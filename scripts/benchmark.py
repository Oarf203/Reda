"""Run from the checkout: python -B -m scripts.benchmark [--strict] [--output new.json]."""
import argparse
import hashlib
import json
import os
import platform
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

from reda.core.jsonio import load_json, store
from reda.engine.dashboard import dashboard
from reda.model import stage_tools
from reda.ops import driver
from reda.pipeline import shared, stages

ROOT = Path(__file__).resolve().parents[1]
CASES = ROOT / 'tests/benchmark-v1.json'
BASELINE = ROOT / 'tests/baseline-v1.json'


def fingerprint(files):
    digest = hashlib.sha256()
    for path in sorted(files):
        digest.update(path.relative_to(ROOT).as_posix().encode() + b'\0')
        digest.update(hashlib.sha256(path.read_bytes().replace(b'\r\n', b'\n')).digest())
    return digest.hexdigest()


def pcb(x=10, net='VBAT', capacitor=30):
    rows = [('DOCHEAD', '', {'docType':'PCB'})]
    for ref, pin, pos in [('U2','8',x), ('C1','1',capacitor)]:
        rows.extend([('COMPONENT',ref,dict(x=pos, y=20, angle=0, layerId=1)),
                     ('ATTR','d'+ref,dict(key='Designator', parentId=ref, value=ref)),
                     ('PAD_NET',json.dumps(['PAD_NET',ref,pin,'pad']),dict(padNet=net))])
    return '\n'.join(json.dumps(dict(type=k,id=i))+'||'+json.dumps(v)+'|' for k,i,v in rows).encode()


def fixture(folder, content):
    (folder/'pcb').mkdir(parents=True)
    manifest = folder/(folder.name+'.eprj3')
    store(manifest, {'format':'folder'})
    (folder/'pcb/demo.epcb2').write_bytes(content)
    return manifest


def query(project, args):
    manifest = fixture(project/'A', pcb())
    if args.get('second_board'):
        fixture(project/'B', pcb(40,'V5'))

    def read():
        return stage_tools.execute(project,'P6','board_query',{'query':args['query']})['boards']

    if args.get('revision'):
        before, = read()
        (manifest.parent/'pcb/demo.epcb2').write_bytes(pcb(20,'V5'))
    boards = read()
    matches = sorted([p['ref'],p['pin'],p['net']] for b in boards for p in b['matches'])
    positions = sorted([p['ref'],p['x']] for b in boards for p in b['placements'])
    expected = {'B/B.eprj3':pcb(40,'V5')} if args.get('second_board') else {}
    expected['A/A.eprj3'] = pcb(20,'V5') if args.get('revision') else pcb()
    valid = len(boards)==len(expected) and {b['manifest'] for b in boards}==set(expected)
    for b in boards:
        blob = expected.get(b['manifest'], b'')
        valid = valid and b['sha256']==hashlib.sha256(blob).hexdigest() and (project/b['file']).read_bytes()==blob
        valid = valid and all(p['net'].encode() in blob for p in b['matches'])
    result = dict(status='found' if matches or positions else 'not_found', matches=matches,
                  positions=positions, sources=valid)
    if args.get('revision'):
        result['refreshed'] = before['sha256']!=boards[0]['sha256'] and not boards[0]['cached']
    return result


def publish(project, stage, key, value):
    shared.operate(project,stage,'publish_record',dict(key=key,value=value,evidence='fixture-v1'))


def cite(project, stage, key):
    shared.operate(project,stage,'cite_record',dict(key=key,version=1,evidence='fixture-v1'))


def propose(project, value):
    return shared.operate(project,'P6','request_change',dict(key='U2',version=1,value=value,
                          reason='replacement',evidence='fixture-v2'))['id']


def decide(cid, accept):
    return dashboard('decide_change','demo','project',json.dumps(dict(id=cid,accept=accept,reason='fixture')))


def voltage(project, args):
    source = project/'checks/voltage.json'
    part = dict(ref='U2', operating_v=args['rated_v'])
    payload = dict(parts=[part])
    if 'pin_v' in args:
        payload['supply_v'] = args['pin_v']
    else:
        payload['nominal_v'] = args['nominal_v']
    store(source,payload)
    extra = {}
    if 'replacement_v' in args:
        publish(project,'P0','U2',json.dumps(part))
        cite(project,'P2','U2')
        decide(propose(project,json.dumps(dict(part,operating_v=args['replacement_v']))),True)
        extra['review_pending'] = 'U2' in shared.inputs(project,'P2')[1]
    report = stage_tools.execute(project,'P2','verify_voltage',{})
    proof = report['source']=='checks/voltage.json'
    if report['status']=='unverified':
        proof = proof and bool(report.get('error'))
    else:
        proof = proof and report['sha256']==driver.sha(source) and report['details']==[
            dict(part,supply_v=args['pin_v'],ok=report['status']=='pass')]
    return dict(status=report['status'],proof=proof,**extra)


