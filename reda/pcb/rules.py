"""P2–P3. Net-name hints are not certified design rules. Units are mil, ohm, mA and ps."""
from collections import defaultdict
import math
import re

from shapely.ops import unary_union

from reda.core.digest import encode
from reda.hardware_ir.edit import require, number
from .geometry import rectangle
from . import electrical


def classify(name):
    n=name.upper()
    if re.fullmatch(r'(?:[ADP]?GND\d*|VSS|GROUND)',n):return 'ground'
    if re.match(r'^(?:VCC|VDD|VBUS|VSYS|VOUT|VIN|BAT|VBAT|[0-9]+(?:\.[0-9]+)?V[0-9]*)',n):return 'power'
    if re.search('DDR|DQS|^DQ[0-9]|LPDDR',n):return 'memory'
    if re.search('USB|PCIE|MIPI|LVDS|HDMI|SERDES|SATA|ETH_|^D[+-]$',n):return 'fast'
    return 'clock' if re.search('CLK|CLOCK|XTAL|OSC',n) else 'signal'


def hints(nets):
    pairs=[]
    for net in sorted(nets):
        for p,n in (('+','-'),('_P','_N'),('DP','DM'),('D_P','D_N'),('TXP','TXN'),('RXP','RXN')):
            other=net[:-len(p)]+n
            if net.endswith(p) and other in nets:
                pairs.append([net,other])
                break
    return pairs


DEFAULTS=dict(width=6,clearance=6,grid=10,iterations=3,budget=20000,via=24,drill=12,
              zones={},fanout={},reroute=[],pair_detour=False,electrical=[],engines=['astar'],
              signal_layers=[],movable=[],fixed=[],route=[],keepouts=[],classes={},groups=[],pairs=[],planes={},
              current_ma={},max_drop_mv=50,return_radius=100,er=4.2,height=5,copper=1.4,
              target=50,diff_target=100,gap=6,tolerance=5,thickness_mm=1.6,
              heights_mm={},mounts_mm=[],case_margin_mm=2,mechanical=None,strategy=None,
              net_widths={},reference_nets=[],fab_limits={})


FAB_LIMITS=('min_width_mil','max_width_mil','min_gap_mil','min_drill_mil','min_ring_mil','max_aspect')


def net_width(r,net):
    """Requested centerline stroke, in mil. Never silently clamp it to a process limit."""
    return r.get('net_widths',{}).get(net,r['width'])


def reference_planes(r):
    return {int(k):unary_union([rectangle(a) for a in zones]) for k,zones in r['planes'].items()}


def fabrication_issues(r):
    """Declared process envelope of the chosen routing settings, even before search."""
    limits=r.get('fab_limits',{})
    if not limits:return []
    actual=dict(min_gap_mil=min(r['clearance'],r.get('trace_gap',r['clearance'])),
                min_drill_mil=r['drill'],min_ring_mil=(r['via']-r['drill'])/2,
                max_aspect=r['thickness_mm']/(r['drill']*.0254))
    return [f'工艺 {key} 设计 {v:.6g}，限值 {limits[key]}' for key,v in actual.items()
            if key in limits and (v>limits[key]+1e-7 if key=='max_aspect' else v<limits[key]-1e-7)]


def width_issue(board,r,width):
    if not board.rules.get('min_width',0)<=width<=board.rules.get('max_width',math.inf):
        return '线宽超出工程规则'
    limits=r.get('fab_limits',{})
    if not limits.get('min_width_mil',0)<=width<=limits.get('max_width_mil',math.inf):
        return '线宽超出工艺能力'


FIXED_ROLES=('connector','switch','heatsink','mount','enclosure')
_ROLES=(*FIXED_ROLES,'critical','driver','sense','bypass','passive','heat_source')


def routing_groups(board, rules, *, include_unnamed=False):
    """Group endpoints once and keep both legs whenever a selected net belongs to a pair."""
    pads = defaultdict(list)
    for pad in board.pads():
        if pad.net or include_unnamed:
            pads[pad.net].append(pad)
    wired = {c.net for c in board.copper if c.kind!='pad'}
    requested = set(rules['route']) or {n for n,ps in pads.items() if len(ps)>1 and n not in wired}
    requested.update(rules['reroute'])
    pairs = [pair for pair in rules['pairs'] if requested.intersection(pair)]
    return pads, wired, pairs, requested.difference(n for pair in pairs for n in pair)


