"""Offline replay of checked-in project evidence. Never writes a sample or calls a model."""
from pathlib import Path
import json
from tempfile import TemporaryDirectory

from reda.checks import drc, netlist
from reda.core.digest import sha
from reda.core.paths import linked
from reda.core.jsonio import store
from reda.hardware_ir import read as read_ir
from reda.hardware_ir.service import system_check
from reda.pipeline import stages
from reda.pipeline.progress import report

ROOT = Path(__file__).resolve().parents[1]


def exercise_pipeline(actual, intent, good, bad):
    """Replay only the two file checks. Do not synthesize reviews or sign-offs."""
    with TemporaryDirectory() as tmp:
        project = Path(tmp)/'R3'
        stages.init(project,skip=[k for k in stages.IDS if k not in ('P4','P8')])
        store(project/'schematic.net',actual)
        store(project/'intent.json',intent)
        store(project/'pcb-drc.json',good)
        logical = stages.run(project,'P4')
        electrical = stages.run(project,'P8')
        baseline = report(project)
        store(project/'pcb-drc.json',bad)
        changed = report(project)
        failed = stages.run(project,'P8')
        return {
            'pipeline.checked':logical['status']==electrical['status']=='passed',
            'pipeline.stale':changed['revision']!=baseline['revision'] and
                             changed['stages'][8]['evidence']=='stale',
            'pipeline.recheck':failed['status']=='failed' and failed['evidence'].get('totalCount')==1,
            'pipeline.not_released':all(v['sample']=='UNVERIFIED' and v['production']=='BLOCKED'
                                        and not v['authorized'] for v in (baseline,changed)),
        }


def exercise_interfaces(board, system, reviews):
    """A synthetic two-switch interface fixture, not a converter simulation."""
    from copy import deepcopy
    with TemporaryDirectory() as tmp:
        project = Path(tmp).resolve()
        source,candidate = 'board.enet.json','change.enet.json'
        store(project/source,board)
        snapshot = read_ir(project,source)['snapshot']
        original = system_check(project,source,snapshot,system)

        def compare(modified, dependencies=None):
            store(project/candidate,modified)
            revision = read_ir(project,candidate)['snapshot']
            return system_check(project,source,snapshot,system,candidate,revision,dependencies)

        missing = deepcopy(board)
        del missing['components']['U1']
        absent = compare(missing)
        wrong = deepcopy(system)
        wrong['links']['SENSE']['voltage'] = [0,5]
        exceeded = system_check(project,source,snapshot,wrong)
        changed = deepcopy(board)
        changed['components']['Q1']['props']['Manufacturer Part'] = 'FIXTURE_SWAP'
        replaced = compare(changed,reviews)
        return {
            'ports.trace': original['status']=='PASS' and original['links']['SENSE']['driver']['pin']=='U4.1',
            'ports.missing_aux': absent['status']=='FAIL' and
                                 any('辅助供电' in s for s in absent['after']['failures']),
            'ports.overvoltage': exceeded['status']=='FAIL' and
                                 any('U2.2' in s for s in exceeded['failures']),
            'ports.swap': replaced['status']=='UNVERIFIED' and
                          set(replaced['impact']['recheck'])=={'驱动','损耗','封装'} and
                          replaced['impact']['unchanged']==['采样'],
        }


