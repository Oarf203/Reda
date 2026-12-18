"""Check R9 primary evidence. No stages, reviews, or previous snapshots are overwritten."""
from pathlib import Path
import sqlite3,json,hashlib,collections,math,csv
from contextlib import closing
from reda.schematic.workflow import inspect
from reda.core.jsonio import load_json,store
from reda.pipeline import stages,shared
from reda.checks import engineering
from reda.ops import evidence
here=Path(__file__).resolve().parent
p=here.parent
MAX_TURN=62  # Last turn in this frozen R9 evidence set.
def check(condition,reason):
    if not condition:raise ValueError(reason)
def digest(path):return hashlib.sha256(path.read_bytes()).hexdigest()
def scan():
    proof=inspect(p)
    revision=proof['artifacts']['native-schematic.json']
    check(revision=='929dcaca5ebad430fe135e7c6fbf33b9db9ddd2a77fc2e15d6bf47ee3393d010','new revision needs new report')
    check([proof[k] for k in ('pages','parts','nets','pins','pads')]==[4,75,53,255,285],'mismatched counts')
    check(proof['release']=='BLOCKED' and proof['hardware']=='UNVERIFIED','release state')
    for stage in stages.IDS[:5]:
        check(stages.read_stage(p,stage)['status']=='passed',stage)
    check(stages.read_stage(p,'P4')['native_revision']==revision,'P5 version')
    first=stages.read_stage(p,'P11')
    check(first['status']=='skipped' and first['evidence']['status']=='unverified','P12')
    for key,h in load_json(here/'pre-r9-P5.json')['artifacts'].items():check(digest(p/key)==h,'changed initial draft '+key)
    for key in ('P2','P3','P5','P6'):
        local=engineering.check(p,key)
        original=load_json(here/'layout-05/decoupling.json') if key=='P6' else load_json(here/'checks.json')[key]
        check(local==original and local['status']=='pass',key+' checker')
    check([r['ref'] for r in load_json(here/'before-c21/checks.json')['P5']['details'] if not r['ok']]==['C21'],'missing bad cap test')
    check(load_json(here/'before-c21/checks.json')['P3']['status']=='fail','160mA counterexample')
    check(load_json(here/'layout-04/decoupling.json')['status']=='fail','decoupling counterexample')
    layout=here/'layout-05'
    boardpath=layout/Path(proof['manifest']).parent.name/'pcb/PCB1.epcb2'
    pcb=evidence.parse(boardpath)
    check(len(pcb['pads'])==285 and {v['ref']+'.'+str(v['pin']):v['net'] for v in pcb['pads']}==load_json(p/'engineering-intent.json'),'placement nets')
    check(len(pcb['components'])==75 and pcb['components']['C3']['angle']==180,'placement orientation')
    for ref,a in load_json(layout/'readback.json')['placements_mil'].items():
        check(max(abs(pcb['components'][ref][k]-a[i]) for i,k in enumerate(('x','y')))<.05,ref)
    drc=load_json(layout/'native.json')['drc']
    check(drc['state']=='failed' and collections.Counter(v['errorType'] for v in drc['violations'])=={'No Connection':253},'unexpected layout state')
    link=load_json(here/'link.json')
    grid=link['nominal']
    check(len(grid)==45 and {(r['vin'],r['bulk'],r['target']) for r in grid}=={(v,b,w) for v in (20,24,30) for b in (22,47,100) for w in (4.8,12,24,36,48)},'model coverage')
    for r in grid+link['corners']:
        check(abs(r['mean']['p']/r['target']-1)<=.001 and r['max_residual']<1e-5,'energy / load convergence')
        for e,eta in r['estimated_efficiency_pct'].items():
            check(math.isclose(eta,100*r['mean']['p']/(r['mean']['front']*100/int(e)+r['aux'])),'efficiency')
    check(link['summary']['aux_stress']<88 and link['summary']['sense_stress_span']>.44,'missing stress cases')
    check(load_json(here/'interface.json')['cases']==65536,'state model')
    delivered=[]
    with closing(sqlite3.connect((p/'.pipeline/conversations.sqlite3').as_uri()+'?mode=ro',uri=True)) as db:
        for id_,stage,question,model,steps in db.execute('SELECT t.id,t.stage,t.question,t.model,s.data FROM turns t JOIN turn_tools s ON t.id=s.turn_id WHERE t.id>32 AND t.id<=? ORDER BY t.id',(MAX_TURN,)):
            if stage=='project':continue
            matches=[i for i,r in db.execute("SELECT id,result FROM dispatches WHERE parent='project' AND delivered IS NOT NULL AND target=? AND task=?",(stage,question)) if json.loads(r).get('steps')==json.loads(steps)]
            check(len(matches)==1 and model=='deepseek-flash','missing dispatch '+str(id_))
            delivered.append(dict(turn=id_,stage='P'+str(int(stage[1:])+1),id=matches[0],model=model,
                 tools=[dict(name=t['tool'],status=t['result'].get('status',t['status']),key=t['result'].get('key')) for t in json.loads(steps)]))
    outputs=[dict(r,display='P'+str(int(r['owner'][1:])+1)) for r in shared.operate(p,'project')['records'] if r['key'].startswith('INV48.R9')]
    keys={r['key'] for r in outputs}
    check({'INV48.R9BOARD','INV48.R9PART','INV48.R9PIN','INV48.R9IO','INV48.R9AUX','INV48.R9LAY'}<=keys,'records absent')
    check(keys<={t['key'] for d in delivered for t in d['tools']},'unmatched records')
    snapshots=[p/proof['manifest'],p/proof['bom'],boardpath,here/'link.json',here/'interface.json',layout/'native.json',layout/'layout.png',here/'selection.csv']
    summary=dict(manifest=proof['manifest'],revision=revision,pcb='UNROUTED',release='BLOCKED',hardware='UNVERIFIED',first_article='skipped',dispatches=len(delivered),records=len(outputs),status='R9 evidence replay only')
    return dict(summary=summary,dispatches=delivered,records=outputs,sha256={q.relative_to(p).as_posix():digest(q) for q in snapshots})
if __name__=='__main__':
    report=scan()
    target=here/'receipts.json'
    if target.exists():check(load_json(target)==report,'snapshot changed')
    else:store(target,report)
    print(report['summary'])
