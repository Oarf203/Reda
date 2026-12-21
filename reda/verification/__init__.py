"""Recheck an applied H-05 operation against current review material and both designs."""
import json
from pathlib import Path
import re

# Candidate previews import verification.candidate_contracts. Delay the H-05
# executor, storage and project readers until an actual recheck needs them.
from reda.core.digest import fingerprint, sha


def _record(project,operation):
    from reda.core import security
    from reda.ops.edit_journal import applied
    from reda.skills.registry import require
    require(isinstance(operation,str) and re.fullmatch('[a-f0-9]{32}',operation),'需要 H5 操作编号')
    require((project/'.pipeline').resolve()==project/'.pipeline','项目状态目录不能是链接')
    actor,detail = applied(project,operation)
    require(security.used_copy(project,actor,detail['approval'],detail['request']),'缺少本项目本次操作的已用审批记录')
    return actor,detail


def _bind(project,folder,result):
    from reda import skills
    from reda.references.catalog import Index
    from reda.skills.registry import require
    require(result.get('schema')=='reda.skills.v1' and result.get('status')=='pending_verification'
            and result.get('authorized') is False,'仅接受已执行且待复验的 H5 回执')
    actor,detail = _record(project,result['operation_id'])
    preview,params = skills.preview_proposal(project,folder,actor)
    receipt = result['receipt']
    require(preview['request']==detail['request']==result['request'] and
            preview['review_sha256']==result['review_sha256'] and
            receipt['before']==detail['before']==params['snapshot'] and
            params['source']==detail['manifest'] and detail['skills']==[s['op'] for s in params['steps']],
            '工程、审查材料或预览与执行记录不一致')
    require(receipt['source']==detail['candidate'] and receipt['snapshot']==detail['after'] and
            receipt['recovery']==detail['recovery'] and receipt['status']=='PASS' and receipt['authorized'] is False,
            '回执与候选副本记录不一致')
    source = Path(params['source'])
    candidate = Path(receipt['source'])
    require(len(candidate.parts)==4 and candidate.parts[0]=='candidates' and
            re.fullmatch('[0-9a-f]{32}',candidate.parts[1]) and candidate.parts[2:]==source.parts[1:],
            '候选路径无效')
    request = fingerprint([params['source'],params['snapshot'],params['steps']])
    stored = Index(project).get('edit',request)
    require(fingerprint(stored)==fingerprint({k:v for k,v in receipt.items() if k!='replayed'}) and
            receipt.get('replayed',True) is True,'副本回执与本地登记不一致')
    ids = sorted({k for item in preview['execution']['operations'] for k in item['verify']})
    require(result['verify']==ids,'复验项与 H4 不一致')
    return preview,params


def _compare(project,params,receipt):
    from reda.hardware_ir import service
    from reda.skills.registry import require
    actual = service.execute(project,'compare_design',dict(source=params['source'],candidate=receipt['source']))
    require(actual['before']==params['snapshot'] and actual['after']==receipt['snapshot'] and
            fingerprint(actual['delta'])==fingerprint(receipt['delta']),'工程或候选副本已变化，旧回执失效')


def _pins(project,model):
    from reda.checks import netlist
    from reda.core.jsonio import _unique_object
    from reda.hardware_ir import checked
    from reda.skills.registry import require
    if not model['enet']:
        return dict(status='UNVERIFIED',reason='缺少独立导出网表')
    path = (project/model['source']).parent/model['enet']
    checked(project,path.relative_to(project).as_posix())
    data = path.read_bytes()
    require(sha(data)==model['files'][model['enet']],'网表版本已变化')
    intent = {ref+'.'+number:net for ref,c in model['components'].items() for number,net in c['pins'].items()}
    require(len(intent)==sum(len(c['pins']) for c in model['components'].values()),'引脚编号不唯一')
    document = json.loads(data,object_pairs_hook=_unique_object)
    comparison = netlist.compare(document,intent)
    conflicts = []
    for item in document['components'].values():
        props = item['props']
        ref = props['Designator']
        part = model['components'].get(ref,{})
        for field,key in (('Manufacturer Part','mpn'),('Value','value')):
            value = props.get(field)
            if isinstance(value,str) and value.strip() and part.get(key) and value.strip()!=part[key]:
                conflicts.append(dict(ref=ref,field=field,pcb=part[key],enet=value.strip()))
    return dict(status=comparison['status'].upper(),material_conflicts=conflicts,pcb_pins=comparison['expected_pins'],
                enet_pins=comparison['actual_pins'],enet_sha256=sha(data),
                differences=[dict(pin=d['pin'],pcb=d['expected'],enet=d['actual']) for d in comparison['differences']])


