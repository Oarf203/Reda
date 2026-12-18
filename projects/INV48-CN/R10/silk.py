"""Adjust local top legend in a fresh copy. Verify identical copper and pad geometry."""
import json,shutil,sys
from shapely import box,STRtree
from reda import hardware_ir
from reda.pcb import dfm,ibom
from reda.hardware_ir.document import Document,encode
from .copper import HERE,check,load_json,read,study,store,digest
from .route import name

def preflight(out):
    manifest=out/name/(name+'.eprj3')
    src=manifest.relative_to(HERE.parent).as_posix()
    ir=hardware_ir.read(HERE.parent,src)
    b,f=read(out)
    result=dfm.check(f,ir,b,{})
    return result,ibom.build(b,ir,src,ir['snapshot'])

def legend(ref,p):
    if ref=='U1':
        if p[2]=='ARC':return [p[0]-4,p[1],*p[2:4],p[4]-4,p[5]]
        if p[2]=='L':return [round(x*.967,4) if isinstance(x,(float,int)) else x for x in p]
    if ref=='U4':
        return [x*.95 if isinstance(x,(float,int)) and abs(x)==59.898 else x for x in p]
    if ref=='C20' and p[0]!='CIRCLE':
        return [p[0]-2,p[1],p[2],p[3]-2,p[4]]
    if ref=='R7':
        return [x*1.03 if isinstance(x,(int,float)) else x for x in p]
    if ref=='C5':
        # Shorten only the top corners of the nonpolar outline; retain lower brackets.
        side=1 if p[0]>0 else -1
        if p[1]==35.575 and p[2]=='L':return [side*77.307,21,'L',side*77.307,31]
        if p[2]=='ARC' and p[1]>0:return [side*77.307,31,'L',side*76,32]
        if p[2]=='L' and p[-1]==29.575:return [*p[:-1],21]
    return p

def annotate(out):
    base=HERE/'route-05'
    orig=load_json(base/'dfm.json')
    check(orig['warn']==67 and orig['fail']==0,'expected original findings')
    out.mkdir()
    shutil.copytree(base/name,out/name)
    b,f=read(out)
    from reda.ops import evidence
    parts=evidence.parse(f)['parts']
    families={p['footprint']:p['ref'] for p in parts if p['ref'] in ('C5','R7','U4','U1','C20')}
    lines=f.read_text('utf-8').splitlines(keepends=True)
    changes=[]
    ref=None
    for i,line in enumerate(lines):
        if not line.startswith(('{"type":"DOCHEAD"','{"type":"POLY"')):continue
        h,body=line.rstrip().split('||',1)
        if body=='|':continue
        item=json.loads(body.removesuffix('|'))
        if json.loads(h)['type']=='DOCHEAD':
            ref=families.get(item.get('uuid')) if item['docType']=='FOOTPRINT' else None
        elif ref and item.get('layerId')==3:
            p=item['path']
            updated=legend(ref,p)
            if p!=updated:
                changes.append(dict(family_example=ref,line=i+1,original=p,updated=updated))
                item['path']=updated
                lines[i]=h+'||'+encode(item)+'|\n'
    doc=Document(''.join(lines).encode('utf8'),'PCB')
    refs={r['subject'] for r in orig['findings'] if r['rule']=='text_pad'}
    obstacles=STRtree([p.shape for p in b.pads()]+list(b.bounds().values()))
    fixed=[]
    moves={}
    def rect(x,y,v):
        h=v['fontSize']
        return box(x,y,x+len(v['value'])*h*.79,y+h)
    labels=[v for _,v in doc.all('ATTR') if v.get('key')=='Designator' and v.get('valueVisible')]
    for v in labels:
        if v['value'] not in refs:fixed.append(rect(v['x'],v['y'],v))
    for v in labels:
        ref=v['value']
        if ref not in refs:continue
        check(v['origin']=='LEFT_BOTTOM' and v['angle']==0,'unexpected label')
        x0,y0=v['x'],v['y']
        for _,dx,dy in sorted((i*i+j*j,i*10,j*10) for i in range(-35,36) for j in range(-35,36)):
            region=rect(x0+dx,y0+dy,v)
            if len(obstacles.query(region,predicate='dwithin',distance=12)):continue
            if any(region.distance(q)<9 for q in fixed):continue
            if not b.outline.contains(region):continue
            fixed.append(region)
            moves[ref]=[dx,dy]
            v.update(x=x0+dx,y=y0+dy)
            break
    check(set(moves)==refs,'missing label')
    f.write_bytes(doc.render())
    g=study(out)
    old=load_json(base/'geometry.json')
    check(dict(g,sha256=old['sha256'])==old,'copper change')
    oldboard,_=read(base)
    newboard,_=read(out)
    check(oldboard.copper==newboard.copper and oldboard.parts==newboard.parts,'geometry changed')
    report,assembly=preflight(out)
    store(out/'silk.json',dict(changes=changes,moves_mil=moves,sha256=digest(f)))
    store(out/'geometry.json',g)
    store(out/'dfm.json',report)
    store(out/'ibom.json',assembly)
    print(report['status'],report['counts'],len(changes),moves,report['findings'][:2])

if __name__=='__main__':
    annotate(HERE/('route-%02d'%int(sys.argv[1])))
