"""X-24: offline replay, scoped to archive snapshots and the R10 analytical model."""
import argparse
import json
from statistics import median
from time import perf_counter_ns

from reda import caba
from reda.core.digest import fingerprint, sha
from scripts.acceptance.vw_acceptance import PROJECTS, build_cases


def _require(ok, message):
    if not ok:
        raise ValueError(message)


def build_requests(projects=PROJECTS):
    archive = build_cases(projects)
    r3 = archive['r3']['decision']
    supply = r3['claims'][0]['condition']
    original = dict(mode='knowledge', snapshot=r3['snapshot'],
                    checks=[dict(id='supply',rule=33,subject='U2.8 / BAT',unit='V',
                                 kind='operating_range',allowed=supply['recommended_v'],
                                 source=r3['evidence'][0]['source'],
                                 measurement=dict(interval=supply['actual_v'],unit='V',
                                                  snapshot=r3['snapshot'],source='R3 BOM + ENET + topology'))],
                    experience=dict(blocks={'power':['U2']}))
    board = archive['route06']['decision']
    root = projects/'INV48-CN/R10'
    native = json.loads((root/'route-06/native.json').read_bytes())
    _require(native['pcb_sha256']==board['context']['pcb_sha256'] and
             native['drc']['state']=='passed' and native['drc']['totalCount']==0,'原生 DRC 基线不符')
    raw = (root/'system.json').read_bytes()
    _require(sha(raw)=='11013b08a738452a3e127db93c323cee7afa6d15b5b552fb6f1647e4cbf8ff6b' and
             sha((root/'system.py').read_bytes())=='5caa48557f67b6cad2d1308ceac7b407128cc16f90fbaec6167b17e6fa534c2a',
             'R10 稳态模型或工况已变化，请复核回放范围')
    system = json.loads(raw)
    grid = system['grid']
    failed = [row for row in grid if row['duty_leg']>0.45]
    _require(len(grid)==180 and len(failed)==15 and system['release']=='BLOCKED',
             'R10 工况或阻断条件与回放不符')
    worst = max(failed,key=lambda r:r['duty_leg'])
    envelope, = [r for r in system['sense_envelope'] if r['gain_plus_minus']==0.001]
    version = fingerprint([board['snapshot'], sha(raw)])

    def check(name, subject, unit, limit, interval, locator):
        return dict(id=name,rule=56,subject=subject,unit=unit,allowed=[0,limit],
                    source='R10/system.py 预研假设',
                    measurement=dict(snapshot=version,unit=unit,interval=interval,
                                     source='R10/system.json '+locator))

    inverter = dict(mode='knowledge',snapshot=version,review=[12,37,55],
                    checks=[check('duty','每管占空比','ratio',0.45,[worst['duty_leg']]*2,
                                  'grid/'+str(grid.index(worst))),
                            check('sense','采样增益偏差包络','V',0.440,[0,envelope['bound_v']],
                                  'sense_envelope ±0.10%')],
                    experience=dict(blocks={'isolation':['J3'],'thermal':['board']}))
    return {'r3':original,'route06':inverter}


def replay(repeat=5):
    if type(repeat) is not int or not 1<=repeat<=100:
        raise ValueError('重复次数应为 1–100')
    requests = build_requests()
    report = {}
    for key, request in requests.items():
        samples = []
        for i in range(repeat+1):
            start = perf_counter_ns()
            result = caba.evaluate(request)
            samples.append(perf_counter_ns()-start)
            facts = {r['id']:r['status'] for r in result['findings']}
            _require(result['status']=='BLOCKED' and not result['authorized']
                     and result['production']=='BLOCKED','预审错误放行')
            if i==0:
                base = fingerprint(result['findings'])
            _require(fingerprint(result['findings'])==base,'复核结果发生变化')
            if key=='r3':
                _require(facts['check.supply']=='refuted','U2 供电反例丢失')
            else:
                _require(facts['check.duty']=='refuted' and facts['check.sense']=='unknown'
                         and all(facts['review.'+str(k)]=='unknown' for k in (12,37,55)),
                         '硬反例、测量包络或待验项边界错误')
        report[key] = dict(findings=facts, selected=result['selected'],snapshot=result['snapshot'],
                           first_ns=samples[0],warm_median_ns=median(samples[1:]),production=result['production'])
    return dict(ok=True,cases=report,scope='归档回放；非整板验证，耗时不含建输入和核对文件。')


if __name__=='__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--repeat',type=int,default=5)
    parser.add_argument('--cases',action='store_true')
    args = parser.parse_args()
    print(json.dumps(build_requests() if args.cases else replay(args.repeat),ensure_ascii=False,indent=2))
