"""Generate a local Specctra routing experiment from the immutable R9 copy."""
from pathlib import Path
from collections import defaultdict, Counter
from reda.ops import evidence
from reda.pcb.geometry import extract
from reda.pcb.audit import audit
from reda.pcb.rules import DEFAULTS
from reda.core.jsonio import store,load_json
from ..R9.audit import check,digest
import sys
from shapely.ops import unary_union,nearest_points

HERE=Path(__file__).resolve().parent
BASE=HERE.parent/'R9/layout-05'
HIGH=set('SEC1 SEC2 RAW BUS HVRET VHA VHB VLO GAH GAL GBH GBL DAH DAL DBH DBL SWA SWB ACOUT BLEED1 BLEED2 BLEED3'.split())
PRIMARY={'LV','PRI1','PRI2'}
BRIDGE={'BUS','HVRET','SWA','SWB','ACOUT','RAW','SEC1','SEC2'}
LAYERS={1:'TopLayer',2:'BottomLayer'}
RETURN_MM=[[(13.54,50),(17.5,46.04),(17.5,36)],
           [(17.5,46.04),(34.54,46.04),(34.54,42.99)],
           [(34.54,46.04),(51.54,46.04),(51.54,42.99)]]

def read(folder):
    path,=folder.rglob('*.epcb2')
    model=evidence.parse(path)
    model['components']={p['ref']:dict(p,placement=model['components'][p['ref']]) for p in model['parts']}
    b=extract(path,model)
    check(len(b.pads())==285 and not b.unknown,str(b.unknown))
    check({p.ref+'.'+p.pin:p.net for p in b.pads()}==load_json(HERE.parent/'engineering-intent.json'),'nets')
    return b,path

def study(folder):
    b,path=read(folder)
    nets=sorted(set(p.net for p in b.pads())-{''})
    check(len(nets)==53 and HIGH<=set(nets),'wrong domain')
    report=audit(b,dict(DEFAULTS,classes={n:'signal' for n in nets},**b.rules))
    hv,lv=[],[]
    for c in b.copper:
        check(c.net in nets or c.kind=='pad' and not c.net,'unknown copper')
        is_high=c.net in HIGH if c.net else c.center[1]*.0254>65
        (hv if is_high else lv).append(c.shape)
    a,d=map(unary_union,[lv,hv])
    report.update(sha256=digest(path),counts=dict(Counter(c.kind for c in b.copper)),
         release='BLOCKED',hardware='UNVERIFIED',min_projected_domain_gap_mm=a.distance(d)*.0254,
         nearest_mm=[[n*.0254 for n in p.coords[0]] for p in nearest_points(a,d)],
         power_widths_mil={n:sorted({c.width for c in b.copper if c.net==n and c.kind=='trace'}) for n in sorted(PRIMARY|BRIDGE|{'RTN'})},
         scope='Copper topology, native rule geometry, projected domain separation. No insulation or current rating.')
    return report

def generate(out):
    out.mkdir(exist_ok=False)
    baseline=study(BASE)
    check(baseline['open'],'missing negative control')
    store(out/'unrouted.json',baseline)
    b,_=read(BASE)
    nets=defaultdict(list)
    lib=[]
    places=[]
    shapes=[]
    for i,c in enumerate(b.pads()):
        x,y,X,Y=c.shape.bounds
        cx,cy=(x+X)/2,(y+Y)/2
        w,h=(X-x)/2,(Y-y)/2
        shapes.append(f'(padstack ps{i} '+''.join(
            f'(shape (rect {LAYERS[k]} {-w:.4f} {-h:.4f} {w:.4f} {h:.4f}))' for k in c.layers)+')')
        lib.append(f'(image I{i} (pin ps{i} 1 0 0))')
        places.append(f'(component I{i} (place A{i} {cx:.4f} {cy:.4f} front 0))')
        if c.net:nets[c.net].append(f'A{i}-1')
    netdata=[]
    for n,pads in sorted(nets.items()):
        netdata.append(f'(net {n} (pins {" ".join(pads)}))')
    for n in sorted(nets):
        width=36 if n in PRIMARY else 20 if n in BRIDGE else 12 if n in HIGH else 8
        gap=16 if n in HIGH else 6.4
        if out.name!='route-02' and n in {'DAH','DAL','DBH','DBL'}:
            width,gap=10,9
        if out.name=='route-05' and n in {'BUS','SEC1','SEC2','RAW','ACOUT'}:
            gap=62
        netdata.append(f'(class N{n} {n} (circuit (use_via via0)) (rule (width {width}) (clearance {gap})))')
    content=['(pcb R10 (parser (string_quote ") (space_in_quoted_tokens on)) (resolution mil 1000) (unit mil)',
        '(structure (layer TopLayer (type signal)) (layer BottomLayer (type signal))',
        '(boundary (rect pcb 0 0 9449 6299)) (boundary (path signal 0 0 0 0 6299 9449 6299 9449 0))',
        '(keepout gapT (rect TopLayer 0 2441 9449 2677)) (keepout gapB (rect BottomLayer 0 2441 9449 2677))',
        '(via via0) (rule (width 8) (clearance 6.4)))',
        '(placement',*places,')','(library',*lib,
        '(padstack via0 (shape (circle TopLayer 26)) (shape (circle BottomLayer 26)))',
        *shapes,')','(network',*netdata,'))']
    data='\n'.join(content)
    if out.name!='route-02':
        data=data.replace('9449 2677','9449 2658')
    if out.name in ('route-04','route-05'):
        wires=['(wire (path BottomLayer 56 '+' '.join(f'{v/.0254:.3f}' for pt in line for v in pt)+') (net RTN) (type protect))' for line in RETURN_MM]
        data=data[:-1]+'\n(wiring\n'+'\n'.join(wires)+'))'
        data=data.replace('0 2441','0 2430').replace('9449 2658','9449 2662')
    (out/'board.dsn').write_text(data,encoding='ascii')
    print('open nets',len(baseline['open']),'gap',baseline['min_projected_domain_gap_mm'])

if __name__=='__main__':
    generate(HERE/('route-%02d'%int(sys.argv[1])))
