"""Reproduce or check a four-layer MP4/FM candidate from the synchronized input.

Run without arguments for an offline preview. --native creates a new review
bundle. --verify checks the supplied candidate without launching LCEDA.
--native-fault deliberately removes one test trace in a private, disposable copy.
"""
import argparse
from copy import deepcopy
import json
import math
import os
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from reda import hardware_ir
from reda.checks import drc,netlist
from reda.core.digest import fingerprint
from reda.core.jsonio import load_json
from reda.hardware_ir.document import require
from reda.hardware_ir.service import execute
from reda.model.board_tools import summarize
from reda.ops.driver import sha
from reda.pcb.autoboard import cam,native_review,planning,publish
from reda.pcb.autoboard.render import materialize
from reda.pcb.autoboard.verify import preflight
from reda.pipeline.stages import init

FIXTURE=ROOT/'projects/MP4-FM-R1'
SPEC=ROOT/'projects/MP4-FM-AJ/board-constraints.json'


def prepare(project):
    source,=(FIXTURE/'engineering').glob('G-*/*.eprj3')
    src='engineering/'+source.stem+'/'+source.name
    init(project)
    shutil.copytree(source.parent,(project/src).parent)
    shutil.copyfile(SPEC,project/SPEC.name)
    ir=hardware_ir.read(project,src)
    require(ir['intent']['independent'] and ir['intent']['pins']==load_json(FIXTURE/'engineering-intent.json'),
            'Synchronized pin intent differs from independent wiring')
    return dict(source=src,snapshot=ir['snapshot'],options=dict(autoboard=SPEC.name))


def crosscheck(folder,pcb):
    # Use the original, frozen R1 checkers as a separate check, after solving.
    sys.path.insert(0,str(FIXTURE/'checks'))
    from check_copper import analyze,read_data,group_pins,ipc_points
    from check_routes import check,read
    gerber,ipc=folder/'review-Gerber.zip',folder/'review.356a'
    intent=load_json(FIXTURE/'engineering-intent.json')
    result=analyze(gerber,ipc,intent)
    tools={}
    plots,plated,vias,_=read_data(gerber,apertures=tools)
    points=list(ipc_points(ipc.read_text('utf8'),intent))
    surfaces,names,_=group_pins(plots,points,plated,vias,tools)
    check(read(pcb),(plots,tools,vias,surfaces,names))
    require(result['status']=='pass' and result['production']=='blocked','Original acceptance failed')
    return result


def verify_inventory(bundle):
    """Optional transport manifest for the expanded review ZIP, separate from PCB identity."""
    checksum=bundle/'SHA256SUMS'
    if not checksum.is_file():return
    require(checksum.resolve()==checksum,'Invalid checksum path')
    rows=checksum.read_text('utf8').splitlines()
    recorded={}
    for line in rows:
        digest,name=line.split('  ',1)
        require(name not in recorded and len(digest)==64,'Invalid checksum manifest')
        recorded[name]=digest
    files=[p for p in bundle.rglob('*') if p.is_file() and p!=checksum]
    require(all(p.resolve()==p for p in files) and
            {p.relative_to(bundle).as_posix():sha(p) for p in files}==recorded,
            'Review package file list or SHA-256 mismatch')


