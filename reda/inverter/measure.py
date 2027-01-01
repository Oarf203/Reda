"""M-10. Independently evaluate recorded AC real power and true RMS readings."""
from reda.core.contracts import check_status
from reda.core.arguments import reject_if
from .loss import number


def evaluate(s,record,revision):
    unknown,failures,results = [],[],[]
    if not record:
        return dict(status='UNVERIFIED',unknown=['缺少实测报告'])
    if record.get('revision')!=revision or record.get('schema')!='reda.inverter.measurements.v1':
        return dict(status='BLOCKED',reason='测试记录版本与设计不符')
    if s.get('example') or record.get('kind')!='bench':
        unknown.append('示例、仿真或来源未确认')
    for k in ('instrument','sample','date','operator'):
        if not isinstance(record.get(k),str) or not record[k].strip():
            unknown.append('缺少 '+k)
    if record.get('aux_included') is not True:
        unknown.append('输入功率未确认包含辅助电源')
    if record.get('steady_true_rms') is not True:
        unknown.append('未确认稳态真有效值')
    rows = record.get('points')
    reject_if(not isinstance(rows,list) or len(rows)>64, '实测数据应为至多 64 个负载点')
    expected = {(b,k) for b in s['bus_v'] for k in s['loads']}
    seen = {}
    for row in rows:
        b,k = number(row,'bus_v'),number(row,'load')
        reject_if((b,k) in seen or (b,k) not in expected, '重复或未约定的负载点')
        seen[b,k] = row
        v = number(row,'rms_v')
        watts = number(row,'out_w')
        if abs(watts-s['output_w']*k)>s['output_w']*k*0.001:
            unknown.append(f'{b} V 负载点 {k} 偏离目标功率超过 0.1%')
        if abs(v-s['output_v'])>s['output_v']*number(s,'voltage_tolerance_pct',high=100)/100:
            failures.append(f'{b} V 负载点 {k} 输出电压超限')
        for limit, field, bounds, missing, failed in (
            ('thd_pct', 'thd_pct', (), '缺少 THD 测量', 'THD 超限'),
            ('temperature_limit_c', 'hotspot_c', (-100,1000), '缺少温度实测', '热点温度超限'),
        ):
            if limit not in s:
                continue
            if field not in row:
                unknown.append(missing)
            elif number(row,field,*bounds,zero=True)>s[limit]:
                failures.append(failed)
    if expected-seen.keys():
        unknown.append('负载或母线覆盖不全')
    for b in s['bus_v']:
        group = [seen[b,k] for k in s['loads'] if (b,k) in seen]
        if len(group)!=len(s['loads']):
            continue
        full = group[-1]
        pin = number(full,'in_w')
        if full['out_w']>pin:
            failures.append('输出功率超过总输入')
        efficiency = 100*full['out_w']/pin
        readings = [row['rms_v'] for row in group]
        regulation = 100*(max(readings)-min(readings))/s['output_v']
        results.append(dict(bus_v=b,efficiency_pct=efficiency,regulation_pct=regulation))
        if efficiency<s['efficiency_pct']-1e-10 or regulation>s['regulation_pct']+1e-10:
            failures.append(f'{b} V 效率或调整率超限')
        elif not all(key in record for key in ('power_error_w','voltage_error_v')):
            unknown.append('测量误差未知')
        else:
            wp = number(record,'power_error_w',zero=True)
            vp = number(record,'voltage_error_v',zero=True)
            if (100*(full['out_w']-wp)/(pin+wp)<s['efficiency_pct']-1e-10 or
                    regulation+200*vp/s['output_v']>s['regulation_pct']+1e-10):
                unknown.append(f'{b} V 测量不确定度覆盖规格边界')
    return dict(status=check_status(failures, unknown),
                results=results,failures=failures,unknown=unknown,
                scope='所提供稳态实测记录的数值核对，仪表校准和原始记录仍需独立审核')
