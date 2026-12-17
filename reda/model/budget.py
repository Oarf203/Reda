"""Per-turn attempt, usage and monetary limits shared by nested task calls."""


class RunBudget:
    def __init__(self, profile):
        self.profile = profile
        self.limit = int(profile.get('max_tools') or 12)
        self.attempts = 0
        self.tokens = 0
        self.token_limit = int(profile.get('max_tokens_total') or 0)
        self.spent = 0.0
        self.ceiling = profile.get('max_cost', 0)
        self.priced = {'input_price', 'output_price'} <= profile.keys()
        self.measured = True

    @property
    def remaining(self):
        return self.limit - self.attempts

    def account(self, result):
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

    def stop_reason(self):
        if self.ceiling and (not self.priced or self.spent >= self.ceiling):
            return '已达到费用预算。' if self.priced else '未上报计费用量，已停止。'
        if self.token_limit and (not self.measured or self.tokens >= self.token_limit):
            return '未上报完整用量，已停止。' if not self.measured else '已达到 Token 预算。'
