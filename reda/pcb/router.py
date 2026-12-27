"""P4–P6. Bounded placement and grid search. No changes to original copper."""
from collections import defaultdict
from dataclasses import replace
import heapq
import math

from shapely import LineString, Point, affinity, box
from shapely.ops import unary_union,linemerge

from reda.core import security
from reda.hardware_ir.edit import require
from .geometry import Obstacles, point, track, via, rectangle
from .electrical import pin_loop_issues, preference
from .rules import FIXED_ROLES, fabrication_issues, net_width, reference_planes, width_issue


def hpwl(board,classes):
    groups=defaultdict(list)
    for p in board.pads():
        if p.net:groups[p.net].append(p.center)
    total=0
    for net,coords in groups.items():
        x,y=zip(*coords)
        w={'ground':.1,'power':.4,'memory':2,'clock':3,'fast':2}.get(classes[net],1)
        total+=w*(max(x)-min(x)+max(y)-min(y))
    return round(total,5)


def priority(board,r):
    """Only declared roles and constraints affect the local trial order."""
    pads=board.pads()
    bottlenecks={p.net for p in pads if p.ref in r['fanout']}
    loops={ref for row in r['electrical'] if row['kind'] in ('loop','bypass') for ref in row['refs']}
    critical={p.net for p in pads if p.ref in loops} | set(r['current_ma'])
    critical.update(row[key] for row in r['electrical'] if row['kind']=='pin_loop'
                    for key in ('supply_net','return_net'))
    sensitive={row['net'] for row in r['electrical'] if row['kind'] in ('sense','timing')}
    pairs={n for pair in r['pairs'] for n in pair}
    return {n:0 if n in bottlenecks else 1 if n in critical or kind=='power' else
            2 if n in pairs else 3 if n in sensitive or kind in ('fast','clock','memory') else 4
            for n,kind in r['classes'].items()}


def _referenced_pad(pad,planes,r,dx=0,dy=0):
    origin=Point(pad.center[0]+dx,pad.center[1]+dy).buffer(net_width(r,pad.net)/2)
    return any(k in pad.layers and k in planes and planes[k].covers(origin) for k in r['signal_layers'])


