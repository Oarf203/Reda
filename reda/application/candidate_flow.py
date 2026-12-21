"""Desktop-only CABA sessions. Proposals, declared claims and approvals are distinct."""
from copy import deepcopy
from pathlib import Path
from re import search
from time import perf_counter
from uuid import uuid4

from reda.caba import ledger, proposals, receipts
from reda.core import security
from reda.core.digest import encode, fingerprint
from reda.hardware_ir.service import execute
from . import candidate_tools as tools


def _check_input(request):
    if not isinstance(request,dict) or request.get('mode')!='propose':
        raise ValueError('需要完整的 propose 请求')
    if len(encode(request).encode()) > 512*1024:
        raise ValueError('会话输入超过 512 KiB')
    # Simulations of user-declared evidence remain available in read-only mode.
    body = proposals.expand({k:v for k,v in request.items() if k!='mode'})
    data = body.get('decision')
    if not isinstance(data,dict) or not isinstance(data.get('claims'),list):
        raise ValueError('请提供候选判据 decision.claims')
    if data.get('evidence') or data.get('withdrawn') or data.get('state'):
        raise ValueError('自填证据或运行状态只能预览，请用本机回执开始会话')
    if len(data['claims'])>64:
        raise ValueError('每次会话最多 64 个判据，请分批复核')
    stack = [request]
    while stack:
        obj = stack.pop()
        if isinstance(obj,dict):
            for key,value in obj.items():
                if key.casefold().replace('-','_') in {
                        'api_key','apikey','password','secret','access_token','authorization',
                        'auth_token','private_key','approval','authorized','messages','prompt'}:
                    raise ValueError('请移除密钥、对话或授权字段')
                stack.append(value)
        elif isinstance(obj,list):
            stack.extend(obj)
        elif isinstance(obj,str) and search(r'(?i)(?:\bsk-[a-z0-9_-]{16,}|\bbearer\s+\S+|[a-z]:[\\/]|^\\\\)',obj):
            raise ValueError('请勿在会话中传入密钥或本机绝对路径')
    return body


def _current(project, body):
    snap = body['decision']['snapshot']
    for key in ('board','schematic','copper','parts'):
        args = body.get('inputs',{}).get(key)
        if key in ('copper','parts') and args is not None and 'source' not in args:
            continue
        if args is not None:
            src = args['source']
            if (not isinstance(src,str) or not src.startswith(('engineering/','candidates/'))
                    or not src.lower().endswith('.eprj3') or '..' in src.split('/') or '\\' in src
                    or args['snapshot']!=snap):
                raise ValueError('需要同版已导入工程的相对路径')
            security.safe_path(project,src)
            if execute(project,'inspect_hardware',dict(source=src))['snapshot']!=snap:
                raise ValueError('工程快照变化，候选与旧审批已失效，请重新预览')
    return snap


def _preview(project, view, *, include_done=False):
    body = deepcopy(view['payload'])
    prior = body.pop('_calibration',[])
    data = body['decision']
    logs = view['receipts']
    evidence = []
    for row in logs:
        contract = row['contract']
        action = dict(type=row['tool'],params=contract['params'])
        current = proposals.build(dict(actions=[action],claim_ids=contract['claim_ids']))
        if contract != current or row.get('applied'):
            continue
        if 'raw' in row and fingerprint(row['raw'])!=row['raw_digest']:
            continue
        evidence.extend(row.get('evidence',[]))
    data['evidence'] = evidence
    stagnant = 0
    for r in reversed(logs):
        if r.get('evidence'):
            break
        stagnant += 1
    data['state'] = dict(spent=view['spent'],attempts=len(logs),stagnant=stagnant,
                         elapsed_s=sum(r.get('elapsed_s',0) for r in logs))
    completed = {r['proposal_id'] for r in logs}
    if include_done and logs:
        completed.discard(logs[-1]['proposal_id'])
    preview = proposals.evaluate(body, history=ledger.history(project)+prior, completed=completed)
    preview['reference_trials'] = len(prior)
    return preview


