"""Loaded, independent divider outputs on a common reference, with a shunt capacitor."""
from fractions import Fraction
from itertools import product
from math import lcm, log
import re

from reda.core.arguments import invalid_if
from reda.core.digest import fingerprint
from .electrical import passive


def _fields(data, keys, name):
    invalid_if(not isinstance(data,dict) or set(data)!=set(keys.split()), f'{name} 需要且仅接受 {keys}')


def _positive(value, name):
    invalid_if(type(value) not in (int,float) or not 1e-15 <= value <= 1e15, name+' 需要正的有限数值')
    return value


def _endpoints(span, name, *, load=False):
    invalid_if(not isinstance(span,list) or len(span)!=2, name+' 需要 [下限,上限]')
    for x in span:
        if not load or x is not None:
            _positive(x,name)
    a,b = span
    invalid_if(b is not None and (a is None or a>b), name+' 范围倒置，开路用 null')
    return [a] if a==b else span


def _corners(net, channel, requirements, error_limit):
    """Solve at most 16 points per branch before combining the independent loads."""
    axes = {}
    _fields(channel,'target upper lower cap effective_nf load_ohm',net)
    target = channel['target']
    invalid_if(not isinstance(target,str) or not re.fullmatch(r'[1-9][0-9]{0,8}/[1-9][0-9]{0,8}',target)
               or Fraction(target)>=1, net+' 的 target 需要 0 与 1 之间的精确分数，如 1/3')
    for arm in ('upper','lower','cap'):
        spec = channel[arm]
        cap = arm=='cap'
        invalid_if(not isinstance(spec,list) or len(spec)!=3, arm+' 需要 [位号,带单位标称值,标称公差百分数]')
        ref,value,tol = spec
        invalid_if(not isinstance(ref,str) or not re.fullmatch(('C' if cap else 'R')+r'[1-9][0-9]{0,5}',ref)
                   or ref in requirements, arm+' 需要独立且不重复的阻容位号，不支持共臂或串链抽头')
        nominal = passive(value,'capacitor' if cap else 'resistor',exact=True)
        invalid_if(not nominal or type(tol) not in (int,float) or not 0<=tol<100,
                   ref+' 需要可解析的阻容标称值与 0 至小于 100 的公差百分数')
        requirements[ref] = dict(value=value,tolerance_pct=tol)
        if cap:
            # Bias and temperature are not determined by the nominal tolerance.
            axes[ref] = _endpoints(channel['effective_nf'],ref+' effective_nf')
        else:
            delta = nominal*Fraction(str(tol))/100
            axes[ref] = [nominal-delta,nominal+delta] if tol else [nominal]
    load_key = net+'.load_ohm'
    axes[load_key] = _endpoints(channel['load_ohm'],load_key,load=True)
    target = Fraction(target)
    # Keep inclusive limits exact, even when the tolerance is itself the limit.
    for u,d,nf,load in product(*axes.values()):
        g = 0 if load is None else 1/Fraction(str(load))
        k = 1/(1+u/d+u*g)
        error = (k/target-1)*100
        settling = log(100)*nf*1e-3/float(1/u+1/d+g)
        case = dict(zip(axes,(float(u),float(d),nf,load),strict=True))
        yield case,float(k),float(error),abs(error)>error_limit,settling,1000*k*(1/d+g)


def _scaled_currents(supply, branches):
    """Scale V and mA/V once. The combined current then has one exact denominator."""
    volts = [(v,Fraction(str(v))) for v in supply]
    v_scale = lcm(*(value.denominator for _,value in volts))
    g_scale = lcm(*(row[-1].denominator for rows in branches.values() for row in rows))
    volts = [(v,int(value*v_scale)) for v,value in volts]
    rows = [[(*point,int(rate*g_scale)) for *point,rate in branch] for branch in branches.values()]
    return v_scale*g_scale,volts,rows