def fixed_components(board, rules, pads=None):
    """Protect explicit locks, fixed mechanical roles, routed copper and through pads."""
    roles = (rules.get('strategy') or {}).get('roles', {})
    fixed = set(board.locked) | set(rules['fixed']) | {ref for ref,v in roles.items() if v in FIXED_ROLES}
    routed = {c.net for c in board.copper if c.kind!='pad'} | board.locked_nets
    return fixed | {p.ref for p in (board.pads() if pads is None else pads) if p.net in routed or len(p.layers)>1}


def validate_strategy(cfg,ir):
    require(isinstance(cfg,dict) and not set(cfg)-{'as_of','processes','roles','region','restore'},
            'strategy 仅接受 as_of、processes、roles、region 和 restore')
    require(type(cfg.get('restore',False)) is bool,'restore 需为布尔值')
    if 'region' in cfg:rectangle(cfg['region'])
    roles=cfg.get('roles',{})
    require(isinstance(roles,dict) and set(roles)<=ir['components'].keys()
            and all(v in _ROLES for v in roles.values()),'未知器件角色或位号')
    rows=cfg.get('processes',[])
    require(isinstance(rows,list) and len(rows)<=8 and
            all(isinstance(x,dict) and isinstance(x.get('id'),str) and 0<len(x['id'].strip())<=160 for x in rows)
            and len({x['id'] for x in rows})==len(rows),'工艺需要 0–8 个唯一 id')
    require(len(encode(cfg))<=100000,'工艺数据过大')


def validate(raw,ir):
    require(isinstance(raw,dict) and not set(raw)-DEFAULTS.keys()-{'solver'},'未知 PCB 规则')
    r={**DEFAULTS,**raw}
    if 'solver' in raw:
        from .solver import validate_request
        validate_request(raw['solver'],ir['components'])
        if 'strategy' not in raw:r['strategy']={}
        require(isinstance(r['strategy'],dict),'分级求解需要 strategy 规则')
    r['electrical']=electrical.validate(r['electrical'],ir)
    engines=r['engines']
    require(isinstance(engines,list) and 1<=len(engines)<=2 and
            all(k in ('astar','channel') for k in engines) and len(set(engines))==len(engines),
            '请选择不同的布线引擎 astar 或 channel')
    nets,parts=ir['nets'],ir['components']
    layers=r['signal_layers']
    require(isinstance(layers,list) and len(layers)<=8 and all(type(i) is int for i in layers)
            and len(set(layers))==len(layers),'需要至多八个不同信号层')
    for key in ('iterations','budget'):
        require(type(r[key]) is int and 1<=r[key]<=(6 if key=='iterations' else 100000),'迭代或搜索预算无效')
    require(r['budget']>=len(engines),'每个引擎至少需要一个搜索预算单位')
    for key in ('width','clearance','grid','via','drill','gap','target','diff_target','height','copper',
                'max_drop_mv','return_radius','thickness_mm','case_margin_mm'):
        require(.01<=number(r[key])<=5000,key+' 超出范围')
    require(1<number(r['er'])<=25 and r['via']>r['drill'] and 0<=number(r['tolerance'])<=1000,'材料、过孔或容差无效')
    def names(seq,allowed):
        require(isinstance(seq,list) and len(seq)<=512 and all(isinstance(n,str) and n in allowed for n in seq)
                and len(set(seq))==len(seq),'未知或重复的网络 / 位号')
    for key in ('route','fixed','movable'):
        names(r[key],nets if key=='route' else parts)
    names(r['reference_nets'],nets)
    widths=r['net_widths']
    require(isinstance(widths,dict),'net_widths 需按网络指定线宽')
    names(list(widths),nets)
    require(all(.01<=number(v)<=1000 for v in widths.values()),'逐网线宽超出编辑范围')
    limits=r['fab_limits']
    require(isinstance(limits,dict) and not set(limits)-set(FAB_LIMITS)
            and all(number(v)>0 for v in limits.values())
            and limits.get('min_width_mil',0)<=limits.get('max_width_mil',math.inf),'工艺能力无效')
    require(not set(r['movable'])&set(r['fixed']),'活动器件与固定器件冲突')
    names(r['reroute'],nets)
    require(type(r['pair_detour']) is bool,'差分绕障选项无效')
    for key in ('zones','fanout'):
        require(isinstance(r[key],dict),'分区和扇出按位号指定')
        names(list(r[key]),parts)
    for zone in r['zones'].values():rectangle(zone)
    for xy in r['fanout'].values():
        require(isinstance(xy,list) and len(xy)==2 and 0<math.hypot(*map(number,xy))<=1000,'扇出偏移无效')
    for k in ('classes','current_ma','heights_mm','planes'):
        require(isinstance(r[k],dict),k+' 需为对象')
    names(list(r['classes']),nets)
    require(all(v in ('signal','ground','power','fast','memory','clock') for v in r['classes'].values()),'无效网络类别')
    r['classes']={n:r['classes'].get(n,classify(n)) for n in sorted(nets)}
    for k in ('current_ma','heights_mm'):
        names(list(r[k]),nets if k=='current_ma' else parts)
        require(all(0<number(v)<=100000 for v in r[k].values()),k+' 无效')
    for k in ('groups','pairs','keepouts','mounts_mm'):
        require(isinstance(r[k],list) and len(r[k])<=100,k+' 数量无效')
    for group in r['groups']+r['pairs']:
        names(group,nets)
        require(len(group)>=2,'等长组至少需要两条网络')
    require(all(len(p)==2 for p in r['pairs']),'差分对须有两条网络')
    require(len({n for pair in r['pairs'] for n in pair})==2*len(r['pairs']),'差分网络重复')
    require(r['width']<=1000 and r['via']<=1000,'线宽或过孔尺寸超出编辑范围')
    for zone in r['keepouts']:
        rectangle(zone)
    for layer,areas in r['planes'].items():
        require(isinstance(layer,str) and layer.isdigit() and isinstance(areas,list) and 0<len(areas)<=100,'参考平面需按走线层声明')
        for area in areas:rectangle(area)
    for hole in r['mounts_mm']:
        require(isinstance(hole,list) and len(hole)==3 and number(hole[2])>0,'安装孔需为 [x,y,直径] mm')
        number(hole[0]);number(hole[1])
    if r['strategy'] is not None:
        if 'engines' not in raw:r['engines']=['astar','channel']
        validate_strategy(r['strategy'],ir)
    fixed=set(r['fixed'])|{k for k,v in (r['strategy'] or {}).get('roles',{}).items() if v in FIXED_ROLES}
    if fixed:
        origins={}
        for ref in fixed:
            part=parts[ref]
            location=part.get('placement') if isinstance(part,dict) else part
            if isinstance(location,dict):location=(location['x'],location['y'])
            if location is not None:origins[ref]=tuple(location)
        r['_fixed_origins']=origins
    return r


