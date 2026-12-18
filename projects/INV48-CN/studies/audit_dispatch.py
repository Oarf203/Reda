"""Read-only replay of the INV48-CN research dispatch and R8 numerical evidence."""
from contextlib import closing
from hashlib import sha256
import json
from math import isclose
from pathlib import Path
import sqlite3

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / '.pipeline'


def require(ok, detail):
    if not ok:
        raise ValueError(detail)


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def read(path):
    return json.loads(path.read_text('utf-8'))


def simulate_audit():
    source = ROOT / 'studies/r8-balance.json'
    points = read(source)['points']
    rated = [x for x in points if x['target_w'] == 48]
    expected = {(bus, bulk, l, c, watts)
                for bus in (360,380,400) for bulk in (22,47,100)
                for l,c in [(6,.68),(5.4,.612),(5.4,.748),(6.6,.612),(6.6,.748)]
                for watts in ([4.8,12,24,36,48] if l == 6 else [4.8,48])}
    require(len(points)==117 and len(rated)==45, 'R8 point count changed')
    require({tuple(x[k] for k in ('bus_v','bulk_uf','l_mh','c_uf','target_w'))
             for x in points} == expected, 'R8 coverage changed')
    for x in rated:
        ratio = 1+x['post_w']/x['mean']['w']
        require(isclose(94/ratio,x['overall_at_94_pct']) and
                isclose(88*ratio,x['min_front_pct']), 'R8 loss arithmetic')
    def bounds(values):
        return [min(values),max(values)]
    return dict(sha256=digest(source),points=len(points),rated=len(rated),
                max_thd_pct=max(x['thd_2_40_pct'] for x in points),
                max_inductor_peak_a=max(x['l_peak_a'] for x in points),
                max_temporal_span_v=max(x['tail_span_v'] for x in points),
                efficiency_at_94_pct=bounds([x['overall_at_94_pct'] for x in rated]),
                efficiency_at_92_pct=bounds([92*x['overall_at_94_pct']/94 for x in rated]),
                min_front_worst_pct=max(x['min_front_pct'] for x in rated))


def connect(name):
    db=sqlite3.connect((DB/name).as_uri()+'?mode=ro',uri=True)
    db.row_factory=sqlite3.Row
    return closing(db)