def sweep(params):
    _fields(params,'model source rail ground supply_v limits channels','divider')
    source,rail,ground = (params[k] for k in ('source','rail','ground'))
    invalid_if(params['model']!='divider' or not isinstance(source,str) or not source.strip()
               or len(source)>160, '请提供 divider 模型和 1–160 字的规格来源与版本 source')
    limits,channels = params['limits'],params['channels']
    _fields(limits,'error_pct settling_us current_ma','limits')
    for k,v in limits.items():
        _positive(v,k)
    invalid_if(not isinstance(channels,dict) or not 1<=len(channels)<=3,'仅支持 1–3 路独立分压，最多 8192 个端点工况')
    nets = [rail,ground,*channels]
    invalid_if(any(not isinstance(n,str) or not re.fullmatch(r'[A-Za-z][A-Za-z0-9_+-]{0,47}',n) for n in nets)
               or len({n.lower() for n in nets})!=len(nets),'电源、参考地与输出须是不同的有效网络')
    supply = _endpoints(params['supply_v'],'supply_v')
    error_limit = Fraction(str(limits['error_pct']))
    requirements = {}
    branches = {n:tuple(_corners(n,channels[n],requirements,error_limit)) for n in sorted(channels)}
    scale,volts,curves = _scaled_currents(supply,branches)
    # Integer current > floor(scaled limit) iff the exact current exceeds the limit.
    current_limit = int(Fraction(str(limits['current_ma']))*scale)
    points = {n:dict(target=channels[n]['target'],error_pct=[None,None],output_v=[None,None],
                     ratio=[None,None]) for n in branches}
    worst,violations = {},set()
    peak = slow = failed = 0
    for count,((v,voltage),*rows) in enumerate(product(volts,*curves),1):
        case = dict(supply_v=v)
        current = delay = 0
        bad = set()
        for net,(values,k,error,exceeds,settling,ma_per_v) in zip(branches,rows,strict=True):
            case.update(values)
            current += voltage*ma_per_v
            if settling>delay:
                delay,slow_net = settling,net
            if exceeds:
                bad.add(net+'.error_pct')
            point = points[net]
            for i,sign,suffix in ((0,-1,'.min'),(1,1,'.max')):
                prev = point['error_pct'][i]
                if prev is None or sign*(error-prev)>0:
                    point['error_pct'][i] = error
                    point['ratio'][i] = k
                    worst[net+suffix] = case
                previous = point['output_v'][i]
                if previous is None or sign*(v*k-previous)>0:
                    point['output_v'][i] = v*k
        if current>peak:
            peak,worst['current_ma'] = current,case
        if delay>slow:
            slow,worst['settling_us'] = delay,dict(case,channel=slow_net)
        if current>current_limit:
            bad.add('current_ma')
        if delay>=limits['settling_us']:
            bad.add('settling_us')
        violations.update(bad)
        failed += bool(bad)
    # The ratio is independent of supply and capacitance. Keep its actual arm/load
    # corner visible even in a bounded chat receipt without duplicating every axis.
    error,net,side = max(((value,n,side) for n,p in points.items()
                          for value,side in zip(p['error_pct'],('min','max'))),key=lambda row:abs(row[0]))
    corner = worst[net+'.'+side]
    upper,lower = (channels[net][arm][0] for arm in ('upper','lower'))
    worst_error = dict(channel=net,error_pct=error,upper=[upper,corner[upper]],lower=[lower,corner[lower]],
                       load_ohm=corner[net+'.load_ohm'])
    return dict(model='divider',status='FAIL' if failed else 'PASS',cases=count,failed=failed,
                worst_error=worst_error,source=source,
                violations=sorted(violations),channels=points,settling_us=slow,current_ma=peak/scale,worst=worst,
                units='V、Ω、nF、%、µs、mA，负载 null 表示开路',
                formula='k=1/(1+U/D+U·g)，Vout=V·k，I=ΣVout·(1/D+g)，t₁%=ln(100)·C/(1/U+1/D+g)',
                inputs=params,requirements=requirements,revision=fingerprint(params),
                scope='仅此候选的独立分压与对地电容，理想共参考、静态负载，按给定有效容值计算，未实测',
                authorized=False)


def bind(ir, params):
    """Check physical nets independently of the proposed numeric model."""
    rail,ground = params['rail'],params['ground']
    parts = ir['components']
    for net,c in params['channels'].items():
        expected = {c[key][0]:other for key,other in [('upper',rail),('lower',ground),('cap',ground)]}
        for ref,other in expected.items():
            pins = parts.get(ref,{}).get('pins',{})
            invalid_if(len(pins)!=2 or set(pins.values())!={net,other},
                       f'{ref} 与分压计算不符，需连接 {net} 和 {other}')
        extra = {pin.split('.')[0] for pin in ir['nets'][net]}-expected.keys()
        invalid_if(any(not re.fullmatch(r'(J|P|TP|CN)[0-9]+',ref) for ref in extra),
                   net+' 含未建模支路，请将负载单独核实')
