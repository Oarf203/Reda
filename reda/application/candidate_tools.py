"""V/W host adapters. Only registered, non-writing checks and previews live here."""
from copy import deepcopy

from reda.caba import evaluate
from reda.caba.proposals import PCB
from reda.core.digest import fingerprint
from reda.hardware_ir.service import execute


def compile_board(action, raw):
    """Resolve semantic intent against explicit desktop engineering constraints."""
    if set(raw) - {'source','snapshot','options'} or not {'source','snapshot'} <= raw.keys():
        raise ValueError('板级输入需要来源和快照')
    options = deepcopy(raw.get('options', {}))
    if not isinstance(options,dict) or not isinstance(options.get('strategy',{}),dict):
        raise ValueError('无效规划参数')
    if not 1 <= options.get('budget',20000) <= 200000:
        raise ValueError('单轮规划预算应为 1–200000')
    params = action['params']
    strategy = options.setdefault('strategy', {})
    if strategy.get('restore') or strategy.get('rollback') or options.get('mechanical'):
        raise ValueError('请将恢复或机械变更作为独立方案')
    if action['type']=='place_near':
        target, anchor = params['target'], params['reference']
        if target==anchor or options.get('reroute') or options.get('movable', [target])!=[target]:
            raise ValueError('邻近规划只允许移动一个明确目标且不能拆网')
        # Do not invent a bypass check, distance or hardware role for the caller.
        rules = [row for row in options.get('electrical',[])
                 if row.get('kind')=='bypass' and set(row.get('refs',[]))=={target,anchor}
                 and row.get('source') and row.get('max_mil')]
        if len(rules)!=1:
            raise ValueError('需要唯一、带来源和距离上限的已声明邻近规则')
        options['movable'] = [target]
        if target in options.get('fixed',[]):
            raise ValueError('目标器件已固定')
    elif action['type']=='plan_route':
        net = params.get('net')
        if not net or options.get('movable') or options.get('reroute') not in (None,[],[net]):
            raise ValueError('请仅指定单个目标网，不得同时移动器件')
        if options.get('route') not in (None,[],[net]):
            raise ValueError('请求网络与布线范围不一致')
        options['route'] = [net]
    else:
        raise ValueError('不能编译为板级操作')
    return dict(source=raw['source'],snapshot=raw['snapshot'],options=options)


def board_plan(project, item, inputs):
    action = item['actions'][0]
    args = compile_board(action,inputs['board'])
    report = execute(project,'pcb_plan',args)
    if any(report.get(k)!=args[k] for k in ('source','snapshot')):
        raise ValueError('规划回执的工程来源或快照不匹配')
    steps = report.get('steps',[])
    moved = sorted(set(s['ref'] for s in steps if s['op']=='place_components'))
    nets = sorted(set(s['net'] for s in steps if 'net' in s))
    allowed = {'place_components','remove_routes','route_pcb','add_via'}
    params = action['params']
    if any(s['op'] not in allowed for s in steps):
        raise ValueError('规划结果含未注册操作')
    if action['type']=='place_near':
        if moved and moved!=[params['target']]:
            raise ValueError('规划移动了未指定器件')
        # Only connections belonging to the moving part are within scope.
        related = {p['net'] for p in report['geometry']['pads'] if p['ref']==params['target']}
        if set(nets)-related or any(s['op']=='remove_routes' for s in steps):
            raise ValueError('规划影响了未授权网络，请缩小布线范围')
        in_scope = bool(moved)
    else:
        if moved or set(nets)-{params['net']}:
            raise ValueError('规划越过指定网络')
        in_scope = bool(nets)
    summary = dict(moved=moved,nets=nets,operations=len(steps),
                   removals=sum(s['op']=='remove_routes' for s in steps),
                   blockers=report.get('blockers',[]),status=report['status'],
                   before=report['baseline'].get('status'),after=report['result'].get('status'),
                   native_drc=report['native_drc'])
    can_apply = bool(in_scope and report.get('selected') and steps and not summary['blockers']
                     and report['result'].get('status')=='PASS'
                     and report['status'] not in ('BLOCKED','TOOL_ERROR','BUDGET_EXHAUSTED'))
    # A plan ID binds the tool's exact operations. The host binding additionally
    # includes the candidate, checker policy, budget, context and the displayed diff.
    plan = dict(id=report['id'],**args,summary=summary,can_apply=can_apply,
                contract_digest=fingerprint(item['contract']),proposal_id=item['id'],
                context_digest=item['context_digest'],cost=item['cost'])
    plan['binding'] = fingerprint(plan)
    return report,plan


def compare(project, plan, receipt):
    other = {k:receipt[k] for k in ('source','snapshot')}
    return execute(project,'pcb_compare',
                   {k:plan[k] for k in ('source','snapshot','options')} | dict(other=other))


def run(project, item, inputs):
    """Return (raw tool result, optional immutable preview). Never dispatch by user command name."""
    kind = item['actions'][0]['type']
    name = item['input_kind']
    if name not in inputs:
        return dict(status='MISSING_CONTEXT',missing=[name]),None
    args = inputs[name]
    if kind in PCB:
        return board_plan(project,item,inputs)
    if name=='study' and item['actions'][0]['params'].get('choice')=='first_counterexample':
        from reda.caba import study
        return dict(study.evaluate(args,find_violation=True),mode='study'),None
    if name in ('wish','parts','strategy','copper','assembly','study'):
        if 'mode' in args or 'example' in args:
            raise ValueError('工具数据不能覆盖模式或使用演示回执')
        if name=='wish' and kind!='search_reference':
            args = dict(args,local=False)
        raw = evaluate(dict(args,mode=name),project=project)
        if name=='copper' and 'scheduling' not in raw:
            from reda.pcb.local_copper import assist
            raw['local_review'] = assist(args,raw,project=project)
        elif name=='parts':
            from reda.hardware_ir.part_repair import review
            raw['part_repair'] = review(args,raw,project=project)
        return raw,None
    if name=='schematic' and 'groups' not in args:
        from reda.generation.schematic import build
        if set(args)-{'source','snapshot','grouping'}:
            raise ValueError('原理图自动分组仅接受来源、快照和 grouping')
        source = args['source']
        ir = execute(project,'inspect_hardware',dict(source=source))
        if ir['snapshot']!=args['snapshot']:
            raise ValueError('原理图已变化')
        semantic = build(ir,args.get('grouping'))
        if semantic['status']=='BLOCKED':
            return semantic,None
        report = execute(project,'schematic_plan',dict(source=source,
                         snapshot=ir['snapshot'],groups=semantic['groups']))
        return dict(report,grouping=semantic),None
    if name in ('schematic','synthesis'):
        tool = 'schematic_plan' if name=='schematic' else 'synthesis_plan'
        return execute(project,tool,args),None
    if name=='combination':
        from reda.generation.composition import compose
        return compose(**args),None
    if name=='repair':
        # Constraints for a repair, not arbitrary executor instructions.
        from reda.checks.study import compare as screen
        return screen(args),None
    raise ValueError('没有已登记的只读适配器')