def audit():
    dispatch=[]
    names=['P'+str(i) for i in range(1,6)]
    with connect('conversations.sqlite3') as db:
        for master in (21,27):
            def turn(number):
                row=db.execute('SELECT t.*,s.data FROM turns t JOIN turn_tools s ON s.turn_id=t.id WHERE t.id=?',
                               (number,)).fetchone()
                require(row and row['model']=='deepseek-flash','model or turn mismatch')
                return row,json.loads(row['data'])
            parent,steps=turn(master)
            require(parent['stage']=='project' and [x['result']['stage'] for x in steps
                    if x['tool']=='delegate' and x['status']=='completed']==names,'dispatch order')
            for i,label in enumerate(names):
                stage=f'P{i}'
                child,tools=turn(master-5+i)
                require(child['stage']==stage,'worker order')
                matches=db.execute('SELECT id,result FROM dispatches WHERE parent=? AND target=? AND task=? AND delivered IS NOT NULL',
                                   ('project',stage,child['question'])).fetchall()
                row,=[r for r in matches if json.loads(r['result']).get('steps')==tools]
                if master==21:
                    published,=[n for n,t in enumerate(tools) if t['tool']=='publish_record'
                               and t['result'].get('key')=='INV48.'+label and t['status']=='completed']
                    require(any(t['tool']==('check_netlist' if i==4 else 'check_review')
                                and t['status']==('failed' if i==4 else 'passed')
                                for t in tools[published+1:]),'no validation after publication')
                else:
                    require(any(t['tool']=='request_change' and t['status']=='proposed' for t in tools),'no correction')
                dispatch.append(dict(master_turn=master,worker_turn=child['id'],display=label,storage=stage,
                                     dispatch_id=row['id'],model=child['model'],completed=child['created'],
                                     tools=[dict(name=t['tool'],status=t['result'].get('status',t['status']),
                                                 **({'file':t['file']} if 'file' in t else {})) for t in tools]))
    revisions=[]
    with connect('shared.sqlite3') as db:
        for i,label in enumerate(names):
            key='INV48.'+label
            row=db.execute('SELECT * FROM records WHERE key=? ORDER BY version DESC LIMIT 1',(key,)).fetchone()
            change=db.execute('SELECT * FROM changes WHERE key=? AND base=1 AND status=?',(key,'closed')).fetchone()
            require(change and row and row['version']==2 and row['value']==change['value']
                    and row['owner']==change['origin']==f'P{i}',key+' revision mismatch')
            state=read(DB/f'P{i}.json')
            require(state['status']=='passed',key+' status changed')
            for path,stamp in state['artifacts'].items():
                require(digest(ROOT/path)==stamp,path+' changed')
            if i<4:
                review=read(ROOT/f'reviews/P{i}.json')
                require(review['approved'] is True and digest(ROOT/review['artifact'])==review['artifact_sha256']
                        and len(state['artifacts'])==2,key+' signoff')
            else:
                require(state['generated_schematic'] and state['evidence']['status']=='pass'
                        and state['evidence']['actual_pins']==128 and not state['evidence']['differences'],
                        'unexpected netlist outcome')
            refs={r['key']:r['version'] for r in db.execute('SELECT * FROM refs WHERE stage=?',(f'P{i}',))}
            require(refs==state['input_versions'] and all(v==2 for v in refs.values()),key+' references')
            revisions.append(dict(key=key,version=2,change=change['id'],status=state['status'],
                                  inputs=refs,artifacts=state['artifacts'],sha256=sha256(row['value'].encode()).hexdigest()))
    require(all(read(DB/f'P{i}.json')['status']=='pending' for i in range(5,13)),'downstream changed')
    missing=[s for s in ('checks/footprint.json','checks/voltage.json','checks/power.json') if not (ROOT/s).exists()]
    require(len(missing)==3,'new evidence requires review')
    with connect('conversations.sqlite3') as db:
        for master,worker,stage,tool,status in [(29,28,'P4','generate_schematic','mismatch'),
                (32,30,'P4','check_netlist','passed'),(32,31,'P5','verify_footprint','unverified')]:
            parent,steps=turn(master)
            child,tools=turn(worker)
            require(parent['stage']=='project' and child['stage']==stage,'incorrect stage')
            step=steps[1 if worker==31 else 0]
            target=step['result']
            require(step['tool']=='delegate' and step['status']=='completed' and
                    (target.get('stage_key')==stage or (target.get('truncated') and
                     f'"stage_key": "{stage}"' in target['excerpt'][:100])),'missing dispatch')
            require(any(t['tool']==tool and t['result'].get('status',t['status'])==status for t in tools),'missing tool')
            matches=db.execute('SELECT id,result FROM dispatches WHERE parent=? AND target=? AND task=? AND delivered IS NOT NULL',
                               ('project',stage,child['question'])).fetchall()
            row,=[r for r in matches if json.loads(r['result']).get('steps')==tools]
            dispatch.append(dict(master_turn=master,worker_turn=worker,storage=stage,
                                 dispatch_id=row['id'],model=child['model'],completed=child['created'],
                                 tools=[dict(name=t['tool'],status=t['result'].get('status',t['status'])) for t in tools]))
    source=read(ROOT/'schematic-source.json')
    require(digest(ROOT/source['export'])==digest(ROOT/'schematic.net'),'wrong export')
    components=read(ROOT/'schematic.net')['components'].values()
    actual={c['props']['Designator']+'.'+n:p['net'] for c in components for n,p in c['pinInfoMap'].items()}
    require(actual==read(ROOT/'intent.json') and len(actual)==128 and len(set(actual.values()))==35,'wiring changed')
    names={c['props']['Designator']:[c['pinInfoMap'][str(i+1)]['name'] for i in range(len(c['pinInfoMap']))] for c in components}
    require(names=={p[0]:p[5].split() for p in read(ROOT/'schematic-parts.json')},'pin names changed')
    require(len(source['native_drc'])==34 and all(r['rule']=='MISSFOOTPRINT' for r in source['native_drc']),'DRC changed')
    return dict(project=ROOT.name,hardware='UNVERIFIED',manufacturing='BLOCKED',missing=missing,
                dispatch=dispatch,revisions=revisions,r8=simulate_audit())


if __name__=='__main__':
    print(json.dumps(audit(),indent=2,ensure_ascii=False))
