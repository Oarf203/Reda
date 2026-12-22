"""Explicit, isolated acceptance. Neither mode installs or starts a bridge."""
import argparse
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from reda.core import security
from reda.engine.dashboard import dashboard
from reda.hardware_ir import read
from reda.integrations.gateway_compare import _native, _layout, _delta
from reda.ops import workspace
from reda.pipeline import stages


def native(root):
    project = root/'fixture'
    stages.init(project)
    sample = Path(__file__).resolve().parents[1]/'projects/BREATH-555-R3/BREATH-555-R3/BREATH-555-R3.eprj3'
    workspace.adopt(project,sample)
    source = 'engineering/BREATH-555-R3/BREATH-555-R3.eprj3'
    with security.session(project,'project'):
        model = read(project,source)
        observed = _layout(_native(project,source,model))
        local = _layout([dict(ref=ref,primitiveId=p['object'],x=p['placement']['x'],
                              y=p['placement']['y'],rotation=p['placement']['angle'])
                         for ref,p in model['components'].items()])
        count = len(_delta(local,observed))
        unchanged = read(project,source)['snapshot']==model['snapshot']
        return dict(channel='CLI/file',components=len(observed),differences=count,
                    unchanged=unchanged,accepted=unchanged and not count and len(observed)==35)


def live(port):
    def call(action,**options):
        return dashboard('gateway','','',json.dumps(dict(action=action,port=port,**options)))
    first = call('connect',consent=True)
    kind = 'pcb' if first['summary']['document']=='pcb' else 'schematic'
    result = call(kind,binding=first['binding'])
    return dict(channel='Gateway',document=kind,complete=result['complete'],
                components=len(result['items']),accepted=result['complete'] and
                not result['authorized'] and not result['release'])


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    choices = parser.add_mutually_exclusive_group(required=True)
    choices.add_argument('--native',action='store_true',help='Read the public R3 fixture via CLI in a temporary copy')
    choices.add_argument('--live',type=int,metavar='PORT',help='Consent to read the active editor document via local MCP')
    args = parser.parse_args()
    with TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        os.environ.update(REDA_CONFIG_HOME=str(root/'settings'),REDA_PROJECTS=str(root))
        check = native(root) if args.native else live(args.live)
        print(json.dumps(dict(check,release=False)))
        raise SystemExit(0 if check['accepted'] else 1)