def placement(board,r,variant,targets):
    selected=list(dict.fromkeys([*targets,*r['movable']]))
    if not selected:return []
    boxes=board.bounds()
    routed={c.net for c in board.copper if c.kind!='pad'} | board.locked_nets
    required=set(r.get('reference_nets',()))
    planes=reference_planes(r) if required else {}
    fixed=set(board.locked)|set(r['fixed'])
    fixed.update(k for k,v in (r.get('strategy') or {}).get('roles',{}).items() if v in FIXED_ROLES)
    fixed.update(p.ref for p in board.pads() if p.net in routed or len(p.layers)>1)
    # Reject the entire move list before translating even one pad.
    for ref in selected:
        require(ref not in fixed and ref in boxes,
                ref+' 已固定、缺少几何或已有走线，无法移动')
    if variant%2:selected.reverse()
    if r.get('_local'):
        order=priority(board,r)
        roles=r['strategy'].get('roles',{})
        ranks={'critical':0,'driver':1,'sense':2,'bypass':3}
        pads=board.pads()
        selected.sort(key=lambda ref:(ref not in targets,ranks.get(roles.get(ref),4),
                                       min((order.get(p.net,5) for p in pads if p.ref==ref),default=5)))
    moves=[]
    for ref in selected:
        security.checkpoint()
        local=[p for p in board.pads() if p.ref==ref]
        referenced=[p for p in local if p.net in required]
        nets={p.net for p in local if p.net}
        pitch=max((net_width(r,n) for n in nets),default=r['width'])
        x,y=board.parts[ref]
        neighbors=[p for p in board.pads() if p.ref!=ref and p.net in nets]
        if ref in targets:
            candidates=[point(targets[ref])]
        else:
            anchors=[(x,y)]+[p.center for p in neighbors[:12]]
            if neighbors:
                anchors.insert(0,tuple(sum(k)/len(k) for k in zip(*(p.center for p in neighbors))))
            if r.get('_local'):
                # Consider vacated positions and nearby alternatives around a local peer.
                peers=[k for k in selected if k!=ref and k in boxes]
                peers.sort(key=lambda k:math.dist(board.parts[k],(x,y)))
                anchors.extend(board.parts[k] for k in peers[:2])
                anchors.extend(r['_origins'][k] for k in peers[:2] if r['_origins'][k]!=board.parts[k])
            size=max(boxes[ref].bounds[2]-boxes[ref].bounds[0],boxes[ref].bounds[3]-boxes[ref].bounds[1])
            step=max(r['grid'],size/2+r['clearance'])*(1+.12*variant)
            candidates=[(round((a+i*step)/r['grid'])*r['grid'],round((b+j*step)/r['grid'])*r['grid'])
                        for a,b in anchors for i in range(-3,4) for j in range(-3,4)]
            candidates.append((x,y))
        obstacles=unary_union([v for key,v in boxes.items() if key!=ref]+board.keepouts+
                              [c.shape for c in board.copper if c.kind!='pad'])
        interior=board.outline.buffer(-r['clearance'])
        if ref in r['zones']:
            zone=rectangle(r['zones'][ref])
            interior=interior.intersection(zone)
            if ref not in targets:candidates.append(tuple(zone.centroid.coords[0]))
        penalty=preference(board,ref,r['electrical'])
        best=None
        for index,(a,b) in enumerate(dict.fromkeys(candidates)):
            if index%128==0:security.checkpoint()
            shape=affinity.translate(boxes[ref],a-x,b-y)
            if not interior.covers(shape) or (not obstacles.is_empty and shape.distance(obstacles)<r['clearance']):continue
            if (a,b)!= (x,y) and (a,b) in board.parts.values():continue
            if referenced and not all(_referenced_pad(p,planes,r,a-x,b-y) for p in referenced):continue
            cost=sum(math.dist((a,b),p.center)*(.1 if r['classes'][p.net]=='ground' else 1) for p in neighbors)
            # Prefer a free routing channel around the envelope, capped at one track pitch.
            deficit=0
            if r.get('_local') and not obstacles.is_empty:
                deficit=max(0,2*r['clearance']+pitch-shape.distance(obstacles))
            rank=penalty(a,b),cost+deficit,math.dist((x,y),(a,b)),a,b
            if best is None or rank<best[0]:best=(rank,a,b,shape)
        require(best is not None,ref+' 没有满足板框和避让要求的位置')
        _,a,b,boxes[ref]=best
        if (a,b)!=(x,y):
            board.move(ref,a,b)
            moves.append(dict(op='place_components',ref=ref,x=a,y=b))
    return moves


class RoutingSpace(Obstacles):
    """For declared nets the full stroke must stay inside the layer's reference area."""
    def __init__(self,board,net,r):
        super().__init__(board,net,r['clearance'])
        self.planes=None
        if net in r.get('reference_nets',()):
            self.planes=r['_planes'] if '_planes' in r else reference_planes(r)

    def clear(self,shape,layers):
        if self.planes is not None and len(layers)==1:
            plane=self.planes.get(layers[0])
            if plane is None or not plane.covers(shape):return False
        return super().clear(shape,layers)


def _direct_paths(start,end,layer,free,r):
    x,y=start
    a,b=end
    d=min(abs(a-x),abs(b-y))
    dx,dy=math.copysign(d,a-x),math.copysign(d,b-y)
    for middle in ((x+dx,y+dy),(a-dx,b-dy),(x,b),(a,y)):
        pts=list(dict.fromkeys([start,middle,end]))
        if len(pts)>1 and free.clear(LineString(pts).buffer(r['width']/2),(layer,)):
            yield [(*p,layer) for p in pts]


def direct(start,end,layer,free,r):
    return next(_direct_paths(start,end,layer,free,r),None)