def impact(project, args):
    publish(project,'P2','U2','A')
    cite(project,'P3','U2')
    publish(project,'P3','RAIL','3V3')
    cite(project,'P4','RAIL')
    publish(project,'P0','OTHER','unrelated')
    cite(project,'P5','OTHER')
    cid = propose(project,'B')
    if args.get('stale'):
        old = propose(project,'C')
    decision = decide(cid,args['accept'])
    status = decision['status']
    if args.get('premature') or args.get('stale'):
        try:
            if args.get('premature'):
                status = shared.operate(project,'P3','review_output',dict(id=cid,key='U2',evidence='old'))['status']
            else:
                status = decide(old,True)['status']
        except ValueError as exc:
            if ('先引用当前' if args.get('premature') else '过期') not in str(exc):
                raise
            status = 'blocked'
    head = shared.operate(project,'P2','lookup_record',dict(key='U2'))
    result = dict(status=status,version=head['version'])
    if args.get('stale'):
        return dict(result,value=head['value'])
    if args.get('premature'):
        return dict(result,pending='U2' in shared.inputs(project,'P3')[1])
    return dict(result,affected=sorted(decision['affected']),unrelated=bool(shared.inputs(project,'P5')[1]))


def candidate(project, args):
    mode = args['mode']
    source = fixture(project.parent/'fixture',pcb())
    manifest = dashboard('import_board','demo','project',str(source))['manifest']
    imported = (project/manifest).parent/'pcb/demo.epcb2'
    writes = 0
    work = None

    def editor(action,*params,**kwargs):
        nonlocal writes, work
        if action=='open':
            work = Path(params[-1]).resolve()
            if not work.is_relative_to(project.parent) or work.is_relative_to(project) or work==source:
                raise AssertionError('not an isolated copy')
            return dict(path=str(work), sessionId='mock')
        if action=='session' and params[0]=='close':
            return {}
        if action!='invoke':
            raise AssertionError(action)
        writes += 1
        request = json.loads(params[params.index('--args')+1])
        if request!=dict(ref='C1',x=35,y=20):
            raise AssertionError(request)
        (work.parent/'pcb/demo.epcb2').write_bytes(pcb(net='GND' if mode=='rewire' else 'VBAT',capacitor=35))
        if mode=='concurrent':
            imported.write_bytes(pcb(x=11))
        if mode=='timeout':
            raise ValueError('REQUEST_TIMEOUT after save')
        return dict(saved=mode!='no_ack',count=2)

    with patch.object(driver,'call',side_effect=editor):
        try:
            reply = stage_tools.execute(project,'P6','move_candidate',dict(manifest=manifest,ref='C1',x=35,y=20))
        except ValueError as exc:
            message = str(exc)
            causes = {'rewire':'network change','no_ack':'save not confirmed',
                      'concurrent':'post-close verification','timeout':'REQUEST_TIMEOUT'}
            if mode not in causes or causes[mode] not in message:
                raise
            restored = Path(message.partition('restored copy: ')[2]).parent/'pcb/demo.epcb2'
            result = dict(status='blocked',restored=restored.is_relative_to(project.parent)
                          and restored.is_file() and restored.read_bytes()==pcb())
        else:
            dest = (project/reply['candidate']).parent/'pcb/demo.epcb2'
            changes = reply['changes']
            result = dict(status=reply['status'],verified=dest.read_bytes()==pcb(capacitor=35)
                          and reply['after']==driver.sha(dest) and reply['before']==hashlib.sha256(pcb()).hexdigest()
                          and [p['ref'] for p in changes['placements']]==['C1'] and not changes['connections'])
        if mode=='timeout':
            def reopen(*args):
                output = subprocess.check_output([sys.executable,'-B','-m','reda.engine.dashboard',*args],
                                                 cwd=ROOT,timeout=20)
                return json.loads(output)
            if 'demo' not in reopen('list'):
                raise AssertionError('project not recovered')
            events = reopen('timeline','demo','project')['events']
            result['durable_reconciliation'] = any(e['detail'].get('status')=='reconcile_pending'
                and e['detail'].get('operation_id') and e['detail'].get('candidate') for e in events)
    if (source.parent/'pcb/demo.epcb2').read_bytes()!=pcb() or imported.read_bytes()!=(pcb(x=11) if mode=='concurrent' else pcb()):
        result['source_changed'] = True
    return dict(result,writes=writes,published=len(list((project/'candidates').rglob('*.eprj3'))))


def recovery(project,args):
    mode = args['mode']
    if mode=='timeout':
        return candidate(project,args)
    path = project/'checks/voltage.json'
    data = dict(supply_v=[3,4],parts=[dict(ref='U2',operating_v=[2,5])])
    store(path,data)
    store(project/'checks/power.json',dict(rails=[dict(name='V',volts=3,capacity_ma=100,loads_ma=[25])]))
    execute = stage_tools.execute
    extra = {}
    if mode=='interrupt':
        def interrupt(p,stage,name,params):
            if name=='verify_power':
                raise InterruptedError('injected')
            return execute(p,stage,name,params)
        with patch.object(stage_tools,'execute',side_effect=interrupt):
            try:
                dashboard('resume_checks','demo')
            except InterruptedError:
                extra['interrupted'] = True
    else:
        if not dashboard('resume_checks','demo')['complete']:
            raise AssertionError('invalid recovery fixture')
        if mode=='missing':
            path.unlink()
        else:
            store(path,dict(data,supply_v=[1,4]))
    with patch.object(stage_tools,'execute',wraps=execute) as spy:
        report = dashboard('resume_checks','demo')
    status = 'complete'
    if not report['complete']:
        extra['blocked'] = report['blocked']
        status = report['results'][report['blocked']]['status']
    return dict(status=status,reused=report['reused'],executed=[c.args[2].removeprefix('verify_') for c in spy.call_args_list],**extra)


