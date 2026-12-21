"""Per-call scheduling for the two read-only PCB reviewers."""


class StepLimit(Exception):
    """A bounded review has work left, not an invalid board."""


class Schedule:
    def __init__(self, options):
        if not isinstance(options, dict) or not isinstance(options.get('budget', {}), dict):
            raise ValueError('调度参数和预算必须为对象')
        self.goal = options.get('goal', 'compare')
        self.policy = options.get('policy', 'full')
        budget = options.get('budget', {})
        self.limit = budget.get('steps')
        if (self.goal not in ('blocker', 'feasible', 'compare', 'acceptance')
                or self.policy not in ('full', 'shadow', 'adaptive')
                or ('steps' in budget and (type(self.limit) is not int or self.limit < 0))):
            raise ValueError('审查目标、策略或步数预算无效')
        self.used = 0
        self.deferred = []

    def spend(self, count):
        if self.limit is not None and self.used + count > self.limit:
            raise StepLimit
        self.used += count

    def report(self, reason, *, capacity=None, **stats):
        limit = self.limit
        if capacity is not None:
            limit = capacity if limit is None else min(limit, capacity)
        return dict(goal=self.goal, policy=self.policy, reason=reason, deferred=self.deferred,
                    stats=dict(steps=self.used, step_limit=limit, external_calls=0, **stats))
