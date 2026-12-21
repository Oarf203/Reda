"""P1. LCEDA geometry in mil. Only resolved copper can establish continuity."""
from collections import defaultdict
from dataclasses import dataclass, field, replace
import json
import math

from shapely import Point, LineString, Polygon, box, affinity, STRtree
from shapely.ops import unary_union

from reda.hardware_ir.edit import require, number
from reda.ops.parse_eprj3 import read_pcb


def point(p):
    require(isinstance(p, (list, tuple)) and len(p)==2, '坐标必须是 [x,y]')
    return tuple(map(number,p))


def rectangle(values):
    require(isinstance(values,list) and len(values)==4,'矩形需要 [左,下,右,上]')
    l,b,r,t = map(number,values)
    require(l<r and b<t,'矩形范围无效')
    return box(l,b,r,t)


@dataclass(frozen=True)
class Copper:
    kind: str
    net: str
    layers: tuple
    shape: object
    ref: str = ''
    pin: str = ''
    center: tuple = ()
    path: tuple = ()
    width: float = 0

    def moved(self,dx,dy):
        return replace(self,shape=affinity.translate(self.shape,dx,dy),
                       center=(self.center[0]+dx,self.center[1]+dy))


def track(net,layer,a,b,width):
    a,b = point(a),point(b)
    require(a!=b and number(width)>0,'零长度走线或线宽无效')
    return Copper('trace',net,(layer,),LineString([a,b]).buffer(width/2),path=(a,b),width=width)


def via(net,xy,size,layers):
    require(number(size)>0,'过孔直径无效')
    return Copper('via',net,layers,Point(point(xy)).buffer(size/2),center=tuple(xy),width=size)


def pad_shape(p,location):
    pad=p['defaultPad']
    if pad['padType'] not in ('POLYGON','POLY'):
        require('width' in pad and 'height' in pad,'缺少焊盘尺寸')
    w,h=number(pad.get('width',1)),number(pad.get('height',1))
    require(w>0 and h>0 and not p.get('specialPad'),'异形或分层焊盘')
    form=pad['padType']
    if form in ('POLYGON','POLY'):
        shape=polygon(pad['path'])
    elif form=='RECT':
        shape=box(-w/2,-h/2,w/2,h/2)
    elif form=='ELLIPSE':
        shape=affinity.scale(Point(0,0).buffer(1),w/2,h/2)
    elif form=='OVAL':
        x,y=max(w-h,0)/2,max(h-w,0)/2
        shape=LineString([(-x,-y),(x,y)]).buffer(min(w,h)/2)
    else:
        raise ValueError('未知焊盘形状')
    x,y=number(p['centerX']),number(p['centerY'])
    angle=number(p.get('padAngle',0))
    shape=affinity.translate(shape,number(p.get('padOffsetX',0)),number(p.get('padOffsetY',0)))
    shape=affinity.translate(affinity.rotate(shape,angle,origin=(0,0)),x,y)
    if location['layerId']==2:
        shape=affinity.scale(shape,xfact=-1,origin=(0,0))
    shape=affinity.rotate(shape,location['angle'],origin=(0,0))
    return affinity.translate(shape,location['x'],location['y'])


@dataclass
class Board:
    outline: object = None
    layers: tuple = (1,2)
    routable: tuple = (1,2)
    physical: list = field(default_factory=list)
    copper: list = field(default_factory=list)
    parts: dict = field(default_factory=dict)
    locked: set = field(default_factory=set)
    locked_nets: set = field(default_factory=set)
    unknown: set = field(default_factory=set)
    pours: list = field(default_factory=list)
    rules: dict = field(default_factory=dict)
    fills: list = field(default_factory=list)
    keepouts: list = field(default_factory=list)
    # Only bounded strategy clones carry an index. Source boards stay untouched.
    _index: object = field(default=None,repr=False,compare=False)

    def pads(self):
        return [p for p in self.copper if p.kind=='pad']

    def bounds(self):
        groups=defaultdict(list)
        for p in self.pads():
            groups[p.ref].append(p.shape)
        return {ref:unary_union(shapes).envelope for ref,shapes in groups.items()}

    def move(self,ref,x,y):
        a,b=self.parts[ref]
        self.copper=[p.moved(x-a,y-b) if p.ref==ref else p for p in self.copper]
        self.parts[ref]=(x,y)

    def clone(self):
        return replace(self,parts=self.parts.copy(),copper=self.copper.copy())


