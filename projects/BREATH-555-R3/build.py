"""Rebuild R3 in the local EDA using a separate workspace and the old board's libraries."""
from pathlib import Path
import sys, json, base64, shutil, time, zipfile

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parents[1]))
from reda.ops.driver import call
NAME = 'BREATH-555-R3'
eda = ROOT / NAME
manifest = eda / (NAME + '.eprj3')
src = Path.home() / 'Documents/LCEDA-Pro/projects/BREATH-555'
proof = ROOT / 'checks'
fab = ROOT / 'fab'
for folder in (proof, fab):
    folder.mkdir(exist_ok=True)

def dump(file, data):
    file.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf8')

def run(script, args=None):
    session = call('open', '--headless', '--path', manifest, timeout=75)
    sid = session['sessionId']
    assert Path(session['path']).resolve() == manifest
    try:
        v = call('invoke', '--session', sid, '--code-file', ROOT / script,
                 '--args', json.dumps(args or {}, separators=(',', ':')),
                 '--timeout', '360000', timeout=380)
        for key, data in v.pop('files', {}).items():
            file = (proof if key.endswith('.json') else fab) / key
            file.write_bytes(base64.b64decode(data))
        print(str({k:x for k,x in v.items() if k!='geometry'})[:1350], flush=True)
        dump(proof / (script + '.json'), v)
        return v
    finally:
        call('session', 'close', '--session', sid)

def seed():
    for sess in call('session','list'):
        if sess.get('headless') and sess.get('origin') == 'cli' and Path(sess.get('path','')).resolve()==manifest and sess.get('status')=='alive':
            call('session','close','--session',sess['sessionId'])
    for rel in ['sch/Schematic1/P5.esch2','pcb/PCB1.epcb2']:
        lines = (src/rel).read_text(encoding='utf-8-sig').splitlines()
        pos = max(i for i,l in enumerate(lines) if l.startswith('{"type":"DOCHEAD"'))
        out = lines[:pos]
        for line in lines[pos:]:
            kind = json.loads(line.split('||',1)[0])['type']
            if rel.startswith('sch'):
                if kind=='COMPONENT' and 'pid8a0e77bacb214e' not in line:
                    break
            elif kind in ('COMPONENT','ATTR','POLY','PAD_NET','VIA','LINE','NET'):
                continue
            out.append(line)
        (eda/rel).write_text('\n'.join(out)+'\n',encoding='utf8')

codes = dict(charger=16581,timer=7707,dual=398360,usb=9900062935,ph=9900095162,
             red=2295,green=2297,c10=22467951,c100=3856063,r10=269742,r100=269740,
             r470=269542,r51=269748,r1=269744)
rows = [
    # designator, part, pin nets in numerical order, schematic x/y, PCB x/y in mil
    ('U3','dual','BUF BUF RAMP GND DIM FB DRIVE BAT',920,290,2050,750),
    ('U1','charger','TEMP PROG GND USB BAT FULL CHG USB GND',500,700,790,870),
    ('U2','timer','GND RAMP - BAT CTRL RAMP DIS BAT',500,290,1390,750),
    ('J1','usb','GND USB CC1 - - - USB GND GND USB CC2 - - - USB GND GND',150,700,270,1010),
    ('J2','ph','BAT GND',840,740,890,140),
    ('J3','ph','NTC GND',1030,740,430,140),
    ('D1','red','USB RED',1250,760,680,1260),
    ('D2','green','USB GRN',1250,650,920,1260),
    ('D3','red','DRIVE FB',1360,270,2350,910),
    ('R1','r10','BAT DIS',120,410,1470,1110),
    ('R2','r100','DIS T1',120,310,1260,1110),
    ('R9','r100','T1 T2',120,210,1260,980),
    ('R10','r100','T2 RAMP',120,110,1130,830),
    ('C1','c10','RAMP GND',330,110,1300,530),
    ('C2','c100','CTRL GND',520,110,1530,970),
    ('C3','c100','BAT GND',700,110,1280,865),
    ('C4','c10','USB GND',350,540,915,550),
    ('C5','c100','USB GND',530,540,905,660),
    ('C6','c10','BAT GND',720,540,905,1080),
    ('C7','c100','BAT GND',880,110,1930,960),
    ('R4','r51','PROG GND',700,660,710,660),
    ('R5','r51','CC1 GND',120,540,300,1250),
    ('R6','r51','CC2 GND',120,630,295,770),
    ('R7','r1','CHG RED',1450,760,680,1380),
    ('R8','r1','FULL GRN',1450,650,920,1380),
    ('R11','r10','BUF MID',760,430,1870,525),
    ('R12','r10','MID DIM',955,430,2080,525),
    ('R13','r10','DIM GND',1150,430,2300,525),
    ('R3','r470','FB GND',1160,110,2210,1100),
    ('R14','r51','BAT FB',1160,210,1800,1200),
    ('R15','r10','BAT FB',1160,310,2010,1200),
    ('R16','r100','DRIVE FB',1360,155,2350,755),
    ('R17','r51','USB DIV',910,540,300,570),
    ('R18','r1','DIV TEMP',1090,540,520,570),
    ('R19','r470','TEMP NTC',1280,540,520,430),
]
intent = {f'{d}.{i}':n if n!='-' else '' for d,k,nets,*_ in rows for i,n in enumerate(nets.split(),1)}
dump(proof/'intent.json',intent)
parts = {d:['C'+str(codes[k]),x,y] for d,k,_,x,y,*rest in rows}
place = {r[0]:r[-2:] for r in rows}
place.update(C3=[1355,963], R2=[1170,1170], R9=[1100,994], R10=[1100,830], C7=[2015,965])

