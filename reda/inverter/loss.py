"""M-03–M-04. Rated, resistive-load engineering estimates in SI units."""
from math import pi, sqrt


def number(row,key,low=0,high=1e9,*,zero=False):
    x = row.get(key)
    if type(x) not in (int,float) or not (low<=x<=high if zero else low<x<=high):
        raise ValueError(key+' 超出允许范围或未提供')
    return x


def required(row,keys):
    for key in keys.split():
        number(row,key)


def budget(watts,efficiency_pct):
    pin = watts*100/efficiency_pct
    return dict(input_limit_w=pin,loss_limit_w=pin-watts)


def support(spec,device,peak,rms):
    results = {}
    for key in ('drivers','inductors'):
        items = spec.get(key,[])
        if not isinstance(items,list) or len(items)>32:
            raise ValueError(key+' 至多 32 个候选')
        rows = []
        for item in items:
            if not isinstance(item,dict) or not all(isinstance(item.get(k),str) and item[k].strip()
                                                   for k in ('mpn','source')):
                raise ValueError('驱动器和电感需要料号及参数来源')
            errors = []
            if key=='drivers':
                required(item,'bus_max_v gate_v source_a sink_a propagation_skew_ns')
                if item['bus_max_v']<=max(spec['bus_v'])+spec['overshoot_v']:
                    errors.append('驱动耐压不足')
                if item['gate_v']!=device['drive_v']:
                    errors.append('驱动电平不匹配')
                if (item['source_a']<device['qg_nc']/device['tr_ns'] or
                        item['sink_a']<device['qg_nc']/device['tf_ns']):
                    errors.append('按总栅电荷估算的充放电能力不足')
                if item['propagation_skew_ns']>=spec['dead_ns']:
                    errors.append('传播偏差占满死区')
            else:
                required(item,'l_uh isat_a rms_a dcr_mohm')
                if item['l_uh']!=spec['l_uh'] or item['isat_a']<=peak or item['rms_a']<rms:
                    errors.append('电感值、饱和或有效电流不符合')
                if item['dcr_mohm']*1e-3*rms**2>spec['magnetic_w']:
                    errors.append('绕组铜损已超磁件预算')
            rows.append(dict(mpn=item['mpn'],source=item['source'],failures=errors))
        results[key] = dict(rows=rows,status='UNVERIFIED' if not rows else
                            'PASS' if any(not r['failures'] for r in rows) else 'FAIL')
    return results


def compare(spec):
    w,v,fs = (spec[k] for k in ('output_w','output_v','switch_hz'))
    bus = max(spec['bus_v'])
    i = w/v
    avg = 2*sqrt(2)*i/pi
    peak = sqrt(2)*i+number(spec,'ripple_pp_a',zero=True)/2
    rms2 = i*i+spec['ripple_pp_a']**2/12
    required(spec,'overshoot_v dead_ns driver_v aux_w')
    for key in ('magnetic_w','other_w'):
        number(spec,key,zero=True)
    eta = number(spec,'aux_efficiency_pct',high=100)/100
    limit = budget(w,spec['efficiency_pct'])
    choices = spec['devices']
    if not isinstance(choices,list) or not 1<=len(choices)<=64:
        raise ValueError('需 1 至 64 种候选功率器件')
    rows = []
    for item in choices:
        if not isinstance(item,dict) or not all(isinstance(item.get(k),str) and item[k].strip()
                                               for k in ('mpn','source','package')):
            raise ValueError('每种器件需给出料号、封装及参数来源')
        required(item,'vds_v peak_a hot_mohm tr_ns tf_ns qg_nc vf_v rth_k_w tj_max_c drive_v')
        number(item,'extra_uj',zero=True)
        errors = []
        if item['vds_v']<=bus+spec['overshoot_v']:
            errors.append('母线与尖峰超过耐压余量')
        if item['peak_a']<peak:
            errors.append('峰值电流不足')
        if spec['driver_v']!=item['drive_v']:
            errors.append('驱动电压与导通电阻测试点不一致')
        if spec.get('package') and item['package']!=spec['package']:
            errors.append('封装不符')
        # Four devices, two continuously in the current path. Hard-switching upper model.
        losses = dict(conduction=2*rms2*item['hot_mohm']*1e-3,
                      switching=4*fs*(0.5*bus*avg*(item['tr_ns']+item['tf_ns'])*1e-9+
                                      item['extra_uj']*1e-6),
                      dead_time=4*fs*spec['dead_ns']*1e-9*avg*item['vf_v'],
                      gate=4*fs*item['qg_nc']*1e-9*spec['driver_v'],
                      magnetic=spec['magnetic_w'],aux_load=spec['aux_w'],other=spec['other_w'])
        losses['aux_conversion'] = (losses['aux_load']+losses['gate'])*(1/eta-1)
        total = sum(losses.values())
        tj = number(spec,'ambient_c',-100,200,zero=True)+item['rth_k_w']*sum(
            losses[k] for k in ('conduction','switching','dead_time'))/4
        if tj>=item['tj_max_c']:
            errors.append('估算结温超限')
        if total>limit['loss_limit_w']:
            errors.append('超过整机损耗预算')
        paired = support(spec,item,peak,sqrt(rms2))
        if any(r['status']=='FAIL' for r in paired.values()):
            errors.append('无匹配驱动器或电感')
        rows.append(dict(mpn=item['mpn'],package=item['package'],source=item['source'],failures=errors,support=paired,
                         losses_w=losses,total_w=total,efficiency_pct=100*w/(w+total),junction_c=tj,
                         status='FAIL' if errors else 'PASS'))
    rows.sort(key=lambda r:(bool(r['failures']),r['total_w'],r['mpn']))
    return dict(**limit,rated_a=i,peak_a=peak,rows=rows,selected=None if rows[0]['failures'] else rows[0]['mpn'],
                status=rows[0]['status'],scope='阻性负载、输入上限和给定热参数的估算，需核实热耦合、SOA 与瞬态')