def polyline(path):
    if len(path)==1 and isinstance(path[0],list):path=path[0]
    require(4<=len(path)<=60000,'轮廓点数量无效')
    pts=[point(path[:2])]
    i=2
    while i<len(path):
        angle=0
        if path[i]=='L':i+=1
        elif path[i]=='ARC':
            angle=number(path[i+1])
            require(0<abs(angle)<360,'圆弧角度无效')
            i+=2
        x,y=point(path[i:i+2])
        i+=2
        if angle:
            a,b=pts[-1]
            theta=math.radians(angle)
            factor=.5/math.tan(theta/2)
            u,v=(x+a)/2-(y-b)*factor,(y+b)/2+(x-a)*factor
            radius=math.hypot(a-u,b-v)
            require(radius>0,'退化圆弧')
            start=math.atan2(b-v,a-u)
            count=max(2,math.ceil(abs(theta)*math.sqrt(radius/.008)))
            require(count<=4096 and len(pts)+count<=80000,'弧段过密')
            for j in range(1,count):
                t=start+theta*j/count
                pts.append((u+radius*math.cos(t),v+radius*math.sin(t)))
        pts.append((x,y))
    return pts


def polygon(path):
    pts=polyline(path)
    require(len(pts)>=4 and math.dist(pts[0],pts[-1])<1e-6,'板框未闭合')
    pts[-1]=pts[0]
    poly=Polygon(pts)
    require(poly.is_valid and poly.area>0,'无效板框')
    return poly


def read_rules(records,board):
    for key,data in records:
        if data.get('ruleState')!='DEFAULT':continue
        _,kind,name=json.loads(key)
        ctx=data['ruleContext']
        if kind=='SAFE':
            rows=ctx['safeSpacing']
            if len(rows)==1 and ctx.get('isForAll')=='ALL' and rows[0].get('isOpen'):
                matrix=rows[0]['content']
                # Only adopt the uniform copper block of the triangular LCEDA table.
                if len(matrix)>=7 and all(len(matrix[i])==i+1 for i in range(7)):
                    gaps={number(v) for row in matrix[1:7] for v in row}
                    gap=number(matrix[0][0])
                    if len(gaps)==1 and 0<gap<=min(gaps):
                        board.rules.update(name=name,trace_gap=gap,clearance=min(gaps))
            if 'clearance' not in board.rules:board.unknown.add('不支持的安全间距矩阵')
        elif kind=='TRACK':
            tracks=ctx['track']['content']
            if len(tracks)==1:
                board.rules.update(min_width=number(tracks[0]['stroMin']),max_width=number(tracks[0]['stroMax']))
            else:board.unknown.add('分层线宽规则待核对')


def read_fill(items):
    # LCEDA POURED coordinates use 10 mil units. Keep the cache separate from live copper.
    shapes=[]
    for item in items:
        paths=item['path']
        if item['fill']:
            outer,*holes=[polyline(p) for p in paths]
            poly=Polygon(outer,holes)
            require(poly.is_valid,'无效覆铜轮廓')
            shapes.append(poly)
        else:
            shapes.extend(LineString(polyline(p)).buffer(number(item['strokeWidth'])/2) for p in paths)
    return affinity.scale(unary_union(shapes),10,10,origin=(0,0))