def _prior(project, name, request):
    """One-time permission to transfer bounded method statistics, not design data."""
    from reda.engine import recycle
    project = Path(project).resolve()
    if (not isinstance(name,str) or not name or name in ('.','..') or name!=Path(name).name
            or any(c in name for c in '/\\:') or name.endswith((' ','.'))):
        raise ValueError('需指定同一工作区内的其他项目名')
    source = project.parent/name
    if (source==project or source.resolve()!=source or source.parent!=project.parent
            or not (source/'.pipeline/P0.json').is_file() or recycle.hidden(source)):
        raise ValueError('参考项目不可用')
    allowed = {p['key'] for p in proposals.evaluate(request)['proposals']}
    rows = []
    with security.guard(source,'project','share','VW 方法统计 → '+project.name,
                        dict(target=project.name,request=fingerprint(request))):
        for row in ledger.history(source):
            # No model, source identifiers, raw observations, proposals or project names
            # are copied. An external negative can inform yield but cannot veto a design.
            key = row.get('key')
            if (key not in allowed or row.get('outcome') not in ('supported','refuted','unknown')
                    or not isinstance(row.get('cost'),dict)):
                continue
            value = row['cost'].get('compute')
            if type(value) not in (float,int) or not 0<=value<=1e12:
                continue
            rows.append(dict(key=key,proposal_id=fingerprint([row.get('proposal_id'),row.get('snapshot')]),
                             snapshot='external:'+fingerprint(row.get('snapshot')),
                             context_digest='external:'+fingerprint(row.get('context_digest')),
                             outcome=row['outcome'],cost=dict(compute=value)))
    return rows[-128:]


def _response(project, view):
    preview = _preview(project,view)
    result = {k:v for k,v in view.items() if k!='payload'}
    logs = result['receipts']
    if view['pending']:
        result['status'] = 'reconciliation_required'
    elif view['status']=='running':
        if logs and logs[-1].get('applied'):
            result['status'] = 'applied'
        elif logs and logs[-1].get('board_plan',{}).get('can_apply'):
            check = _preview(project,view,include_done=True)['plan']
            if check['stop'] or logs[-1]['proposal_id'] not in check['ranked']:
                result['status'] = check['stop'] or 'stale'
            else:
                result['status'] = 'awaiting_approval'
        elif not preview['plan']['selected']:
            result['status'] = ('completed' if preview['plan']['stop']=='satisfied'
                                else 'pending_evidence')
    if result['status'] not in ('running','completed','pending_evidence'):
        preview['plan'].update(selected=None, stop=result['status'])
    result.update(preview=preview,authorized=False,production='BLOCKED')
    # Keep the audit log on disk; do not transmit a growing history to the webview.
    if len(encode(result).encode()) > 2*1024*1024:
        result.update(receipts=logs[-1:],receipt_count=len(logs),truncated=True)
    return result


def _select(preview, ident=None):
    key = ident or preview['plan']['selected']
    for item in preview['proposals']:
        if key==item['id']:
            return item
    raise ValueError('没有可执行的候选：'+str(preview['plan']['stop']))


def _feedback(raw):
    keys = ('status','scope','unknown','questions','queries','fields','draft_fields',
            'candidates','conflicts','failures','missing','gaps','tradeoffs','issues',
            'alternatives','combinations','plans','order','frontier','stop','id','groups',
            'recommendations','ranking','selected','rejected','warnings','cost',
            'local_review','part_repair','grouping','scenarios','readability','choices',
            'expanded','pruned','baseline','result','ports','rows','labels')
    info = {}
    for key in keys:
        if key not in raw:
            continue
        val = raw[key]
        if isinstance(val,list):
            val = val[:8]
        if len(encode(val).encode())<8192:
            info[key] = val
        elif key in ('local_review','part_repair','grouping') and isinstance(val,dict):
            info[key] = {field:val[field] for field in
                         ('status','scope','gaps','missing','readability','cost','finding_count')
                         if field in val}
            info[key].update(truncated=True,digest=fingerprint(raw[key]))
        else:
            info[key] = dict(truncated=True,digest=fingerprint(raw[key]))
    return info


