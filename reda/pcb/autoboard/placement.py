"""Edge fixtures, functional zoning and pin-driven footprint packing."""
from collections import defaultdict
import math

import numpy as np

from reda.core import security
from reda.hardware_ir.document import require
from .design import ANGLES, EDGE, collides, envelope, place, rect, rotate

BODY_GAP=.36
WEIGHTS=dict(ground=.025,plane=.06,power=.4,rf=4,analog=1.5,clock=2.1,fast=1.7,local=3,signal=1)


def _holes(d, poses):
    return d.mounts+[(*place((x,y),poses[r]),dia) for r in poses for x,y,dia in d.holes[r]]


def pads_at(d, poses):
    return {p.key:p.at(poses[p.ref]) for p in d.pads.values() if p.ref in poses}


def _keepouts(d):
    return [(x-dia/2-.65,y-dia/2-.65,x+dia/2+.65,y+dia/2+.65) for x,y,dia in d.mounts]


def _edge(d,r,b):
    # A connector's shell can overhang on its declared mating side only.
    edge=d.ports.get(r,{}).get('edge')
    return ((b[0]>=.20 or edge=='W') and (b[1]>=.20 or edge=='S') and
            (b[2]<=d.w-.20 or edge=='E') and (b[3]<=d.h-.20 or edge=='N'))


def verify(d, poses):
    """Recompute constraints from the final poses, independently of trial order."""
    require(poses.keys()==d.by_ref.keys(),'位姿清单与板上器件不一致')
    bounds={}
    pads=pads_at(d,poses)
    for r,(x,y,a) in poses.items():
        require(a in ANGLES and 0<x<d.w and 0<y<d.h,'无效器件位姿 '+r)
        if r in d.fixed:
            require(a==d.fixed[r][2] and math.dist((x,y),d.fixed[r][:2])<.0001,'机械位置改变 '+r)
        if r in d.ports:
            p=d.ports[r]
            depth={'E':d.w-x,'W':x,'N':d.h-y,'S':y}[p['edge']]
            require(abs(depth-p['inset_mm'])<.0001 and a==p['angle'],'接口边距或方向错误 '+r)
        b=rect(d.bounds[r],(x,y,a))
        require(_edge(d,r,b),'器件越过板边 '+r)
        for other,b2 in bounds.items():
            require(not collides(b,b2,BODY_GAP-.0001),'器件干涉 '+other+' / '+r)
        for hole in _keepouts(d):
            require(not collides(b,hole,BODY_GAP-.0001),'安装孔被占用 '+r)
        if d.module and r!=d.spec['module']['header']:
            require(not collides(b,d.module,BODY_GAP-.0001),'侵入核心板 '+r)
        bounds[r]=b
    for p in pads.values():
        a,b,c,e=p.bounds
        require(min(a,b,d.w-c,d.h-e)>=EDGE-.0001,'焊盘太靠板边 '+p.key)
    for a,b,dist in d.apart:
        require(math.dist(poses[a][:2],poses[b][:2])>=dist-.0001,'器件隔离距离不足 '+a+' / '+b)
    checks=[]
    for cap,target in sorted(d.hard.items()):
        distance=math.dist(pads[cap].center,pads[target].center)
        require(distance<=d.limit+.00001, '去耦距离超限 '+cap)
        checks.append(dict(pad=cap,target=target,mm=round(distance,5)))
    return checks


