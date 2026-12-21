"""V/W: pure, bounded candidate preview. A proposal is never an execution grant."""
from copy import deepcopy

from reda.core.digest import fingerprint
from reda.generation.orchestrator import generate
from reda.verification.candidate_contracts import build
from . import decision, planner, receipts, study

# Each input is a typed, host-owned tool payload. No plugin sees these objects.
INPUT = {
    'ask_requirement': 'wish', 'derive_constraints': 'wish', 'search_reference': 'wish',
    'select_topology': 'synthesis', 'inspect_part_fit': 'parts',
    'plan_schematic': 'schematic', 'choose_process': 'strategy',
    'place_near': 'board', 'plan_route': 'board', 'inspect_local_copper': 'copper',
    'check_assembly': 'assembly', 'run_study': 'study',
    'repair_claim': 'repair', 'combine_candidates': 'combination',
}
PCB = ('place_near', 'plan_route')


def expand(params):
    """Build a draft from a T input, not a T verdict. Never copy a claimed PASS."""
    if not isinstance(params,dict):
        raise ValueError('提案需要 JSON 对象')
    if 'task' not in params:
        return params
    if set(params)!={'task'} or not isinstance(params['task'],dict):
        raise ValueError('任务草稿不能混入其他提案参数')
    args = dict(params['task'])
    name = args.pop('mode',None)
    tasks = {'wish':'需求和参考','parts':'完整料号与供电','strategy':'工艺与可布线性',
             'assembly':'机械装配','copper':'铜连通与回流','study':'离散扫参'}
    if name not in tasks or 'example' in args:
        raise ValueError('请选择可复核的 T 工具输入')
    snap = args.get('snapshot') if name in ('parts','copper') else None
    claim = dict(id='check',target=name,criterion=tasks[name],condition='当前输入')
    if name=='study':
        if 'archive' in args or 'resume' in args:
            raise ValueError('归档读取或恢复回执不能作为新实验输入，请重新提供原始模型。')
        if isinstance(args.get('adaptive'),dict):
            # A scheduled preview is not evidence. Start a new, bounded
            # experiment and bind the actual model (not a resume token).
            from .adaptive import parse
            opts=parse(args.pop('adaptive'),'study')
            if 'fit' in args:
                args['adaptive']=args.pop('fit')
            steps=opts['budget'].get('steps')
            if steps is not None:
                count=len(args['x'])*len(args['y'])
                limit=args.get('budget',count)
                if not steps or type(limit) is not int or not 1<=limit<=count:
                    raise ValueError('发起新实验须有可用精算预算')
                args['budget']=min(steps,limit)
            params={'choice':'first_counterexample'} if (opts['goal']=='blocker'
                    and opts['policy']=='adaptive') else {}
            return dict(decision=dict(snapshot=fingerprint(args),claims=[receipts.study_claim(args)]),
                        inputs=dict(study=args),goals=[dict(kind='run_study',claim_ids=['grid'],params=params)])
        claim = receipts.study_claim(args)
    return dict(decision=dict(snapshot=snap or fingerprint(args),claims=[claim]),
                inputs={name:args})


def example():
    source = study.example()
    return dict(decision=dict(snapshot=fingerprint(source), claims=[receipts.study_claim(source)],
        budget=dict(limits=dict(compute=200), attempts=4)),
        goals=[dict(kind='run_study', claim_ids=['grid'], params={})],
        inputs=dict(study=source))


def _auto(review, inputs):
    # Without a declaration do not guess which of several tools tests a claim.
    # Board changes always need an explicit target; no global reroute fallback.
    names = [k for k, v in INPUT.items() if v in inputs and k not in (*PCB,'combine_candidates')]
    checkers = {'study_grid_within_limit':'run_study',
                'part_supply_within_recommended':'inspect_part_fit',
                'copper_pad_connectivity':'inspect_local_copper'}
    for key, card in review['cards'].items():
        if card['blocked_by'] or card['verdict']=='supported':
            continue
        kind = checkers.get(card['claim']['criterion'])
        if kind:
            option = dict(choice='first_counterexample') if kind=='run_study' else {}
            yield dict(kind=kind,claim_ids=[key],params=option)
            if card['verdict']=='refuted':
                yield dict(kind='repair_claim',claim_ids=[key],params={})
            continue
        if not names:
            yield dict(kind='repair_claim' if card['verdict']=='refuted' else 'ask_requirement',
                       claim_ids=[key], params={})
        for kind in names:
            yield dict(kind=kind, claim_ids=[key], params={})


def _reserve(kind, inputs, proposal):
    # Local plugins are not cost authorities. Price grid and board plans by the
    # maximum number of samples / search units; settle from tool receipts.
    args = inputs.get(INPUT[kind], {})
    cost = dict(proposal['cost'])
    if kind == 'run_study':
        units = args.get('budget', len(args.get('x', []))*len(args.get('y', [])))
    elif kind in PCB:
        units = args.get('options', {}).get('budget', 20000)
    elif kind == 'select_topology':
        units = args.get('budget', 24)
    else:
        units = 1
    cost['compute'] = max(cost['compute'], decision.number(units))
    return cost


def evaluate(params, *, history=(), completed=()):
    params = expand(params)
    if not isinstance(params, dict) or set(params)-{'decision','goals','inputs','llm','limits'}:
        raise ValueError('提案仅接受 decision、goals、inputs、llm、limits')
    data = params['decision']
    inputs = params.get('inputs', {})
    if (not isinstance(data, dict) or not isinstance(inputs, dict)
            or set(inputs)-set(INPUT.values()) or any(not isinstance(v,dict) for v in inputs.values())):
        raise ValueError('候选请求或工具输入类型无效')
    if data.get('actions'):
        raise ValueError('请通过 goals 声明语义动作，不接受自定执行权限')
    review = decision.evaluate(data)
    snap = review['snapshot']
    for source in ('board','schematic'):
        if source in inputs and inputs[source].get('snapshot') != snap:
            raise ValueError('目标工程和判据不属于同一快照')
    context = fingerprint([data.get('context'),data['claims'],inputs])
    goals = params.get('goals')
    if goals is None:
        goals = list(_auto(review, inputs))[:256]
    generated = generate(dict(snapshot=snap, context_digest=context,
        cards=review['cards'], goals=goals, available=sorted(inputs),
        limits=params.get('limits',{}), llm=params.get('llm',[])),exclude_ids=completed)
    proposals, rejected = [], list(generated['rejected'])
    for raw in generated['proposals']:
        item = deepcopy(raw)
        action, = item['actions']
        kind = action['type']
        contract = build(item)
        if not contract.get('required'):
            raise ValueError('没有独立强制检查的候选不能进入规划')
        # Even a PCB design action here is only a request for a read-only plan.
        item.update(contract=contract,access='read',context_digest=context,
                    key=fingerprint([kind, item['plugin'], contract.get('version')]),
                    cost=_reserve(kind,inputs,item),input_kind=INPUT[kind],
                    needs_input=INPUT[kind] not in inputs)
        proposals.append(item)
    review['context_digest'] = context
    plan = planner.plan(review, proposals, budget=data.get('budget',{}),
                        state=data.get('state',{}), history=list(history))
    return dict(snapshot=snap, context_digest=context, review=review, plan=plan,
                status='PROPOSED' if plan.get('selected') else 'PENDING_EVIDENCE',
                proposals=proposals, rejected=rejected, stats=generated['stats'],
                baseline=dict(action='keep_baseline',cost={},changes=[]),
                authorized=False,production='BLOCKED')
