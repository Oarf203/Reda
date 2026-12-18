"""Run the real editor only when explicitly invoked. Never touch an existing project."""
from pathlib import Path
from uuid import uuid4
import sys
import os
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from reda.pipeline import stages
from reda.model.stage_tools import execute
from reda.ops.canvas import drawing
from reda.schematic.workflow import inspect
from reda.core.jsonio import store

if __name__=='__main__':
    root=Path(__file__).resolve().parents[1]
    dest=root/'tmp'/('native-check-'+uuid4().hex[:10])
    dest.mkdir(parents=True,exist_ok=False)
    os.environ['REDA_CONFIG_HOME']=str(dest/'.pipeline/test-home')
    stages.init(dest,stages.IDS[:4])
    print(dest,flush=True)
    sample=root/'examples/native-divider'
    execute(dest,'P2','record_intent',dict(data=(sample/'intent.json').read_text(encoding='utf8')))
    execute(dest,'P3','prepare_design',dict(data=(sample/'design.json').read_text(encoding='utf8')))
    r=execute(dest,'P4','draw_native',dict(mode='canvas' if '--canvas' in sys.argv else 'source'))
    print(r,flush=True)
    if r['status']!='pass':
        raise SystemExit(1)
    report=inspect(dest)
    assert (report['parts'],report['pins'],report['pads'],report['pages'])==(4,8,8,2)
    assert execute(dest,'P4','check_netlist',{})['status']=='passed'
    assert execute(dest,'P5','audit_native',{})['revision']==r['revision']
    view=drawing(dest)
    assert len(view['documents'])==3 and all(x['status']=='matched' for x in view['parts'])
    assert stages.run(dest,'P5')['status']!='passed'
    from reda.ops.driver import sha
    (dest/'reviews').mkdir(exist_ok=True)
    store(dest/'reviews/P5.json',dict(reviewer='negative-test',approved=True,
        artifact_sha256=sha(dest/report['bom']),native_revision='obsolete'))
    assert stages.run(dest,'P5')['status']!='passed'
    print('PASS: saved engineering candidate, independent P6 review required')