def _receipt(view, item, execution_id, raw, *, plan=None, applied=False, elapsed=0):
    action = item['actions'][0]['type']
    contract = item['contract']
    assessment = receipts.assess(action,raw,contract)
    digest = fingerprint(raw)
    rid = fingerprint([view['run_id'],execution_id,digest])
    data = view['payload']['decision']
    mapped = []
    if not applied:
        for claim in data['claims']:
            ev = receipts.evidence(claim,view['snapshot'],data.get('context'),assessment,rid)
            if ev:
                mapped.append(ev)
    out = dict(receipt_id=rid,proposal_id=item['id'],execution_id=execution_id,
               tool=action,contract=contract,raw_digest=digest,
               status=raw.get('status','PENDING_EVIDENCE'),elapsed_s=elapsed,
               snapshot=view['snapshot'],applied=applied,feedback=_feedback(raw),
               message=assessment['summary'],evidence=mapped,
               passed=assessment['passed'],missing=assessment['missing'],
               failures=assessment['failures'],outcome=assessment['outcome'])
    if raw.get('status') in ('MISSING_CONTEXT','TOOL_ERROR'):
        out['message']=raw.get('message','请补充工具输入：'+item['input_kind'])
    if plan is not None:
        out['board_plan'] = plan
        out['status'] = 'PLANNED' if plan['can_apply'] else 'BLOCKED'
    if applied:
        out.update({k:raw[k] for k in ('source','snapshot','recovery','invalidated','native_drc',
                                      'plan','write_status') if k in raw})
        out.update(changes=(raw.get('compare') or {}).get('changes',{}),
                   status='REJECTED' if assessment['failures'] else 'PENDING_EVIDENCE')
    # Bounded raw tool results let future audits re-check how a verdict was mapped.
    if len(encode(raw).encode())<=96*1024:
        out['raw'] = raw
    else:
        out['raw_truncated']=True
    # Calibrate only claims matched by the independent verifier, not an arbitrary tool PASS.
    out['history'] = dict(key=item['key'],snapshot=view['snapshot'],
        proposal_id=item['id'],context_digest=item['context_digest'],
        outcome=assessment['outcome'] if mapped else 'unknown',cost=dict(item['cost']))
    return out


def _settle(project, view, receipt, cost):
    receipt['history']['cost'] = receipt['actual_cost'] = cost
    return ledger.finish(project,view['run_id'],receipt['execution_id'],receipt,cost)


def _step(project, view):
    last = view['receipts'][-1] if view['receipts'] else {}
    if last.get('applied') or last.get('board_plan',{}).get('can_apply'):
        raise ValueError('请先核对已生成的计划或副本')
    if len(view['receipts'])>=64:
        raise ValueError('本轮已到执行上限，请拆分任务')
    item = _select(_preview(project,view))
    ident = fingerprint([view['run_id'],item['id'],'check'])
    security.checkpoint()
    ledger.begin(project,view['run_id'],ident,item['id'],item['cost'])
    start = perf_counter()
    try:
        raw,plan = tools.run(project,item,view['payload'].get('inputs',{}))
        security.checkpoint()
    except (ValueError,TypeError,AttributeError,KeyError,ImportError,ArithmeticError,OSError) as error:
        # No trusted evidence was produced. Record the failed attempt, not a refutation.
        raw = dict(status='TOOL_ERROR',message='检查未完成：'+type(error).__name__)
        plan = None
    receipt = _receipt(view,item,ident,raw,plan=plan,elapsed=perf_counter()-start)
    cost = dict(item['cost'])
    if plan:
        cost['compute'] = raw.get('spent',cost['compute'])
    elif item['input_kind']=='study' and 'samples' in raw:
        cost['compute'] = len(raw['samples'])
    elif raw.get('status')=='MISSING_CONTEXT':
        cost['compute'] = 0
    return _settle(project,view,receipt,cost)


def _bound(project, view, plan_id):
    if not view['receipts']:
        raise ValueError('需先生成候选规划')
    last = view['receipts'][-1]
    plan = last.get('board_plan',{})
    if not plan.get('can_apply') or plan['id']!=plan_id:
        raise ValueError('没有匹配的可应用计划')
    preview = _preview(project,view,include_done=True)
    item = _select(preview,last['proposal_id'])
    if item['actions'][0]['type'] not in proposals.PCB:
        raise ValueError('目标不是 PCB 候选')
    args = tools.compile_board(item['actions'][0],view['payload']['inputs']['board'])
    expected = dict(id=plan_id,**args,summary=plan['summary'],can_apply=True,
                    contract_digest=fingerprint(item['contract']),proposal_id=item['id'],
                    context_digest=item['context_digest'],cost=item['cost'])
    if plan != dict(expected,binding=fingerprint(expected)):
        raise ValueError('候选计划、快照、契约或参数变化，请重新规划')
    return item,plan,preview['plan']


def _after(project,view,item,plan,ident,raw,start):
    try:
        raw['compare'] = tools.compare(project,plan,raw)
    except (OSError,ValueError,ImportError):
        raw['compare'] = None
    result = _receipt(view,item,ident,raw,applied=True,elapsed=perf_counter()-start)
    cost = dict(item['cost'])
    cost['compute'] = raw['spent']
    return _settle(project,view,result,cost)