def separate():
    # The editor inserts only unit A. Place the second local unit with its own ID.
    import secrets
    path=eda/'sch/Schematic1/P5.esch2'
    rows=[]
    for line in path.read_text(encoding='utf-8-sig').splitlines():
        head,data=line.removesuffix('|').split('||',1)
        rows.append((json.loads(head),json.loads(data) if data else None))
    start=max(i for i,(h,b) in enumerate(rows) if h['type']=='DOCHEAD')
    parts=[h['id'] for h,b in rows[start:] if h['type']=='COMPONENT' and b and b.get('partId')=='TLV9002IDR.1']
    assert len(parts)==1
    orig=parts[0]
    assert not any(h['type']=='COMPONENT' and b and b.get('partId')=='TLV9002IDR.2' for h,b in rows[start:])
    new=secrets.token_hex(8)
    extra=[]
    wires=[b['lineGroup'] for h,b in rows[start:] if h['type']=='LINE' and b][:8]
    for h,b in rows[start:]:
        if not b:continue
        if h.get('id')==orig or b.get('parentId')==orig:
            a=b.copy()
            if a.get('x') is not None:a['x']-=190
            if h.get('id')==orig:
                a['partId']='TLV9002IDR.2'
            else:
                a['parentId']=new
                if a.get('key')=='Unique ID':a['value']='gge3101'
            extra.append((dict(h,id=new if h.get('id')==orig else secrets.token_hex(8)),a))
        if b.get('lineGroup') in wires[5:]:
            b['startX']-=190
            b['endX']-=190
        if b.get('parentId') in wires[5:]:b['x']-=190
        if b.get('key')=='NET' and b.get('x') is not None:
            if any(l and l.get('lineGroup')==b.get('parentId') and l['endX']<l['startX'] for _,l in rows[start:]):
                b['align']='RIGHT_BOTTOM'
    rows+=extra
    enc=lambda val:json.dumps(val,ensure_ascii=False,separators=(',',':'))
    path.write_text(''.join(enc(h)+'||'+(enc(b) if b is not None else '')+'|\n' for h,b in rows),encoding='utf8')

