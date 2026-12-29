"""Build multi-terminal signal trees and short inner-plane escapes. No guide tracks."""
from collections import defaultdict
import math

from reda.core import security
from reda.hardware_ir.document import require
from .design import WIDTH, EDGE
from .grid import Grid, SCALE, VIA_COST, cell
from .placement import pads_at

PRIORITY={'ground':0,'plane':1,'rf':2,'local':3,'analog':4,'clock':5,'fast':6,'power':7,'signal':8}


def fields(d,pads):
    extent=(EDGE,EDGE,round(d.w-EDGE,5),round(d.h-EDGE,5))
    regions={d.ground:extent}
    if len(d.planes)==1:
        regions[d.planes[0]]=extent
        return regions
    # A split is only valid when one straight axis separates the power sinks.
    best=None
    for axis in (0,1):
        bounds={n:[pads[p.key].center[axis] for p in d.by_net[n]] for n in d.planes}
        a,b=sorted(d.planes,key=lambda n:min(bounds[n]))
        low,high=max(bounds[a]),min(bounds[b])
        trial=(high-low,axis,a,b,round((low+high)/2,3))
        if best is None or trial>best:best=trial
    gap,axis,a,b,where=best
    require(gap>=2.4,'电源负载交错，不能安全切分内电层，请调整分区或使用单电源面')
    left,right=list(extent),list(extent)
    left[axis+2]=where-.3
    right[axis]=where+.3
    regions[a]=tuple(left)
    regions[b]=tuple(right)
    return regions


def tree(pads):
    # Prim tree, tied by physical pin keys. Admit the existing trace as a
    # tap point below so a multi-drop net does not retrace every branch.
    start=min(pads,key=lambda p:(not p.through,p.key))
    placed=[start]
    remaining={p.key:p for p in pads if p!=start}
    while remaining:
        _,a,b=min(((math.dist(p.center,q.center),p,q) for p in placed for q in remaining.values()),
                  key=lambda row:(row[0],row[1].key,row[2].key))
        yield a,b
        placed.append(remaining.pop(b.key))


def _lines(grid, path, route):
    for a,b in zip(path,path[1:]):
        if a//grid.plane!=b//grid.plane:
            k=a%grid.plane
            require(not grid.no_drill[k],'新过孔距离不足')
            route['vias'].append(k)
            grid.forbid_via(k)
        else:
            route['lines'].append((a,b))


def _ends(grid,pad):
    k=grid.node(pad.center)
    return [k,k+grid.plane] if pad.through else [k]