def channel(board,net,start,end,r,budget,variant):
    """Bounded rectilinear channel sweep; no maze search or layer changes."""
    layers=[k for k in r['signal_layers'] if k in start.layers and k in end.layers]
    if not layers or start.center==end.center:return None
    if variant%2:layers.reverse()
    free=RoutingSpace(board,net,r)
    width=net_width(r,net)
    x,y=start.center
    a,b=end.center
    def paths():
        yield [(x,b)]
        yield [(a,y)]
        for i in range(65):
            gap=r['grid']*i
            for h in (min(b,y)-gap,max(b,y)+gap,(b+y)/2-gap,(b+y)/2+gap):
                yield [(x,h),(a,h)]
            for v in (min(a,x)-gap,max(a,x)+gap,(a+x)/2-gap,(a+x)/2+gap):
                yield [(v,y),(v,b)]
    seen=set()
    price=r.get('_route_price')
    best=None
    limit=0
    for middle in paths():
        points=tuple(dict.fromkeys([start.center,*middle,end.center]))
        if points in seen or points[-1]!=end.center:continue
        seen.add(points)
        if budget[0]<=0 or (best and budget[0]<=limit):break
        budget[0]-=1
        if budget[0]%32==0:security.checkpoint()
        line=LineString(points)
        if not line.is_simple:continue
        shape=line.buffer(width/2)
        for layer in layers:
            if free.clear(shape,(layer,)):
                path=[(*p,layer) for p in points]
                if price is None:return path
                if best is None:limit=budget[0]-price.lookahead
                score=line.length+price(path)
                if best is None or score<best[0]:best=score,path
                if score<=math.dist(start.center,end.center)+1e-7:return path
    return best[1] if best else None


def search(board,net,start,end,r,budget,variant):
    free=RoutingSpace(board,net,r)
    if net in r.get('net_widths',{}):r=dict(r,width=net_width(r,net))
    layers=r['signal_layers'][::(-1 if variant%2 else 1)]
    if free.planes is not None:
        layers=[k for k in layers if k in free.planes]
    if budget[0]<=0:return None
    budget[0]-=1
    price=r.get('_route_price')
    best=None
    for k in layers:
        if k in start.layers and k in end.layers:
            if price is None:
                found=direct(start.center,end.center,k,free,r)
                if found:return found
            else:
                for path in _direct_paths(start.center,end.center,k,free,r):
                    penalty=price(path)
                    score=sum(math.dist(a,b) for a,b in zip(path,path[1:]))+penalty
                    if best is None or score<best[0]:best=score,path,penalty
    step=r['grid']
    if best and best[2]<step:return best[1]
    limit=max(0,budget[0]-price.lookahead*8) if best else 0
    x,y=start.center
    queue=[]
    cost,prev={},{}
    for layer in layers:
        if layer in start.layers:
            key=(0,0,layer)
            cost[key]=0
            prev[key]=None
            heapq.heappush(queue,(0,0,key))
    directions=[(1,0),(0,1),(-1,0),(0,-1),(1,1),(-1,1),(-1,-1),(1,-1)]
    def loc(key):return (x+key[0]*step,y+key[1]*step)
    while queue and budget[0]>limit:
        estimate,g,key=heapq.heappop(queue)
        if best and estimate>=best[0]:break
        if cost[key]!=g:continue
        budget[0]-=1
        if budget[0]%128==0:security.checkpoint()
        i,j,k=key
        a=loc(key)
        if k in end.layers and math.dist(a,end.center)<=step*1.45:
            tail=direct(a,end.center,k,free,r) if a!=end.center else [(*a,k)]
            if tail:
                if best and g+sum(math.dist(u,v) for u,v in zip(tail,tail[1:]))+price(tail)>=best[0]:
                    return best[1]
                path=[]
                while prev[key] is not None:
                    key=prev[key]
                    path.append((*loc(key),key[2]))
                return path[::-1]+tail
        choices=[(dx,dy,k) for dx,dy in directions]+[(0,0,layer) for layer in layers if layer!=k]
        for dx,dy,layer in choices:
            jump=layer!=k
            if jump and (prev[key] is None or math.dist(a,end.center)<r['via']/2):continue
            nxt=i+dx,j+dy,layer
            b=loc(nxt)
            turn=prev[key] and (i-prev[key][0],j-prev[key][1])!=(dx,dy)
            score=g+(max(5*step,r['via']*2) if jump else math.dist(a,b))+(step*.35 if turn else 0)
            if score>=cost.get(nxt,math.inf):continue
            if price is not None:
                score+=price([(*a,k),(*b,layer)])
                if score>=cost.get(nxt,math.inf):continue
            if jump:
                if not free.clear(Point(a).buffer(r['via']/2),board.layers):continue
                if any(c.kind!='trace' and c.shape.distance(Point(a))<r['via']/2+r['clearance']
                       for c in board.copper if c.net==net):continue
            elif not free.clear(LineString([a,b]).buffer(r['width']/2),(k,)):continue
            prev[nxt]=key
            cost[nxt]=score
            heapq.heappush(queue,(score+math.dist(b,end.center),score,nxt))
    return best[1] if best else None