def clean_sheet():
    import secrets
    path=eda/'sch/Schematic1/P5.esch2'
    lines=path.read_text(encoding='utf-8-sig').splitlines()
    start=max(i for i,l in enumerate(lines) if l.startswith('{"type":"DOCHEAD"'))
    doc=[]
    for line in lines[start:]:
        head,data=line.removesuffix('|').split('||',1)
        if data:doc.append((json.loads(head),json.loads(data)))
    coords={'U3':(790,315),'U1':(400,695),'U2':(370,325),'J1':(145,685),
            'J2':(625,755),'J3':(770,755),'D1':(910,755),'D2':(910,675),
            'R7':(1060,755),'R8':(1060,675),'R4':(580,660),
            'R5':(125,540),'R6':(265,540),'C4':(405,540),'C5':(545,540),
            'C6':(685,540),'R17':(825,540),'R18':(965,540),'R19':(1090,540),
            'R1':(120,415),'R2':(120,320),'R9':(120,225),'R10':(120,115),
            'C1':(260,115),'C2':(400,115),'C3':(290,435),'C7':(950,435),
            'R11':(530,435),'R12':(675,435),'R13':(815,435),
            'R14':(610,215),'R15':(755,215),'R16':(910,215),'R3':(1055,215),
            'D3':(1020,325)}
    names={b['parentId']:b['value'] for h,b in doc if b.get('key')=='Designator'}
    shifts={}
    for h,b in doc:
        if h['type']=='COMPONENT' and h['id'] in names and names[h['id']] in coords:
            x,y=(585,315) if b['partId']=='TLV9002IDR.2' else coords[names[h['id']]]
            shifts[h['id']]=(x-b['x'],y-b['y'])
    for h,b in doc:
        key=b.get('parentId',h.get('id'))
        if key in shifts and b.get('x') is not None and b.get('y') is not None:
            dx,dy=shifts[key]
            b['x']+=dx
            b['y']+=dy
    geom=json.loads((proof/'sch.js.json').read_text(encoding='utf8'))['geometry']
    templates={h['type']:b for h,b in doc if h['type'] in ('WIRE','LINE') or b.get('key')=='NET'}
    doc=[(h,b) for h,b in doc if h['type'] not in ('WIRE','LINE') and b.get('key')!='NET']
    def put(kind,body):
        uid=secrets.token_hex(8)
        doc.append((dict(type=kind,ticket=doc[0][0]['ticket'],id=uid),body))
        return uid
    for d,_,_,x0,y0,*_ in rows:
        for num,_,px,py,side in geom[d]:
            net=intent[d+'.'+num]
            if not net:continue
            x,y=(585,315) if d=='U3' and num in '567' else coords[d]
            x+=px-x0
            y+=py-y0
            dx,dy={'left':(-20,0),'right':(20,0),'top':(0,20),'bottom':(0,-20)}[side]
            group=put('WIRE',dict(templates['WIRE'],zIndex=len(doc)))
            put('LINE',dict(templates['LINE'],lineGroup=group,startX=x,startY=y,endX=x+dx,endY=y+dy))
            put('ATTR',dict(templates['ATTR'],parentId=group,value=net,x=x+dx,y=y+dy,
                            align='RIGHT_BOTTOM' if dx<0 else 'LEFT_BOTTOM',zIndex=len(doc)))
    enc=lambda v:json.dumps(v,ensure_ascii=False,separators=(',',':'))
    path.write_text('\n'.join(lines[:start]+[enc(h)+'||'+enc(b)+'|' for h,b in doc])+'\n',encoding='utf8')

def verify():
    from reda.checks.netlist import check
    v=check(proof/'actual.json',proof/'intent.json')
    print(v)
    dump(proof/'netlist.json',v)
    if v['status']!='pass':raise ValueError('net mismatch')

for action in sys.argv[1:]:
    if action=='seed':
        seed()
    elif action=='separate':
        separate()
    elif action=='clean':
        clean_sheet()
    elif action=='verify':
        verify()
    elif action=='blank':
        rel='pcb/PCB1.epcb2'
        lines=(src/rel).read_text(encoding='utf-8-sig').splitlines()
        start=max(i for i,l in enumerate(lines) if l.startswith('{"type":"DOCHEAD"'))
        lines=lines[:start]+[l for l in lines[start:] if json.loads(l.split('||')[0])['type'] not in ('COMPONENT','ATTR','POLY','PAD_NET','VIA','LINE','NET')]
        (eda/rel).write_text('\n'.join(lines)+'\n',encoding='utf8')
    elif action in ('sch','add','wire'):
        v=run('sch.js',dict(parts=parts,nets=intent,action=action))
        if v.get('error'): break
    elif action in ('pcb','layout','export','check'):
        v=run('pcb.js',dict(place=place,action=action))
        if v.get('error'): break
