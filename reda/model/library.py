"""Global instruction library and project-local agent switches."""
from uuid import uuid4
from reda.core.jsonio import load_json, store
from reda.core.locks import exclusive
from reda.model.providers import settings_path
from reda.pipeline.catalog import ids

BUILTIN = {
    'spec': ('需求澄清','先列出已知条件与未知项，逐项追问可测量的验收标准。'),
    'review': ('证据复核','区分检查结果、推断和待验证项；给出证据来源和复现步骤。'),
    'handoff': ('改版交接','按改动原因、影响工序、待复核证据、下一步整理回复。')}
MASTER = ['delegate','delegate_background','memory_search','lookup_record']


def preferences(project, stage):
    path = project/'.pipeline/extensions.json'
    data = load_json(path) if path.exists() else {}
    return data.get(stage, {'skills':[], 'disabled':[]})


def skills():
    path = settings_path().with_name('skills.json')
    return {**BUILTIN, **(load_json(path) if path.exists() else {})}


def instructions(project,stage):
    keys = preferences(project,stage)['skills']
    if not keys: return ''
    pool = skills()
    return '\n'.join(pool[k][1] for k in keys if k in pool)


def manage(project,stage,args=None):
    from reda.model.stage_tools import catalog
    if stage not in ('project',*ids(project)): raise ValueError('请选择有效代理')
    tools = MASTER if stage=='project' else [*catalog(stage,project,unfiltered=True)['tools'],'memory_search']
    if args is not None:
        action=args['action']
        if action=='set':
            prefs={k:args[k] for k in ('skills','disabled')}
            for key, allowed in [('skills',skills()),('disabled',tools)]:
                values=prefs[key]
                if not isinstance(values,list) or not all(isinstance(v,str) and v in allowed for v in values):
                    raise ValueError('无效的技能或插件')
            if len(prefs['skills'])>4: raise ValueError('每个代理最多同时启用 4 个技能')
            path=project/'.pipeline/extensions.json'
            with exclusive(path.with_suffix('.lock')):
                data=load_json(path) if path.exists() else {}
                data[stage]=prefs
                store(path,data)
        elif action in ('add','remove'):
            path=settings_path().with_name('skills.json')
            with exclusive(path.with_suffix('.lock')):
                data=load_json(path) if path.exists() else {}
                if action=='add':
                    name,body=args['name'].strip(),args['body'].strip()
                    if not 0<len(name)<=60 or not 0<len(body)<=1500: raise ValueError('请填写名称和技能内容')
                    if any(n==name for n,_ in skills().values()): raise ValueError('技能名称已存在')
                    data[uuid4().hex]=[name,body]
                elif args['id'] in data:
                    del data[args['id']]
                else: raise ValueError('不能删除内置技能')
                store(path,data)
        else: raise ValueError('无效的操作')
    return dict(skills=skills(),tools=tools,prefs=preferences(project,stage),builtin=list(BUILTIN))
