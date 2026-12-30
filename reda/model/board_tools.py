"""Compact PCB evidence for P6/P7 and the project agent, without editor code or coordinates."""
from pathlib import Path

from reda import hardware_ir
from reda.core import security
from reda.ops.workspace import EngineeringSnapshot
from .turn_evidence import board_pin


def summarize(result):
    plan=result.get('schema')=='reda.autoboard.plan.v1'
    q=(result.get('result') if plan else result.get('quality')) or {}
    common=dict(status=result['status'],source=result['source'],snapshot=result['snapshot'],
                native_drc=result['native_drc'],authorized=False,production='blocked',
                **{k:q[k] for k in ('parts','net_count','nc','pads','lines','vias','length_mm',
                                    'max_decoupling_mm','decoupling','minimum_clearance_mm') if k in q})
    if plan:
        tries=[dict(variant=v['variant'],status=v['status'],completed=v.get('completed',0),
                    failed=list(v.get('unresolved',{}))[:3],reason=v.get('error','')[:55])
               for v in result['versions']]
        passed=sum(v['status']=='PASS' for v in tries)
        rounds=result.get('iterations',[])
        return dict(common,plan_id=result['id'] if result['selected'] else None,
                    preview_snapshot=result.get('preview_snapshot'),
                    selection=(f"全部 {len(tries)} 套中的第 {result['selected']} 套" if result['selected'] else '没有可写方案'),
                    variant=result.get('variant'),
                    passed_candidates=passed,failed_candidates=len(tries)-passed,
                    selected_routing_rounds=dict(count=len(rounds),local_rework_count=max(0,len(rounds)-1),
                        completed_by_round=[t['completed'] for t in rounds],
                        retained_by_rework=[t['retained'] for t in rounds[1:]]),
                    native_rework_limit=result['native_rework'],cam='UNVERIFIED',
                    scope='预览，内层连通待重铺及光绘复验',blockers=result['blockers'],attempts=tries)
    proof=result['cam']
    relative=Path(result['board_file']).relative_to(Path(result['source']).parent).as_posix()
    return dict(common,board_file=result['board_file'],recovery=result['recovery'],erc=result['erc'],
                board_sha256=result['files'][relative],receipt_sha256=board_pin(result),
                plan_id=result['plan'],cam=proof['status'],repairs=len(result['repairs']),
                opens=proof['opens'],shorts=proof['shorts'],unassigned_copper=proof['unassigned_copper'],
                review=next(k for k in result['evidence'] if k.endswith('/review.json')),
                replayed=result.get('replayed',False),scope=result['scope'])


def pin_candidate(index,result):
    key=result['board_file']
    if index.files is not None:
        index.files[key]=index.project/key
    folder=Path(result['source']).parent
    for name,digest in result['files'].items():
        index.pin_input((folder/name).as_posix(),digest)
    for name,digest in result['evidence'].items():
        index.pin_input(name,digest)


def run_board(project,stage,name,args,snapshot):
    from reda.pcb import run
    index=snapshot or EngineeringSnapshot(project)
    info,*_=index.drawing(args['board_file'])
    index.validate()
    source=info['manifest']
    if not source:raise ValueError('请先导入独立的工程目录')
    model=hardware_ir.read(project,source)
    if not model['pcb'] or Path(source).parent/model['pcb']!=Path(info['file']):
        raise ValueError('选择的 PCB 与工程不符')
    for rel,digest in model['files'].items():
        index.pin_input((Path(source).parent/rel).as_posix(),digest)
    params=dict(source=source,snapshot=model['snapshot'],options=dict(autoboard='board-constraints.json'))
    publish=name=='pcb_build'
    if publish:params['plan_id']=args['plan_id']
    with security.session(project,stage):
        index.validate()
        if publish:
            with security.pcb_candidate_guard(project,stage,name,args,params):
                result=run('pcb_apply',project,**params)
        else:
            result=run('pcb_plan',project,**params)
    for rel,digest in result['inputs'].items():index.pin_input(rel,digest)
    if publish:pin_candidate(index,result)
    index.validate()
    return dict(summarize(result),input_board=info['file'])
