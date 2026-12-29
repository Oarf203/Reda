"""Normalize an empty PCB and a declarative design brief. Lengths below are mm."""
from collections import defaultdict
from dataclasses import dataclass
import math
from pathlib import Path
import re

from reda import hardware_ir
from reda.core.digest import fingerprint
from reda.hardware_ir.document import require, number
from reda.ops.parse_eprj3 import read_pcb
from reda.pcb.coordinates import MM, polyline
from reda.pcb.geometry import extract

LAYERS = (1, 15, 16, 2)
ANGLES = (0, 90, 180, 270)
CORNERS = ('NW', 'NE', 'SW', 'SE')
ZONES = (*CORNERS, 'N', 'W', 'C', 'E', 'S')
# One or two power fields on inner 2. GND is always continuous on inner 1.
WIDTH = dict(power=.32, plane=.22, ground=.21, local=.18, rf=.20,
             clock=.17, fast=.17, analog=.18, signal=.16)
VIA = .64
DRILL = .30
GAP = .20
EDGE = .45


def rotate(pt, angle):
    x, y = pt
    return {0: (x, y), 90: (-y, x), 180: (-x, -y), 270: (y, -x)}[angle]


def place(pt, pose):
    x, y, a = pose
    dx, dy = rotate(pt, a)
    return round(x+dx, 6), round(y+dy, 6)


def rect(bounds, pose):
    x1, y1, x2, y2 = bounds
    a, b = place((x1, y1), pose)
    c, d = place((x2, y2), pose)
    return min(a,c), min(b,d), max(a,c), max(b,d)


def envelope(bounds):
    return tuple(fn(v[k] for v in bounds) for k,fn in enumerate((min,min,max,max)))


def collides(a, b, gap=0):
    return not (a[2]+gap<=b[0] or b[2]+gap<=a[0] or b[3]+gap<=a[1] or a[3]+gap<=b[1])


def fields(value, allowed, label, *, required=()):
    require(type(value) is dict and set(required)<=value.keys()<=set(allowed),
            label+' 缺少必填项或含未定义字段')
    return value


def vector(values, n, low, high):
    require(type(values) is list and len(values)==n and
            all(low <= number(x) <= high for x in values), '坐标、尺寸或间距超出范围')
    return tuple(values)


@dataclass(frozen=True)
class Pad:
    ref: str
    pin: str
    net: str
    center: tuple
    bounds: tuple
    through: bool

    @property
    def key(self):
        return self.ref+'.'+self.pin

    def at(self, pose):
        return Pad(self.ref,self.pin,self.net,place(self.center,pose),rect(self.bounds,pose),self.through)


def _library(path, model):
    """Keep pad metal, assembly extents and mechanical bores separate."""
    where = {}
    silk, holes = defaultdict(list), defaultdict(list)
    used = {part['footprint'] for part in model['components'].values()}
    def collect(h,b,_):
        tag=h['type']
        if tag=='DOCHEAD':
            where.update(b)
            return
        uid=where['uuid']
        if where['docType']=='PCB':
            require(tag not in {'POUR','POURED','LINE','VIA','POLY','FILL','ARC','HOLE',
                                'STRING','PROHIBITEDREGION','REGION','PAD','REUSE_BLOCK'},
                    '只接受同步后没有板框、铜线、铺铜或板级图形的空板')
        if where['docType']!='FOOTPRINT' or uid not in used:
            return
        layer=b.get('layerId')
        if tag=='POLY' and layer==3:
            r=number(b.get('width',0))*MM/2
            path=b['path']
            if path[0]=='CIRCLE':
                _,cx,cy,radius=path
                r+=number(radius)*MM
                points=[(number(cx),number(cy))]
            else:
                points=polyline(path)
            for x,y in points:
                silk[uid].append((x*MM-r,y*MM-r,x*MM+r,y*MM+r))
        if tag=='FILL' and layer==12:
            values=b['path']
            require(len(values)==4 and values[0]=='CIRCLE' and not b.get('netName'),
                    '只支持圆形非金属化定位孔')
            _,x,y,r=values
            holes[uid].append((number(x)*MM,number(y)*MM,2*number(r)*MM))
        elif tag!='PAD' and layer in (*LAYERS,12) and tag not in ('LAYER','ACTIVE_LAYER','LAYER_PHYS'):
            raise ValueError('含未建模封装铜图元 '+tag)
    read_pcb(path,collect=collect)
    return silk,holes


