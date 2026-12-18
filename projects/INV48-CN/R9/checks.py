from pathlib import Path
from reda.schematic import workflow
from reda.ops import evidence
from reda.core.jsonio import load_json,store
from reda.checks import engineering
import csv,json,re,hashlib
here=Path(__file__).resolve().parent
root=here.parent
proof=workflow.inspect(root)
base=(root/proof['manifest']).parent
pcb=evidence.parse(base/'pcb/PCB1.epcb2')
sch=load_json(base/'actual.json')['components']
board={v['ref']:v for v in pcb['parts']}
inputs=load_json(root/'design.json')['parts']
library=load_json(here/'library.json')
sources={}
for line in (base/'pcb/PCB1.epcb2').read_text('utf8').splitlines():
    a,b=line[:-1].split('||',1)
    kind=json.loads(a)['type']
    if kind=='DOCHEAD':doc=json.loads(b)
    if kind=='META' and doc['docType']=='FOOTPRINT':
        sources[doc['uuid']]=json.loads(b)['source'].split('|')[0]
record=[]
for c in sch.values():
    p=c['props']
    ref=p['Designator']
    code=inputs[ref]['candidates'][0]
    assert library[code]['footprint']==sources[p['Footprint']] and p['Footprint']==board[ref]['footprint']
    assert library[code]['mpn']==p['Manufacturer Part']==board[ref]['mpn']
    need=re.search(r',D([.0-9]+)xL',library[code]['package'])
    actual=re.search(r'_BD([.0-9]+)-',p['FootprintName'])
    expected=p['FootprintName']
    if need and (not actual or float(need[1])!=float(actual[1])):
        expected='diameter '+need[1]+' mm'
        print('dimension conflict',ref,expected,p['FootprintName'])
    record.append(dict(ref=ref,expected=expected,actual=board[ref]['footprint_name'],
        pins=sorted(library[code]['pins']),pads=[str(v['pin']) for v in pcb['pads'] if v['ref']==ref]))
assert len(record)==75 and sum(len(v['pads']) for v in record)==285
checks=root/'checks'
checks.mkdir(exist_ok=True)
def save(name,data):
    path=checks/(name+'.json')
    assert not path.exists() or load_json(path)==data or load_json(path)==load_json(here/'before-c21'/path.name)
    store(path,data)
save('footprint',dict(parts=record,scope='Library vs. actual EDA schematic and imported PCB only',revision=proof['artifacts']['native-schematic.json']))
save('voltage',dict(supply_v=[10.8,13.2],scope='12 V gate bias only, scenario +/-10%, not all rails',
      parts=[dict(ref=f'U{i}',operating_v=[9.2,25],source='TI SLUSCQ2E 5.3 VDDA/B') for i in (2,3)]+
          [dict(ref='U4',operating_v=[4.5,18],source='TI SLUSBP4C recommended operating conditions')]))
save('power',dict(scope='Design envelope, assumed DC/DC output current limits. 160 mA counterexample archived separately. Not hardware ratings.',
      rails=[dict(name='BUS @368V lower-valley budget',volts=368,capacity_ma=180,loads_ma=[1000*50.237/368,368/1320]),
         dict(name='BUS @380V, 180mA candidate budget only',volts=380,capacity_ma=180,loads_ma=[1000*50.237/380,380/1320])]))
with (here/'selection.csv').open('w',newline='',encoding='utf-8-sig') as f:
    out=csv.writer(f)
    out.writerow(['库编号','型号','厂商','封装','用量','位号','库参数','来源','结论'])
    for code,v in sorted(library.items()):
        refs=[ref for ref,spec in inputs.items() if code in spec['candidates']]
        out.writerow([code,v['mpn'],v['manufacturer'],v['package'],len(refs),' '.join(refs),v['description'],v['source'],'设计候选，采购、实物和安规未签认'])
results={stage:engineering.check(root,stage) for stage in ('P2','P3','P5')}
store(here/'checks.json',results)
print([(k,v['status'],len(v.get('details',[]))) for k,v in results.items()])
print(results['P3'])