def _apply(project,view,plan_id):
    if view['status']!='running' or view['pending']:
        raise ValueError('请先继续会话或核对中断结果')
    item,plan,check = _bound(project,view,plan_id)
    if check['stop'] or item['id'] not in check['ranked']:
        raise ValueError('计划已失效或可用预算不足，不能发起副本审批')
    run_id = view['run_id']
    binding = fingerprint([run_id,plan['binding'],view['snapshot'],view['receipts'][-1]['receipt_id']])
    epoch,_ = security.control()
    security.approve_copy_once(project,'project','VW '+run_id+' · '+plan_id,binding,epoch)
    ident = 'copy:'+binding
    ledger.begin(project,run_id,ident,item['id'],item['cost'])
    start = perf_counter()
    security.ensure(epoch)
    # Only the guarded hardware API may publish, and only into a candidate copy.
    args = {k:plan[k] for k in ('source','snapshot','options')}
    raw = execute(project,'pcb_apply',dict(args,plan_id=plan_id))
    return _after(project,view,item,plan,ident,raw,start)


def _reconcile(project,view):
    """Do not retry an uncertain write. Recover only an exact existing edit."""
    from reda.references.catalog import Index
    pending = view['pending']
    ident = pending['execution_id']
    if not ident.startswith('copy:'):
        raise ValueError('只读检查中断，成本待核对；不得自动重试，请重新预览')
    plan_id = view['receipts'][-1]['board_plan']['id']
    start = perf_counter()
    item,plan,_ = _bound(project,view,plan_id)
    report, expected = tools.board_plan(project,item,view['payload']['inputs'])
    if expected != plan:
        raise ValueError('无法复现中断时的计划，需人工对账')
    key = fingerprint([plan['source'],plan['snapshot'],report['steps']])
    raw = Index(project).get('edit',key,{})
    if not raw or raw['snapshot']!=execute(project,'inspect_hardware',dict(source=raw['source']))['snapshot']:
        raise ValueError('无法确认同版副本，保留待对账状态，禁止重发')
    raw.update(write_status=raw['status'],plan=plan_id,quality=report['result'],spent=report['spent'],
               status=report['result']['status'],native_drc='UNVERIFIED')
    return _after(project,view,item,plan,ident,raw,start)


def _handle(project, args, *, apply=False):
    if not isinstance(args,dict) or len(encode(args).encode())>512*1024:
        raise ValueError('需要 512 KiB 内的会话参数')
    op = 'apply' if apply else args.get('op')
    if not apply and op=='apply':
        raise ValueError('副本必须使用独立的单次审批入口')
    if op=='recent' and set(args)=={'op'}:
        return dict(runs=ledger.recent(project))
    if op=='start' and {'op','request'}<=set(args)<={'op','request','calibrate_from'}:
        body = _check_input(args['request'])
        proposals.evaluate(body)
        snap = _current(project,body)
        if 'calibrate_from' in args:
            body['_calibration'] = _prior(project,args['calibrate_from'],body)
        view = ledger.start(project,uuid4().hex,snap,body,body['decision'].get('budget',{}))
        return _response(project,view)
    fields = {'run_id','plan_id'} if apply else {'op','run_id'}
    if set(args)!=fields or op not in ('apply','get','pause','resume','step'):
        raise ValueError('未知的候选会话命令或多余字段')
    run_id = args['run_id']
    view = ledger.get(project,run_id)
    if op=='get':
        try:
            _current(project,view['payload'])
        except (OSError,ValueError):
            view = dict(view,status='stale')
    elif op=='pause':
        view = ledger.pause(project,run_id)
    elif op!='get':
        _current(project,view['payload'])
        if op=='resume':
            if view['pending']:
                view = _reconcile(project,view)
            view = ledger.resume(project,run_id,view['snapshot'])
        elif op=='step':
            view = _step(project,view)
        else:
            view = _apply(project,view,args['plan_id'])
    return _response(project,view)


def handle(project, args, *, apply=False):
    try:
        return _handle(project, args, apply=apply)
    except (KeyError,TypeError,AttributeError,IndexError,ArithmeticError,RecursionError) as exc:
        raise ValueError('候选会话或工具输入格式无效，请核对当前快照与参数') from exc
