"""Per-turn attempt, usage and monetary limits shared by nested task calls."""
import time


class RunBudget:
    _counters = ('attempts', 'tokens', 'spent', 'priced', 'measured')

    def __init__(self, profile, frame=None, *, clock=None):
        self.clock = clock or time.monotonic
        seconds = int(profile.get('max_seconds') or 300)
        self.deadline = self.clock() + min(seconds, (frame or {}).get('seconds_left', seconds))
        self.profile = profile
        self.limit = int(profile.get('max_tools') or 12)
        self.attempts = 0
        self.tokens = 0
        self.token_limit = int(profile.get('max_tokens_total') or 0)
        self.spent = 0.0
        self.ceiling = profile.get('max_cost', 0)
        self.priced = {'input_price', 'output_price'} <= profile.keys()
        self.measured = True
        if frame:
            for key in self._counters:
                setattr(self, key, frame['budget'][key])

    def checkpoint(self):
        return dict(budget={k:getattr(self,k) for k in self._counters},
                    seconds_left=max(0,self.deadline-self.clock()))

    def consume(self, *, reserved=0):
        if self.remaining <= reserved:
            raise ValueError('工具额度不足')
        self.attempts += 1

    def refund_unstarted(self):
        if not self.attempts:
            raise ValueError('无可退回的工具额度')
        self.attempts -= 1

    @property
    def remaining(self):
        return self.limit - self.attempts

    def account(self, result):
        if result.get('usage_gap'):
            self.measured = self.priced = False
        usage = result.get('usage') or {}
        cost = usage.get('total')
        if cost is None and usage.get('prompt') is not None and usage.get('completion') is not None:
            cost = usage['prompt'] + usage['completion']
        self.tokens += cost or 0
        self.measured = self.measured and cost is not None
        if usage.get('prompt') is None or usage.get('completion') is None:
            self.priced = False
        if self.priced:
            self.spent += (usage['prompt']*self.profile['input_price'] + usage['completion']*self.profile['output_price']) / 1_000_000
        if usage:
            result['usage'] = dict(usage,run_tokens=self.tokens if self.measured else None,estimated_cost=self.spent if self.priced else None)

    def stop_reason(self, proposed=0):
        if self.clock() >= self.deadline:
            return '已达到运行时间上限。'
        if self.ceiling and (not self.priced or self.spent >= self.ceiling):
            return '已达到费用预算。' if self.priced else '未上报计费用量，已停止。'
        if self.token_limit and (not self.measured or self.tokens >= self.token_limit):
            return '未上报完整用量，已停止。' if not self.measured else '已达到 Token 预算。'
        from . import team_budget
        shared = team_budget.stop_reason()
        if shared:
            return shared
        if proposed > self.remaining:
            return '本轮工具调用额度不足，整批未执行。'
