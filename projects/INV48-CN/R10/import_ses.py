"""Import only recognised traces and vias from our router, never SES placement."""
import re,sys,shutil
from reda.hardware_ir.edit import Revision
from .copper import HERE,BASE,read,study,check,store,load_json,digest
from .route import name

def build(out):
    src=BASE/name
    board,path=read(BASE)
    check(digest(path)==load_json(out/'unrouted.json')['sha256'],'baseline mismatch')
    netnames=set(c.net for c in board.pads())-{''}
    slot=out/name
    shutil.copytree(src,slot)
    pcb=path.relative_to(src).as_posix()
    rev=Revision(slot,dict(pcb=pcb,components=board.parts,geometry={pcb:{}},nets=netnames))
    ses=(out/'board.ses').read_text('utf8')
    check('(resolution mil 1000)' in ses and ses.count('(network_out')==1,'resolution')
    groups=re.split(r'\(net\s+(\w+)\s+',ses.split('(network_out')[1])
    count=0
    for n,block in zip(groups[1::2],groups[2::2]):
        check(n in netnames,n)
        for layer,width,coords in re.findall(r'\(path\s+(TopLayer|BottomLayer)\s+(\d+)\s+([\s\d-]+)\)',block):
            values=[int(x)/1000 for x in coords.split()]
            check(len(values)%2==0,'path')
            rev.route_pcb(n,[values[i:i+2] for i in range(0,len(values),2)],int(width)/1000,
                          1 if layer=='TopLayer' else 2)
            count+=1
        for x,y in re.findall(r'\(via\s+via0\s+(\d+)\s+(\d+)\s*\)',block):
            rev.add_via(n,int(x)/1000,int(y)/1000,26,12)
            count+=1
    check(count==ses.count('(wire')+ses.count('(via ') and count>0,'unrecognized routing')
    data=rev.board.render().replace(b'R9   /   PLACEMENT STUDY ONLY',b'R10   /   ROUTING STUDY ONLY')
    (slot/pcb).write_bytes(data)
    r=study(out)
    store(out/'geometry.json',r)
    print(r['counts'],r['min_projected_domain_gap_mm'],r['open'],r['failures'][:20],r['unknown'])

if __name__=='__main__':
    build(HERE/('route-%02d'%int(sys.argv[1])))