def compress(points):
    out=[]
    for p in points:
        if len(out)>=2:
            a,b=out[-2:]
            if math.isclose(math.dist(a,p),math.dist(a,b)+math.dist(b,p),abs_tol=1e-7):
                out.pop()
        out.append(p)
    return out


def emit(board,net,path,r):
    steps=[]
    pts=[]
    width=net_width(r,net)
    def flush():
        xy=compress(pts)
        if len(xy)<2:return
        require(len(xy)<=256,'单条布线路径超过 256 点')
        steps.append(dict(op='route_pcb',net=net,layer=layer,points=xy,width=width))
        board.copper.extend(track(net,layer,a,b,width) for a,b in zip(xy,xy[1:]))
    layer=path[0][2]
    for x,y,k in path:
        if layer!=k:
            flush()
            board.copper.append(via(net,(x,y),r['via'],board.layers,r['drill']))
            steps.append(dict(op='add_via',net=net,x=x,y=y,diameter=r['via'],drill=r['drill']))
            layer=k
            pts=[]
        pts.append([x,y])
    flush()
    return steps


def parallel_paths(start,end,offset,pitch,r,budget):
    yield [start,end],offset
    if not r['pair_detour']:return
    span=math.dist(start,end)
    ux,uy=((b-a)/span for a,b in zip(start,end))
    sign=1 if ux*(offset[0][1]-start[1])-uy*(offset[0][0]-start[0])>0 else -1
    def pos(t,h):return start[0]+ux*t-uy*h,start[1]+uy*t+ux*h
    for i in range(1,33):
        h=i*r['grid']
        lead=max(pitch,span*.1)
        if 2*(lead+h+pitch)>span:break
        for side in (1,-1):
            if budget[0]<=0:return
            budget[0]-=1
            points=[start,pos(lead,0),pos(lead+h,h*side),pos(span-lead-h,h*side),pos(span-lead,0),end]
            cx,cy=(offset[0][0]-start[0])/2,(offset[0][1]-start[1])/2
            center=LineString([(a+cx,b+cy) for a,b in points])
            pair=[]
            for direction,anchor in ((-sign,start),(sign,offset[0])):
                peer=center.offset_curve(direction*pitch/2,join_style='round',quad_segs=4)
                if peer.geom_type=='MultiLineString':peer=linemerge(peer)
                if peer.geom_type!='LineString' or peer.is_empty:break
                other=list(peer.coords)
                if math.dist(other[0],anchor)>1e-5:other.reverse()
                if math.dist(other[0],anchor)>1e-5:break
                pair.append(other)
            if len(pair)==2:yield pair


def paired(board,pads,pair,r,budget):
    # Route both rails in one transaction. The pad pitch must already match.
    a,b=pair
    if any(len(pads[n])!=2 for n in pair) or r['gap']<r['clearance']:return []
    start,end=pads[a]
    x,y=start.center
    dx,dy=end.center[0]-x,end.center[1]-y
    span=math.hypot(dx,dy)
    if span<1e-6 or (dx and dy and not math.isclose(abs(dx),abs(dy),abs_tol=1e-6)):return []
    widths=[net_width(r,n) for n in pair]
    pitch=sum(widths)/2+r['gap']
    for sign in (1,-1):
        sx,sy=-sign*dy*pitch/span,sign*dx*pitch/span
        offset=[(p.center[0]+sx,p.center[1]+sy) for p in pads[a]]
        if not any(all(math.dist(u,v.center)<1e-5 for u,v in zip(offset,order))
                   for order in (pads[b],pads[b][::-1])):continue
        for layer in r['signal_layers']:
            if not all(layer in p.layers for p in pads[a]+pads[b]):continue
            free=[RoutingSpace(board,n,r) for n in pair]
            for paths in parallel_paths(start.center,end.center,offset,pitch,r,budget):
                shapes=[LineString(path).buffer(w/2) for path,w in zip(paths,widths)]
                if shapes[0].distance(shapes[1])<r['clearance']-1e-7:continue
                if not all(f.clear(s,(layer,)) for f,s in zip(free,shapes)):continue
                work=board.clone()
                steps=[]
                for net,path in zip(pair,paths):
                    steps.extend(emit(work,net,[(*p,layer) for p in path],r))
                board.copper=work.copper
                return steps
    return []


