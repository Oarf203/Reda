"""Bounded, advisory engineering decisions. Never authorizes writes or release."""
from pathlib import Path
from reda.core.digest import encode, fingerprint


def _module(mode):
    if mode == 'knowledge':
        from reda import knowledge as module
    elif mode == 'propose':
        from . import proposals as module
    elif mode == 'parts':
        from reda.hardware_ir import selection as module
    elif mode == 'strategy':
        from reda.pcb import strategy as module
    elif mode == 'assembly':
        from reda.pcb import assembly as module
    elif mode == 'copper':
        from reda.pcb import copper as module
    elif mode == 'decision':
        from . import decision as module
    elif mode == 'wish':
        from . import wish as module
    elif mode == 'study':
        from . import study as module
    else:
        raise ValueError('未知决策类型')
    return module


def _board(module, params, project, snapshot, **kwargs):
    from reda.hardware_ir import read, read_scope
    with read_scope():
        result = module.evaluate(params, project=project, **kwargs)
        if snapshot is not None:
            for row in (result, result.get('before', {})):
                if not row.get('source') or not row.get('snapshot'):
                    continue
                ir = read(project, row['source'])
                if ir['snapshot'] != row['snapshot']:
                    raise ValueError('工程已变化，需重新复核')
                folder = Path(row['source']).parent
                for name, digest in ir['files'].items():
                    snapshot.pin_input((folder/name).as_posix(),digest)
        return result


def evaluate(params, *, project=None, actor='project', snapshot=None):
    """One entry point for the guarded desktop command and the agent tool."""
    try:
        if not isinstance(params,dict) or len(encode(params).encode()) > 512*1024:
            raise ValueError('需要 512 KiB 内的 JSON 对象')
        body = dict(params)
        mode = body.pop('mode', 'project')
        token = fingerprint(params)
        kwargs = {}
        # T study already uses a boolean adaptive flag for low-rank fitting.
        if 'adaptive' in body and not (mode == 'study' and type(body['adaptive']) is bool):
            from . import adaptive
            kwargs['adaptive'] = adaptive.parse(body.pop('adaptive'), mode)
            if mode == 'study' and 'fit' in body:
                body['adaptive'] = body.pop('fit')
        if mode == 'project':
            from .project import review
            result = review(project,body,snapshot)
        else:
            module = _module(mode)
            if body.get('example') is True and len(body)==1:
                return dict(mode=mode, example=module.example(), authorized=False, status='EXAMPLE')
            if mode == 'knowledge':
                result = module.evaluate(body,project=project,snapshot=snapshot,**kwargs)
            elif mode == 'wish':
                result = module.evaluate(body,project=project,actor=actor)
            elif mode in ('parts','copper'):
                result = _board(module,body,project,snapshot,**kwargs)
            else:
                result = module.evaluate(body,**kwargs)
            if kwargs:
                adaptive.receipt(result, kwargs['adaptive'])
        response = dict(result, mode=mode, input_digest=token, authorized=False)
        if len(encode(response).encode())>2*1024*1024:
            raise ValueError('回执超过 2 MiB，请减少候选、搜索预算或拆分工况')
        return response
    except ImportError as exc:
        raise ValueError('缺少所选分析依赖，请检查本地安装：'+str(exc)[:160]) from exc
    except (KeyError,TypeError,AttributeError,IndexError,ArithmeticError,RecursionError) as exc:
        raise ValueError('输入结构不完整，请对照该模式的示例：'+str(exc)[:160]) from exc
