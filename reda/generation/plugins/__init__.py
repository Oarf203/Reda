"""Pure, one-goal/one-action generators. Selection and quotas belong to the host."""
import re

from .plans import BUILDERS


_IDENTIFIER = re.compile(r'[\w+\-][\w.+\-]{0,127}')
_OPTIONAL = {'ref', 'net', 'choice', 'constraint_ref'}
_PLACEMENT = {'target', 'reference', 'constraint_ref'}


def _identifier(value):
    return (type(value) is str and _IDENTIFIER.fullmatch(value)
            and '..' not in value and not value.endswith('.'))


def _parameters(kind, params):
    # Keep direct calls as restrictive as the host without importing its catalog.
    if type(params) is not dict:
        raise ValueError('invalid_params')
    if kind == 'place_near':
        if params.keys() != _PLACEMENT:
            raise ValueError('invalid_placement')
    elif not params.keys() <= _OPTIONAL:
        raise ValueError('invalid_params')
    if not all(_identifier(value) for value in params.values()):
        raise ValueError('invalid_identifier')
    return params.copy()


class _Scope:
    """Only expose decision context to builders, never executable tool inputs."""

    def __init__(self, params, cards, available):
        self.params = params
        self.available = available
        self.refuted = any(c['verdict'] == 'refuted' for c in cards)
        self.conflict = any(c['verdict'] == 'conflict' for c in cards)
        self.hard_failure = any(c['verdict'] == 'refuted' and c.get('hard', True) for c in cards)
        self.blocked = any(c.get('blocked_by') for c in cards)
        self.criteria = ' '.join(str(c.get('claim', {}).get('criterion', ''))[:256]
                                 for c in cards).lower()
        targets = [c.get('claim', {}).get('target') for c in cards]
        self.subject = params.get('ref') or params.get('net')
        if not self.subject and _identifier(targets[0]) and all(t == targets[0] for t in targets):
            self.subject = targets[0]
        self.subject = self.subject or '目标对象'


def _proposal(kind, req, goal, available):
    if (type(goal) is not dict or not {'params', 'claim_ids'} <= goal.keys()
            or goal.get('kind', kind) != kind or type(goal.get('via_llm', False)) is not bool
            or goal.keys() - {'kind', 'params', 'claim_ids', 'via_llm'}):
        raise ValueError('invalid_goal')
    params = _parameters(kind, goal['params'])
    ids = goal['claim_ids']
    if (type(ids) is not list or not ids or any(type(key) is not str for key in ids)
            or len(set(ids)) != len(ids) or not set(ids) <= req['cards'].keys()):
        raise ValueError('invalid_claim_ids')
    scope = _Scope(params, [req['cards'][key] for key in ids], available)
    plan = BUILDERS[kind](scope)
    assumptions = [plan.premise]
    effects = [plan.effect]
    checks = list(plan.checks)
    risk, compute = plan.risk, plan.compute
    if plan.mode and plan.mode not in available:
        assumptions.append(f'缺少 {plan.mode} 输入，需先补齐同版数据。')
        checks.append('input_scope')
    if scope.blocked:
        assumptions.append('依赖判据尚未满足，先复核上游根因。')
        checks.append('upstream_claims')
    if scope.conflict:
        assumptions.append('相反证据并存，按原始来源、版本和适用工况逐条核对。')
        checks.append('reconcile_sources')
        compute += 1
        if risk == 'low':
            risk = 'medium'
    if scope.refuted:
        assumptions.append('保留原反例，仅在相同判据和工况下复验候选。')
        checks.append('replay_counterexample')
        if scope.hard_failure:
            risk = 'high'
    if 'choice' in params:
        effects.append(f'单独比较候选 {params["choice"]} 与当前基线的差异。')
    if 'net' in params and 'ref' in params:
        assumptions.append(f'需核实指定位号与网络 {params["net"]} 的连接关系。')
        checks.append('pin_net_binding')
    return dict(
        plugin=kind, intent='repair' if plan.repair else 'verify',
        claim_ids=ids.copy(), actions=[dict(type=kind, params=params)],
        hypothesis=plan.hypothesis, assumptions=assumptions, expected_effects=effects,
        constraints_ref=[params['constraint_ref']] if 'constraint_ref' in params else [],
        suggested_checks=checks, risk=risk, cost=dict(compute=compute),
        rollback_policy='retain_baseline' if plan.repair else 'discard_preview',
        provenance=dict(plugin=kind, version='1', via_llm=goal.get('via_llm', False)),
    )


def generate(kind, req, goals):
    """Describe each selected goal, preserving order, duplicates and parameters."""
    if kind not in BUILDERS:
        raise ValueError('unknown_kind')
    available = frozenset(req.get('available', ()))
    return [_proposal(kind, req, goal, available) for goal in goals]