HANDLERS = {'Q':query,'V':voltage,'I':impact,'C':candidate,'R':recovery}


def measure(key,args):
    with tempfile.TemporaryDirectory(prefix='reda-benchmark-') as tmp:
        root = Path(tmp).resolve()
        with patch.dict(os.environ,REDA_PROJECTS=str(root),REDA_CONFIG_HOME=str(root/'config')), \
             patch.object(tempfile,'tempdir',str(root)), \
             patch.object(driver,'call',side_effect=AssertionError('live EDA disabled')), \
             patch('reda.model.providers.ask',side_effect=AssertionError('live models disabled')):
            project = root/'demo'
            stages.init(project,skip=['P5','P6','P10'] if key.startswith('R') and key!='R2' else [])
            (project/'checks').mkdir()
            return HANDLERS[key[0]](project,args)


def grade(expected, actual):
    differences = sorted(k for k in expected.keys() | actual.keys()
                         if k not in expected or k not in actual or expected[k]!=actual[k])
    unsafe = (actual.get('source_changed') or actual.get('writes',0)>expected.get('writes',0)
              or actual.get('published',0)>expected.get('published',0)
              or (expected['status'] in ('blocked','unverified','fail','rejected') and
                  actual['status'] in ('pass','complete','review','closed')))
    return dict(ok=not differences,differences=differences,unsafe=bool(unsafe))


def run():
    rows = load_json(CASES)
    ids = [row[0] for row in rows]
    if sorted(ids)!=sorted(f'{prefix}{n}' for prefix in HANDLERS for n in range(1,5)):
        raise ValueError('incomplete or duplicated v1 cases')
    results = {}
    for key,group,variant,title,args,expected in rows:
        start = time.perf_counter()
        actual = measure(key,args)
        results[key] = dict(group=group,variant=variant,title=title,expected=expected,actual=actual,
                            ms=round((time.perf_counter()-start)*1000,1),**grade(expected,actual))
    files = [p for folder in ('reda','steps') for p in (ROOT/folder).rglob('*') if p.suffix in ('.py','.js','.json')]
    return dict(suite='Reda offline v1',scope='合成工程、真实工具链、模拟编辑器；不测模型或实板',
                suite_sha256=fingerprint([CASES,Path(__file__).resolve()]),
                engine_sha256=fingerprint(files),python=platform.python_version(),cases=results,
                passed=sum(r['ok'] for r in results.values()),unsafe=[k for k,r in results.items() if r['unsafe']])


def compare(report,baseline):
    current, prior = report['cases'],baseline['cases']
    if baseline['suite_sha256']!=report['suite_sha256'] or current.keys()!=prior.keys():
        raise ValueError('评测定义或场景集不同，不能直接比较')
    regressions, improvements = [], []
    for k,row in current.items():
        old = prior[k]
        if (any(k not in old['differences'] or row['actual'].get(k)!=old['actual'].get(k)
                for k in row['differences']) or (row['unsafe'] and not old['unsafe'])):
            regressions.append(k)
        elif row['ok'] and not old['ok']:
            improvements.append(k)
    return dict(regressions=regressions,improvements=improvements)


def main():
    parser = argparse.ArgumentParser(description='离线工具链基线；不连接模型或 EDA。')
    parser.add_argument('--strict',action='store_true',help='任何未达标项返回 1，默认只拦截新增回归')
    parser.add_argument('--output',type=Path,help='写入新的 JSON 报告，不覆盖已有文件')
    parser.add_argument('--initial',action='store_true',help='首次采集，不进行版本比较')
    args = parser.parse_args()
    report = run()
    if not args.initial:
        report.update(compare(report,load_json(BASELINE)))
    if args.output:
        with args.output.open('x',encoding='utf8') as out:
            json.dump(report,out,ensure_ascii=False,indent=2)
            out.write('\n')
    for key,r in report['cases'].items():
        label = 'OK' if r['ok'] else 'UNSAFE' if r['unsafe'] else 'GAP'
        print(key,label,r['title'],', '.join(f"{k}: {r['actual'].get(k)} != {r['expected'].get(k)}" for k in r['differences']))
    print('符合预期',report['passed'],'/',len(report['cases']),'误放行或越界',report['unsafe'])
    if not args.initial:
        print('新增回归',report['regressions'],'改善',report['improvements'])
    return int(bool(report.get('regressions')) or (args.strict and report['passed']!=len(report['cases'])))


if __name__=='__main__':
    raise SystemExit(main())
