"""Measure real dashboard responses and optionally replay the published AJ review in a temporary project."""
import argparse
from contextlib import closing
from datetime import datetime, timedelta, timezone
from io import BytesIO
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from reda import hardware_ir
from reda.core.digest import sha
from reda.core.jsonio import load_json
from reda.engine.dashboard import dashboard
from reda.model import board_tools, receipts, thread_store
from reda.references.catalog import Index

AJ_SHA256 = '47711e678313fb88a34e1f1f49a7334fc7bae7571a2c9a34be551a808eb95724'


def check(condition, message):
    if not condition:
        raise ValueError(message)


def ask_cli(action, **args):
    command = [sys.executable,'-B','-m','reda.engine.dashboard',action,'history','project',json.dumps(args)]
    result = subprocess.run(command, cwd=ROOT, capture_output=True, check=True,timeout=90)
    raw = result.stdout.rstrip(b'\r\n')
    return json.loads(raw),len(raw)


def history(directory):
    dashboard('create','history')
    steps = [dict(tool=name,status='completed',result=dict(summary='模拟检查结果。'*36))
             for name in ('workflow_plan','read_file','check_drc')]
    start = datetime(2026,1,1,tzinfo=timezone.utc)
    print('turns    full_bytes    page_bytes    directory_bytes    page_reduction')
    with closing(thread_store.connection(directory/'history')) as db:
        for n in range(1,1001):
            question = f'合成请求 {n:04d}，检查连接器周围的间距，列出待确认项。'
            answer = f'检查 {n:04d}。'+'合成记录，仅供检查界面读取量。请核对焊盘间距与封装方向。'*12
            db.execute("INSERT INTO turns VALUES(?,'project',?,?,'mock','offline',?)",
                       (n,question,answer,(start+timedelta(minutes=n)).isoformat()))
            db.execute('INSERT INTO turn_tools VALUES(?,?)',(n,json.dumps(steps)))
            db.execute('INSERT INTO turn_usage VALUES(?,?)',(n,'{"run_tokens":1600}'))
            if n not in (20,200,1000):
                continue
            db.commit()
            full,raw = ask_cli('thread')
            page,size = ask_cli('thread',page=True)
            index,preview = ask_cli('turn_page',number=1,directory=True)
            check(len(full['turns'])==n and page['turns']==full['turns'][-20:],'different visible turns')
            check([r['id'] for r in index['items']]==list(range(n,n-20,-1)),'wrong turn index')
            print(f'{n:5} {raw:13,} {size:13,} {preview:18,} {100*(1-size/raw):16.3f}%')
        check(size * 40 < raw,'unexpected payload growth')
    ids = []
    while True:
        ids[:0] = [t['id'] for t in page['turns']]
        if page['before'] is None:
            break
        cursor = {k:page[k] for k in ('number','history_id','through','before')}
        page = dashboard('turn_page','history','project',json.dumps(cursor))
    check(ids==list(range(1,1001)),'turns lost or duplicated')
    print('PASS · 1,000 turns across 50 pages')


def review(archive, directory):
    """This is a newly constructed test turn, not a recovered historical approval."""
    data = archive.read_bytes()
    check(sha(data)==AJ_SHA256,'expected the original MP4-FM-AJ-review.zip from v1.10.0')
    dashboard('create','board')
    project = directory/'board'
    root = project/'candidates'/('a'*32)
    with ZipFile(BytesIO(data)) as bundle:
        def read(name):
            return bundle.read('MP4-FM-AJ/'+name)
        expected = [line.split('  ',1) for line in read('SHA256SUMS').decode('utf-8-sig').splitlines()]
        check(len(expected)==30 and all(sha(read(name))==digest for digest,name in expected),'bad AJ inventory')
        plan = json.loads(read('review/plan.json'))
        stem = Path(plan['source']).stem
        for _,name in expected:
            if not name.startswith(('review/',stem+'/')):
                continue
            dest = (root/name).resolve()
            check(dest.is_relative_to(root),'invalid AJ path')
            dest.parent.mkdir(parents=True,exist_ok=True)
            dest.write_bytes(read(name))
        constraints = project/'board-constraints.json'
        constraints.write_bytes(read('inputs/board-constraints.json'))
    source = Path(plan['source'])
    shutil.copytree(ROOT/'projects/MP4-FM-R1'/source.parent,project/source.parent)
    report = load_json(root/'review/review.json')
    def relative(path):
        return path.relative_to(project).as_posix()
    board = root/stem/plan['pcb']
    record = dict(engine='autoboard', plan=plan['id'], inputs=plan['inputs'], snapshot=report['snapshot'],
                  source=relative(root/stem/source.name), board_file=relative(board),
                  evidence={relative(p):sha(p.read_bytes()) for p in (root/'review').iterdir()},
                  files=hardware_ir.inventory(root/stem), status='PASS',write_status='PASS',production='blocked',
                  authorized=False,native_drc=report['checks']['drc'],erc=report['checks']['erc'],
                  cam=report['checks']['cam'],quality=plan['result'],recovery='',scope='offline test',
                  repairs=report['repairs'])
    Index(project).save('autoboard',record['plan'],record)
    steps = [dict(tool=name,status=entry['status'],result=receipts._compact(board_tools.summarize(entry),name))
             for name,entry in [('pcb_quality',plan),('pcb_build',record)]]
    with closing(thread_store.connection(project)) as db, db:
        db.execute("INSERT INTO turns VALUES(1,'P6','离线核对','测试回执','fixture','offline','')")
        db.execute('INSERT INTO turn_tools VALUES(1,?)',(json.dumps(steps),))
    page = dashboard('thread','board','P6','{"page":true}')
    turn, = page['turns']
    check([i['kind'] for i in turn['deliveries']]==['preview','board'],'incorrect production count')
    def verify(part):
        request = dict(history_id=page['history_id'],number=1,turn_id=1,step=2,part=part)
        return dashboard('turn_delivery','board','P6',json.dumps(request))
    for part in ('board','review','drc','cam'):
        result = verify(part)
        check(result['status']=='current' and result['authorized'] is False and result['preview']['text'],
              'bad preview '+part)
    for file,reason in [(board,'changed'),(root/'review/review.356a','changed'),(root/'review/review.json','changed'),
                        (project/source.parent/plan['pcb'],'inputs_changed'),(constraints,'inputs_changed')]:
        original = file.read_bytes()
        file.write_bytes(original+b' ')
        result = verify('board')
        check(result['status']==reason and 'preview' not in result,'stale file opened '+relative(file))
        file.write_bytes(original)
    check(verify('board')['status']=='current','restore failed')
    print('PASS · AJ archive, 30 digests, one test candidate, four previews, five invalidations, no production grant')


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--review-zip',type=Path,help='Original v1.10.0 MP4-FM-AJ-review.zip, read only')
    args = cli.parse_args()
    with TemporaryDirectory(prefix='reda-ak-') as folder:
        root = Path(folder).resolve()
        env = {k:v for k,v in os.environ.items() if not k.upper().startswith('REDA_')}
        env.update(REDA_CONFIG_HOME=str(root/'config'),REDA_PROJECTS=str(root/'projects'),
                   REDA_REFERENCE_ROOTS='',PYTHONUTF8='1',PYTHONDONTWRITEBYTECODE='1')
        with patch.dict(os.environ,env,clear=True):
            history(root/'projects')
            if args.review_zip:
                review(args.review_zip,root/'projects')


if __name__=='__main__':
    main()
