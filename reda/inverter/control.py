"""M-05–M-07. Center-aligned unipolar PWM and a cycle-rate RMS voltage loop."""
import math
from decimal import Decimal
from math import sin, cos, pi, sqrt

from reda.core import security
from .loss import number


def parameters(s):
    for name,lo,hi in [('output_w',0,1e5),('output_v',0,1e4),('output_hz',1,1000),
                       ('switch_hz',100,1e6),('dead_ns',0,1e5),('efficiency_pct',0,100),
                       ('regulation_pct',0,100),('l_uh',0,1e6),('c_uf',0,1e6),
                       ('series_ohm',0,1e4),('ki',0,1e4),('limit',0,1)]:
        number(s,name,lo,hi)
    number(s,'kp',high=10,zero=True)
    for key in ('ticks','cycles'):
        if type(s.get(key))!=int:
            raise ValueError(key+' 必须为整数')
    if not 32<=s['ticks']<=65534 or not 4<=s['cycles']<=100:
        raise ValueError('定时器周期或仿真周期超限')
    n = s['switch_hz']/s['output_hz']
    if n!=int(n) or not 32<=n<=4096:
        raise ValueError('载波与基波之比须为 32 至 4096 的整数')
    for key,maximum in [('bus_v',1e4),('loads',1)]:
        data = s.get(key)
        if not isinstance(data,list) or not 1<=len(data)<=8 or any(
                type(v) not in (int,float) or not 0<v<=maximum for v in data) or sorted(set(data))!=data:
            raise ValueError(key+' 必须为升序的正数测试点')
    if len(s['loads'])<2 or s['loads'][-1]!=1:
        raise ValueError('需包含额定及较轻负载')
    if (len(s['loads'])*len(s['bus_v'])+(8 if 'lc_tolerance_pct' in s else 0))*n*s['cycles']>400000:
        raise ValueError('仿真总载波周期超过 400000')
    dead = math.ceil(Decimal(str(s['dead_ns']))*Decimal(str(s['switch_hz']))*s['ticks']/10**9)
    if dead*2+2>=(1-s['limit'])*s['ticks']/2:
        raise ValueError('调制度上限未给死区和最小脉宽留足余量')
    if s['limit']*min(s['bus_v'])<sqrt(2)*s['output_v']:
        raise ValueError('最低母线电压与调制度无法提供目标峰值，需复核前级')
    return int(n),dead


def intervals(ticks,dead,ref):
    # [rise,fall) in one carrier. Mirror pulse widths across the two legs.
    a = int(ticks*(1+ref)*0.5+0.5)
    edges = []
    for width in (a,ticks-a):
        left = (ticks-width)//2
        right = left+width
        if not (0<left<left+dead<right<right+dead<ticks):
            raise ValueError('栅极脉冲不足或跨越载波边界')
        edges.append((left+dead,right,right+dead,left))
    return edges


def segments(edges,ticks,adc=None):
    times = {0,ticks,*(t for group in edges for t in group)}
    if adc is not None:
        if type(adc)!=int or not 0<adc<ticks:
            raise ValueError('ADC 触发点超出载波周期')
        times.add(adc)
    times = sorted(times)
    for start,end in zip(times,times[1:]):
        states = []
        for on,off,lon,loff in edges:
            high,low = on<=start<off, start>=lon or start<loff
            if high and low:
                raise ValueError('同臂互锁失败')
            states.append(1 if high else -1 if low else 0)
        yield start,end,states


def resonant(s):
    """Optional quasi-PR coefficients, prewarped at the fundamental. Not used by the RMS loop."""
    settings = s['pr']
    kp = number(settings,'kp',zero=True)
    kr = number(settings,'kr')
    w = 2*pi*s['output_hz']
    wc = 2*pi*number(settings,'bandwidth_hz',high=s['output_hz'])
    k = w/math.tan(w/(2*s['switch_hz']))
    den = k*k+2*wc*k+w*w
    a1,a2 = 2*(w*w-k*k)/den,(k*k-2*wc*k+w*w)/den
    b = 2*kr*wc*k/den
    return dict(a=[1,a1,a2],b=[kp+b,kp*a1,kp*a2-b],
                stable=abs(a2)<1 and 1+a1+a2>0 and 1-a1+a2>0,
                scope='可选瞬时电压准 PR 的双线性变换，仅检查滤波器极点，未接入有效值 PI')


