"""I-05. Independently re-read the selected revision, never the optimizer's in-memory candidate."""
import json
import math

from reda.checks import netlist
from reda.core.digest import fingerprint
from reda.core.jsonio import load_json,_unique_object
from reda.hardware_ir import sheets,inventory
from reda.hardware_ir.edit import require,number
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


def verify(project,source,snapshot,options,simulation,live):
    model,board,r,_=load(project,source,snapshot,{} if options is None else options)
    folder=(project/source).parent
    geometry=audit(board,r)
    try:
        pins=sheets.check(folder,model)
    except (TypeError,ValueError,KeyError) as exc:
        pins=dict(status='UNVERIFIED',reason=str(exc))
    checks=dict(design=model['baseline'],pins=pins,geometry=geometry,netlist=_pins(project,model),
                erc=dict(status='UNVERIFIED'),drc=dict(status='UNVERIFIED'),simulation=simulate(simulation),
                parameters=dict(status='FAIL' if any(v['status']=='fail' for v in model['constraints'])
                                else 'UNVERIFIED' if not model['constraints'] or any(v['status']!='pass'
                                for v in model['constraints']) else 'PASS',items=model['constraints']))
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
    states={c['status'] for c in checks.values()}
    status=next((s for s in ('FAIL','BLOCKED','UNVERIFIED') if s in states),'PASS')
    return dict(schema='reda.engineering.check.v1',source=source,snapshot=snapshot,status=status,
                checks=checks,evidence=model['evidence'],authorized=False)
