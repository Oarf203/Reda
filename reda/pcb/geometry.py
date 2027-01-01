"""P1. LCEDA geometry in mil. Only resolved copper can establish continuity."""
from collections import defaultdict
from dataclasses import dataclass, field, replace
import json
import math

from shapely import GeometryCollection, Point, LineString, Polygon, box, affinity, STRtree
from shapely.errors import GEOSException
from shapely.ops import unary_union

from reda.hardware_ir.edit import require, number
from reda.ops.parse_eprj3 import read_pcb
from . import coordinates
from .coordinates import point, polyline
from .spacing import read_rules
from .fill_cache import collect_fills, read_fill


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
    anchor: tuple = ()
    pad_id: str = ''
    drill: float | None = None

    def moved(self,dx,dy):
        return replace(self,shape=affinity.translate(self.shape,dx,dy),
                       anchor=(self.anchor[0]+dx,self.anchor[1]+dy) if self.anchor else (),
                       center=(self.center[0]+dx,self.center[1]+dy))


def track(net,layer,a,b,width):
    a,b = point(a),point(b)
    require(a!=b and number(width)>0,'零长度走线或线宽无效')
    return Copper('trace',net,(layer,),LineString([a,b]).buffer(width/2),path=(a,b),width=width)


def via(net,xy,size,layers,drill=None):
    require(number(size)>0,'过孔直径无效')
    # Legacy and synthetic boards may have only the outside copper diameter.
    if type(drill) not in (int,float) or not 0 < drill < size:
        drill = None
    return Copper('via',net,layers,Point(point(xy)).buffer(size/2),center=tuple(xy),width=size,drill=drill)


def pad_shape(p,location,coordinate_profile=None):
    """pad 路径相对锚点；footprint 路径已有平移，仍绕锚点应用偏移与焊盘角。"""
    spec=coordinates.profile(coordinate_profile)
    pad=p['defaultPad']
    require(isinstance(pad,dict),'缺少焊盘定义')
    if pad['padType'] not in ('POLYGON','POLY'):
        require('width' in pad and 'height' in pad,'缺少焊盘尺寸')
    w,h=number(pad.get('width',1)),number(pad.get('height',1))
    require(w>0 and h>0 and not p.get('specialPad'),'异形或分层焊盘')
    form=pad['padType']
    x,y=number(p['centerX']),number(p['centerY'])
    if form in ('POLYGON','POLY'):
        shape=polygon(pad['path'])
        if spec and spec['polygon_frame']=='footprint':
            shape=affinity.translate(shape,-x,-y)
    elif form=='RECT':
        shape=box(-w/2,-h/2,w/2,h/2)
    elif form=='ELLIPSE':
        shape=affinity.scale(Point(0,0).buffer(1),w/2,h/2)
    elif form=='OVAL':
        dx,dy=max(w-h,0)/2,max(h-w,0)/2
        shape=LineString([(-dx,-dy),(dx,dy)]).buffer(min(w,h)/2)
    else:
        raise ValueError('未知焊盘形状')
    angle=number(p.get('padAngle',0))
    shape=affinity.translate(shape,number(p.get('padOffsetX',0)),number(p.get('padOffsetY',0)))
    shape=affinity.translate(affinity.rotate(shape,angle,origin=(0,0)),x,y)
    result=coordinates.place(shape,location,spec)
    require(result.is_valid and not result.is_empty and result.area>0,'焊盘几何退化')
    return result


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
    coordinate_profile: dict = None
    placements: dict = field(default_factory=dict)
    fill_evidence: list = field(default_factory=list)

    def pads(self):
        return [p for p in self.copper if p.kind=='pad']

    def bounds(self):
        groups=defaultdict(list)
        for p in self.pads():
            groups[p.ref].append(p.shape)
        # An envelope only needs extrema. Avoid overlaying every pad of a footprint.
        return {ref:GeometryCollection(shapes).envelope for ref,shapes in groups.items()}

    def move(self,ref,x,y):
        a,b=self.parts[ref]
        self.copper=[p.moved(x-a,y-b) if p.ref==ref else p for p in self.copper]
        self.parts[ref]=(x,y)
        if ref in self.placements:
            self.placements[ref]=dict(self.placements[ref],x=x,y=y)

    def clone(self):
        return replace(self,parts=self.parts.copy(),copper=self.copper.copy(),placements=self.placements.copy())