def tuning(s):
    n,dead = parameters(s)
    fs = s['switch_hz']
    resonance = 1e6/(2*pi*sqrt(s['l_uh']*s['c_uf']))
    gain = max(s['bus_v'])/sqrt(2)
    p,q = 0.65,-0.2
    suggested = dict(kp=-p*q/gain,ki=(1-p)*(1-q)*s['output_hz']/gain,
                     poles=[p,q],scope='最大母线下单周期静态增益近似，需阶跃复核')
    # Simplified one-cycle plant, next RMS = G*m. Jury test of the incremental PI.
    stable = gain*(2*s['kp']+s['ki']/s['output_hz'])<2
    failures = []
    if not stable:
        failures.append('周期增量 PI 简化模型不满足离散稳定判据')
    if not s['output_hz']<resonance<fs/2:
        failures.append('LC 谐振频率未处于基波和半载波频率之间')
    if resonance>fs/3:
        failures.append('滤波器谐振过高，当前积分步长不适用')
    peak = intervals(s['ticks'],dead,s['limit'])
    return dict(status='FAIL' if failures else 'PASS',failures=failures,carrier_count=n,dead_ticks=dead,
                actual_dead_ns=dead*1e9/(s['ticks']*fs),peak_edges=peak,lc_hz=resonance,
                pi_sample_s=1/s['output_hz'],pi_model_stable=stable,suggested=suggested,
                pr=resonant(s) if 'pr' in s else None,
                scope='每基波周期按有效值更新 PI，限幅和条件积分，简化增益判据不证明实机稳定')


def update(s,error,integral,feedforward):
    delta = s['ki']*error/s['output_hz']
    u = feedforward+s['kp']*error+integral
    # Only integrate as far as the remaining control authority.
    if delta>0:
        integral += max(0,min(delta,s['limit']-u))
    else:
        integral += min(0,max(delta,-u))
    return max(0,min(s['limit'],feedforward+s['kp']*error+integral)),integral


def spectrum(samples,harmonics=15):
    n = len(samples)
    rms = sqrt(sum(v*v for v in samples)/n)
    amps = []
    for k in range(1,harmonics+1):
        w = 2*pi*k/n
        x = sum(v*cos(w*j) for j,v in enumerate(samples))
        y = sum(v*sin(w*j) for j,v in enumerate(samples))
        amps.append(math.hypot(x,y)*sqrt(2)/n)
    if not math.isfinite(rms) or amps[0]<1e-10:
        raise ValueError('仿真无有效基波')
    return dict(rms_v=rms,fundamental_v=amps[0],thd_2_15_pct=100*math.hypot(*amps[1:])/amps[0])


