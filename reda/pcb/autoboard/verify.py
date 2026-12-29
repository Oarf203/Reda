"""Vector preflight independent of lattice search and the router's success flag."""
from collections import Counter, defaultdict
import math

from shapely import LineString, Point, STRtree, box
from shapely.ops import unary_union

from reda.core import security
from reda.hardware_ir.document import require
from .design import DRILL, VIA, WIDTH
from .placement import pads_at, verify, _holes
from .routing import fields


def quality(d,routing):
    counts=Counter()
    lengths=Counter()
    nets={}
    vias=Counter()
    for n,row in routing['routes'].items():
        kind=d.kinds[n]
        length=sum(math.hypot(x-u,y-v) for _,x,y,u,v in row['lines'])
        counts[kind]+=1
        lengths[kind]+=length
        vias[kind]+=len(row['vias'])
        nets[n]=dict(kind=kind,length_mm=round(length,4),vias=len(row['vias']),lines=len(row['lines']))
    # Cost in equivalent millimetres. A via on a clock has much higher cost
    # than a grounded stitching hole, but no score can override a failed check.
    weights=dict(rf=(5,80),clock=(2.4,26),local=(3,13),analog=(1.5,6),fast=(1.8,13),
                 ground=(1,.7),plane=(1,1.8),power=(1.1,4.5),signal=(1,3))
    cost=.16*routing['lines']
    for kind in counts:
        a,b=weights[kind]
        cost+=a*lengths[kind]+b*vias[kind]
    return dict(cost=round(cost,3),nets=nets,
                classes={k:dict(vias=vias[k],length_mm=round(lengths[k],3),
                                nets=counts[k]) for k in sorted(counts)})


