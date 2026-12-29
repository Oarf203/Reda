"""Conservative 0.1 mm lattice for two signal layers and plated through vias.

Copper is represented by blocked centre points, with an extra sagitta allowance
between lattice samples. A separate vector check is required after routing.
"""
from functools import lru_cache
from heapq import heappop, heappush
import math

import numpy as np

from reda.core import security
from .design import EDGE, GAP, VIA

STEP=.1
SCALE=10
GUARD=.020
VIA_COST=180


def cell(v):
    return round(v*SCALE)


def mm(t):
    return t/SCALE


def compact(nodes):
    if len(nodes)<=2:return list(nodes)
    return [nodes[0],*(b for a,b,c in zip(nodes,nodes[1:],nodes[2:]) if c-b!=b-a),nodes[-1]]


@lru_cache(maxsize=96)
def _disc(radius):
    # Both centreline samples can be offset by half a diagonal step.
    n=math.ceil(radius)
    return tuple((i,j) for i in range(-n,n+1) for j in range(-n,n+1) if i*i+j*j<=radius**2)


class Grid:
    def __init__(self, width, height, pads, holes, exclusions=()):
        self.cols=math.floor(width*SCALE)+1
        self.rows=math.floor(height*SCALE)+1
        self.plane=self.cols*self.rows
        self.pads=pads
        self.holes=holes
        self.exclusions=exclusions
        self.directions=(1,self.cols,-1,-self.cols,self.cols+1,self.cols-1,-self.cols+1,-self.cols-1)
        self._paint={}
        self.expanded=0
        self.budget=1_200_000

    def node(self,point,side=0):
        return side*self.plane+cell(point[1])*self.cols+cell(point[0])

    def xy(self,k):
        return k%self.cols, (k%self.plane)//self.cols

    def point(self,k):
        x,y=self.xy(k)
        return mm(x),mm(y)

    def _rectangle(self,mask,rect,r):
        x0,y0,x1,y1=rect
        left=max(0,math.ceil((x0-r)*SCALE))
        right=max(0,min(self.cols,math.floor((x1+r)*SCALE)+1))
        bottom=max(0,math.ceil((y0-r)*SCALE))
        top=max(0,min(self.rows,math.floor((y1+r)*SCALE)+1))
        mask[...,bottom:top,left:right]=True

    def _indices(self,a,b,radius):
        """Union of disks along a cardinal, diagonal or zero-length run."""
        key=a,b,round(radius*SCALE,5)
        if key in self._paint:return self._paint[key]
        x,y=self.xy(a)
        u,v=self.xy(b)
        count=max(abs(u-x),abs(v-y))
        inc=(b-a)//count if count else 0
        centre=np.arange(count+1,dtype=np.int32)*inc+a
        offsets=np.array([dy*self.cols+dx for dx,dy in _disc(key[2])],dtype=np.int32)
        hits=(centre[:,None]+offsets[None,:]).ravel()
        if min(x,u,y,v,self.cols-max(x,u)-1,self.rows-max(y,v)-1)<key[2]:
            # Off-board disk pixels cannot spill into an adjacent row or layer.
            first=a//self.plane*self.plane
            hit_x=centre[:,None]%self.cols+np.array([dx for dx,_ in _disc(key[2])],dtype=np.int32)
            hits=hits[(hits>=first)&(hits<first+self.plane)&((hit_x>=0)&(hit_x<self.cols)).ravel()]
        if len(hits)>100:
            hits=np.unique(hits)
        if len(self._paint)<10000:self._paint[key]=hits
        return hits

    def mask(self, net, width, routes):
        """Rebuild masks from surviving branches after each negotiated rip-up."""
        trace=np.zeros((2,self.rows,self.cols),dtype=np.bool_)
        drill=np.zeros((self.rows,self.cols),dtype=np.bool_)
        for arr,r in ((trace,width/2),(drill,VIA/2)):
            keep=math.ceil((EDGE+r+GUARD)*SCALE)
            arr[...,:keep,:]=arr[...,-keep:,:]=True
            arr[...,:,:keep]=arr[...,:,-keep:]=True
            for x,y,d in self.holes:
                self._rectangle(arr,(x,y,x,y),d/2+r+.35)
            for bounds in self.exclusions:
                self._rectangle(arr,bounds,r+GAP)
        for p in self.pads.values():
            if p.net!=net:
                self._rectangle(trace if p.through else trace[0],p.bounds,width/2+GAP+GUARD)
            # No via-in-pad, including the pad being fanned out.
            self._rectangle(drill,p.bounds,VIA/2+GAP+GUARD)
        self.trace=trace.reshape(-1)
        self.drill=drill.reshape(-1)
        for other,route in routes.items():
            for a,b in route['lines']:
                if other!=net:
                    self.trace[self._indices(a,b,(width+route['width'])/2+GAP+GUARD)]=True
                    self.drill[self._indices(a%self.plane,b%self.plane,
                                             (VIA+route['width'])/2+GAP+GUARD)]=True
            for k in route['vias']:
                self.forbid_via(k)
                if other!=net:
                    idx=self._indices(k,k,(VIA+width)/2+GAP+GUARD)
                    self.trace[idx]=self.trace[self.plane+idx]=True
        self.blocked=memoryview(self.trace).cast('B')
        self.no_drill=memoryview(self.drill).cast('B')

    def forbid_via(self,k):
        self.drill[self._indices(k,k,VIA+GAP+GUARD)]=True

    def _direct(self, start, end):
        x,y=self.xy(start)
        u,v=self.xy(end)
        dx,dy=abs(u-x),abs(v-y)
        a=1 if u>x else -1
        b=self.cols if v>y else -self.cols
        diag,leg=min(dx,dy),abs(dx-dy)
        long=a if dx>dy else b
        for steps in ([(a+b,diag),(long,leg)],[(long,leg),(a+b,diag)]):
            path=[start]
            for inc,length in steps:
                if not length:continue
                last=path[-1]
                if any(self.blocked[last+i*inc] for i in range(1,length+1)):break
                path.append(last+inc*length)
            if path[-1]==end:return path

    def _shorten(self,path):
        """Remove staircase fragments while preserving every layer transition."""
        small=[path[0]]
        i=0
        while i<len(path)-1:
            for j in range(min(i+15,len(path)-1),i+2,-1):
                if any(k//self.plane!=path[i]//self.plane for k in path[i+1:j+1]):continue
                direct=self._direct(path[i],path[j])
                if direct:
                    small.extend(direct[1:])
                    i=j
                    break
            else:
                i+=1
                small.append(path[i])
        return small

    def search(self, sources, targets, *, via_cost=VIA_COST, plane_field=None, limit=85000):
        """Weighted octile A*. A plane escape ends at a via or a same-net barrel."""
        starts=[k for k in sources if not self.blocked[k]]
        stops={k for k in targets if not self.blocked[k]}
        if not starts or (not stops and not plane_field):return None
        plane=self.plane
        if not plane_field:
            for a in starts:
                for b in sorted(stops):
                    if a//plane==b//plane:
                        direct=self._direct(a,b)
                        if direct:return direct
            goal=next(iter(stops))
            gx,gy=self.xy(goal)
            target_side=goal//plane if len(stops)==1 else -1
        else:
            x1,y1,x2,y2=plane_field
        width=self.cols
        queue=[]
        came={}
        best={}
        for a in starts:
            heappush(queue,(0,0,a,0))
            best[a]=0
        pop,push=heappop,heappush
        blocked,no_drill=self.blocked,self.no_drill
        costs=tuple((k,(10 if i<4 else 14)) for i,k in enumerate(self.directions))
        end_count=min(self.expanded+limit,self.budget)
        while queue and self.expanded<end_count:
            _,g,k,last=pop(queue)
            if best[k]!=g:continue
            self.expanded+=1
            if self.expanded%4096==0:security.checkpoint()
            found=k in stops
            if plane_field and not no_drill[k]:
                x,y=k%width,k//width
                if x1<=x<=x2 and y1<=y<=y2:found=True
            if found:
                path=[k]
                while k in came:
                    k=came[k]
                    path.append(k)
                return self._shorten(compact(path[::-1]))
            bottom=k>=plane
            for step,cost in costs:
                n=k+step
                if blocked[n]:continue
                score=g+cost+(8 if last and step!=last else 0)+(1 if bottom else 0)
                if score>=best.get(n,10**10):continue
                best[n]=score
                came[n]=k
                h=0
                if not plane_field:
                    dx=abs(n%width-gx)
                    dy=abs((n%plane)//width-gy)
                    h=(max(dx,dy)*22+min(dx,dy)*9)
                    if target_side>=0 and bottom!=target_side:h+=via_cost
                push(queue,(score+h,score,n,step))
            if not plane_field and via_cost and not no_drill[k%plane]:
                n=k-plane if bottom else k+plane
                score=g+via_cost
                if not blocked[n] and score<best.get(n,10**10):
                    best[n]=score
                    came[n]=k
                    dx=abs(n%width-gx)
                    dy=abs((n%plane)//width-gy)
                    h=max(dx,dy)*22+min(dx,dy)*9
                    if target_side>=0 and (not bottom)!=target_side:h+=via_cost
                    push(queue,(score+h,score,n,0))
        return None
