"""Extract actual pin and power decoupling pad distances from the saved research PCB."""
from pathlib import Path
from reda.core.jsonio import load_json,store
from reda.ops import evidence
import json,math
from reda.checks import engineering
base=Path(__file__).resolve().parent
folder=base/'layout-05'
path=next(folder.rglob('*.epcb2'))
pcb=evidence.parse(path)
parts={v['ref']:v for v in pcb['parts']}
pads={}
for line in path.read_text('utf8').splitlines():
    if not line.startswith(('{"type":"DOCHEAD"','{"type":"PAD"')):continue
    a,b=line.rstrip().split('||',1)
    if not b.strip('|'):continue
    h,v=json.loads(a),json.loads(b.removesuffix('|'))
    if h['type']=='DOCHEAD':doc=v
    elif doc['docType']=='FOOTPRINT':
        pads[(doc['uuid'],str(v['num']))]=[v['centerX'],v['centerY']]
def coord(ref,n):
    v=pcb['components'][ref]
    x,y=pads[parts[ref]['footprint'],str(n)]
    assert v['angle'] in (0,180)
    sign=1 if v['angle']==0 else -1
    return [round(.0254*(v['x']+sign*x),4),round(.0254*(v['y']+sign*y),4)]
pairs=[]
intent=load_json(base.parent/'engineering-intent.json')
for u,pin,c in [(1,24,1),(1,36,2),(1,48,3),(1,21,4),(1,20,4),(2,3,8),(2,8,5),(2,16,12),(2,11,16),
                (3,3,9),(3,8,6),(3,16,14),(3,11,18),(4,6,10)]:
    name=f'U{u}.{pin}'
    assert intent[name]==intent[f'C{c}.1']
    pairs.append(dict(ref=name+' C'+str(c)+'.1',pin_mm=coord('U'+str(u),pin),capacitor_mm=coord('C'+str(c),1),limit_mm=3))
data=dict(pairs=pairs,scope='layout-05 only, supply pad centre distances, no routing',revision=load_json(folder/'readback.json')['revision'])
target=base.parent/'checks/placement.json'
assert not target.exists() or data==load_json(target) or load_json(target)==load_json(base/'layout-04/placement.json')
store(target,data)
r=engineering.check(base.parent,'P6')
print(r['status'],[(v['ref'],round(v['distance_mm'],3)) for v in r['details']])
store(folder/'decoupling.json',r)

