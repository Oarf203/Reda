"""Generate the mainboard design from LCEDA offers. Independent acceptance data = P3 records."""
from pathlib import Path
import json,sys
from reda.pipeline import shared
from reda.schematic import tools
from reda.hardware_ir.expansion import expand
from reda.core.jsonio import store
here=Path(__file__).resolve().parent
root=here.parent
lib={}
for f in sorted(Path('tmp/r9lib').glob('*.json')):
    lib.update(json.loads(f.read_text('utf8')))
if not lib:
    lib=json.loads((here/'library.json').read_text('utf8'))
parts={}
offers={}
def place(ref,code,*nets):
    assert ref not in parts
    d=lib[code]
    assert set(d['pins'])=={str(i+1) for i in range(len(nets))},(ref,d['pins'])
    offers[code]={k:d[k] for k in ['code','mpn','package','pins','source']}
    parts[ref]=dict(candidates=[code],pins=d['pins'],nets={str(i+1):v for i,v in enumerate(nets)})
mcu=['']*48
for net,nums in {'V33':[1,20,21,24,36,48],'RTN':[19,23,35,47]}.items():
    for pin in nums:mcu[pin-1]=net
for pin,net in {30:'AH',27:'AL',31:'BH',28:'BL',26:'KILL',15:'RUN',16:'WD',17:'READY',7:'NRST',
                8:'VAC',9:'IAC',10:'VBUS',11:'TEMP',37:'SWDIO',38:'SWCLK',45:'BOOT'}.items():
    assert not mcu[pin-1]
    mcu[pin-1]=net
place('U1','C529355',*mcu)
for i,leg in enumerate('AB',2):
    place('U'+str(i),'C540888',leg+'H',leg+'L','V33','RTN','KILL','DT'+leg,'','V33','HVRET',
          'D'+leg+'L','VLO','','','SW'+leg,'D'+leg+'H','VH'+leg)
place('U4','C185857','FEN','PPA','RTN','PPB','DPB','V12','DPA','FEN')
for i,(ch,d,s) in enumerate([('AH','BUS','SWA'),('AL','SWA','HVRET'),('BH','BUS','SWB'),
                             ('BL','SWB','HVRET'),('PA','PRI1','RTN'),('PB','PRI2','RTN')],1):
    place(f'Q{i}','C3279021' if i<5 else 'C2566','G'+ch,d,s)
    place(f'R{i}','C17415','D'+ch,'G'+ch)
    place(f'R{i+6}','C17414','G'+ch,s)
for i in (1,2):
    place(f'D{i}','C672350','RAW',f'SEC{i}')
    place(f'D{i+2}','C672350',f'SEC{i}','HVRET')
for i,n in enumerate(['DTA','DTB','KILL','FEN','BOOT','RUN','NRST'],13):
    place(f'R{i}','C17621' if i<15 else 'C17513' if i<17 else 'C17414',n,'V33' if i in (15,19) else 'RTN')
chain=['BUS','BLEED1','BLEED2','BLEED3','HVRET']
for i in range(4):place(f'R{i+20}','C17929',*chain[i:i+2])
for i in range(1,10):place(f'C{i}',{5:'C1712',6:'C15850'}.get(i,'C49678'),'NRST' if i==7 else 'V33','RTN')
for i,(rail,ref) in enumerate([('V12','RTN'),('VHA','SWA'),('VHB','SWB'),('VLO','HVRET'),('VLO','HVRET')]):
    place(f'C{10+2*i}','C49678',rail,ref)
    place(f'C{11+2*i}','C1712',rail,ref)
place('C20','C2960279','LV','RTN')
place('C21','C49332853','BUS','HVRET')
place('C22','C270268','BUS','HVRET')
place('C23','C2686079','ACOUT','SWB')
for i,pair in enumerate(['LV RTN','PRI1 LV PRI2','SEC1 SEC2','RAW BUS','SWA ACOUT','ACOUT SWB',
                         'BUS HVRET','VHA SWA','VHB SWB','VLO HVRET','V12 RTN','V33 RTN'],1):
    place(f'J{i}',{2:'C72334',3:'C7435784',4:'C7435784',5:'C7435784',6:'C7435784',7:'C7435784'}.get(i,'C8465'),*pair.split())
place('J13','C54876673','VAC','IAC','VBUS','TEMP','RTN','V33','RTN','')
place('J14','C54876673','PPA','PPB','FEN','KILL','RUN','WD','READY','RTN')
place('J15','C54876673','V33','SWDIO','SWCLK','NRST','RTN','','','')
design=dict(parts=parts,offers=offers)
ir=expand(design,root)
expected={}
for key in ('PIN','IO'):
    row=shared.operate(root,'project','lookup_record',dict(key='INV48.R9'+key))
    assert row['owner']=='P2'
    for line in row['value'].strip().splitlines():
        ref,*nets=line.split()
        for i,net in enumerate(nets,1):
            pin=f'{ref}.{i}'
            assert pin not in expected
            expected[pin]='' if net=='NC' else net
actual={k+'.'+num:net for k,v in parts.items() for num,net in v['nets'].items()}
diff=[(k,actual.get(k),expected.get(k)) for k in actual.keys()|expected.keys() if actual.get(k)!=expected.get(k)]
assert not diff,diff[:25]
print(len(parts),len(expected),len(ir['nets']),len(offers))
if '--save' in sys.argv:
    store(here/'library.json',{k:lib[k] for k in sorted(offers)})
    for name,data in [('record_intent',expected),('prepare_design',design)]:
        print(tools.execute(root,name,dict(data=json.dumps(data),**({'previous':'849f8278e6b060f2034404bef8a6b791f0341bbbc533e3ef8b892e6d974897f0'} if name=='prepare_design' and (root/'design.json').exists() else {})))['revision'])

