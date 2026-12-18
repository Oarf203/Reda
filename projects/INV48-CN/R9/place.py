"""Mechanical placement study in a new, isolated sibling of the verification files."""
import json,base64,shutil,sys
from pathlib import Path
from reda.integrations import lceda
from reda.ops import driver,evidence
from reda.schematic import workflow
from reda.core.jsonio import store,load_json
here=Path(__file__).resolve().parent
root=here.parent
proof=workflow.inspect(root)
base=(root/proof['manifest']).parent
assert base.name=='G-e166b84aefe64698'
place={}
def group(prefix,coords):
    for n,xy in enumerate(coords,1):
        place[prefix+str(n)]=[round(z/.0254,2) for z in xy]
group('U',[(115,29),(100,65),(157,65),(41,30)])
group('J',[(11,50),(39,55),(24,138),(68,138),(171,138),(215,138),(115,138),
            (75,82),(133,82),(190,82),(12,21),(86,19),(146,18),(60,17),(115,15)])
group('Q',[(91,82),(109,82),(148,82),(166,82),(32,43),(49,43)])
group('D',[(30,108),(46,108),(30,98),(46,98)])
group('C',[(123,31.75),(113.25,35.5),(107.3,26.25),(123,29.25),(106.5,58),(163.5,58),(116.25,22.4),
           (99,58),(156,58),(42.65,35),(38.6,35),(96.5,72.3),(96.5,74.8),(153.5,72.3),(153.5,74.8),
           (102.9,72.3),(102.9,74.8),(159.9,72.3),(159.9,74.8),(15,36),(75,105),(119,103),(195,106)])
group('R',[(95,78),(110,75),(152,78),(167,75),(33,37),(48,37),(92,89),(110,89),(149,89),(167,89),(26,39),(56,39),
           (102,54.5),(159,54.5),(138,45),(42,24),(107,32),(122,22),(111,22),(62,92),(62,100),(62,108),(62,116)])
assert len(place)==75
out=here/('layout-'+sys.argv[1])
assert not out.exists() and out.resolve().parent==here
out.mkdir()
slot=out/base.name
shutil.copytree(base,slot,ignore=shutil.ignore_patterns('*.csv','*.json'))
manifest=slot/(slot.name+'.eprj3')
board=next(iter(load_json(manifest)['profile']['pcbs']))
def invoke(action):
    with lceda.headless(driver.call,manifest) as sid:
        raw=json.dumps(dict(place=place,board=board,action=action,w=round(240/.0254),h=round(160/.0254)),separators=(',',':'))
        return driver.call('invoke','--session',sid,'--code-file',here/'place.js','--args',raw,'--timeout',95000,timeout=115)
print(invoke('place'),flush=True)
result=invoke('read')
print(list(result),str(result.get('drc'))[:400])
if result.get('png'):(out/'layout.png').write_bytes(base64.b64decode(result.pop('png')))
store(out/'native.json',result)
actual=evidence.parse(slot/'pcb/PCB1.epcb2')
intent=load_json(root/'engineering-intent.json')
assert {p['ref']+'.'+str(p['pin']):p['net'] for p in actual['pads']}==intent
assert len(actual['pads'])==285
for ref,coords in place.items():
    pos=actual['components'][ref]
    assert max(abs(coords[i]-pos[k]) for i,k in enumerate(('x','y')))<.05,ref
print('C3 angle',actual['components']['C3']['angle'])
store(out/'readback.json',dict(c3_angle=actual['components']['C3']['angle'],scope='Exploratory component placement only. No routing, no release.',mm=[240,160],revision=proof['artifacts']['native-schematic.json'],placements_mil=place,pads=len(actual['pads'])))
assert workflow.inspect(root)==proof