def replay(root=ROOT):
    files, checks = {}, {}
    root = root.resolve()

    def read(relative):
        path = root/relative
        if path.resolve()!=path or linked(path) or not path.is_file():
            raise ValueError('无效样例路径 '+relative)
        content = path.read_bytes()
        files[relative] = sha(content)
        return content

    def document(relative):
        from reda.core.jsonio import parse_json
        return parse_json(read(relative).decode('utf-8-sig'))

    def check(name, ok):
        checks[name] = bool(ok)

    base = 'projects/BREATH-555-R3/checks/'
    actual = document(base+'actual.json')
    intent = document(base+'intent.json')
    result = netlist.compare(actual,intent)
    check('R3.netlist',result['status']=='pass' and result['actual_pins']==104)
    changed = dict(intent)
    changed['U3.1'] = 'DRIVE'
    negative = netlist.compare(actual,changed)
    check('R3.wrong_pin',[item['pin'] for item in negative['differences']]==['U3.1'])
    rule = document(base+'pcb.js.json')['drc']
    check('R3.drc',drc.inspect_report(rule)['status']=='pass')
    example = document('examples/breath555/pcb-drc-fail.json')
    check('R3.spacing',drc.inspect_report(example)['status']=='fail')
    checks.update(exercise_pipeline(actual,intent,rule,example))
    check('R3.unmeasured',document(base+'review.json')['measured'] is False)

    ports = 'examples/buck-boost-ports/'
    checks.update(exercise_interfaces(*(document(ports+name+'.json') for name in
                                      ('board.enet','system','reviews'))))

    folder = 'projects/INV48-CN/R10/'
    receipts = document(folder+'receipts.json')
    summary = receipts['summary']
    system = document(folder+'system.json')
    control = document(folder+'control.json')
    limit = 0.45  # R10/system.py uses 0.9 for the full period, half per leg.
    grid = system['grid']
    fields = ('vin','drop_v','load_w','bulk_uf','mode','duty_leg')
    outliers = [dict(index=i, **{key:r[key] for key in fields})
                for i,r in enumerate(grid) if r['duty_leg']>limit]
    check('R10.duty',len(grid)==180 and len(outliers)==15 and
          all(type(r['duty_leg']) in (int,float) and 0<=r['duty_leg']<=1 and
              r['duty_budget_ok'] is (r['duty_leg']<=limit) for r in grid))
    dispatches = receipts['dispatches']
    check('R10.dispatches',len({d['id'] for d in dispatches})==len(dispatches)==5 and
          sorted(d['key'] for d in dispatches)==sorted(r['key'] for r in receipts['records']))
    check('R10.unverified',summary['first_article']=='skipped' and
          all(r['hardware']=='UNVERIFIED' and r['release']=='BLOCKED' for r in (system,control,summary)))
    final = folder+'route-06/'
    native, geometry = document(final+'native.json'),document(final+'geometry.json')
    board, = (root/final).rglob('*.epcb2')
    board_key = board.relative_to(root).as_posix()
    read(board_key)
    check('R10.evidence',all(files[folder+name]==receipts['sha256'].get(name) for name in
          ('system.json','control.json','route-06/native.json','route-06/geometry.json',
           board_key.removeprefix(folder))))
    check('R10.same_board',files[board_key]==summary['pcb']==geometry['sha256']==native['pcb_sha256'])
    check('R10.connected',len(geometry['nets'])==53 and not geometry['open'] and
          all(net['islands']==1 for net in geometry['nets'].values()))
    check('R10.drc',native['drc']['state']=='passed' and native['drc']['totalCount']==0)
    layers = dict(netlist='UNVERIFIED',erc='UNVERIFIED',parameters='UNVERIFIED',
                  drc='PASS' if checks['R10.drc'] else 'FAIL',
                  stress='FAIL' if outliers else 'UNVERIFIED',bench='UNVERIFIED')
    bound = checks['R10.evidence'] and checks['R10.same_board']
    if not bound:
        layers.update(drc='BLOCKED',stress='BLOCKED')
    check('R10.layers',layers['stress']=='FAIL' and layers['bench']=='UNVERIFIED')
    return dict(scope='offline_fixture_replay',status='PASS' if all(checks.values()) else 'FAIL',
                r10=dict(pcb_sha256=files[board_key],layers=layers,
                         status='BLOCKED' if not bound else 'FAIL' if 'FAIL' in layers.values() else 'UNVERIFIED',
                         cases=len(grid),counterexamples=len(outliers)),
                checks=checks,files=files,failed=[name for name,ok in checks.items() if not ok],
                duty_limit=limit,duty_failures=outliers,hardware='UNVERIFIED',release='BLOCKED',authorized=False,
                not_run=['Buck-Boost full design','live_eda','live_model','physical_measurement'],
                metrics=dict(cases=len(checks),passed=sum(checks.values()),
                             recorded_r10_dispatches=len(dispatches),external_dispatches=None,
                             manual_interventions=None,repair_success_rate=None,model_cost=None))


if __name__=='__main__':
    result = replay()
    print(json.dumps(result,ensure_ascii=False,indent=2))
    raise SystemExit(0 if result['status']=='PASS' else 1)
