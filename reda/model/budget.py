"""Per-turn attempt, usage and monetary limits shared by nested task calls."""
import re
import time


_EMPTY = re.compile(r'(?:工具(?:调用)?(?:的)?(?:次数|限额|额度|预算|配额|上限)?|调用(?:次数|额度))'
                    r'[^，,。！？；\n]{0,14}?(?:用完|用光|耗尽|已满|达到上限|(?:为|剩余)\s*0(?!\d))'
                    r'|(?:已达(?:到)?|没有(?:剩余)?)(?:本轮)?工具调用(?:次数)?(?:上限|额度)'
                    r'|(?:exhausted|out of) (?:my )?tool (?:calls|budget)',re.I)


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
        return max(0,self.limit - self.attempts)

    def false_limit(self, answer):
        if not self.remaining:
            return False
        for clause in re.split(r'[。！？；\n，,]',answer.replace('*','')):
            if (_EMPTY.search(clause) and not re.search(
                    r'假如|如果|假设|若|一旦|是否|(?:没[有]?|未|不会|并非)(?:被|全部|完全)?(?:用|耗|达)|吗|么$',clause)):
                return True
        return False

    def report(self, result, steps):
        """Budget slots include retries and reused decisions. Unstarted approvals were refunded."""
        reason = result.get('reason')
        mismatch = not reason and self.false_limit(result['answer'])
        if not (steps or mismatch or 'protocol_recovery' in result or reason in ('budget_limit','protocol_mismatch')):
            return
        result['tool_budget'] = dict(limit=self.limit,used=self.attempts,remaining=self.remaining)
        if mismatch:
            sentences = re.split(r'(?<=[。！？；\n])',result['answer'])
            result['answer'] = ''.join(s for s in sentences if not self.false_limit(s)
                                       and not re.search('说.{0,10}继续|回复.{0,6}继续',s)).strip()
        if mismatch or reason=='protocol_mismatch':
            balance = f'本轮工具额度已计入 {self.attempts}/{self.limit} 次，剩余 {self.remaining} 次。'
            if not any(s['status'] in ('proposed','completed') and
                       s['tool'] in ('publish_record','request_change') for s in steps):
                balance += '未收到本轮共享记录的新增或提案回执。'
            result['answer'] = (result['answer']+'\n'+balance).strip()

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
            return f'本轮已计入 {self.attempts} 次工具调用，剩余 {self.remaining} 次。额度不足，本批未执行。'
