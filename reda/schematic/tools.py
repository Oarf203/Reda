"""Small stage-facing API. All edits stay inside the current project."""
from reda.core import security
from reda.core.jsonio import parse_json, mapping, store,load_json
from reda.core.locks import writer
from reda.ops import driver
from .semantics import compile_design, port_index
from . import workflow,layout,native,reflow


def execute(project,name,args):
    root=project.resolve()
    if name=='find_device':
        return native.lookup(args['query'])
    if name=='draw_native':
        return workflow.build(root,**args)
    if name=='audit_native':
        result=workflow.inspect(root)
        revision=result.pop('artifacts')[workflow.POINTER]
        return dict(result,revision=revision)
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
