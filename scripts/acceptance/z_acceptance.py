"""Blind Z regression runner. Labels never reach the reader, no paths in the report.

python -B -m scripts.acceptance.z_acceptance MANIFEST.json
Format: {"cases":[{"input":"drawing.svg","expected":{"refs":["R1"],
 "pins":[{"ref":"R1","pin":"1","net":"IN"}],"modules":["USB"]}}]}
Optional expected segments: same page/a/b as reader, same frame, no fitting.
"""
import argparse
from collections import Counter
from math import ceil
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
import json
import tracemalloc

from reda.core.jsonio import load_json
from reda.core import security
from reda.understanding.service import analyze,logical
from reda.understanding.topology import compare


def metrics(truth, observed):
    a,b=Counter(truth),Counter(observed)
    n,m=sum(a.values()),sum(b.values())
    hit=sum((a&b).values())
    return dict(expected=n,predicted=m,matched=hit,precision=hit/m if m else None,
                recall=hit/n if n else None,f1=2*hit/(n+m) if n+m else None)


def edge(row):
    return str(row['page']), tuple(sorted((tuple(row['a']),tuple(row['b']))))


def grade(r, expected):
    if not expected or expected.keys()-{'refs','segments','modules','pins'}:
        raise ValueError('需要至少一种受支持的参照标注')
    scores={}
    if 'refs' in expected:
        scores['refs']=metrics(expected['refs'],[p['ref'] for p in r['parts'] if p.get('ref')])
    if 'modules' in expected:
        scores['modules']=metrics(expected['modules'],[b['kind'] for b in r['blocks']])
    if 'segments' in expected:
        scores['segments']=metrics(map(edge,expected['segments']),map(edge,r['segments']))
    if 'pins' in expected:
        truth=expected['pins']
        if not truth or compare(truth,truth)['status']!='pass':
            raise ValueError('盲测引脚参照缺失、重复或不明确')
        pins=logical(r['pins'])
        diff=compare(truth,pins)
        def triples(rows):
            return [(p['ref'],str(p['pin']),p.get('net')) for p in rows if p.get('net') or p.get('nc')]
        labels, proposed=triples(truth),triples(pins)
        ids={(a,b) for a,b,_ in labels}
        coverage=len(ids & {(a,b) for a,b,_ in proposed})/len(ids)
        scores['pins']=dict(**metrics(labels,proposed),coverage=coverage,abstention=1-coverage,
                            merges=len(diff['merges']),splits=len(diff['splits']),
                            exact=diff['status']=='pass',comparison=diff['status'])
    return scores


def run(path):
    cases=load_json(path)['cases']
    if type(cases)!=list or not 1<=len(cases)<=5000:
        raise ValueError('每批 1–5000 例')
    results=[]
    root=path.parent.resolve()
    for i,case in enumerate(cases):
        security.checkpoint()
        name=Path(case['input'])
        if name.is_absolute() or '..' in name.parts or (root/name).resolve()!=root/name:
            raise ValueError('样本应在清单目录内，禁止链接')
        start=perf_counter()
        tracemalloc.start()
        try:
            report=analyze([root/name],mode=case.get('mode','schematic'),ocr=case.get('ocr',False))
            peak=tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()
        elapsed=round((perf_counter()-start)*1000,2)
        scores=grade(report,case['expected'])
        results.append(dict(case=i+1,metrics=scores,elapsed_ms=elapsed,python_peak_bytes=peak,
                            external_calls=report['stats']['external_calls'],issues=len(report['issues'])))
    times=sorted(r['elapsed_ms'] for r in results)
    return dict(cases=results,count=len(results),p95_ms=times[ceil(.95*len(times))-1],
                python_peak_bytes=max(r['python_peak_bytes'] for r in results),
                note='只计 Python 主进程分配；未计解析子进程、GPU 或系统总内存。')


def smoke():
    with TemporaryDirectory() as tmp:
        d=Path(tmp)
        data={'components':{'part':{'props':{'Designator':'R1','Value':'1k'},
              'pinInfoMap':{'1':{'net':'VIN'},'2':{'net':'VOUT'}}}}}
        (d/'design.enet.json').write_text(json.dumps(data),encoding='utf-8')
        expected=dict(refs=['R1'],pins=[dict(ref='R1',pin='1',net='VIN'),dict(ref='R1',pin='2',net='VOUT')])
        (d/'cases.json').write_text(json.dumps({'cases':[dict(input='design.enet.json',expected=expected)]}),encoding='utf-8')
        result=run(d/'cases.json')
        if not result['cases'][0]['metrics']['pins']['exact']:
            raise ValueError('自建盲测失败')
        return result


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('manifest',type=Path,nargs='?')
    root=parser.parse_args().manifest
    with security.session(Path.cwd(),'project'),security.guard(Path.cwd(),'project','analysis','z_benchmark',str(root)):
        print(json.dumps(run(root) if root else smoke(),ensure_ascii=False,allow_nan=False))