def _drc(project,path,model):
    from reda.checks import drc
    from reda.core.jsonio import load_json
    from reda.hardware_ir import checked
    from reda.skills.registry import require
    if not path:
        return dict(status='UNVERIFIED',reason='无本版 PCB DRC 报告')
    file = checked(project,str(path))
    require(file.stat().st_size<=16*1024**2,'DRC 报告过大')
    digest = sha(file.read_bytes())
    data = load_json(file)
    require(data['snapshot']==model['snapshot'] and data['pcb_sha256']==model['files'][model['pcb']],
            'DRC 报告与候选快照或 PCB 摘要不符')
    result = drc.check(file)
    require(sha(file.read_bytes())==digest,'复验期间 DRC 报告已变化')
    return dict(status=result['status'].upper(),count=result['totalCount'],sha256=digest,
                violations=result['violations'],scope='仅核对所附报告，未执行 DRC 或核验来源')


def _simulate(model,criterion,request):
    """Run the fixed 555 template with values from this candidate. A measured period is model evidence only."""
    from reda import acceptance, simulation
    from reda.skills.registry import require
    keys = {'model','vcc','tolerance'}
    require(isinstance(request,dict) and {'model','vcc'}<=set(request)<=keys,'仿真请求只接受 model、vcc、tolerance')
    branches = [b for b in model['branches'] if b['kind']=='timer_rc' and 'period_s' in b.get('nominal',{})]
    caps = [r for r in (branches[0]['refs'] if len(branches)==1 else [])
            if model['components'].get(r,{}).get('kind')=='capacitor']
    if len(branches)!=1 or len(caps)!=1:
        return dict(status='UNVERIFIED',reason='需要且仅有一个已取得全部标称值的 555 定时分支')
    nominal = branches[0]['nominal']
    try:
        run = simulation.sweep(request['model'],nominal['ra_ohm'],nominal['rb_ohm'],branches[0]['inputs_si'][caps[0]],
                               request['vcc'],request.get('tolerance') or {})
    except (simulation.SimulationError,OSError) as exc:
        return dict(status='UNVERIFIED',reason=str(exc))
    measured = run['nominal']
    row = dict(status='UNVERIFIED',reason=run['reason'],model=measured['model'],netlist_sha256=measured['netlist_sha256'],
               ideal_s=measured['ideal_s'],tolerance=run['tolerance'],assumption=run['assumption'],note=measured['note'],
               period_s=measured.get('period_s'),swing_v=measured.get('swing_v'),range_s=run['range_s'],vcc=request['vcc'])
    if run['status']=='MEASURED':
        values = {'nominal':row['period_s'],**dict(zip(('low','high'),run['range_s'] or ()))}
        row['comparison'] = {k:acceptance.compare(criterion,v,'s') for k,v in values.items()} if criterion else {}
        if criterion and row['comparison']['nominal']=='outside' and criterion['priority']=='required':
            row['status'] = 'FAIL'
        elif row['comparison'] and all(v=='within' for v in row['comparison'].values()):
            row['status'] = 'PASS'
        else:
            row['reason'] = '周期未与可比较的验收范围逐项相符，需人工判读'
    return row


def _criteria(criteria,model,selected,simulated=None):
    from reda import acceptance
    rows = []
    for c in criteria['criteria']:
        row = dict(id=c['id'],label=c['label'],target=c['target'],priority=c['priority'],
                   affected=c['id'] in selected,required=c['evidence_required'],status='UNVERIFIED')
        if c['field']=='period_s':
            values = [b['nominal']['period_s'] for b in model['branches'] if b['kind']=='timer_rc'
                      and 'period_s' in b.get('nominal',{})]
            if len(values)==1:
                row.update(nominal_s=values[0],comparison=acceptance.compare(c,values[0],'s'))
                if row['comparison']=='outside' and c['priority']=='required':
                    row['status']='FAIL'
            if simulated and simulated.get('period_s') is not None:
                row.update(simulated_s=simulated['period_s'],simulated_range_s=simulated['range_s'],
                           simulated_status=simulated['status'])
                if simulated['status']=='FAIL':
                    row['status']='FAIL'
        if c['field']=='breathing' and c['target']['value'] is True:
            row['ramp_detected'] = any(b['kind']=='ramp_led' for b in model['branches'])
        rows.append(row)
    return rows