def polygon(path):
    pts=polyline(path)
    require(len(pts)>=4 and math.dist(pts[0],pts[-1])<1e-6,'板框未闭合')
    pts[-1]=pts[0]
    poly=Polygon(pts)
    require(poly.is_valid and poly.area>0,'无效板框')
    return poly


def extract(path,ir,*,coordinate_profile=None,spacing_profile=None):
    spec=coordinates.profile(coordinate_profile)
    board=Board(coordinate_profile=spec)
    library=defaultdict(dict)
    records=defaultdict(list)
    doc=uid=''
    def collect(head,body,line):
        nonlocal doc,uid
        require(type(body) is dict,'PCB 记录缺少对象')
        tag=head['type']
        if tag=='DOCHEAD':
            doc,uid=body['docType'],body.get('uuid')
        elif doc=='FOOTPRINT' and tag=='PAD':
            require(head['id'] not in library[uid],'重复封装焊盘')
            library[uid][head['id']]=body
        elif doc=='PCB' and tag=='POURED':
            records[tag].append((head.get('id'),body,line))
        elif doc=='PCB':
            records[tag].append((head.get('id'),body))
    read_pcb(path,collect=collect)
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
    require(len(board.layers)<=32,'板层数量超限')
    read_rules(records['RULE'],board,spacing_profile,records['RULE_SELECTOR'])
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
    collect_fills(board,records['POUR'],records['POURED'])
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
        board.copper.append(via(v.get('netName',''),(v['centerX'],v['centerY']),v['viaDiameter'],
                                board.layers,v.get('holeDiameter')))
    locked={k for k,v in records['COMPONENT'] if v.get('locked')}
    assigned={(v['ref'],v['pad']):v for v in ir['pads']}
    require(len(assigned)==len(ir['pads']),'重复焊盘映射')
    pad_count=0
    for ref,c in ir['components'].items():
        loc=c['placement']
        board.parts[ref]=point((loc['x'],loc['y']))
        number(loc['angle'])
        if c['object'] in locked:
            board.locked.add(ref)
        table=library.get(c.get('footprint'))
        if type(loc['layerId']) is not int or loc['layerId'] not in (1,2):
            board.unknown.add(ref+' 缺封装或未知器件层')
            continue
        board.placements[ref]=dict(loc)
        if loc['layerId']==2 and not spec:
            board.unknown.add('底面沿用旧版局部 X 取反，未提供来源约定')
        if not table:
            board.unknown.add(ref+' 缺封装或未知器件层')
            continue
        pad_count+=len(table)
        require(pad_count<=40000,'实例化焊盘超出预算')
        for key,p in table.items():
            pin=assigned.pop((ref,key),None)
            try:
                shape=pad_shape(p,loc,spec)
                if p['defaultPad']['padType'] in ('POLYGON','POLY') and not spec:
                    board.unknown.add('异形焊盘沿用锚点相对路径，未提供来源约定')
                anchor=coordinates.place(Point(p['centerX'],p['centerY']),loc,spec)
                layer=coordinates.layer(p['layerId'],loc)
                layers=board.layers if layer==12 and p.get('plated') is True else (layer,)
                require(set(layers)<=set(board.layers),'焊盘层未知')
                require(not pin or str(pin['pin'])==str(p['num']),'引脚不匹配')
                board.copper.append(Copper('pad',pin['net'] if pin else '',layers,shape,ref,
                                           str(p['num']),tuple(shape.centroid.coords[0]),
                                           anchor=(anchor.x,anchor.y),pad_id=key))
            except (ValueError,TypeError,KeyError,IndexError,OverflowError,GEOSException):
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
