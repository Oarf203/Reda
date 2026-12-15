"""S21. Shared, guarded H5/H6 adapter. No model prompts or project scripts."""
from pathlib import Path

from reda.core import security
from reda.core.locks import writer
from reda.ops import driver
from . import diff, edit, modules, read


def inspect_hardware(project,source):
    return read(project,source)


def analyze_modules(project,source):
    model = read(project,source)
    return dict(snapshot=model['snapshot'],modules=modules.detect(model))


def extract_module(project,source,snapshot,**params):
    model = read(project,source)
    edit.require(snapshot==model['snapshot'],'模块来源版本已变化')
    return modules.extract(model,**params)


def save_module(project,**params):
    with writer(project):
        item = extract_module(project,**params)
        security.checkpoint()
        return modules.save(project,item)


def verify_design(project,source,snapshot):
    model = read(project,source)
    if snapshot!=model['snapshot']:
        return dict(status='BLOCKED',reason='工程版本变化',snapshot=model['snapshot'])
    return dict(model['baseline'],snapshot=snapshot,files=model['files'],constraints=model['constraints'],
                branches=model['branches'],authorized=False)


def verify_format(project,source,snapshot):
    model = read(project,source)
    edit.require(model['snapshot']==snapshot and model['pcb'],'工程版本不符或缺少 PCB')
    file = (project/source).parent/model['pcb']
    security.checkpoint()
    result = driver.call('format','validate','--file',file,'--max-problems','100')
    edit.require(isinstance(result,dict) and type(result.get('ok')) is bool,'CLI 返回格式无效')
    edit.require(read(project,source)['snapshot']==snapshot,'格式检查期间文件变化')
    return dict(status='PASS' if result['ok'] else 'FAIL',scope='PCB 文件格式',
                snapshot=snapshot,summary=result.get('summary'),problems=result.get('problems',[]),
                authorized=False)


def compare_design(project,source,candidate):
    a,b = read(project,source),read(project,candidate)
    return dict(before=a['snapshot'],after=b['snapshot'],delta=diff(a,b),
                baseline=a['baseline'],candidate=b['baseline'])


def preview(project,source,snapshot,steps):
    model = read(project,source)
    edit.require(model['snapshot']==snapshot and model['pcb'],'缺少同版 PCB')
    root = (project/source).parent
    rev = edit.Revision(root,model)
    files = rev.generate(steps)
    edit.require(files and edit.inventory(root)==model['files'],'生成预览时版本变化或没有改动')
    return dict(snapshot=snapshot,changed_files=sorted(files),operations=[s['op'] for s in steps],
                expected_components=rev.expected,authorized=False)


TOOLS = {
    'inspect_hardware':('analysis',inspect_hardware),
    'analyze_modules':('analysis',analyze_modules),
    'extract_module':('analysis',extract_module),
    'save_module':('project',save_module),
    'search_modules':('read',modules.search),
    'get_module':('read',modules.load),
    'compose_modules':('analysis',modules.compose),
    'compare_design':('analysis',compare_design),
    'verify_design':('analysis',verify_design),
    'verify_format':('analysis',verify_format),
    'preview':('analysis',preview),
    'apply':('copy',edit.apply),
    'restore':('restore',edit.restore),
}


def execute(project,name,params,*,actor='project'):
    """Raise on invalid inputs or denied permission. Verification scope is explicit."""
    project = Path(project).resolve()
    if name not in TOOLS or not isinstance(params,dict):
        raise ValueError('未知硬件操作或请求参数无效')
    state = project/'.pipeline'
    if state.resolve()!=state or not (state/'P0.json').is_file():
        raise ValueError('需要已初始化的 Reda 项目')
    active = security.ACTIVE.get()
    if active:
        if Path(active[0]).resolve()!=project:
            raise security.AccessDenied('不能跨项目操作')
        actor = active[1]
    action,handler = TOOLS[name]
    scope = 'hardware.'+name
    with security.guard(project,actor,action,scope,params),security.session(project,actor):
        # Model-invoked edits need explicit project authorization in addition to copy policy.
        if active and name in ('apply','restore'):
            security.authorize(project,actor,'project',scope,params)
        try:
            return handler(project,**params)
        except (TypeError,KeyError,AttributeError,IndexError,StopIteration,OverflowError) as exc:
            raise ValueError(f'{name} 参数或工程记录不完整 · {exc}') from exc