def verify(project,params,bundle):
    review=bundle/'review'
    require(bundle.is_dir() and review.is_dir() and review==review.resolve(),'Missing review folder')
    verify_inventory(bundle)
    require(all(p.is_file() and p.resolve()==p for p in review.iterdir()),'Invalid review entry')
    report=load_json(review/'review.json')
    plan=load_json(review/'plan.json')
    solution=load_json(review/'solution.json')
    spec=load_json(review/'constraints.json')
    d,current,chosen=planning.plan(project,**params)
    require(report['schema']=='reda.autoboard.review.v1' and chosen and spec==d.spec and
            fingerprint(plan)==fingerprint(current) and
            report['plan']==current['id'] and report['input']==params['snapshot'] and
            report['authorized'] is False and report['production']=='blocked',
            'Source, constraints or preview changed')
    require(len(report['repairs'])<=d.rework,'Repair budget exceeded')
    for i,row in enumerate(report['repairs'],1):
        require(row['attempt']==i and drc.inspect_report(row['report'])['status']=='fail','Unexpected repair report')
        with TemporaryDirectory() as tmp:
            path=materialize(d,params['source'],Path(tmp)/Path(params['source']).stem,**chosen)
            chosen,log=planning.repair(d,chosen,row['report']['violations'],i,pcb=path.parent/d.model['pcb'])
        require(fingerprint(log)==fingerprint(row['repair']),'Unexpected repair scope')
    quality=preflight(d,**chosen)
    require(fingerprint(dict(**chosen,quality=quality))==fingerprint(solution),'Different route or placement')
    base=Path(params['source'])
    path=bundle/base.stem/base.name
    expected,readback=native_review.readback(d,path,chosen['layout'],poured=True)
    require(report['snapshot']==expected['snapshot'] and report['checks']['readback']==readback,
            'Review not bound to this revision')
    with TemporaryDirectory() as tmp:
        fresh=materialize(d,params['source'],Path(tmp)/base.stem,**chosen)
        args=(d.model['pcb'],d.model['pcb_id'])
        before=native_review.identity(fresh,*args)
        after=native_review.identity(path,*args)
        after.pop('actual.json',None)
        require(before==after,'Native board differs from regenerated candidate')
    comparison=netlist.compare(load_json(path.parent/'actual.json'),load_json(FIXTURE/'engineering-intent.json'))
    require(comparison['status']=='pass' and report['checks']['netlist']==comparison,'Pin differences')
    pcb=path.parent/d.model['pcb']
    saved=load_json(review/'native-drc.json')
    require(drc.inspect_report(saved)['status']=='pass' and saved['document']==d.model['pcb_id'] and
            saved['snapshot']==expected['snapshot'] and saved['pcb_sha256']==sha(pcb),
            'Missing or mismatched native DRC receipt')
    measured=cam.analyze(d,pcb,review/'review-Gerber.zip',review/'review.356a',**chosen)
    require(measured==load_json(review/'cam.json')==report['checks']['cam'] and
            report['checks']['drc']=='PASS' and report['checks']['erc']=='PASS' and
            report['checks']['format']['error']==0 and report['checks']['pages']==5 and
            report['checks']['violations']==0,'Check reports do not agree')
    other=crosscheck(review,pcb)
    require(other['vias']==measured['vias'] and other['gerber_sha256']==measured['gerber_sha256'],
            'R1 crosscheck mismatch')
    planning.unchanged(d,current['inputs'])
    return dict(status='PASS',mode='offline replay and stored native reports',source=params['snapshot'],
                candidate=expected['snapshot'],variant=plan['variant'],layers=readback['layers'],
                board_mm=measured['board_mm'],pins=measured['pins'],nets=measured['nets'],
                tracks=measured['tracks'],vias=measured['vias'],max_decoupling_mm=quality['max_decoupling_mm'],
                opens=measured['opens'],shorts=measured['shorts'],r1_crosscheck=other['status'],
                production='blocked')