def route(board,r,variant,budget):
    steps,misses=[],[]
    issues=fabrication_issues(r)+pin_loop_issues(board,r['electrical'])
    if issues:return [],issues
    if r.get('reference_nets'):r=dict(r,_planes=reference_planes(r))
    pads=defaultdict(list)
    existing={c.net for c in board.copper if c.kind!='pad'}
    for p in board.pads():
        if p.net:pads[p.net].append(p)
    names=list(dict.fromkeys((r['route'] or sorted(n for n,ps in pads.items() if len(ps)>1 and n not in existing))+r['reroute']))
    order=priority(board,r) if r.get('_local') else {}
    pairs=[pair for pair in r['pairs'] if set(pair).intersection(names)]
    paired_nets={n for pair in pairs for n in pair}
    names=[n for n in names if n not in paired_nets]
    def route_pair(pair):
        security.checkpoint()
        if set(pair)&(existing|board.locked_nets) or len(steps)>62 or budget[0]<2:
            reason=' 已有走线或锁定' if set(pair)&(existing|board.locked_nets) else ' 成对布线预算不足'
            misses.append('/'.join(pair)+reason)
            return
        budget[0]-=2
        new=paired(board,pads,pair,r,budget)
        if new:steps.extend(new)
        else:misses.append('/'.join(pair)+(' 成对搜索预算耗尽' if budget[0]<=0 else ' 未找到匹配焊盘间距、层和避障的成对路径'))
    names=sorted(names,key=lambda n:(r['classes'][n] not in ('fast','memory','clock'),len(pads[n]),n))
    if variant%2:names.reverse()
    if names:
        offset=(variant//2)%len(names)
        names=names[offset:]+names[:offset]
    jobs=pairs+names
    if order:jobs.sort(key=lambda job:min(order[n] for n in job) if isinstance(job,list) else order[job])
    for n in jobs:
        blocked=[]
        members=n if isinstance(n,list) else [n]
        for net in members:
            width=net_width(r,net)
            issue=width_issue(board,r,width)
            if issue:blocked.append(f'{net} {issue} ({width} mil)')
            if net in r.get('reference_nets',()):
                layers=set(r['signal_layers']) & r['_planes'].keys()
                if not layers:blocked.append(net+' 无参考平面证据')
                elif any(not _referenced_pad(p,r['_planes'],r) for p in pads[net]):
                    blocked.append(net+' 焊盘出线跨参考平面缺口')
        if blocked:
            misses.extend(blocked)
            continue
        if isinstance(n,list):
            route_pair(n)
            continue
        security.checkpoint()
        if n in board.locked_nets:
            misses.append(n+' 网络已锁定')
            continue
        if n in existing or len(pads[n])<2:
            misses.append(n+' 已有铜线或不足两焊盘')
            continue
        if budget[0]<=0 or len(steps)>=64:
            misses.append(n+' 搜索或操作预算已耗尽')
            continue
        # Each net is atomic. A failed branch leaves no partial stubs.
        if len(pads[n])>65-len(steps):
            misses.append(n+' 端点数超过剩余操作预算')
            continue
        work=board.clone()
        new=[]
        pending=pads[n].copy()
        for i,pin in enumerate(pending):
            if pin.ref not in r['fanout']:continue
            dx,dy=r['fanout'][pin.ref]
            end=(pin.center[0]+dx,pin.center[1]+dy)
            layer=pin.layers[0]
            require(len(pin.layers)==1 and layer in r['signal_layers'],'扇出需要单面信号焊盘')
            shape=LineString([pin.center,end]).buffer(net_width(r,n)/2)
            require(RoutingSpace(work,n,r).clear(shape,(layer,)),'扇出路径受阻')
            new.extend(emit(work,n,[(*pin.center,layer),(*end,layer)],r))
            pending[i]=replace(pin,center=end)
        latest=pending.pop(0)
        nearest={}
        while pending and len(new)<64 and budget[0]>0:
            for pin in pending:
                distance=math.dist(latest.center,pin.center)
                if id(pin) not in nearest or distance<nearest[id(pin)][0]:
                    nearest[id(pin)]=(distance,latest)
            b=min(pending,key=lambda pin:nearest[id(pin)][0])
            a=nearest[id(b)][1]
            engine=channel if r.get('engine')=='channel' else search
            path=engine(work,n,a,b,r,budget,variant)
            if not path:break
            new.extend(emit(work,n,path,r))
            latest=b
            pending.remove(b)
        if pending or len(new)+len(steps)>64:
            if budget[0]<=0:reason=' 搜索预算耗尽'
            elif len(new)+len(steps)>=64:reason=' 操作预算耗尽'
            elif engine is channel and not set(a.layers)&set(b.layers)&set(r['signal_layers']):
                reason=' 通道引擎无共同信号层'
            else:reason=f' {a.ref}.{a.pin} → {b.ref}.{b.pin} 在板框、禁布区和铜间距约束下未找到完整路径'
            misses.append(n+reason)
        else:
            steps.extend(new)
            board.copper=work.copper
    return steps,misses


def single_path(pads,lines,vias):
    # Conservative: require a simple, non-overlapping centerline between pad centers.
    if len(pads)!=2 or not lines or vias or len({t.layers for t in lines})!=1:return False
    if any(lines[0].layers[0] not in p.layers for p in pads):return False
    graph=defaultdict(list)
    def key(p):return tuple(round(c,6) for c in p)
    for line in lines:
        a,b=map(key,line.path)
        graph[a].append(b)
        graph[b].append(a)
    ends={key(p.center) for p in pads}
    if len(ends)!=2 or ends-set(graph) or any(len(v)!=(1 if k in ends else 2) for k,v in graph.items()):
        return False
    path=[key(pads[0].center)]
    while len(path)<=len(lines):
        adjacent=[p for p in graph[path[-1]] if len(path)==1 or p!=path[-2]]
        if len(adjacent)!=1:return False
        path.append(adjacent[0])
    return path[-1]==key(pads[1].center) and LineString(path).is_simple


def tune(board,steps,r):
    """Lengthen an unobstructed straight run with a 45 degree trapezoid."""
    by_net=defaultdict(lambda:defaultdict(list))
    for c in board.copper:by_net[c.net][c.kind].append(c)
    for group in r['groups']:
        if any(not single_path(by_net[n]['pad'],by_net[n]['trace'],by_net[n]['via']) for n in group):continue
        lengths={n:sum(math.dist(*c.path) for c in board.copper if c.kind=='trace' and c.net==n) for n in group}
        if min(lengths.values())<=0:continue
        for n,length in lengths.items():
            extra=max(lengths.values())-length
            if extra<=r['tolerance'] or any(n in pair for pair in r['pairs']):continue
            free=RoutingSpace(board,n,r)
            width=net_width(r,n)
            for step in steps:
                if step.get('net')!=n or step['op']!='route_pcb' or len(step['points'])!=2:continue
                # Length tuning cannot repair a stroke searched under another rule.
                if step['width']!=width:continue
                a,b=step['points']
                span=math.dist(a,b)
                h=extra/(2*(math.sqrt(2)-1))
                if h*2+width*4>span:continue
                u,v=(b[0]-a[0])/span,(b[1]-a[1])/span
                lead=(span-2*h)/4
                def offset(t,w):return [a[0]+u*t-v*w,a[1]+v*t+u*w]
                for side in (1,-1):
                    pts=[a,offset(lead,0),offset(lead+h,h*side),offset(span-lead-h,h*side),offset(span-lead,0),b]
                    layer=step['layer']
                    if not free.clear(LineString(pts).buffer(width/2),(layer,)):continue
                    old=next(c for c in board.copper if c.net==n and c.kind=='trace' and
                             c.path==(tuple(a),tuple(b)) and c.layers==(layer,))
                    board.copper.remove(old)
                    board.copper.extend(track(n,layer,p,q,width) for p,q in zip(pts,pts[1:]))
                    step['points']=pts
                    break
                if len(step['points'])>2:break
