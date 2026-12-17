"""Global instruction library and project-local agent switches."""
from uuid import uuid4
from reda.core.jsonio import load_json, store
from reda.core.locks import exclusive
from reda.core.config import settings_path
from reda.core.preferences import preferences
from reda.pipeline.catalog import ids
from reda.skill_engine.instructions import BUILTIN, skills, extensions
from reda.skill_engine.runtime import discover


def instructions(project,stage):
    keys = preferences(project,stage)['skills']
    if not keys: return ''
    pool = skills()
    return '\n'.join(pool[k][1] for k in keys if k in pool)


def inspect_library(project,stage,args):
    from reda.skill_engine import metrics,packages,runtime
    packages.user_only()
    if stage not in ('project',*ids(project)) or not isinstance(args,dict):
        raise ValueError('请选择有效代理')
    if args.get('action')=='report':
        return metrics.report(project,stage)
    if args.get('action')=='preview':
        for key,m,_,group in runtime.entries(stage):
            if key!=args.get('id'):
                continue
            pack = packages.full(group[m['name']])
            file = args.get('file','SKILL.md')
            if isinstance(file,str) and file in pack.text:
                return dict(text=pack.text[file],files=sorted(pack.text),digest=pack.digest,
                            chain=list(group),blocked=m['blocked'],origin=m['origin'],source=m['source'])
    raise ValueError('技能版本、附件或查询操作无效')


def manage(project,stage,args=None):
    from reda.model.stage_tools import catalog
    from reda.skill_engine.runtime import menu
    if stage not in ('project',*ids(project)): raise ValueError('请选择有效代理')
    packs = menu(stage)
    from reda.model.tool_registry import MASTER
    tools = list(MASTER) if stage=='project' else [*catalog(stage,project,unfiltered=True)['tools'],'memory_search']
    if args is not None:
        action=args['action']
        if action=='feedback':
            from reda.skill_engine.metrics import feedback
            feedback(project,stage,args['run'],args['outcome'],args['note'])
            return dict(saved=True)
        if action=='set':
            prefs={k:args[k] for k in ('skills','disabled')}
            for key, allowed in [('skills',{**skills(),**packs}),('disabled',tools)]:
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
                    if any(n==name for n,_ in {**skills(),**packs}.values()): raise ValueError('技能名称已存在')
                    data[uuid4().hex]=[name,body]
                elif args['id'] in data:
                    del data[args['id']]
                else: raise ValueError('不能删除内置技能')
                store(path,data)
        else: raise ValueError('无效的操作')
    return dict(skills={**skills(),**packs},tools=tools,prefs=preferences(project,stage),
                builtin=[*BUILTIN,*packs,*extensions()])
