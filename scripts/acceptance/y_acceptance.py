"""Y-16. Offline archive replay via the same guarded JSON dispatcher as the UI."""
import json

from reda import caba
from reda.checks.topology import from_netlist
from reda.core.digest import sha
from reda.references.service import design_inputs
from scripts.acceptance.vw_acceptance import PROJECTS
from scripts.acceptance.x_acceptance import build_requests


def require(condition, message):
    if not condition:
        raise ValueError(message)


def _review(request, goal, policy):
    result = caba.evaluate(dict(request, adaptive=dict(goal=goal, policy=policy,
                                                      budget=dict(money=0, external_calls=0))))
    plan = result['scheduling']
    require(result['authorized'] is False and not plan['external_calls'] and not plan['money'],
            '离线回放不允许外部调用、费用或授权')
    return result


def preflight(key, request):
    baseline = caba.evaluate(request)
    views = {}
    for policy, goal in [('full','blocker'), ('shadow','blocker'),
                         ('adaptive','blocker'), ('adaptive','acceptance')]:
        name = policy + '.' + goal
        result = _review(request, goal, policy)
        plan = result['scheduling']
        facts = {r['id']:r['status'] for r in result['findings']}
        require(result['status'] == result['production'] == 'BLOCKED', key+' 错误放行')
        require(result['snapshot'] == baseline['snapshot'], key+' 快照不一致')
        if name != 'adaptive.blocker':
            require(not plan['pending'] and result['findings'] == baseline['findings'],
                    key+' 未恢复全量义务')
        else:
            require(plan['pending'] == ['domain.experience'], '非必要领域的延期必须列入明细')
        require(result['selected'] == baseline['selected'], '首要反例发生变化')
        if key == 'r3':
            require(facts['check.supply'] == 'refuted', 'U2.8/BAT 反例丢失')
        else:
            require(facts['check.duty'] == 'refuted' and facts['check.sense'] == 'unknown'
                    and all(facts['review.'+str(n)] == 'unknown' for n in [12,37,55]),
                    'R10 反例、包络或人工待验项发生变化')
        views[name] = dict(steps=plan['actual_cost']['steps'], pending=plan['pending'],
                           shadow_missed=plan['shadow_missed'], selected=result['selected'])
    return dict(snapshot=baseline['snapshot'], findings=facts, status=baseline['status'], views=views)


def _rail(snapshot):
    raw = (PROJECTS/'BREATH-555-R3/checks/actual.json').read_bytes()
    profile = json.loads((PROJECTS/'BREATH-555-R3/checks/offline/r3.topology.json').read_bytes())
    board = dict(from_netlist(json.loads(raw), profile).describe(), file='actual.json', sha256=sha(raw))
    inputs, = design_inputs(dict(boards=[board]))
    result = _review(dict(mode='knowledge', snapshot=snapshot,
                          design=dict(inputs['design'],text='电池供电')), 'blocker','adaptive')
    rows = [r for r in result['findings'] if r.get('rail') and 'U2' in r['subjects']]
    require(len(rows)==1 and not rows[0].get('question') and rows[0]['status']=='refuted'
            and rows[0]['rail']['actual_v']==[3,4.2]
            and rows[0]['manual']['recommended_v']==[5,15], 'R3 真实网表供电复核失败')
    return dict(source=sha(raw), rail=rows[0]['rail'], manual=rows[0]['manual'])


def _study():
    request = dict(mode='study', archive=json.loads((PROJECTS/'INV48-CN/R10/system.json').read_bytes()))
    counts = {}
    for goal, policy in [('blocker','shadow'), ('blocker','adaptive'), ('acceptance','adaptive')]:
        result = _review(request, goal, policy)
        steps = result['cost']['rows_read']
        complete = policy=='shadow' or goal=='acceptance'
        require(steps==(180 if complete else 4) and result['failure_count']==(15 if complete else None)
                and result['counterexample']['index']==3 and not result['cost']['exact']
                and result['sense_envelope']['verdict']=='unknown' and result['release']=='BLOCKED',
                '归档遍历不完整或错误宣称计数/实测')
        counts[policy+'.'+goal] = dict(rows=steps, failure_count=result['failure_count'],
                                      first_index=3, remaining=len(result['unknown']))
    return counts


def replay():
    cases = {k:preflight(k, request) for k, request in build_requests().items()}
    return dict(ok=True, cases=cases, supply=_rail(cases['r3']['snapshot']), study=_study(),
                scope='只读核对冻结工况和归档网表，不重跑仿真、原生 DRC 或实物验收。')


if __name__ == '__main__':
    print(json.dumps(replay(), ensure_ascii=False, indent=2))