def verify(project,folder,result,*,drc_file=None,check_format=False,propose=False,simulate=None):
    from reda import skills
    from reda.core import security
    from reda.hardware_ir import checked, read_scope, service
    from reda.skills.registry import require
    project = Path(project).resolve(strict=True)
    active = security.ACTIVE.get()
    if active and Path(active[0]).resolve()!=project:
        raise security.AccessDenied('禁止跨项目复验')
    actor = active[1] if active else 'project'
    with read_scope(),security.session(project,actor),security.guard(project,actor,'analysis','H6 候选复验'):
        preview,params = _bind(project,folder,result)
        receipt = result['receipt']
        _compare(project,params,receipt)
        docs = skills.read_proposal(project,folder)
        require(fingerprint(docs[-1])==preview['review_sha256'] and
                fingerprint(docs[3])==docs[-1]['changes_sha256'],'审查材料已变化')
        target = dict(source=receipt['source'],snapshot=receipt['snapshot'])
        model = service.execute(project,'inspect_hardware',dict(source=target['source']))
        design = service.execute(project,'verify_design',target)
        require(design['status'] in ('PASS','FAIL','UNVERIFIED') and
                design['snapshot']==model['snapshot']==target['snapshot'],'复验时工程版本已变化')
        checks = dict(design=model['baseline'],pins=_pins(project,model),drc=_drc(project,drc_file,model),
                      format=dict(status='UNVERIFIED',reason='未执行嘉立创格式校验'),
                      erc=dict(status='UNVERIFIED',reason='原理图结构检查不等于 ERC'))
        if model['enet'] and any(f['key']==model['enet'] for f in receipt['delta']['files']):
            pins = checks['pins']
            pins.update(provenance='derived',reason='本次修改同步更新了 ENET，需独立重新导出网表')
            if pins['status']=='PASS':
                pins['status']='UNVERIFIED'
        require(all(fingerprint(design[k])==fingerprint(model['baseline'][k]) for k in model['baseline']),
                '工程基线复验结果不一致')
        material = {c['ref']+' PCB 与 ENET 物料不一致' for c in checks['pins'].get('material_conflicts',[])}
        if material:
            errors = sorted(set(model['baseline']['failures']) | material)
            checks['design'] = dict(model['baseline'],status='FAIL',failures=errors)
        if check_format:
            checks['format'] = service.execute(project,'verify_format',target)
            require(checks['format']['snapshot']==model['snapshot'] and checks['format']['status'] in ('PASS','FAIL'),
                    '格式检查未返回本版有效结果')
        if simulate is not None:
            period = next((c for c in docs[1]['criteria'] if c['field']=='period_s'),None)
            checks['simulation'] = _simulate(model,period,simulate)
        criteria = _criteria(docs[1],model,result['verify'],checks.get('simulation'))
        failures = [k for k,v in checks.items() if v['status']=='FAIL']
        failures.extend(c['id'] for c in criteria if c['status']=='FAIL')
        report = dict(schema='reda.verification.v1',status='FAIL' if failures else 'UNVERIFIED',
                      authorized=False,operation_id=result['operation_id'],request=result['request'],
                      review_sha256=preview['review_sha256'],receipt_sha256=fingerprint(result),
                      candidate=target,checks=checks,failures=failures,criteria=criteria,
                      invalidated=receipt['invalidated'],constraints=design['constraints'],repair=None)
        if propose:
            from .repair import propose_sync
            report['repair'] = propose_sync(project,docs,report,model,params)
        _compare(project,params,receipt)
        require(fingerprint(skills.read_proposal(project,folder))==fingerprint(docs) and
                fingerprint(skills.check_proposal(project,folder)[0])==preview['review_sha256'],'复验期间材料已变化')
        _record(project,result['operation_id'])
        if drc_file:
            require(sha(checked(project,str(drc_file)).read_bytes())==checks['drc']['sha256'],'DRC 报告已变化')
        security.checkpoint()
        return report


def recheck(project,folder,result,previous_folder,previous,*,drc_file=None,check_format=False,simulate=None):
    """Bind the two approved operations by regenerating the exact H4 repair review."""
    from .repair import outcome
    from reda.skills.registry import require
    before = verify(project,previous_folder,previous,propose=True)
    after = verify(project,folder,result,drc_file=drc_file,check_format=check_format,simulate=simulate)
    receipt = result['receipt']
    require(receipt['before']==previous['receipt']['before'] and
            receipt['recovery']==previous['receipt']['recovery'],'修复基线或恢复点不一致')
    baseline = dict(snapshot=receipt['before'],recovery=receipt['recovery'])
    after['repair'] = outcome(before,after,baseline)
    return after
