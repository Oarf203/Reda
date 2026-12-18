"""LCEDA routing experiment in a fresh copy only. Never emit fabrication data."""
import base64
import json
import shutil
import sys
from collections import Counter
from pathlib import Path
from reda.integrations import lceda
from reda.ops import driver,evidence
from reda.core.jsonio import load_json,store
from ..R9.audit import check,digest

here=Path(__file__).resolve().parent
base=here.parent/'R9/layout-05'
name='G-e166b84aefe64698'
def run(number):
    out=here/f'route-{number:02d}'
    out.mkdir(exist_ok=False)
    source=base/name
    slot=out/name
    before=digest(source/'pcb/PCB1.epcb2')
    check(before==load_json(base.parent/'receipts.json')['sha256'][(source/'pcb/PCB1.epcb2').relative_to(here.parent).as_posix()],'source changed')
    shutil.copytree(source,slot)
    manifest=slot/(name+'.eprj3')
    board=next(iter(load_json(manifest)['profile']['pcbs']))
    def invoke(action):
        with lceda.headless(driver.call,manifest) as sid:
            args=dict(board=board,action=action,place=load_json(base/'readback.json')['placements_mil'])
            return driver.call('invoke','--session',sid,'--code-file',here/'route.js','--args',
                               json.dumps(args,separators=(',',':')),'--timeout',265000,timeout=280)
    job=invoke('route')
    print(job,flush=True)
    store(out/'job.json',job)
    result=invoke('read')
    if result.get('png'):
        (out/'preview.png').write_bytes(base64.b64decode(result.pop('png')))
    store(out/'native.json',result)
    print(result['drc']['state'],Counter(x['errorType'] for x in result['drc']['violations']))
    path=slot/'pcb/PCB1.epcb2'
    actual=evidence.parse(path)
    check(len(actual['pads'])==285 and len(actual['parts'])==75,'pad or part count')
    check({v['ref']+'.'+str(v['pin']):v['net'] for v in actual['pads']}==
          load_json(here.parent/'engineering-intent.json'),'changed netlist')
    check(before==digest(source/'pcb/PCB1.epcb2'),'changed original')
    store(out/'readback.json',dict(source=before,pcb=digest(path),pads=285,parts=75,
          hardware='UNVERIFIED',release='BLOCKED'))

if __name__=='__main__':
    run(int(sys.argv[1]))
