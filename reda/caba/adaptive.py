"""Y-01/03. Only JSON policy, never a caller-provided result or authority."""
from reda.core.arguments import reject_if, require
from .decision import number

MODES = ('knowledge', 'strategy', 'copper', 'assembly', 'study')
GOALS = ('blocker', 'feasible', 'compare', 'acceptance')
POLICIES = ('full', 'shadow', 'adaptive')
PAGE = 12


def parse(raw, mode):
    require(mode in MODES, '该模式不支持 adaptive 调度')
    if type(raw) is not dict or raw.keys() - {'goal', 'policy', 'budget', 'offset', 'focus'}:
        raise ValueError('adaptive 只接受目标、策略、预算、预审焦点与分页')
    goal = raw.get('goal', 'compare')
    policy = raw.get('policy', 'full')
    reject_if(goal not in GOALS or policy not in POLICIES, '无效的调度目标或执行策略')
    budget = raw.get('budget', {})
    if type(budget) is not dict or budget.keys() - {'steps', 'external_calls', 'money'}:
        raise ValueError('执行预算只接受 steps、external_calls、money')
    for key, value in budget.items():
        number(value)
        reject_if(key != 'money' and type(value) is not int, '搜索步数和外部调用次数须为非负整数')
    offset = raw.get('offset', 0)
    reject_if(type(offset) is not int or not 0 <= offset <= 10000 or offset % PAGE, '分页偏移应为 12 的非负整数倍')
    focus = raw.get('focus')
    reject_if('focus' in raw and focus not in ('design', 'power', 'production', 'experience'), '请选择有效预审领域')
    reject_if(mode != 'knowledge' and (focus or offset), '仅工程预审支持分领域查询和分页')
    reject_if(goal == 'acceptance' and focus, '完整验收不能限定单一领域')
    return dict(goal=goal, policy=policy, budget=dict(budget), offset=offset, focus=focus)


def receipt(result, options):
    """Report actual offline use. Neither limits nor local success grant access."""
    require(isinstance(result.get('scheduling'), dict), '分析未返回调度明细，不能确认执行范围，请改用全量对照。')
    schedule = result['scheduling']
    schedule.update(limits=options['budget'], external_calls=0, money=0)
    result['authorized'] = False
    return result
