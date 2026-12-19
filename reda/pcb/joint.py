"""I-05. Independently re-read the selected revision, never the optimizer's in-memory candidate."""
import json
import math

from reda.checks import netlist
from reda.core.digest import fingerprint,sha
from reda.core.jsonio import load_json,_unique_object
from reda.hardware_ir import sheets,inventory,checked
from reda.hardware_ir.edit import require,number
from reda.hardware_ir.system import assess
from reda.verification import _pins
from . import native
from .audit import audit
from .service import load


def simulate(spec):
    if spec is None:return dict(status='UNVERIFIED',reason='无仿真工况')
    require(isinstance(spec,dict) and set(spec)=={'r_ohm','c_f','voltage','time_s','min_v'}
            and all(number(v)>0 for v in spec.values()),'需要有效的 RC 充电工况')
    tau=spec['r_ohm']*spec['c_f']
    require(tau>0,'时间常数无效')
    waveform=[-spec['voltage']*math.expm1(-spec['time_s']*(i/32)/tau) for i in range(33)]
    return dict(status='PASS' if waveform[-1]>=spec['min_v'] else 'FAIL',scope='指定一阶 RC 零初值阶跃',
                input=spec,tau_s=tau,samples_v=waveform)


def verify(project,source,snapshot,options,simulation,live,*,system=None,inverter=None):
    model,board,r,_=load(project,source,snapshot,{} if options is None else options)
    folder=(project/source).parent
    geometry=audit(board,r)
    try:
        pins=sheets.check(folder,model)
    except (TypeError,ValueError,KeyError) as exc:
        pins=dict(status='UNVERIFIED',reason=str(exc))
    checks=dict(design=model['baseline'],pins=pins,geometry=geometry,netlist=_pins(project,model),
                erc=dict(status='UNVERIFIED'),drc=dict(status='UNVERIFIED'),simulation=simulate(simulation),
                stress=dict(status='UNVERIFIED',reason='未提供本版逆变器工况'),
                bench=dict(status='UNVERIFIED',reason='无本版实测记录'),
                parameters=dict(status='FAIL' if any(v['status']=='fail' for v in model['constraints'])
                                else 'UNVERIFIED' if not model['constraints'] or any(v['status']!='pass'
                                for v in model['constraints']) else 'PASS',items=model['constraints']))
    if system is not None:
        checks['system'] = assess(model,system)
    inputs = {}
    if inverter is not None:
        from reda.inverter import run
        require(isinstance(inverter,dict) and {'file'}<=inverter.keys()<={'file','measurements'}
                and all(isinstance(v,str) and v.strip() for v in inverter.values()),'需提供本版逆变器配置路径')
        study = run(project,**inverter,expected=(source,snapshot))
        inputs = study['inputs']
        layers = study['checks']
        checks['stress'] = dict(layers['sweep'],revision=study['revision'],example=study['example'])
        checks['bench'] = dict(layers['bench'],revision=study['revision'],digest=study['measurement_digest'])
        checks['inverter'] = dict(status=study['status'],revision=study['revision'],
                                  results={k:v['status'] for k,v in layers.items()})
        if 'mcu_host' in layers:
            checks['mcu_host'] = layers['mcu_host']
    if live:
        result=native.check(project,source,snapshot,joint=True)
        data=load_json(project/result['file'])
        require(result['file']=='pcb-reports/'+fingerprint(data)+'.json','原生报告摘要变化')
        checks['drc']=result
        if data.get('schematic'):
            sheet=data['schematic']
            issues=sheet['erc']
            checks['erc']=dict(status='FAIL' if any(str(row.get('severity',row.get('level',row.get('type','')))).lower()=='error'
                for row in issues if isinstance(row,dict)) else 'UNVERIFIED' if issues else 'PASS',
                count=len(issues),issues=issues[:30])
            document=json.loads(sheet['netlist'].lstrip('\ufeff'),object_pairs_hook=_unique_object)
            intent={ref+'.'+pin:net for ref,c in model['components'].items() for pin,net in c['pins'].items()}
            comparison=netlist.compare(document,intent)
            checks['netlist']=dict(comparison,status=comparison['status'].upper(),origin='原生原理图导出')
    require(inventory(folder)==model['files'],'联合复验期间工程变化')
    for path,digest in inputs.items():
        require(sha(checked(project,path).read_bytes())==digest,'联合复验期间配置或实测报告变化')
    states={c['status'] for c in checks.values()}
    status=next((s for s in ('FAIL','BLOCKED','UNVERIFIED') if s in states),'PASS')
    return dict(schema='reda.engineering.check.v1',source=source,snapshot=snapshot,status=status,
                checks=checks,evidence=model['evidence'],files=model['files'],inputs=inputs,authorized=False)