def impedance(width,r):
    # Simplified surface microstrip over continuous reference, all lengths in mil.
    h,t,er=r['height'],r['copper'],r['er']
    z=87/math.sqrt(er+1.41)*math.log(5.98*h/(.8*width+t))
    return z,2*z*(1-.48*math.exp(-.96*r['gap']/h))


def stackup(board,r):
    fast=sum(v in ('fast','memory','clock') for v in r['classes'].values())
    options=[]
    for roles in ('SG','SGGS','SGSPGS','SGSGGSGS'):
        # G = reference ground, P = supply, S = signal. 2-layer is a low-density option.
        signals=roles.count('S')
        penalty=abs(len(roles)-len(board.layers))+len(roles)*.3+max(0,fast-12*signals)*2
        if fast and len(roles)==2:penalty+=8
        options.append(dict(layers=len(roles),roles=list(roles),penalty=round(penalty,3)))
    widths={}
    for i,target in enumerate((r['target'],r['diff_target'])):
        lo,hi=.1*r['height'],2*r['height']
        if impedance(hi,r)[i]<=target<=impedance(lo,r)[i]:
            for _ in range(40):
                mid=(lo+hi)/2
                if impedance(mid,r)[i]>target:lo=mid
                else:hi=mid
            widths['single' if i==0 else 'differential']=round((lo+hi)/2,4)
    values=impedance(r['width'],r)
    valid=.1<=r['width']/r['height']<=2 and min(values)>0
    return dict(status='UNVERIFIED',physical=board.physical,actual_layers=list(board.layers),
                alternatives=sorted(options,key=lambda a:a['penalty']),suggested_width_mil=widths,
                estimate_ohm=[round(v,2) for v in values] if valid else None,
                assumptions={k:r[k] for k in ('er','height','copper','width','gap','target','diff_target')},
                note='外层微带近似，叠层按高速网络数量和层数代价排序，需板厂确认材料与阻抗')