def exercise_repair(project,params):
    """Run the real review/retry loop on a deliberately faulty board without publishing."""
    d,plan,choice=planning.plan(project,**params)
    require(choice and d.rework,'Need a routable candidate and at least one allowed repair')
    damaged=deepcopy(choice)
    routing=damaged['routing']
    traces=routing['routes']['MOSI']['lines']
    length=lambda s:math.dist(s[1:3],s[3:])
    removed=max(traces,key=length)
    traces.remove(removed)
    routing['lines']-=1
    routing['length_mm']=round(sum(length(s) for row in routing['routes'].values() for s in row['lines']),3)
    try:preflight(d,**damaged)
    except ValueError as exc:blocked=str(exc)
    else:raise ValueError('Preflight did not detect the injected open')
    # Only this negative test proceeds past preflight. Bind its own preview,
    # never reuse a real plan ID or create a project candidate.
    with TemporaryDirectory(prefix='reda-aj-fault-') as temp:
        root=Path(temp).resolve()
        path=materialize(d,params['source'],root/Path(params['source']).stem,**damaged)
        preview=fingerprint(hardware_ir.inventory(path.parent))
        trial=dict(plan,id=fingerprint(['fault test',preview]),preview_snapshot=preview)
        work,model,checks,quality,history=publish._review(d,trial,damaged,root)
        require(len(history)==1 and history[0]['repair']['nets']==['MOSI'] and
                history[0]['repair']['retained']==len(d.by_net)-1,'Repair scope mismatch')
        failure=history[0]['report']
        require(drc.inspect_report(failure)['status']=='fail' and
                all(v['errorType']=='No Connection' for v in failure['violations']),'Unexpected injected fault')
        folder=work/'review'
        fixed=load_json(folder/'solution.json')
        require(fingerprint(fixed['layout'])==fingerprint(choice['layout']),'Placement changed')
        changed=[n for n,row in routing['routes'].items()
                 if fingerprint(row)!=fingerprint(fixed['routing']['routes'][n])]
        require(changed==['MOSI'] and quality['net_count']==len(d.by_net),'Unexpected net changes')
        after=load_json(folder/'native-drc.json')
        require(drc.inspect_report(after)['status']=='pass' and after['snapshot']==model['snapshot'],
                'Repaired DRC is inconsistent')
        other=crosscheck(folder,work/path.parent.name/d.model['pcb'])
        planning.unchanged(d,plan['inputs'])
        require(not list((project/'candidates').glob('*')),'A fault trial must not be published')
        return dict(schema='reda.aj.repair-experiment.v1',scope='隔离断线实验，未发布为正式候选',
                    reference_plan=plan['id'],injected=dict(net='MOSI',layer=removed[0],mm=removed[1:]),
                    preflight=blocked,fault_drc=failure,affected=changed,repair=history[0]['repair'],
                    after_drc=after,after_erc=checks['erc'],after_netlist=checks['netlist'],
                    after_cam=checks['cam'],r1_crosscheck=other['status'],production='blocked')


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    group=parser.add_mutually_exclusive_group()
    group.add_argument('--verify',type=Path,help='复核含工程目录与 review 文件夹的候选包')
    group.add_argument('--native',type=Path,help='用本机嘉立创生成并复核副本，目标目录必须不存在')
    group.add_argument('--native-fault',action='store_true',help='仅在临时副本断开 MOSI，验证原生 DRC 和单网返工')
    args=parser.parse_args()
    with TemporaryDirectory(prefix='reda-aj-') as temp:
        os.environ['REDA_CONFIG_HOME']=str(Path(temp)/'config')
        os.environ['REDA_PROJECTS']=temp
        project=Path(temp).resolve()/'MP4-FM-AJ'
        params=prepare(project)
        if args.native_fault:
            data=exercise_repair(project,params)
        elif args.verify:
            data=verify(project,params,args.verify.resolve(strict=True))
        else:
            if args.native:
                target=args.native.absolute()
                require(not target.exists() and target.resolve()==target and not target.is_relative_to(FIXTURE),
                        '请使用全新的独立输出目录')
            preview=execute(project,'pcb_plan',params)
            data=summarize(preview)
            if args.native:
                require(preview['selected'],'没有可写候选')
                saved=execute(project,'pcb_apply',dict(params,plan_id=preview['id']))
                bundle=(project/saved['source']).parents[1]
                data=verify(project,params,bundle)
                target.parent.mkdir(parents=True,exist_ok=True)
                shutil.copytree(bundle,target)
                for name,digest in saved['evidence'].items():
                    require(sha(target/'review'/Path(name).name)==digest,'审查资料复制失败')
                require(hardware_ir.inventory(target/Path(params['source']).stem)==saved['files'],'候选复制失败')
                data['output']=str(target)
        print(json.dumps(data,ensure_ascii=False,indent=2))


if __name__=='__main__':
    main()
