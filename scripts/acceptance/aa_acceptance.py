"""AA-32. Fixed-input, equal search-cap trials. No EDA, model or project access."""
from collections import Counter
from copy import deepcopy
from itertools import product
import json
from statistics import median
from time import perf_counter

from reda import caba
from reda.pcb import strategy


def barriers():
    for height in (65,90,110,140,165,215):
        for cap in (40,400,4000,40000):
            data=strategy.example()
            data['options'].update(movable=[],mounts_mm=[],budget=cap,
                electrical=[dict(kind='isolation',area=[150,0,180,height],source='barrier')])
            data['options']['strategy']['processes']=[]
            yield data


def example():
    data=strategy.example()
    data['options']['strategy']['processes']=[]
    return data


def sample(points):
    pads=[]
    parts={}
    for net,group in points.items():
        for i,xy in enumerate(group):
            ref=net+str(i)
            parts[ref]=xy
            pads.append(dict(ref=ref,pin='1',net=net,center=xy,size=[8,8],layers=[1]))
    return dict(board=dict(outline=[0,0,300,220],parts=parts,pads=pads),
                options=dict(iterations=1,strategy={},budget=8000,signal_layers=[1]))


def arms(data):
    case=dict(id='synthetic',parts={'J8':dict(role='connector',pins={'1':'S'}),
                                    'C9':dict(role='bypass',pins={'1':'S'})},
              groups=[['J8','C9']],near=[['J8','C9']])
    for arm in 'ABCDEF':
        inp=deepcopy(data)
        if arm!='A':
            inp['options']['solver']=dict(mode='standard',symmetry=arm>='D',negotiation=arm>='E',
                cases=[case] if arm>='C' else [], experiments=6 if arm=='F' else 0)
        if arm=='F':
            inp['adaptive']=dict(goal='compare',policy='adaptive')
        yield arm,inp


def symmetry():
    """Exhaust two interchangeable pairs. Count layout evaluations, not router calls."""
    from reda.pcb.audit import audit
    from reda.pcb.equivalence import signature
    request=sample({'A':[[50,40],[150,40]],'B':[[50,140],[150,140]]})
    board,r=strategy._board(request['board'],dict(movable=list(request['board']['parts'])))
    groups=[['A0','A1'],['B0','B1']]
    records={}
    for p in board.pads():
        x,y=board.parts[p.ref]
        pose=dict(x=x,y=y,angle=0,layerId=1)
        records[p.ref]=dict(ref=p.ref,placement=pose,footprint='synthetic',
                            value='testpoint',pins={p.pin:p.net})
        board.placements[p.ref]=pose.copy()
    r.update(_aa=dict(mode='full',groups=[],near=[],exchangeable=groups),_aa_parts=records)
    seen={}
    trials=0
    for perm in product((0,1),repeat=2):
        work=board.clone()
        steps=[]
        for i,group in enumerate(groups):
            for j,ref in enumerate(group):
                y=60+100*i+40*(perm[i]^j)
                work.move(ref,100,y)
                steps.append(dict(op='place_components',ref=ref,x=100,y=y))
        info=signature(work,r,{},steps)
        check=audit(work,r)
        verdict={k:check[k] for k in ('status','failures','open','unknown','hpwl','length_mil','vias')}
        trials+=1
        if verdict!=seen.setdefault(info['key'],verdict):
            raise AssertionError('symmetry changed verdict')
    return dict(enumerated=trials,representatives=len(seen),layout_reduction=1-len(seen)/trials)


def run():
    samples=[*barriers(),example(),
             sample({'S':[[24,28],[276,28],[140,180]]}),
             sample({'A':[[14,110],[286,110]],'B':[[150,50],[150,170]]})]
    rows={k:Counter() for k in 'ABCDEF'}
    elapsed={k:[] for k in rows}
    regressions=[]
    for i,data in enumerate(samples):
        baseline=False
        for key,task in arms(data):
            before=deepcopy(task)
            start=perf_counter()
            result=caba.evaluate(dict(task,mode='strategy'))
            elapsed[key].append(1000*(perf_counter()-start))
            ok=bool(result.get('selected'))
            if (task!=before or 'spent' not in result or result['spent']>task['options']['budget']
                    or result['authorized'] or result['native_drc']!='UNVERIFIED'):
                raise AssertionError((i,key,result.get('gaps')))
            if ok and (result['result']['failures'] or result['result']['open']):
                raise AssertionError('invalid candidate')
            if key=='A':
                baseline=ok
            if baseline and not ok:
                regressions.append([i,key])
            if key!='A':
                s=result['solver']
                if (s['release'] or s['external_calls'] or s['candidates']>s['budget']['candidates']
                        or ok and (s['assurance']['failures'] or not s['assurance']['replay_matches'])):
                    raise AssertionError('evidence or budget violation')
                rows[key].update(matches=len(s['references'].get('matches',[])),
                                 pruned=s['pruned'],next_experiments=len(s['next']['sequence']))
            rows[key].update(candidates=int(ok),barriers=int(ok and i<24),steps=result['spent'])
    for key in rows:
        rows[key]['median_ms']=round(median(elapsed[key]),3)
    orbit=symmetry()
    return dict(ok=not regressions and rows['A']['barriers']==14 and orbit['representatives']==1,
                symmetry=orbit,workloads=len(samples),
                scope='offline candidates only',results=rows,regressions=regressions)


if __name__=='__main__':
    result=run()
    print(json.dumps(result,ensure_ascii=False,indent=2))
    raise SystemExit(not result['ok'])