class Packing:
    def __init__(self,d,variant):
        self.d=d
        self.variant=variant
        self.poses={}
        self.taken=_keepouts(d)
        self.peers=defaultdict(list)
        self.groups=defaultdict(list)
        self.bodies={r:envelope([p.bounds for p in ps]) for r,ps in d.by_ref.items()}
        for cap,target in d.hard.items():
            self.groups[target].append(d.pads[cap])

    def put(self, ref, pose):
        require(ref not in self.poses,'重复摆放 '+ref)
        self.poses[ref]=pose
        self.taken.append(rect(self.d.bounds[ref],pose))
        for p in self.d.by_ref[ref]:
            if p.net:
                self.peers[p.net].append(place(p.center,pose))

    def feasible(self,r,offset,x,y,angle,margin=0):
        d=self.d
        left,bottom,right,top=rect(d.bounds[r],(0,0,angle))
        edge=d.ports.get(r,{}).get('edge')
        lo,bt,hi,tp=rect(self.bodies[r],(0,0,angle))
        keep=(x+lo>=EDGE)&(x+hi<=d.w-EDGE)&(y+bt>=EDGE)&(y+tp<=d.h-EDGE)
        if edge!='W':keep &= x+left>=.21
        if edge!='S':keep &= y+bottom>=.21
        if edge!='E':keep &= x+right<=d.w-.21
        if edge!='N':keep &= y+top<=d.h-.21
        # Coarse envelope rejection first. No combinatorial search across the whole board.
        x0,x1,y0,y1=offset
        gap=BODY_GAP+margin
        for l,b,h,t in self.taken:
            if x0+left>=h+gap or x1+right<=l-gap or y1+top<=b-gap or y0+bottom>=t+gap:continue
            keep &= (x+left>=h+gap)|(x+right<=l-gap)|(y+bottom>=t+gap)|(y+top<=b-gap)
        for a,b,distance in d.apart:
            if r in (a,b):
                other=a if b==r else b
                if other in self.poses:
                    q=self.poses[other]
                    keep &= (x-q[0])**2+(y-q[1])**2>=(distance+.001)**2
        return keep

    def score(self,r,x,y,angle):
        d=self.d
        score=0.
        for p in d.by_ref[r]:
            if not self.peers[p.net]:continue
            # Give a multi-drop supply less pull than a dedicated signal pair.
            wx,wy=rotate(p.center,angle)
            peers=self.peers[p.net]
            weight=WEIGHTS[d.kinds[p.net]]/len(d.by_net[p.net])
            if len(peers)>4:
                peers=[(sum(v[0] for v in peers)/len(peers),sum(v[1] for v in peers)/len(peers))]
            for a,b in peers:
                score=score+weight*np.hypot(x+wx-a,y+wy-b)
        return score

    def remote(self,r):
        """Look through unplaced series passives to orient a functional block.

        An IC on one side of a damping resistor still belongs close to the
        driver on the other. Do not infer signal paths through shared rails.
        """
        d=self.d
        for terminal in d.by_ref[r]:
            kind=d.kinds.get(terminal.net)
            if kind not in ('rf','clock','fast','analog'):continue
            todo=[(terminal,0)]
            seen=set()
            while todo:
                src,depth=todo.pop(0)
                if src.net in seen or depth>4:continue
                seen.add(src.net)
                for p in d.by_net[src.net]:
                    if p.ref in (src.ref,r):continue
                    if p.ref in self.poses and depth:
                        yield terminal,place(p.center,self.poses[p.ref]),WEIGHTS[kind]/depth
                    elif len(d.by_ref[p.ref])==2 and p.ref not in self.poses:
                        for q in d.by_ref[p.ref]:
                            if q.pin!=p.pin and d.kinds.get(q.net) in ('rf','clock','fast','analog'):
                                todo.append((q,depth+1))

    def primary(self,r):
        d,v=self.d,self.variant
        part=d.ports.get(r)
        if part:
            side=part.get('side','middle')
            edge=part['edge']
            extent=d.w if edge in ('N','S') else d.h
            along=np.arange(1.,extent,.5)
            inset=part['inset_mm']
            pos=np.full_like(along, (d.h-inset if edge=='N' else d.w-inset if edge=='E' else inset))
            x,y=(along,pos) if edge in ('N','S') else (pos,along)
            center={'left':.25,'right':.75,'upper':.72,'lower':.28,'middle':.5}[side]
            penalty=(along-extent*center)**2*.26
            angles=(part['angle'],)
        else:
            xs=np.arange(1.,d.w,1. if v<2 else .8)
            ys=np.arange(1.,d.h,1. if v<2 else .8)
            x,y=map(np.ravel,np.meshgrid(xs,ys))
            zone=d.zones.get(r)
            tx=.18 if zone and 'W' in zone else .82 if zone and 'E' in zone else .5
            ty=.74 if zone and 'N' in zone else .22 if zone and 'S' in zone else .50
            # Avoid collapsing unconstrained blocks into the hosting module.
            ty+=((0,.04,-.04,.08,-.08)[v])
            penalty=((x-d.w*tx)**2+(y-d.h*ty)**2)*(.16 if zone else .007)
            angles=ANGLES
        lookahead=list(self.remote(r)) if v in (1,2,3) and not part else []
        spans=(min(x),max(x),min(y),max(y))
        best=None
        for angle in angles:
            keep=self.feasible(r,spans,x,y,angle,margin=(2.6 if part else 4.5))
            if not keep.any():continue
            value=penalty[keep]+self.score(r,x[keep],y[keep],angle)*(.5+.2*v)
            for pin,(px,py),weight in lookahead:
                a,b=rotate(pin.center,angle)
                # Limit the displacement of the requested zone while rewarding
                # an angle that faces the destination.
                centre=np.hypot(x[keep]-px,y[keep]-py)
                travel=np.hypot(x[keep]+a-px,y[keep]+b-py)
                value+=weight*(travel-centre*(.95-.05*v))
            j=int(np.argmin(value))
            choice=(float(value[j]),round(float(x[keep][j]),5),round(float(y[keep][j]),5),angle)
            if best is None or choice<best:best=choice
        require(best,'没有器件放置空间 '+r)
        self.put(r,best[1:])

    def decouple(self,target):
        d=self.d
        caps=self.groups[target]
        power=d.pads[target]
        pose=self.poses[power.ref]
        px,py=place(power.center,pose)
        best=None
        # Search a full bank at once. Greedily placing the first cap on the
        # centreline can starve the other two at a corner pin.
        for angle in ANGLES:
            u,v=rotate((1,0),angle)
            mx,my=rotate((0,1),angle)
            pitch=math.ceil((max(d.bounds[p.ref][3]-d.bounds[p.ref][1] for p in caps)+BODY_GAP+.04)*20)/20
            outer=np.arange(.8,d.limit+.001,.1)
            lateral=np.arange(-d.limit,d.limit+.001,.1)
            a,b=map(np.ravel,np.meshgrid(outer,lateral))
            active=np.ones_like(a,dtype=bool)
            objective=np.zeros_like(a)
            trials=[]
            for i,p in enumerate(caps):
                dx,dy=rotate(p.center,angle)
                spacing=b+(i-(len(caps)-1)/2)*pitch
                x=px+u*a+mx*spacing-dx
                y=py+v*a+my*spacing-dy
                dist=a*a+spacing*spacing
                active &= dist<=(d.limit-.0001)**2
                active &= self.feasible(p.ref,(x.min(),x.max(),y.min(),y.max()),x,y,angle)
                objective+=dist
                trials.append((p.ref,x,y,angle))
            if active.any():
                j=int(np.argmin(np.where(active,objective,np.inf)))
                rank=float(objective[j])
                if best is None or rank<best[0]:
                    best=(rank,[(r,(round(float(x[j]),5),round(float(y[j]),5),ang))
                                for r,x,y,ang in trials])
        require(best,'去耦组无可行位置 '+target)
        for r,pose in best[1]:self.put(r,pose)

    def peer(self,r,pair):
        p,q=pair
        px,py=place(q.center,self.poses[q.ref])
        d=self.d
        best=None
        # Clearance beyond the minimum leaves room to escape dense pin rows.
        margin=(.38,.20,.52,.65,.10)[self.variant]
        for reach in (7,14,28):
            step=.2 if reach<=7 else .4
            x,y=map(np.ravel,np.meshgrid(np.arange(round(px)-reach,round(px)+reach,step),
                                         np.arange(round(py)-reach,round(py)+reach,step)))
            span=(x.min(),x.max(),y.min(),y.max())
            for angle in ANGLES:
                keep=self.feasible(r,span,x,y,angle,margin=margin)
                if not keep.any():continue
                xx,yy=x[keep],y[keep]
                dx,dy=rotate(p.center,angle)
                cost=3*np.hypot(xx+dx-px,yy+dy-py)+self.score(r,xx,yy,angle)
                j=int(np.argmin(cost))
                entry=(round(float(cost[j]),7),round(float(xx[j]),5),round(float(yy[j]),5),angle)
                if best is None or entry<best:best=entry
            if best:break
        require(best,'没有就近器件放置空间 '+r)
        self.put(r,best[1:])

    def run(self):
        d=self.d
        for r,pose in d.fixed.items():self.put(r,pose)
        if d.module:self.taken.append(d.module)
        for r in sorted(d.ports):self.primary(r)
        for r in sorted(d.zones,key=lambda k:(-len(d.by_ref[k]),k)):
            self.primary(r)
        # ICs, connectors and other root packages before pin-bound components.
        for r in sorted(set(d.by_ref)-self.poses.keys()-d.near.keys(),
                        key=lambda k:(-len(d.by_ref[k]),k)):
            security.checkpoint()
            if len(d.by_ref[r])<=2:
                links=[(p,q) for p in d.by_ref[r] if p.net for q in d.by_net[p.net] if q.ref in self.poses]
                if links:
                    self.peer(r,min(links,key=lambda link: (len(d.by_net[link[0].net]),link[1].key)))
                    continue
            self.primary(r)
        remaining=set(d.near)
        while remaining:
            security.checkpoint()
            ready=[r for r in remaining if d.near[r][1].ref in self.poses]
            require(ready,'就近约束循环引用')
            def rank(r):
                p,q=d.near[r]
                if p.key in d.hard:return (0,-len(self.groups[q.key]),q.key,r)
                return (1,-WEIGHTS[d.kinds[p.net]],q.key,r)
            r=min(ready,key=rank)
            p,q=d.near[r]
            if p.key in d.hard:
                self.decouple(q.key)
                remaining.difference_update(x.ref for x in self.groups[q.key])
            else:
                self.peer(r,(p,q))
                remaining.remove(r)
        checks=verify(d,self.poses)
        pads=pads_at(d,self.poses)
        length=0
        for net,group in d.by_net.items():
            xs,ys=zip(*(pads[p.key].center for p in group))
            length+=WEIGHTS[d.kinds[net]]*(max(xs)-min(xs)+max(ys)-min(ys))
        return dict(variant=self.variant,poses=self.poses,decoupling=checks,
                    weighted_hpwl_mm=round(length,4),holes=_holes(d,self.poses))


def variants(d):
    good,failed=[],[]
    for i in range(d.variants):
        security.checkpoint()
        try:
            good.append(Packing(d,i).run())
        except ValueError as e:
            security.checkpoint()
            failed.append(dict(variant=i,error=str(e)))
    return sorted(good,key=lambda x:(x['weighted_hpwl_mm'],x['variant'])),failed