def _tap(grid,route,src,dst):
    goals=_ends(grid,dst)
    best=math.dist(src.center,dst.center)
    x,y=grid.xy(grid.node(src.center))
    for a,b in route['lines']:
        u,v=grid.xy(a)
        dx,dy=grid.xy(b)
        dx,dy=dx-u,dy-v
        length=max(abs(dx),abs(dy))
        prop=((x-u)*dx+(y-v)*dy)/(dx*dx+dy*dy)
        k=a+max(0,min(length,round(prop*length)))*((b-a)//length)
        score=math.dist(src.center,grid.point(k))+(2 if k>=grid.plane and not src.through else 0)
        if score<best:
            goals=[k]
            best=score
    return goals


def _fanout(grid,group,route,rect,pairs):
    # One GND via can serve adjacent tied pins. A plated pin already goes
    # through its field and should never receive a via in its drill.
    x,y,u,v=rect
    area=(math.ceil((x+.4)*SCALE),math.ceil((y+.4)*SCALE),
          math.floor((u-.4)*SCALE),math.floor((v-.4)*SCALE))
    barrels={grid.node(p.center) for p in group if p.through}
    peers={p.key:p for p in group}
    placed={p.key for p in group if p.through}
    for p in sorted(group,key=lambda p:(p.key in pairs,not p.ref.startswith('U'),p.key)):
        if p.through:continue
        start=grid.node(p.center)
        target=pairs.get(p.key)
        if target in placed:
            path=grid.search([start],[grid.node(peers[target].center)],via_cost=0,limit=1100)
            if path and sum(math.dist(grid.point(a),grid.point(b)) for a,b in zip(path,path[1:]))<=3.8:
                _lines(grid,path,route)
                placed.add(p.key)
                continue
        path=grid.search([start],barrels,plane_field=area,limit=18000)
        if not path:return p.key
        _lines(grid,path,route)
        placed.add(p.key)
        k=path[-1]
        if k not in barrels:
            route['vias'].append(k)
            grid.forbid_via(k)
            barrels.add(k)


def _signals(grid,group,route,kind):
    for dst,src in tree(group):
        goals=_tap(grid,route,src,dst)
        # RF must stay on the component side. Clocks strongly prefer L1.
        fee={'rf':0,'clock':VIA_COST*3,'fast':VIA_COST*2,'local':VIA_COST*2}.get(kind,VIA_COST)
        path=None
        if kind in ('clock','fast'):
            path=grid.search([grid.node(src.center)],[k for k in goals if k<grid.plane],
                             via_cost=0,limit=12000)
            if path and sum(math.dist(grid.point(a),grid.point(b)) for a,b in zip(path,path[1:]))>1.5*math.dist(src.center,dst.center)+3:
                path=None
        if not path:path=grid.search(_ends(grid,src),goals,via_cost=fee)
        if not path and goals!=_ends(grid,dst):
            path=grid.search(_ends(grid,src),_ends(grid,dst),via_cost=fee)
        if not path:return src.key+' / '+dst.key
        _lines(grid,path,route)


def stitch(d,grid,routes):
    """Tie the outer ground fills to the reference field where clearance permits."""
    ground=d.ground
    route=routes[ground]
    grid.mask(ground,route['width'],routes)
    pitch=d.stitch
    xqty,yqty=math.floor((d.w-4)/pitch),math.floor((d.h-4)/pitch)
    seeds=[(2+i*(d.w-4)/xqty,y) for i in range(xqty+1) for y in (2,d.h-2)] if xqty else []
    if yqty:seeds.extend((x,2+i*(d.h-4)/yqty) for i in range(1,yqty) for x in (2,d.w-2))
    # Anchor GND return sites near a signal layer transition as well.
    for name,other in routes.items():
        if d.kinds[name] not in ('clock','fast','rf'):continue
        for k in other['vias']:
            x,y=grid.point(k)
            seeds.extend(((x-1.2,y),(x+1.2,y)))
    result=[]
    for x,y in seeds:
        if not (1<x<d.w-1 and 1<y<d.h-1):continue
        k=grid.node((x,y))
        if not grid.no_drill[k]:
            route['vias'].append(k)
            result.append(k)
            grid.forbid_via(k)
    return result


def _summary(grid,routes):
    return dict(lines=sum(len(row['lines']) for row in routes.values()),
                vias=sum(len(row['vias']) for row in routes.values()),
                length_mm=round(sum(math.dist(grid.point(a),grid.point(b))
                                    for row in routes.values() for a,b in row['lines']),3))


def merge(grid,lines):
    """Union overlapping intervals on the same track axis, net and side."""
    groups=defaultdict(list)
    for a,b in lines:
        a,b=sorted((a,b))
        x,y=grid.xy(a)
        u,v=grid.xy(b)
        step=(b-a)//max(u-x,v-y)
        axis={1:y,grid.cols:x,grid.cols+1:x-y,grid.cols-1:x+y}[step]
        groups[a//grid.plane,step,axis].append((a,b))
    for intervals in groups.values():
        (a,b),*rest=sorted(intervals)
        for u,v in rest:
            if u>b:
                yield a,b
                a,b=u,v
            else:
                b=max(b,v)
        yield a,b


def export(grid,routes):
    def branch(row):
        return dict(width=row['width'],vias=[grid.point(k) for k in row['vias']],
                    lines=[(a//grid.plane+1,*grid.point(a),*grid.point(b)) for a,b in row['lines']])
    return {n:branch(row) for n,row in sorted(routes.items())}


def _restore(grid,row):
    return dict(width=row['width'],vias=[grid.node(pt) for pt in row['vias']],
                lines=[(grid.node((x,y),layer-1),grid.node((u,v),layer-1))
                       for layer,x,y,u,v in row['lines']])


def route(d,layout, *, priority=(), exclusions=(), keep=None, extra_clearance=0):
    pads=pads_at(d,layout['poses'])
    groups={n:[pads[p.key] for p in ps] for n,ps in d.by_net.items()}
    regions=fields(d,pads)
    grid=Grid(d.w,d.h,pads,layout['holes'],exclusions)
    def key(n):
        kind=d.kinds[n]
        xs,ys=zip(*(p.center for p in groups[n]))
        span=max(xs)-min(xs)+max(ys)-min(ys)
        return 6.5 if kind=='analog' and span>12 else PRIORITY[kind],span,n
    order=list(dict.fromkeys([*priority,*sorted(groups,key=key)]))
    routes={n:_restore(grid,row) for n,row in (keep or {}).items()}
    fixed=set(routes)
    log=[]
    best=None
    for i in range(d.rounds):
        errors={}
        security.checkpoint()
        previous=set(routes)
        for net in order:
            if net in routes:continue
            security.checkpoint()
            kind=d.kinds[net]
            row=dict(lines=[],vias=[],width=WIDTH[kind])
            grid.mask(net,row['width']+extra_clearance,routes)
            try:
                if net in regions:
                    failed=_fanout(grid,groups[net],row,regions[net],d.hard)
                else:
                    failed=_signals(grid,groups[net],row,kind)
            except ValueError as exc:
                security.checkpoint()
                failed=str(exc)
            if failed:
                errors[net]=failed
            else:
                row['lines']=list(merge(grid,row['lines']))
                routes[net]=row
        summary=_summary(grid,routes)
        log.append(dict(round=i+1,retained=len(previous),completed=len(routes),
                        unresolved=errors,expanded=grid.expanded,**summary))
        rank=(len(errors),summary['vias'],summary['length_mm'])
        if best is None or rank<best[0]:best=rank,routes.copy(),errors
        if not errors or grid.expanded>=grid.budget:break
        # Negotiate only around the failed terminals. Other nets retain their
        # entire routed tree, including all branches and fan-out vias.
        stuck=[]
        for net,message in errors.items():
            keys=message.split(' / ')
            stuck.extend([p.center for p in groups[net] if p.key in keys] or
                         [p.center for p in groups[net]])
        radius=(4+i*3)*SCALE
        def close(k):
            return any(math.dist(grid.xy(k),(cell(x),cell(y)))<radius for x,y in stuck)
        redo=[n for n,row in routes.items() if n not in fixed and (
              any(close(k) for k in row['vias']) or any(close(k) for ab in row['lines'] for k in ab))]
        if not redo:break
        log[-1]['retry']=redo
        for n in redo:del routes[n]
        order=list(errors)+[n for n in order if n not in errors]
    _,routes,errors=best
    stitching=stitch(d,grid,routes) if not errors and d.ground not in fixed else []
    return dict(routes=export(grid,routes),errors=errors,iterations=log,
                fields=regions,stitching=[grid.point(k) for k in stitching],**_summary(grid,routes))