class Design:
    def __init__(self, project, source, snapshot, spec):
        require(type(source) is str and len(Path(source).parts)>=3 and
                Path(source).parts[0] in ('engineering','candidates') and
                source.lower().endswith('.eprj3'), '请选择已导入的单板同步工程')
        self.project=Path(project).resolve()
        self.model=m=hardware_ir.read(self.project,source)
        require(m['snapshot']==snapshot and m['pcb'] and m['pcb_id'], '同步工程已变更或缺少 PCB')
        require(not m['baseline']['failures'], '请先修正独立网表或工程错误')
        self.path=self.project/Path(source).parent/m['pcb']
        board=extract(self.path,m)
        require(not board.locked and not board.locked_nets,'同步板存在锁定对象，不能自动重排')
        require(board.outline is None and board.unknown=={'需要唯一闭合直线板框'} and
                board.layers==(1,2) and board.routable==(1,2),
                '需要支持的双层空白同步板，当前存在未解析几何、叠层或规则')
        require(board.rules.get('clearance',0)*MM<=GAP and
                board.rules.get('min_width',0)*MM<=min(WIDTH.values()) and
                board.rules.get('max_width',100)*MM>=max(WIDTH.values()), '本板规则超出自动布线工艺范围')
        require(1<=len(board.parts)<=128 and 2<=len(board.pads())<=512, '超出自动排板容量')
        silk,holes=_library(self.path,m)
        self.pads={}
        self.by_ref=defaultdict(list)
        self.by_net=defaultdict(list)
        self.bounds={}
        self.holes={}
        for item in board.pads():
            r=item.ref
            pos=board.placements[r]
            require(pos['layerId']==1 and pos['angle'] in ANGLES, '只支持顶面正交方向的同步板')
            x,y=board.parts[r]
            origin=(-x*MM,-y*MM,0)
            angle=(360-pos['angle'])%360
            point=rotate(place(tuple(v*MM for v in item.center),origin),angle)
            bounds=rect(rect(tuple(v*MM for v in item.shape.bounds),origin),(0,0,angle))
            p=Pad(r,item.pin,item.net,point,bounds,len(item.layers)>1)
            require(p.key not in self.pads and p.key.isprintable() and
                    min(bounds[2]-bounds[0],bounds[3]-bounds[1])>=.20,
                    '存在重复或过窄的焊盘 '+p.key)
            self.pads[p.key]=p
            self.by_ref[r].append(p)
            if p.net:
                self.by_net[p.net].append(p)
        require(set(self.by_ref)==set(board.parts) and all(len(p)>=2 for p in self.by_net.values()),
                '器件缺少焊盘或网络只有一个焊盘')
        for r,group in self.by_ref.items():
            uid=m['components'][r]['footprint']
            self.bounds[r]=envelope([p.bounds for p in group]+silk[uid])
            self.holes[r]=holes[uid]
        require(hardware_ir.inventory(self.path.parents[len(Path(m['pcb']).parts)-1])==m['files'],
                '读取同步板期间工程变更')
        self.spec=spec
        self._parse()
        self.digest=fingerprint([source,snapshot,spec])

    def _parse(self):
        s=fields(self.spec, ('schema','size_mm','ground','power_planes','power','classes',
                  'module','mounts_mm','ports','keys','zones','keep_apart_mm','decoupling_mm',
                  'decoupling','near','variants','rounds','stitch_mm','native_rework','legends','title'), '自动布局约束',
                  required=('schema','size_mm','ground','power_planes'))
        require(s['schema']=='reda.autoboard.v1','不支持的自动布局格式')
        self.w,self.h=vector(s['size_mm'],2,20,160)
        self.ground=s['ground']
        self.planes=s['power_planes']
        require(type(self.planes) is list and 1<=len(self.planes)<=2,'内电层需要一到两个电源网')
        self.kinds={n:'signal' for n in self.by_net}
        self.explicit=set()
        classes=fields(s.get('classes',{}),set(WIDTH)-{'ground','plane','power'},'网络类别')
        for kind,nets in dict(classes,ground=[self.ground],plane=self.planes,power=s.get('power',[])).items():
            require(type(nets) is list,'网络类别需要数组')
            for n in nets:
                require(type(n) is str and n in self.kinds and n not in self.explicit,
                        '重复或未知网络 '+str(n))
                self.explicit.add(n)
                self.kinds[n]=kind
        for n in set(self.kinds)-self.explicit:
            if re.search(r'(^|_)(CLK|SCLK|BCLK|BCK|MCLK|XTAL|OSC|RCLK)\d*$',n,re.I):
                self.kinds[n]='clock'
            elif re.search(r'^(ANT|FMIN|RF_IN|RF_OUT)\d*$',n,re.I):
                self.kinds[n]='rf'
            elif re.search(r'^(VDD|VCC|VSS|VBAT|VUSB|V[0-9]|[0-9]V)',n,re.I):
                self.kinds[n]='power'
        self.variants=s.get('variants',3)
        self.rounds=s.get('rounds',4)
        self.rework=s.get('native_rework',0)
        require(type(self.rework) is int and 0<=self.rework<=2,'原生局部返工最多两轮')
        require(type(self.variants) is int and 1<=self.variants<=5 and
                type(self.rounds) is int and 1<=self.rounds<=8,'候选数或返工轮数超限')
        self.stitch=number(s.get('stitch_mm',7))
        self.limit=number(s.get('decoupling_mm',3))
        require(4<=self.stitch<=30 and .5<=self.limit<=6, '地孔间距或去耦距离超限')
        self.hard={}
        self.near={}
        for parent,links in fields(s.get('decoupling',{}),self.pads,'去耦引脚').items():
            require(type(links) is list and 1<=len(links)<=8, '去耦器件组无效')
            for child in links:
                self._pair(child,parent,True)
        for child,parent in fields(s.get('near',{}),self.pads,'就近引脚').items():
            self._pair(child,parent,False)
        self.special=set()
        self._mechanical()
        self.legends=fields(s.get('legends',{}),self.by_ref,'功能丝印')
        self.title=s.get('title','')
        require(isinstance(self.title,str) and all(
            isinstance(txt,str) and re.fullmatch(r'[A-Z0-9 /+._()-]{1,24}',txt) and txt.strip()
            for txt in [*self.legends.values(),*([self.title] if self.title else [])]),
            '丝印需使用 1 至 24 位大写英文、数字或常用标点')
        self.zones=fields(s.get('zones',{}),self.by_ref,'器件分区')
        require(all(z in ZONES for z in self.zones.values()),'分区应为九宫格方位')
        require(not (self.special & self.zones.keys()) and
                not (self.near.keys() & (self.special|self.zones.keys())), '重复安排器件')
        self.apart=s.get('keep_apart_mm',[])
        require(type(self.apart) is list and len(self.apart)<=256,'隔离约束过多')
        for row in self.apart:
            require(type(row) is list and len(row)==3 and all(type(r) is str and r in self.by_ref for r in row[:2])
                    and row[0]!=row[1] and 0<number(row[2])<=180,'隔离距离或器件无效')

    def _pair(self,child,parent,hard):
        require(all(type(k) is str and k in self.pads for k in (child,parent)), '未知引脚')
        p,q=self.pads[child],self.pads[parent]
        require(p.ref!=q.ref and p.net and p.net==q.net and p.ref not in self.near,
                '引脚需同网且每个就近器件只能指定一次 '+child)
        self.near[p.ref]=(p,q)
        if hard:
            self.hard[child]=parent

    def _mechanical(self):
        s=self.spec
        def reserve(ref):
            require(type(ref) is str and ref in self.by_ref and ref not in self.special, '机械位号无效或重复')
            self.special.add(ref)
        def mounts(rows,x=0,y=0):
            require(type(rows) is list and len(rows)<=32,'安装孔表超限')
            for v in rows:
                a,b,d=vector(v,3,0,160)
                require(.5<=d<=8 and d/2+.4<=a+x<=self.w-d/2-.4 and d/2+.4<=b+y<=self.h-d/2-.4,
                        '安装孔径或板边间距不合格')
                require(all(math.hypot(i-a-x,j-b-y)>=(d+k)/2+.4 for i,j,k in self.mounts),'安装孔重叠')
                self.mounts.append((a+x,b+y,d))
        self.mounts=[]
        self.fixed={}
        self.module=None
        if 'module' in s:
            keys=('header','corner','size_mm','header_offset_mm','mounts_mm')
            a=fields(s['module'],keys,'核心板',required=keys)
            r=a['header']
            reserve(r)
            w,h=vector(a['size_mm'],2,5,160)
            ox,oy=vector(a['header_offset_mm'],2,0,160)
            require(w<=self.w and h<=self.h and ox<w and oy<h and a['corner'] in CORNERS,'核心板范围无效')
            left,bottom=(0 if 'W' in a['corner'] else self.w-w),(0 if 'S' in a['corner'] else self.h-h)
            self.module=(left,bottom,left+w,bottom+h)
            self.fixed[r]=(left+ox,bottom+oy,0)
            mounts(a['mounts_mm'],left,bottom)
        mounts(s.get('mounts_mm',[]))
        self.ports=fields(s.get('ports',{}),self.by_ref,'边缘接口')
        for r,p in self.ports.items():
            reserve(r)
            fields(p,('edge','inset_mm','angle','side'),'接口方向',required=('edge','inset_mm','angle'))
            require(p['edge'] in ('N','E','S','W') and type(p['angle']) is int and p['angle'] in ANGLES and
                    1<=number(p['inset_mm'])<=30 and p.get('side','middle') in
                    (('left','middle','right') if p['edge'] in ('N','S') else ('lower','middle','upper')),
                    '接口位置、朝向或插入深度无效')
        if 'keys' in s:
            keys=('refs','columns','corner','pitch_mm')
            k=fields(s['keys'],keys,'按键阵列',required=keys)
            cols=k['columns']
            dx,dy=vector(k['pitch_mm'],2,4,30)
            require(type(k['refs']) is list and type(cols) is int and 1<=cols<=len(k['refs'])<=32
                    and k['corner'] in CORNERS,'按键行列或方位无效')
            rows=math.ceil(len(k['refs'])/cols)
            for i,r in enumerate(k['refs']):
                reserve(r)
                x=dx*(.85+i%cols)+(0 if 'W' in k['corner'] else self.w-(cols+.7)*dx)
                y=dy*(rows-.15-i//cols)+(0 if 'S' in k['corner'] else self.h-(rows+.7)*dy)
                self.fixed[r]=(round(x,4),round(y,4),0)