def extract(path,ir):
    board=Board()
    library=defaultdict(dict)
    records=defaultdict(list)
    doc=uid=''
    def collect(head,body,line):
        nonlocal doc,uid
        tag=head['type']
        if tag=='DOCHEAD':
            doc,uid=body['docType'],body.get('uuid')
        elif doc=='FOOTPRINT' and tag=='PAD':
            require(head['id'] not in library[uid],'重复封装焊盘')
            library[uid][head['id']]=body
        elif doc=='PCB':
            records[tag].append((head.get('id'),body))
    read_pcb(path,collect=collect)
    read_rules(records['RULE'],board)
    board.locked_nets={b.get('netName') for _,b in records['LINE']+records['VIA'] if b.get('locked')}
    require(len(records['LINE'])+len(records['VIA'])+len(ir['pads'])<=40000,'PCB 超出几何分析上限')
    def layer_id(key,body):
        value=body.get('layerId')
        if value is None:value=json.loads(key)[1]
        require(type(value) is int,'层号无效')
        return value
    for k,v in records['LAYER_PHYS']:
        board.physical.append(dict(v,id=layer_id(k,v)))
    board.physical.sort(key=lambda v:v.get('zIndex',0))
    enabled={}
    for k,v in records['LAYER']:
        if v.get('use') and v.get('layerType') in ('TOP','BOTTOM','INNER','SIGNAL','PLANE','POWER'):
            ident=layer_id(k,v)
            if ident in enabled:board.unknown.add('重复层定义')
            enabled[ident]=v
    ordered=[p for p in board.physical if p['id'] in enabled]
    board.layers=(1,*(p['id'] for p in ordered if p['id'] not in (1,2)),2)
    if enabled:
        if (set(enabled)!=set(board.layers) or len(board.layers)!=len(enabled) or
            (len(enabled)>2 and ([p['id'] for p in ordered]!=list(board.layers) or
            len({p.get('zIndex') for p in ordered if type(p.get('zIndex')) is int})!=len(enabled)))):
            board.unknown.add('未确定铜层顺序')
        board.routable=tuple(k for k in board.layers if k in enabled and not enabled[k].get('locked')
                             and enabled[k]['layerType'] in ('TOP','BOTTOM','SIGNAL'))
    outlines=[]
    for k,v in records['POLY']:
        if v['layerId']==11:
            try:
                outlines.append(polygon(v['path']))
            except (TypeError,ValueError,KeyError):
                board.unknown.add('板框含不支持的曲线')
        elif v['layerId'] in board.layers:
            board.unknown.add('铜层多边形')
    if outlines:
        outer=max(outlines,key=lambda p:p.area)
        holes=[p for p in outlines if p is not outer]
        if all(outer.contains(p) for p in holes):
            board.outline=outer.difference(unary_union(holes)) if holes else outer
            if board.outline.geom_type!='Polygon':
                board.outline=None
                board.unknown.add('分离板框')
        else:board.unknown.add('多个独立板框')
    else:
        board.unknown.add('需要唯一闭合直线板框')
    cache={json.loads(k)[1]:v for k,v in records['POURED']}
    for k,v in records['POUR']:
        data=dict(net=v.get('netName'),layer=v.get('layerId'),path=v.get('path'),area_mil2=None)
        board.pours.append(data)
        if k in cache:
            try:
                fill=read_fill(cache[k]['pourFill'])
                data['area_mil2']=round(fill.area,3)
                board.fills.append((data['net'],data['layer'],fill))
            except (ValueError,KeyError,TypeError,IndexError):
                board.unknown.add('覆铜缓存轮廓无效')
    if board.pours or records['POURED']:
        board.unknown.add('覆铜需原生重铺及复验，未计入连接')
    for _,v in records['PROHIBITEDREGION']:
        board.keepouts.append(polygon(v['path']))
    for k in ('ARC','REGION','FILL','PAD','HOLE','SLOT','SOLIDREGION','CIRCLE','REUSE_BLOCK'):
        if records[k]:
            board.unknown.add('未建模图元 '+k)
    for k,v in records['LINE']:
        if v['layerId'] in board.layers:
            board.copper.append(track(v.get('netName',''),v['layerId'],(v['startX'],v['startY']),
                                      (v['endX'],v['endY']),v['width']))
        elif v['layerId']==11 or v.get('netName'):
            board.unknown.add('未解析走线层或分段板框')
    for k,v in records['VIA']:
        if v.get('viaType','NORMAL')!='NORMAL' or v.get('unusedInnerLayers'):
            board.unknown.add('非全层过孔')
            continue
        board.copper.append(via(v.get('netName',''),(v['centerX'],v['centerY']),v['viaDiameter'],board.layers))
    locked={k for k,v in records['COMPONENT'] if v.get('locked')}
    assigned={(v['ref'],v['pad']):v for v in ir['pads']}
    require(len(assigned)==len(ir['pads']),'重复焊盘映射')
    for ref,c in ir['components'].items():
        loc=c['placement']
        board.parts[ref]=(loc['x'],loc['y'])
        if c['object'] in locked:
            board.locked.add(ref)
        table=library.get(c.get('footprint'))
        if not table or loc['layerId'] not in (1,2):
            board.unknown.add(ref+' 缺封装或未知器件层')
            continue
        for key,p in table.items():
            pin=assigned.pop((ref,key),None)
            try:
                shape=pad_shape(p,loc)
                layers=board.layers if p['layerId']==12 and p.get('plated') else (p['layerId'],)
                if loc['layerId']==2 and p['layerId'] in (1,2):layers=(3-p['layerId'],)
                require(set(layers)<=set(board.layers),'焊盘层未知')
                require(not pin or str(pin['pin'])==str(p['num']),'引脚不匹配')
                board.copper.append(Copper('pad',pin['net'] if pin else '',layers,shape,ref,
                                           str(p['num']),tuple(shape.centroid.coords[0])))
            except (ValueError,TypeError,KeyError):
                board.unknown.add(ref+' 焊盘几何不完整')
    if assigned:
        board.unknown.add('存在未解析的焊盘网络')
    return board


