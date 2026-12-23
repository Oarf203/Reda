"""Small stage-facing API. All edits stay inside the current project."""
from pathlib import Path

from reda.core import security
from reda.core.jsonio import parse_json, mapping, store,load_json
from reda.core.locks import writer
from reda.ops import driver
from .semantics import compile_design, port_index
from . import workflow,layout,native,reflow,draft


def _audit(root):
    result=workflow.inspect(root,allow_candidate=True)
    revision=result.pop('artifacts')[workflow.POINTER]
    return dict(result,revision=revision,next='check_netlist' if result['status']=='pass' else 'draw_native')


def _guide(result,ready,gaps):
    if ready:
        result['next']='draw_native'
    elif gaps:
        result['next']=workflow.next_action(gaps[0])
        result['missing']=[*gaps,*result['missing']]
    return dict(result,can_draw=bool(ready))


def summary(project):
    """Dashboard projection. Derive levels from current files, never from progress flags."""
    root=Path(project).resolve(strict=True)
    view=draft.preview(root)
    status=root/'.pipeline/drawing.json'
    ready,gaps=workflow.preflight(root)
    marker=root/workflow.POINTER
    result=_guide(dict(view),ready,gaps)
    if marker.exists():
        try:
            verified=_audit(root)
        except (security.AccessDenied,security.ApprovalRequired):
            raise
        except draft.ERRORS as exc:
            result.update(status='BLOCKED',reason=str(exc)[:320])
            result['missing'].insert(0,'当前工程复核失败 · '+result['reason'])
        else:
            result=dict(verified,can_draw=bool(ready),draft=view)
    try:
        if status.resolve()==status and status.is_file() and status.stat().st_size<=64000:
            row=load_json(status)
            if (row.get('phase')=='failed' and ready and row.get('inputs')==ready[2]
                    and row.get('upstream')==ready[3]):
                failure=str(row['reason'])[:480]
                result['last_failure']=failure
                if 'candidate' in row and result.get('level')!='L3':
                    copy=workflow.candidate(root,row['candidate'],ready[0])
                    if copy['candidate_sha256']==row['candidate_sha256']:
                        result=dict(copy,can_draw=True,draft=view,reason=failure,last_failure=failure,missing=[
                                    '仅保留原生器件候选，修正后重新绘图并检查'],status='BLOCKED',
                                    next='draw_native',**draft.GUARDS)
    except (security.AccessDenied,security.ApprovalRequired):
        raise
    except draft.ERRORS:
        pass  # Unknown, interrupted or changed attempts do not establish a level.
    return result


def execute(project,name,args):
    root=project.resolve()
    if name=='find_device':
        return native.lookup(args['query'])
    if name=='draw_draft':
        result=draft.draw(root,**args)
        if result.get('source')=='design.json':
            return _guide(result,*workflow.preflight(root))
        return result
    if name=='draw_native':
        return workflow.build(root,**args)
    if name=='audit_native':
        result=summary(root)
        result.pop('svg',None)
        result.pop('draft',None)
        if result['level'] not in ('L2','L3'):
            result.update(status='BLOCKED',reason=result.get('reason') or
                          result.get('last_failure') or '缺少可复核的同版原生工程')
        return result
    if name not in ('record_intent','prepare_design'):
        raise ValueError('未知绘图工具')
    content=mapping(parse_json(args['data']),'data')
    if name=='record_intent':
        if not all(len(pin.split('.'))==2 and all(pin.split('.')) and isinstance(v,str) for pin,v in content.items()):
            raise ValueError('需要逐脚意图')
        relative='engineering-intent.json'
        result=dict(pins=len(content))
    else:
        ir=compile_design(content,root)
        pages=layout.groups(ir)
        ports=port_index(ir,pages)
        relative='design.json'
        result=dict(pages=pages,nets=len(ir['nets']),parts=len(ir['components']),
                    choices={k:v['chosen']['code'] for k,v in ir['components'].items()})
        if 'reflow' in ir:
            _,result['reflow']=reflow.prepare(ir,pages,root/workflow.POINTER)
            result['ports']={n:v for n,v in ports.items() if len(v['pages'])>1}
    with writer(root):
        path=root/relative
        if security.safe_path(root,relative)!=path:
            raise ValueError('输入路径无效')
        if path.exists():
            old=driver.sha(path)
            if load_json(path)==content:
                return dict(result,file=relative,revision=old)
            if old!=args.get('previous'):
                raise ValueError('先核对已有文件，previous 需要当前摘要 '+old)
            backup=root/'.pipeline/inputs'/old
            if backup.resolve()!=backup:
                raise ValueError('备份路径无效')
            backup.parent.mkdir(exist_ok=True)
            if not backup.exists():
                with backup.open('xb') as f:
                    f.write(path.read_bytes())
            if driver.sha(backup)!=old or driver.sha(path)!=old:
                raise ValueError('输入已变化')
        elif args.get('previous'):
            raise ValueError('找不到上一版输入')
        security.checkpoint()
        store(path,content)
        return dict(result,file=relative,revision=driver.sha(path))
