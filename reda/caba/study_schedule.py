"""Y-14. Offline search budgets and replay of the frozen R10 JSON model."""
import hmac
import secrets

from reda.core import security
from reda.core.digest import encode, sha
from reda.core.jsonio import parse_json
from . import adaptive, boundaries


# Canonical JSON fingerprint of the system.json pinned by scripts/acceptance/x_acceptance.py.
R10 = 'de225cab51c0860931976b78768d976e26fe5c670f1409a41b7ec719491eedb7'
_KEY = secrets.token_bytes(32)


class Schedule:
    """Only this process can issue a valid prefix of the deterministic sweep."""

    def __init__(self, options, snapshot, count, resume, batch_limit=None):
        if type(options) is not dict:
            raise ValueError('调度选项应为 JSON 对象')
        # The dispatcher has already normalized absent focus to None.
        self.options = adaptive.parse({k: v for k, v in options.items()
                                       if k != 'focus' or v is not None}, 'study')
        self.snapshot = snapshot
        self.goal = self.options['goal']
        self.policy = self.options['policy']
        self.early = self.goal == 'blocker' and self.policy == 'adaptive'
        self.previous = []
        if resume is not None:
            if (type(resume) is not dict or resume.keys() != {'values', 'tag'}
                    or type(resume['values']) is not list or len(resume['values']) >= count
                    or not all(type(v) in (int, float) and -1e20 < v < 1e20 for v in resume['values'])
                    or type(resume['tag']) is not str or not resume['tag'].isascii()
                    or not hmac.compare_digest(self._tag(resume['values']), resume['tag'])):
                raise ValueError('恢复点已过期、被修改或与本次模型和目标不匹配')
            self.previous = [float(v) for v in resume['values']]
        steps = self.options['budget'].get('steps', count)
        self.end = min(count, len(self.previous) + min(steps, batch_limit or count))

    def _tag(self, values):
        # A JSON round trip through the desktop may serialize 1.0 as 1.
        raw = encode([self.snapshot, self.goal, self.policy, [float(v) if v else 0.0 for v in values]]).encode()
        return hmac.digest(_KEY, raw, 'sha256').hex()

    def finish(self, result, limit, order, *, archive=False):
        samples = result['samples']
        checked = len(samples)
        steps = checked - len(self.previous)
        remaining = len(result['unknown'])
        witness = next((s for s in samples if s['value'] > limit), None)
        stats = dict(steps=steps, reused=len(self.previous), checked=checked, full=len(order),
                     remaining=remaining, failures=len(result['failures']), complete=not remaining,
                     rows_read=steps if archive else 0, exact=0 if archive else steps)
        method = 'archive' if archive else 'counterexample' if self.early else 'sweep'
        schedule = dict(goal=self.goal, policy=self.policy, reason=result['stop'], method=method,
                        stats=stats, resume=None)
        if self.early and not archive:
            stats.update(corners=min(4, checked), centre=int(checked > 4), sweep=max(0, checked-5))
            schedule['escalation'] = ('no_corner_witness' if checked > 4 else
                                      'exact_witness' if witness else 'no_interior_checked')
        if self.policy == 'shadow' and self.goal == 'blocker':
            # Infer the proposed prefix only from points already checked by the full run.
            observed = {s['index'] if archive else tuple(s['point']): s['value'] for s in samples}
            shadow = dict(would_run=self.end, would_skip=0, reason='no_confirmed_shortcut')
            for i, key in enumerate(order):
                if key not in observed:
                    break
                if observed[key] > limit:
                    shadow.update(would_run=i+1, would_skip=self.end-i-1, reason='counterexample')
                    break
            schedule['shadow'] = shadow
        if result['stop'] == 'budget_exhausted':
            values = [s['value'] for s in samples]
            schedule['resume'] = dict(values=values, tag=self._tag(values))
        result.update(snapshot=self.snapshot, scheduling=schedule,
                      failure_count=None if remaining else len(result['failures']),
                      counterexample=None if not witness else dict(
                          witness, snapshot=self.snapshot, limit=limit,
                          source='R10/system.json#grid/'+str(witness['index']) if archive else 'formula'))
        return adaptive.receipt(result, self.options)


def replay(archive, options, resume):
    """Accept parsed JSON only. The pinned digest fixes units, row order and assumptions."""
    if type(archive) is not dict:
        raise ValueError('请传入 R10 system.json 对象，不接受路径')
    raw = encode(archive).encode()
    if len(raw) > 512*1024 or sha(raw) != R10:
        raise ValueError('R10 归档内容与冻结版本不符')
    data = parse_json(raw)
    rows = data['grid']
    plan = Schedule(options, R10, len(rows), resume)
    limit = .45
    samples, failures = [], []
    for index in range(plan.end):
        row = rows[index]
        if index < len(plan.previous):
            value = plan.previous[index]
        else:
            security.checkpoint()
            value = row['duty_leg']
        point = {k: row[k] for k in ('vin', 'load_w', 'bulk_uf', 'drop_v', 'mode')}
        samples.append(dict(index=index, point=point, value=value, unit='ratio'))
        if value > limit:
            failures.append(index)
            if plan.early:
                break
    remaining = list(range(len(samples), len(rows)))
    stop = ('complete' if not remaining else 'counterexample' if failures and plan.early
            else 'budget_exhausted')
    sense = dict(status='unknown', verdict='unknown', reason='not_run', counterexample=None)
    if len(samples) > len(plan.previous):
        bound, = [r['bound_v'] for r in data['sense_envelope'] if r['gain_plus_minus'] == .001]
        sense = boundaries.propagate(dict(kind='enclosure', interval=[0, bound], allowed=[0, .440]))
        sense.update(unit='V', gain_plus_minus=.001, snapshot=R10, source='R10/system.json#sense_envelope')
    result = dict(status='COUNTEREXAMPLE' if failures else 'UNVERIFIED' if remaining else 'GRID_SUPPORTED',
                  samples=samples, failures=failures, unknown=remaining, stop=stop, sense_envelope=sense,
                  cost=dict(rows_read=len(samples)-len(plan.previous), exact=0, full=len(rows)),
                  scope='仅回放 R10 归档每管占空比，不重跑仿真。采样包络单列，未验证实物。',
                  hardware=data['hardware'], release=data['release'])
    return plan.finish(result, limit, range(len(rows)), archive=True)