def preflight(d,layout,routing):
    """Rebuild electrical islands. Field connections remain *hypotheses* until CAM."""
    security.checkpoint()
    poses=layout['poses']
    checks=verify(d,poses)
    pads=pads_at(d,poses)
    holes=_holes(d,poses)
    fields_mm=fields(d,pads)
    require(len(holes)==len(layout['holes']) and
            all(math.dist(x,y)<.00001 for x,y in zip(holes,layout['holes'])), '定位孔被改动')
    require(not routing['errors'] and routing['routes'].keys()==d.by_net.keys(), '存在未完成网络')
    require(fields_mm.keys()==routing['fields'].keys() and
            all(math.dist(box_,routing['fields'][n])<.00001 for n,box_ in fields_mm.items()), '内层分区变动')
    frame=box(0,0,d.w,d.h)
    bore=[Point(x,y).buffer(dia/2,quad_segs=24) for x,y,dia in holes]
    if bore:
        require(all(frame.contains(h) and frame.boundary.distance(h)>=.25 for h in bore)
                and all(a.distance(b)>=.25 for i,a in enumerate(bore) for b in bore[:i]),'定位孔越界或重合')
    bare=unary_union(bore) if bore else None
    shapes=[]
    nets=[]
    kinds=[]
    layers=[]
    tags=[]
    barrels=[]
    targets=defaultdict(list)
    endpoints=[]
    centers={}
    def add(shape,net,kind,side,label):
        k=len(shapes)
        shapes.append(shape)
        nets.append(net)
        kinds.append(kind)
        layers.append(side)
        tags.append(label)
        if side==3:barrels.append(k)
        return k

    for p in pads.values():
        add(box(*p.bounds),p.net or ('NC',p.key),'pad',3 if p.through else 1,p.key)
    lines=vias=0
    for net,row in routing['routes'].items():
        kind=d.kinds[net]
        width=row['width']
        require(width==WIDTH[kind], '走线宽度改变 '+net)
        for layer,x,y,u,v in row['lines']:
            dx,dy=abs(u-x),abs(v-y)
            require(layer in (1,2) and max(dx,dy)>=.09999 and
                    (min(dx,dy)<.00001 or abs(dx-dy)<.00001),'非正交或非 45 度走线 '+net)
            require(kind!='rf' or layer==1,'射频线必须使用顶层 '+net)
            axis=LineString([(x,y),(u,v)])
            shape=axis.buffer(width/2,quad_segs=24)
            index=add(shape,net,'track',layer,net+' trace')
            centers[index]=axis
            endpoints.extend(((index,Point(x,y)),(index,Point(u,v))))
            lines+=1
        for x,y in row['vias']:
            require(kind!='rf' and (VIA-DRILL)/2>=.15,'过孔工艺或射频约束不符 '+net)
            add(Point(x,y).buffer(VIA/2,quad_segs=24),net,'via',3,net+' via')
            vias+=1
    require(vias==routing['vias'] and lines==routing['lines'],'线段或过孔计数不一致')
    require(abs(math.fsum(v.length for v in centers.values())-routing['length_mm'])<=.000501,
            '走线总长与几何不一致')
    stitching={tuple(p) for p in routing['stitching']}
    require(len(stitching)==len(routing['stitching']) and
            stitching<={tuple(p) for p in routing['routes'][d.ground]['vias']},'地缝合孔与走线不一致')
    index=STRtree(shapes)
    parent=list(range(len(shapes)))
    def root(k):
        while k!=parent[k]:
            parent[k]=parent[parent[k]]
            k=parent[k]
        return k
    def link(a,b):
        parent[root(a)]=root(b)

    clearance=1.
    for i,g in enumerate(shapes):
        if i%200==0:security.checkpoint()
        require(frame.covers(g) and g.distance(frame.boundary)>=.35, '铜到板边不足 '+tags[i])
        if bare is not None:require(g.distance(bare)>=.25,'铜距非金属孔不足 '+tags[i])
        for j in index.query(g,predicate='dwithin',distance=1.):
            if j<=i or not (layers[i]&layers[j]):continue
            gap=g.distance(shapes[j])
            if nets[i]!=nets[j]:
                require(gap>=.18-1e-7,f'异网铜间距不足 {tags[i]} / {tags[j]} {gap:.4f} mm')
                clearance=min(clearance,gap)
            elif 'via' in (kinds[i],kinds[j]) and 'track' not in (kinds[i],kinds[j]):
                require(gap>=.18-1e-7,'过孔压焊盘或孔距不足 '+tags[i])
            elif gap<=1e-8:
                if i in centers and j in centers:
                    require(centers[i].intersection(centers[j]).length<1e-7,'同层走线重复或部分重叠 '+nets[i])
                link(i,j)
    for i,pt in endpoints:
        require(any(i!=j and nets[i]==nets[j] and layers[i]&layers[j]
                    for j in index.query(pt,predicate='intersects')),'走线悬空 '+tags[i])
    for k in barrels:
        n=nets[k]
        if n in fields_mm:
            require(box(*fields_mm[n]).contains(shapes[k].centroid),'过孔或通孔不在所属内层区域 '+tags[k])
            targets[n].append(k)
    for n in fields_mm:
        require(targets[n],'内层缺少接入点 '+n)
        for k in targets[n][1:]:link(targets[n][0],k)
    groups=defaultdict(set)
    for k,n in enumerate(nets):groups[n].add(root(k))
    opened=[n for n,roots in groups.items() if len(roots)!=1]
    require(not opened,'几何断网或孤立走线 '+str(opened))
    return dict(status='PASS',planes='UNVERIFIED',scope='外层矢量预检，内层连接待重铺及光绘复核',
                net_count=len(d.by_net),pads=len(pads),nc=sum(not p.net for p in pads.values()),
                parts=len(poses),npth=len(holes),vias=vias,lines=lines,stitching=len(routing['stitching']),
                minimum_clearance_mm=round(clearance,5),decoupling=len(checks),
                max_decoupling_mm=max((row['mm'] for row in checks),default=None),
                length_mm=routing['length_mm'],**quality(d,routing))