def run_point(s,bus,load,*,capture=False):
    n,dead = parameters(s)
    l,c,r = s['l_uh']*1e-6,s['c_uf']*1e-6,s['series_ohm']
    g = s['output_w']*load/s['output_v']**2
    ticks = s['ticks']
    adc = s['mcu']['adc_tick'] if 'mcu' in s else None
    dt = 1/(ticks*s['switch_hz'])
    ff = sqrt(2)*s['output_v']/bus
    m,integral,i,v = ff,0.,0.,0.
    history,drive = [],[]
    coefficients = {}
    for cycle in range(s['cycles']):
        security.checkpoint()
        samples = []
        energy = 0.
        sampled = 0.
        for j in range(n):
            area = 0.
            ref = m*sin((j+0.5)*2*pi/n)
            for start,end,(a,b) in segments(intervals(ticks,dead,ref),ticks,adc):
                if start==adc:
                    sampled += v*v
                # Floating legs clamp through the freewheel diode according to current direction.
                u = bus*(int(a>0 or (not a and i<0))-int(b>0 or (not b and i>0)))
                if capture and cycle==s['cycles']-1:
                    drive.append(((j*ticks+start)*dt,u))
                span = end-start
                if span not in coefficients:
                    # Bilinear LC update. Bound subdivisions within each PWM segment.
                    steps = math.ceil(span*16/ticks)
                    h = span*dt/(2*steps)
                    x,y = h/l,h/c
                    det = (1+x*r)*(1+y*g)+x*y
                    coefficients[span] = (steps,span/(steps*ticks),
                        ((1-x*r)*(1+y*g)-x*y)/det,-2*x/det,2*x*(1+y*g)/det,
                        2*y/det,((1-y*g)*(1+x*r)-x*y)/det,2*x*y/det)
                steps,weight,aa,ab,au,ba,bb,bu = coefficients[span]
                for _ in range(steps):
                    old = v
                    i,v = aa*i+ab*v+au*u,ba*i+bb*v+bu*u
                    area += weight*(old+v)*0.5
                    energy += weight*(old*old+v*v)*0.5
            samples.append(area)
        rms = sqrt(energy/n)
        feedback = sqrt(sampled/n) if adc is not None else rms
        history.append(dict(rms_v=rms,modulation=m,feedback_v=feedback))
        m,integral = update(s,s['output_v']-feedback,integral,ff)
    stats = spectrum(samples)
    stats['rms_v'] = rms
    stable = max(abs(rms-p['rms_v']) for p in history[-3:])<=s['output_v']*0.0001
    return dict(**stats,bus_v=bus,load=load,history=history,drive=drive,settled=stable,
                samples=samples[::max(1,n//128)],power_w=rms*rms*g)


def sweep(s):
    points,summary = [],[]
    failures,unknown = [],[]
    for bus in s['bus_v']:
        group = [run_point(s,bus,k) for k in s['loads']]
        volts = [p['rms_v'] for p in group]
        pct = 100*(max(volts)-min(volts))/s['output_v']
        summary.append(dict(bus_v=bus,regulation_pct=pct))
        if not all(p['settled'] for p in group):
            unknown.append(f'{bus} V 未稳定，不能判定调整率')
        elif pct>s['regulation_pct']:
            failures.append(f'{bus} V 负载调整率超限')
        if any(abs(v-s['output_v'])*100/s['output_v']>s['voltage_tolerance_pct'] for v in volts):
            failures.append(f'{bus} V 输出有效值偏差超限')
        if 'thd_pct' in s and any(p['thd_2_15_pct']>s['thd_pct'] for p in group):
            failures.append(f'{bus} V 低次谐波超限')
        points.extend(group)
    corners = []
    if 'lc_tolerance_pct' in s:
        tol = number(s,'lc_tolerance_pct',high=50)/100
        for a in (1-tol,1+tol):
            for b in (1-tol,1+tol):
                case = dict(s,l_uh=a*s['l_uh'],c_uf=b*s['c_uf'])
                corner = dict(l_uh=case['l_uh'],c_uf=case['c_uf'])
                corners.append(corner)
                if tuning(case)['failures']:
                    failures.append('LC 容差角点预检失败')
                    corner.update(status='FAIL')
                    continue
                group = [run_point(case,min(s['bus_v']),load) for load in (s['loads'][0],1)]
                delta = abs(group[1]['rms_v']-group[0]['rms_v'])*100/s['output_v']
                corner.update(regulation_pct=delta,rms_v=[p['rms_v'] for p in group],
                              thd_pct=max(p['thd_2_15_pct'] for p in group))
                if not all(p['settled'] for p in group):
                    corner.update(status='UNVERIFIED')
                    unknown.append('LC 容差角点未稳定')
                elif (delta>s['regulation_pct'] or corner['thd_pct']>s['thd_pct'] or
                      any(abs(v-s['output_v'])*100/s['output_v']>s['voltage_tolerance_pct'] for v in corner['rms_v'])):
                    corner.update(status='FAIL')
                    failures.append('LC 容差角点输出电压、调整率或谐波超限')
                else:
                    corner.update(status='PASS')
    return dict(points=points,summary=summary,lc_corners=corners,failures=failures,unknown=unknown,
                status='FAIL' if failures else 'UNVERIFIED' if unknown else 'PASS',
                scope='理想开关、串联等效电阻、LC 与阻性负载，分段积分有效值，载波均值低次频谱，调整率分母为额定有效值')
