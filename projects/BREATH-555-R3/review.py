"""Read back the EDA exports. A packaging run is deliberately offline."""
import csv
import hashlib
import json
import math
from pathlib import Path
from tempfile import TemporaryDirectory
import zipfile
import xml.etree.ElementTree as ET
from collections import Counter

root = Path(__file__).resolve().parent
fab = root / 'fab'
proof = root / 'checks'

def read(name):
    return json.loads((proof/name).read_text(encoding='utf8'))

report = read('pcb.js.json')
print('PCB', {k:str(v)[:640] for k,v in report.items() if k!='sch'})
print('SCH',Counter(v['rule'] for v in report['sch']))
assert not any(v['type']!='warn' for v in report['sch'])
assert report['save'] and report['pours']==2 and report['drc']['totalCount']==0
assert report['drc']['state']=='passed' and not report['drc']['violations']
intent = read('intent.json')
assert len(intent)==104
assert read('netlist.json')['status']=='pass'
with zipfile.ZipFile(fab/'R3-gerber.zip') as z:
    assert z.testzip() is None
    fp = json.loads(z.read('FlyingProbeTesting.json'))
    assert fp['lengthUnit']=='mil'
    for name in ('Gerber_TopLayer.GTL','Gerber_BottomLayer.GBL'):
        layer=z.read(name)
        print(name,len(layer),layer.count(b'G36'))
        assert b'G36' in layer
    outline=z.read('Gerber_BoardOutlineLayer.GKO').decode().split('PolygonModel Start')[-1]
    print(outline[:200])
pin_rows=fp['pins']['rows']
nets = Counter(r[6] for r in pin_rows)
pin_data = {r[1].replace('_','.'):r for r in pin_rows}
assert intent.keys()==pin_data.keys()
for r in pin_rows:
    design=intent[r[1].replace('_','.')]
    assert (design==r[6] if design else nets[r[6]]==1),(r,design)
components = {r[1]:r[2:] for r in fp['components']['rows']}
with (fab/'R3-bom.tsv').open(encoding='utf16') as f:
    bom={}
    for row in csv.DictReader(f,delimiter='\t'):
        refs=row['Designator'].split(',')
        assert len(refs)==int(row['Quantity'])
        for ref in refs:
            assert ref not in bom
            bom[ref]=row
with zipfile.ZipFile(fab/'R3-pnp.xlsx') as z:
    assert z.testzip() is None
    shared=[''.join(s.itertext()) for s in ET.fromstring(z.read('xl/sharedStrings.xml'))] if 'xl/sharedStrings.xml' in z.namelist() else []
    def value(c):
        text=c.findtext('{*}v')
        if c.get('t')=='inlineStr':return ''.join(c.itertext())
        if c.get('t')=='s':return shared[int(text)]
        return float(text) if text and c.get('t','n')=='n' else text
    rows=[{c.get('r').rstrip('0123456789'):value(c) for c in row}
          for row in ET.fromstring(z.read('xl/worksheets/sheet1.xml')).iterfind('.//{*}row')][1:]
assert len(bom)==len(rows)==len(components)==35
assert set(bom)==set(components)=={r['A'] for r in rows}
for row in rows:
    ref=row['A']
    layer,x,y,a=components[ref]
    assert (row['B'],row['C'],row['K'],row['L'])==(bom[ref]['Manufacturer Part'],bom[ref]['Footprint'],layer,a),ref
    assert max(abs(float(row[k].removesuffix('mm'))-v*.0254) for k,v in zip('FG',[x,y]))<=.00051,ref
distances={f'{cap} to {ic}':round(.0254*math.dist(pin_data[cap][2:4],pin_data[ic][2:4]),3)
           for cap,ic in [('C3.1','U2.8'),('C5.1','U1.4'),('C6.1','U1.5'),('C7.1','U3.8')]}
print('PASS fab',len(components),len(pin_data),distances)

# Triangle-like exponential waveform at the high impedance timing node.
up=310000*10e-6*math.log(2)
down=300000*10e-6*math.log(2)
def led_ma(t,v,vf=1.85):
    ramp=v*(1-2/3*math.exp(-t/3.1)) if t<=up else v*2/3*math.exp(-(t-up)/3)
    dim=ramp/3
    return 1000*max(0,min(dim/470-(v-dim)*(1/5100+1/10000)-vf/100000,
                          (v-.1-vf)/470-(vf+.1)*(1/5100+1/10000)-vf/100000))
samples=[]
for v in (3,3.7,4.2):
    data=[led_ma((up+down)*i/400,v) for i in range(401)]
    assert data[0]==data[-1]==0 and max(data)>.6
    pk=data.index(max(data))
    assert data[:pk+1]==sorted(data[:pk+1]) and data[pk:]==sorted(data[pk:],reverse=True)
    samples.append(dict(volts=v,peak_mA=round(max(data),3),mean_mA=round(sum(data[:-1])/400,3)))
print('Nominal model',up+down,samples)
result=dict(pin_count=len(intent),components=len(components),supply_pad_distance_mm=distances,
            period_s=round(up+down,4),estimated_red_LED=samples,measured=False)
# Keep the original archive immutable. Package only the R3 review files, never
# earlier layouts, local experiments, the output ZIP itself or workbench state.
package=root/'out/BREATH-555-R3.zip'
if package.resolve() != package:
    raise ValueError('Redirected R3 output directory or archive')
package.parent.mkdir(exist_ok=True)
members = [
    'README.md', 'build.py', 'review.py', 'pcb.js', 'sch.js',
    'BREATH-555-R3/BREATH-555-R3.eprj3', 'BREATH-555-R3/pcb/PCB1.epcb2',
    'BREATH-555-R3/sch/Schematic1/P5.esch2', 'BREATH-555-R3/sch/Schematic1/Schematic1.ecfg',
    'checks/actual.json', 'checks/intent.json', 'checks/netlist.json',
    'checks/pcb.js.json', 'checks/sch.js.json', 'checks/review.json',
    'fab/R3-board.png', 'fab/R3-bom.tsv', 'fab/R3-gerber.zip', 'fab/R3-pnp.xlsx',
]
for name in members:
    path = root/name
    if not path.is_file() or path.resolve() != path:
        raise ValueError(f'Missing or redirected R3 file: {name}')
with TemporaryDirectory(dir=package.parent) as scratch:
    staged = Path(scratch)/package.name
    with zipfile.ZipFile(staged,'x',zipfile.ZIP_DEFLATED) as archive:
        for name in sorted(members):
            target = 'BREATH-555-R3/' + name
            if name == 'checks/review.json':
                archive.writestr(target, json.dumps(result, indent=2))
            else:
                archive.write(root/name, target)
    with zipfile.ZipFile(staged) as archive:
        assert archive.testzip() is None
    staged.replace(package)
print(package,package.stat().st_size,hashlib.sha256(package.read_bytes()).hexdigest())
