"""Replay local evidence; never change the pipeline or issue release credentials."""
import sqlite3,json,itertools
from contextlib import closing
from shapely.ops import nearest_points
from reda.pipeline import stages,shared
from ..R9 import review
from .copper import BASE,HERE,BRIDGE,HIGH,read,study,check,digest,load_json,store
from .silk import preflight
from .system import evaluate
from .route import name

P=HERE.parent
FINAL=HERE/'route-06'

def dispatch():
    records=[r for r in shared.operate(P,'project')['records'] if r['key'].startswith('INV48.R10')]
    keys={r['key']:r['owner'] for r in records}
    receipts=[]
    with closing(sqlite3.connect((P/'.pipeline/conversations.sqlite3').as_uri()+'?mode=ro',uri=True)) as db:
        turns={i:(stage,model,task,json.loads(steps)) for i,stage,model,task,steps in db.execute(
            'SELECT t.id,t.stage,t.model,t.question,s.data FROM turns t JOIN turn_tools s ON s.turn_id=t.id WHERE t.id BETWEEN 63 AND 72')}
        for i in range(63,73,2):
            stage,model,task,steps=turns[i]
            master,owner,_,tools=turns[i+1]
            check(master=='project' and model==owner=='deepseek-flash','model')
            check(any(x['tool']=='delegate' and x['status']=='completed' and x['result']['stage_key']==stage for x in tools),'delegate')
            key,=[x['result']['key'] for x in steps if x['tool']=='publish_record' and x['status']=='completed']
            check(keys.get(key)==stage,'record owner')
            match,=[k for k,r in db.execute("SELECT id,result FROM dispatches WHERE parent='project' AND target=? AND task=? AND delivered IS NOT NULL",(stage,task)) if json.loads(r)['steps']==steps]
            receipts.append(dict(id=match,worker_turn=i,parent_turn=i+1,stage='P'+str(int(stage[1:])+1),
                            model=model,key=key,tools=[x['tool'] for x in steps]))
    check(len(keys)==len(receipts)==5 and {r['stage'] for r in receipts}=={'P8','P9','P10','P11','P13'},'coverage')
    return dict(dispatches=receipts,records=records)

def spacing(board):
    groups={n:g for g,names in [('A','SWA VHA DAH GAH'),('B','SWB VHB DBH GBH'),
                              ('return','HVRET VLO DAL DBL GAL GBL')] for n in names.split()}
    nearest={}
    items=[c for c in board.copper if c.net in HIGH]
    for a,b in itertools.combinations(items,2):
        if groups.get(a.net,a.net)==groups.get(b.net,b.net):continue
        layers=sorted(set(a.layers)&set(b.layers))
        if not layers:continue
        k=' / '.join(sorted((a.net,b.net)))
        gap=a.shape.distance(b.shape)*.0254
        if k in nearest and nearest[k]['gap_mm']<=gap:continue
        pts=[list(q.coords[0]) for q in nearest_points(a.shape,b.shape)]
        nearest[k]=dict(pair=k,gap_mm=gap,points_mil=pts,layers=layers,
                        power_pair=a.net in BRIDGE and b.net in BRIDGE)
    return sorted(nearest.values(),key=lambda x:x['gap_mm'])

def run():
    check(review.evaluate()==load_json(BASE.parent/'review.json'),'R9 changed')
    state=[stages.read_stage(P,s)['status'] for s in stages.IDS]
    check(state==['passed']*5+['pending']*6+['skipped','pending'],'new pipeline state requires re-review')
    result=dispatch()
    check(load_json(HERE/'route-02/geometry.json')['open']==['DAH','DAL','DBH','DBL'],'negative control')
    check(load_json(HERE/'route-05/dfm.json')['warn']==67,'legend negative control')
    geom=study(FINAL)
    check(geom==load_json(FINAL/'geometry.json') and geom['status']=='PASS' and
          len(geom['nets'])==53 and all(v['islands']==1 for v in geom['nets'].values()),'connectivity')
    native=load_json(FINAL/'native.json')
    check(native['pcb_sha256']==geom['sha256'] and native['drc']['state']=='passed'
          and native['drc']['totalCount']==0 and native['drc']['violations']==[],'native DRC')
    board,_=read(FINAL)
    old,_=read(HERE/'route-05')
    check(board.copper==old.copper and board.parts==old.parts,'legend mutated copper')
    src=BASE/name
    for f in (src/'sch').rglob('*'):
        if f.is_file():check(digest(f)==digest(FINAL/name/f.relative_to(src)),'schematic')
    dfm,ibom=preflight(FINAL)
    check(dfm==load_json(FINAL/'dfm.json') and dfm['status']=='PASS','DFM')
    check(ibom==load_json(FINAL/'ibom.json') and ibom['summary']['parts']==75,'BOM')
    control=load_json(HERE/'control.json')
    for n,h in control['sha256'].items():check(digest(HERE/n)==h,'rerun host control test')
    check(control['carriers']==200000 and control['injected_fault_masks']==16380,'control test coverage')
    check(evaluate()==load_json(HERE/'system.json'),'external blocks')
    gaps=spacing(board)
    summary=dict(pcb=geom['sha256'],drc=0,dfm=dfm['status'],nets=53,**geom['counts'],
                 domain_gap_mm=geom['min_projected_domain_gap_mm'],
                 power_gap_mm=min(v['gap_mm'] for v in gaps if v['power_pair']),
                 gate_gap_mm=min(v['gap_mm'] for v in gaps if any(n in v['pair'].split(' / ') for n in ['DAH','DAL','DBH','DBL','GAH','GAL','GBH','GBL','VLO','VHA','VHB'])),
                 display_status=state,first_article='skipped',hardware='UNVERIFIED',release='BLOCKED')
    tracked=[f for f in FINAL.rglob('*') if f.is_file()]+[HERE/n for n in ('control.json','system.json','system.py','copper.py','silk.py','audit.py','import_ses.py','native.py','route.js','route.py')]
    result.update(summary=summary,same_layer_pairs=gaps,
                  sha256={f.relative_to(HERE).as_posix():digest(f) for f in sorted(tracked)})
    dst=HERE/'receipts.json'
    if dst.exists():check(load_json(dst)==result,'evidence snapshot mismatch')
    else:store(dst,result)
    print(summary)

if __name__=='__main__':run()
