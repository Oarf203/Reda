"""Identity, file budgets, ENET adaptation and same-design representation checks."""
from collections import Counter, defaultdict

from reda.core.digest import fingerprint, sha
from reda.core.jsonio import load_json
from reda.checks.topology import from_netlist
from .fab_io import read_file

FORMATS = {
    'native': ('.eprj3','.epro','.epro2','.epru','.epcb','.esch','.kicad_sch','.kicad_pcb','.esch2','.epcb2'),
    'vector': ('.pdf','.svg'),
    'raster': ('.png','.jpg','.jpeg','.bmp'),
    'fabrication': ('.csv','.tsv','.zip','.xlsx'),
    'enet': ('.enet.json', '.enet'),
    'mechanical': ('.step','.stp','.dxf'),
}


def identify(path):
    name=path.name.casefold()
    if name=='flyingprobetesting.json':
        return 'fabrication'
    for kind,suffixes in FORMATS.items():
        if name.endswith(suffixes):
            return kind
    raise ValueError('未支持的工程文件格式')


def inventory(entries):
    if not 1<=len(entries)<=16:
        raise ValueError('一次选择 1–16 个文件')
    sources=[]
    size=0
    for i,(path,kind) in enumerate(entries,1):
        if path.suffix.lower()=='.eprj3':
            from .native_io import sources as folder
            files=folder(path)
            digest=fingerprint({k:sha(v) for k,v in files.items()})
            count=sum(map(len,files.values()))
        else:
            raw=read_file(path,limit=100*1024**2)
            count=len(raw)
            digest=sha(raw)
        size+=count
        if size>192*1024**2:
            raise ValueError('资料合计超过 192 MiB')
        sources.append(dict(id=f's{i}',kind=kind,name=path.name,sha256=digest,bytes=count))
    return sources


def enet(path):
    board=from_netlist(load_json(path))
    parts=[dict(ref=r,mpn=p['mpn'],value=p['value'],footprint=p['footprint_name'])
           for r,p in board.parts.items()]
    pins=[dict(ref=r,pin=n,net=net,name=board.parts[r]['pin_names'].get(n,''))
          for r,pads in board.pins.items() for n,net in pads.items()]
    return dict(parts=parts,pins=pins,issues=[])


def mechanical(path):
    """Inventory only: do not infer clearance from an entity count or a name."""
    data=read_file(path,limit=32*1024**2).decode('latin-1')
    if path.suffix.lower()=='.dxf':
        lines=data.splitlines()
        if not lines or len(lines)>500000 or 'SECTION' not in data or 'EOF' not in data:
            raise ValueError('不支持的 DXF，需文本图元')
        counts=Counter(b.strip() for a,b in zip(lines[0::2],lines[1::2])
                       if a.strip()=='0' and b.strip() in ('LINE','LWPOLYLINE','CIRCLE','ARC','INSERT'))
    else:
        if not data.startswith('ISO-10303-21;') or 'END-ISO-10303-21;' not in data:
            raise ValueError('未识别 STEP 交换格式')
        counts={k:data.count(k+'(') for k in ('MANIFOLD_SOLID_BREP','CARTESIAN_POINT','ADVANCED_FACE')}
    return dict(entities=dict(counts),issues=['仅识别机械图元；请在装配检查中绑定单位、实体及位姿'])


def alignment(first, second):
    """Compare two single-page geometry bags; calibrating on a reference isn't blind scoring."""
    def axes(lines):
        if not lines or len({r.get('page') for r in lines})!=1:
            return None
        coords=[p for r in lines for p in (r['a'],r['b'])]
        def bounds(values):
            a,b=min(values),max(values)
            return (a,b-a)
        return [bounds(v) for v in zip(*coords)]
    sa,sb=axes(first),axes(second)
    if not sa or not sb or not all(w for _,w in sa+sb):
        return None
    def bag(lines,scale,offset):
        def point(xy):
            return tuple(round(x*k+t,3) for x,k,t in zip(xy,scale,offset))
        return Counter(tuple(sorted((point(r['a']),point(r['b'])))) for r in lines)
    target=bag(second,[1,1],[0,0])
    trials=[]
    for dx,dy in ((1,1),(1,-1),(-1,1),(-1,-1)):
        k=[d*b[1]/a[1] for a,b,d in zip(sa,sb,(dx,dy))]
        if abs(abs(k[0])-abs(k[1]))>max(map(abs,k))*1e-5:
            continue
        offset=[b[0]-a[0]*s+(b[1] if s<0 else 0) for a,b,s in zip(sa,sb,k)]
        count=sum((bag(first,k,offset)&target).values())
        trials.append(dict(scale=k,offset=offset,matched=count))
    if not trials:
        return None
    ranked=sorted(trials,key=lambda x:-x['matched'])
    return dict(**ranked[0],unique=ranked[0]['matched']>ranked[1]['matched'],
                original=len(first),observed=len(second),precision=0.001,calibrated=True)


def compare_parts(left,right):
    def index(data):
        out=defaultdict(set)
        for p in data:
            if p.get('ref'):
                val=(str(p.get('mpn') or ''),str(p.get('footprint') or ''))
                out[p['ref']].add(val)
        return out
    a,b=index(left),index(right)
    mismatches=[]
    for ref in sorted(a.keys() & b.keys()):
        for i,key in enumerate(('mpn','footprint')):
            x,y=({r[i] for r in rows if r[i]} for rows in (a[ref],b[ref]))
            if x and y and x!=y:
                mismatches.append(dict(ref=ref,field=key,left=sorted(x),right=sorted(y)))
    return dict(matched=len(a.keys() & b.keys()),missing=sorted(a.keys()-b.keys()),
                extra=sorted(b.keys()-a.keys()),differences=mismatches)


def witness(original, observed, fit):
    """Attach declared wire identities to a separate overlay, never to the blind reconstruction."""
    def edge(line,scale,offset):
        def point(pair):
            return tuple(round(x*k+t,3) for x,k,t in zip(pair,scale,offset))
        return tuple(sorted((point(line['a']),point(line['b']))))
    wires=defaultdict(list)
    for i,line in enumerate(original['segments']):
        wires[edge(line,fit['scale'],fit['offset'])].append(i)
    overlay={}
    for i,line in enumerate(observed['segments']):
        matches=wires.get(edge(line,(1,1),(0,0)),[])
        if len(matches)==1 and line['a']!=line['b']:
            w=original['segments'][matches[0]]
            overlay[i]=dict(index=matches[0],net=w.get('net'),group=w.get('group'))
    decisions=[]
    for c in observed.get('topology',{}).get('candidates',[]):
        if not c['unresolved']:
            continue
        rows=[overlay.get(i,{}) for i in c['segments']]
        nets={r.get('net') for r in rows}
        groups={r.get('group') for r in rows}
        rule='unknown'
        if all(nets) and len(nets)>1:
            rule='do_not_join'
        elif len(groups)==1 and all(groups) and len(nets)==1:
            rule='same_wire'
        decisions.append(dict(**c,reference=rule,refs=rows))
    return dict(segments=[dict(segment=i,**row) for i,row in overlay.items()],junctions=decisions,
                scope='calibrated_reference_only',independent=False)
