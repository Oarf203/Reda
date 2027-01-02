"""Q-08. Parameterized passive values on reviewed, revision-bound module copies."""
import math
from pathlib import Path

from reda.checks.electrical import passive
from reda.checks.study import sweep
from reda.core.digest import fingerprint
from . import edit, modules, read
from .document import require


def plan(project,key,values):
    models = {}
    module = modules.resolve(project,key,models)
    spec = module['rules'].get('parameters')
    require(isinstance(spec,dict) and set(spec)=={'bounds','values'},'缺少参数范围或标称值公式')
    require(module['license'] in modules.REUSABLE,'模块许可未确认')
    require(module['ports'] and not module['undeclared'] and not module['failures']
            and all(c['status']=='pass' for c in module['checks']),'模块接口、供电或基线未通过')
    records = module['records']
    require(records and all(modules._verified(project,module,r) for r in records),
            '模块参数或接口验证记录失效')
    source = module['source']
    model = models[source]
    require(model['snapshot']==module['snapshot'] and model.get('pcb') and
            Path(source).parts[0] in ('engineering','candidates'),'来源已变化或缺少导入的 PCB 工程')
    declarations = spec['values']
    require(isinstance(declarations,dict) and 1<=len(declarations)<=32,'需要 1–32 个阻容公式')
    steps = []
    for ref,row in sorted(declarations.items()):
        require(ref in module['components'] and isinstance(row,dict) and set(row)=={'formula','unit'},
                '公式须绑定模块内位号、formula 和 unit')
        part = model['components'][ref]
        kind = part['kind']
        units = {'resistor':('R','k','M'),'capacitor':('pF','nF','uF','mF')}
        require(row['unit'] in units.get(kind,()) and (part.get('package') or part.get('footprint')
                or part.get('footprint_name')),ref+' 类型、封装或单位不明确')
        scale = passive('1'+row['unit'],kind)
        value = sweep(dict(formula=row['formula'],bounds=spec['bounds'],cases={'input':values}))['values']['input']
        text = format(value,'.12f').rstrip('0').rstrip('.')+row['unit']
        actual = passive(text,kind)
        require(actual is not None and math.isclose(actual,value*scale,rel_tol=1e-12),
                ref+' 结果不是可表示的正标称值')
        if part.get('value')!=text:
            steps.append(dict(op='set_value',ref=ref,value=text))
    require(steps,'没有参数变化')
    revision = edit.Revision((project/source).parent,model)
    files = revision.generate(steps)
    require(files and read(project,source)['snapshot']==model['snapshot'],'预览期间工程变化')
    inputs = {(Path(source).parent/name).as_posix():digest for name,digest in model['files'].items()}
    inputs.update({r['evidence']:r['sha256'] for r in records})
    result = dict(key=key,values=values,parameters=spec,steps=steps,source=source,
                  snapshot=model['snapshot'],inputs=inputs,changed_files=sorted(files),
                  status='PASS',authorized=False,scope='仅参数预览，修改标称值后须重新选料和验证')
    return dict(result,plan_id=fingerprint(result))


def apply(project,key,values,plan_id):
    preview = plan(project,key,values)
    require(preview['plan_id']==plan_id,'预览与参数不符，请重新生成计划')
    def validate(folder,after):
        require(plan(project,key,values)['plan_id']==plan_id,'写入期间模块或证据变化')
        for step in preview['steps']:
            require(after['components'][step['ref']]['value']==step['value'],'候选标称值回读不一致')
    receipt = edit._apply(project,preview['source'],preview['snapshot'],preview['steps'],(1,2),validate)
    return dict(receipt,plan_id=plan_id,module=key,values=values,verification='UNVERIFIED',
                scope='参数副本已回读，原模块验证与采购料号不能沿用')