class CopperIndex:
    """Immutable base copper. Clones retain the identities of untouched primitives."""
    def __init__(self,board):
        self.items=tuple(board.copper)
        self.ids={id(c) for c in self.items}
        self.tree=STRtree([c.shape for c in self.items])

    def overlay(self,board):
        return CopperOverlay(self,board)


class CopperOverlay:
    """Exclude removed shapes and index only additions, including translated pads."""
    def __init__(self,base,board):
        self.base=base
        self.live={id(c) for c in board.copper}
        self.extra=[c for c in board.copper if id(c) not in base.ids]
        self.delta=STRtree([c.shape for c in self.extra]) if self.extra else None

    def near(self,shape,distance):
        for j in self.base.tree.query(shape,predicate='dwithin',distance=distance):
            c=self.base.items[int(j)]
            if id(c) in self.live:
                yield c
        if self.delta is not None:
            for j in self.delta.query(shape,predicate='dwithin',distance=distance):
                yield self.extra[int(j)]


class Obstacles:
    def __init__(self,board,net,clearance):
        self.edge=board.outline.buffer(-clearance)
        self.clearance=clearance
        self.overlay=None
        if board._index is not None:
            self.net=net
            self.overlay=board._index.overlay(board)
            self.keepouts=STRtree(board.keepouts)
            return
        self.solids={}
        for layer in board.layers:
            self.solids[layer]=STRtree(board.keepouts+[c.shape for c in board.copper
                                      if c.net!=net and layer in c.layers])

    def clear(self,shape,layers):
        if self.overlay is not None:
            distance=self.clearance-1e-7
            return (self.edge.covers(shape)
                    and not len(self.keepouts.query(shape,predicate='dwithin',distance=distance))
                    and not any(c.net!=self.net and not set(layers).isdisjoint(c.layers)
                                for c in self.overlay.near(shape,distance)))
        return self.edge.covers(shape) and all(not len(self.solids[k].query(
            shape,predicate='dwithin',distance=self.clearance-1e-7)) for k in layers)
