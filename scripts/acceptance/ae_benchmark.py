"""python -m scripts.acceptance.ae_benchmark [--subprocess] measures hot reads or desktop CLI calls."""
import argparse
import json
import math
import os
import statistics
import subprocess
import sys
import tempfile
from contextlib import closing
from pathlib import Path
from time import perf_counter
from unittest.mock import patch

from reda.engine.dashboard import dashboard
from reda.model.thread_store import connection
from reda.pipeline import catalog, stages

SIZES = {'small': (13,100,20,50,1), 'medium': (20,2000,500,1000,10), 'large': (50,10000,5000,10000,100)}


def fixture(project, size):
    count, turns, jobs, records, copies = SIZES[size]
    stages.init(project)
    for i in range(count-13):
        catalog.add(project, f'复核 {i}')
    with closing(connection(project)) as db, db:
        db.executemany("INSERT INTO turns(stage,question,answer,provider,model,created) VALUES('project',?,'答','local','test','')", ((str(i),) for i in range(turns)))
        db.executemany("INSERT INTO jobs VALUES(?,'done',1,NULL,'local')", ((str(i),) for i in range(jobs)))
        db.executemany("INSERT INTO dispatches(id,target,result,delivered) VALUES(?,'P0','{}',1)", ((str(i),) for i in range(jobs)))
    with (project/'.pipeline/ledger.jsonl').open('w',encoding='utf8') as stream:
        for i in range(records):
            print(json.dumps(dict(stage='P0',kind='review',owner='fixture',reason=f'工程记录 {i}'),ensure_ascii=False),file=stream)
    for i in range(copies):
        for folder in ('engineering','native-attempts'):
            path = project/folder/str(i)
            path.mkdir(parents=True)
            (path/'demo.eprj3').touch()


def measure(action, name, runs=20, *, cold=False):
    times = []
    revision = dashboard('view',name)['stage_revision'] if action=='deliverables' else ''
    args = [action,name,'',revision]
    for _ in range(runs+1):
        start = perf_counter()
        if cold:
            data = subprocess.check_output([sys.executable,'-B','-m','reda.engine.dashboard',*args],timeout=30)
            json.loads(data)
        else:
            data = json.dumps(dashboard(*args),ensure_ascii=False).encode()
        times.append((perf_counter()-start)*1000)
    return dict(p50=round(statistics.median(times[1:]),2), p95=round(sorted(times[1:])[math.ceil(.95*runs)-1],2), bytes=len(data))


if __name__=='__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--subprocess',action='store_true')
    args = parser.parse_args()
    print('Desktop CLI' if args.subprocess else 'In-process', '· milliseconds, 20 samples after warmup')
    with tempfile.TemporaryDirectory() as root, patch.dict(os.environ,REDA_PROJECTS=root,REDA_CONFIG_HOME=str(Path(root)/'config')):
        for size in SIZES:
            fixture(Path(root)/size,size)
            for action in ('view','stage_list','decision_page','deliverables','jobs'):
                print(size,action,measure(action,size,cold=args.subprocess),flush=True)
