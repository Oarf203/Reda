"""M-01–M-10. Single-phase full-bridge engineering study. Never grants manufacturing approval."""
from pathlib import Path

from reda.core.digest import fingerprint,sha
from reda.core.jsonio import load_json,parse_json
from reda.hardware_ir import checked,read
from . import bridge,control,firmware,loss,measure,spice


def _input(project,path,inputs):
    file = checked(project,path)
    if file.suffix.lower()!='.json' or file.stat().st_size>2**20:
        raise ValueError('输入需为项目内 1 MiB 以内的 JSON 文件')
    data = file.read_bytes()
    inputs[path] = sha(data)
    result = parse_json(data.decode('utf-8-sig'))
    if not isinstance(result,dict):
        raise ValueError('工程数据格式错误')
    return result


def study(s,*,project=None,record=None,simulate=False):
    if s.get('schema')!='reda.inverter.v1' or type(s.get('example'))!=bool:
        raise ValueError('需明确逆变器配置版本和样例标志')
    if type(simulate)!=bool:
        raise ValueError('仿真开关需为布尔值')
    for key in ('thd_pct','voltage_tolerance_pct'):
        loss.number(s,key,high=100)
    if 'temperature_limit_c' in s:
        loss.number(s,'temperature_limit_c',-100,1000,zero=True)
    tune = control.tuning(s)
    if s.get('pin_roles') is not None and not isinstance(s['pin_roles'],dict):
        raise ValueError('开关脚位需按位号提供映射')
    budget = loss.compare(s)
    topology = dict(status='UNVERIFIED',reason='未绑定工程网表')
    layout = dict(status='UNVERIFIED',reason='缺少 PCB 几何或布局规则')
    ir = None
    if s.get('source'):
        if project is None:
            raise ValueError('分析工程需指定项目')
        ir = read(project,s['source'])
        if ir['snapshot']!=s.get('snapshot'):
            raise ValueError('工程版本已变化')
        parts = ir['components']
        for ref,names in s.get('pin_roles',{}).items():
            if ref not in parts or not isinstance(names,dict) or names.keys()-parts[ref]['pins'].keys():
                raise ValueError('开关位号或脚号不属于当前工程')
            for pin,role in names.items():
                original = (parts[ref].get('pin_names') or {}).get(pin,'')
                if original and original.upper() in ('D','G','S') and role!=original.upper():
                    raise ValueError('引脚角色与原始网表冲突')
        topology = bridge.identify(parts,{r:p['pins'] for r,p in parts.items()},s.get('pin_roles'))
        topology['baseline'] = ir['baseline']
        if ir['baseline']['failures']:
            topology['status'] = 'FAIL'
        if len(topology['bridges'])==1:
            b = topology['bridges'][0]
            topology['switches'] = {r:parts[r].get('mpn','') for r in b['refs']}
            if set(topology['switches'].values())!={budget['selected']}:
                topology.update(status='UNVERIFIED' if topology['status']!='FAIL' else 'FAIL',
                                reason='桥臂料号与选型不一致，损耗结果仅作候选比较')
            if ir['pcb'] and s.get('layout'):
                rules = s['layout']
                loss.required(rules,'min_width_mil max_gate_mil max_pair_mil')
                if rules.get('sense_nets'):
                    loss.number(rules,'sense_gap_mil')
                    if not isinstance(rules['sense_nets'],list):
                        raise ValueError('采样网络应为列表')
                try:
                    layout = bridge.layout(project,ir,b,rules)
                except ImportError:
                    layout['reason'] = '缺少 PCB 几何依赖'
    code = firmware.render(s) if tune['status']=='PASS' else ''
    revision = fingerprint(dict(config=s,controller=sha(code.encode())))
    host = firmware.timing(s) if 'mcu' in s else None
    ready = code and (not host or host['status']=='PASS')
    sweep = control.sweep(s) if ready else dict(status='BLOCKED',reason='控制参数或 MCU 时序预检失败')
    cross = spice.crosscheck(s) if simulate and code else dict(status='UNVERIFIED',reason='未运行交叉仿真')
    bench = measure.evaluate(s,record,revision)
    if ir and read(project,s['source'])['snapshot']!=s['snapshot']:
        raise ValueError('分析期间工程版本变化')
    checks = dict(topology=topology,selection=budget,control=tune,sweep=sweep,spice=cross,layout=layout,
                  firmware=dict(status='UNVERIFIED',timer_clock_hz=s['ticks']*s['switch_hz'],
                                code=code,scope='可移植参考核心，未适配目标 MCU 或验证硬件保护'),
                  bench=bench)
    if host:
        checks['mcu_host'] = host
    statuses = [c['status'] for c in checks.values()]
    status = next((k for k in ('FAIL','BLOCKED','UNVERIFIED') if k in statuses),'PASS')
    return dict(schema='reda.inverter.report.v1',revision=revision,example=s['example'],checks=checks,
                status=status,authorized=False,targets={k:s[k] for k in (
                'output_w','output_v','output_hz','efficiency_pct','regulation_pct','thd_pct')})


def run(project,file,measurements=None,simulate=False,*,expected=None):
    inputs = {}
    if file=='@demo':
        spec = load_json(Path(__file__).resolve().parents[2]/'examples/inverter48/demo.json')
        if spec.get('example') is not True:
            raise ValueError('内置示例标记已变化')
    else:
        spec = _input(project,file,inputs)
    if expected is not None and (spec.get('source'),spec.get('snapshot'))!=expected:
        raise ValueError('逆变器配置未绑定当前工程及快照')
    record = _input(project,measurements,inputs) if measurements else None
    result = study(spec,project=project,record=record,simulate=simulate)
    for path,digest in inputs.items():
        if sha(checked(project,path).read_bytes())!=digest:
            raise ValueError('分析期间配置或实测报告变化')
    result['inputs'] = inputs
    result['measurement_digest'] = fingerprint(record) if record else None
    return result
