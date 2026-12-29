"""Global instruction library, package lifecycle and project-local agent switches."""
from uuid import uuid4
import json
import time
from pathlib import Path

from reda.core.digest import fingerprint
from reda.core.jsonio import load_json, store
from reda.core.locks import exclusive
from reda.core.paths import linked
from reda.core.config import settings_path
from reda.core.preferences import preferences
from reda.pipeline import catalog
from reda.pipeline import templates
from reda.skill_engine.instructions import BUILTIN, skills, extensions
from reda.skill_engine.runtime import discover, menu, entries
from reda.skill_engine import metrics, packages, runtime

TOOL_LABELS = {
    'send_message':'发送代理消息','followup_task':'追加工序任务',
    'ask_user_question':'询问需求与方案',
    'activate_tools':'按需加载本轮工具','schedule_stages':'按依赖调度工序',
    'find_devices':'批量查询嘉立创器件','draw_draft':'生成结构或逻辑草图',
    'engineering_search':'工程联合检索','verify_part_evidence':'器件证据核对','query_detail':'读取本轮检索详情',
    'skill_discover':'推荐匹配技能','skill_read':'读取技能与附件','skill_run':'运行技能数值公式',
    'pcb_quality':'PCB 几何与布线质量','pcb_build':'生成并复核四层 PCB 候选',
    'workflow_plan':'需求与验收规划','workflow_find':'项目经验',
    'workflow_preview':'修改预览','workflow_verify':'候选复验','workflow_check':'交付复核',
    'workflow_capabilities':'能力目录','workflow_propose':'生成修改清单','workflow_apply':'应用修改',
    'workflow_materialize':'保存交接材料','workflow_delivery':'生成交付草案','workflow_export':'导出交付包',
    'workflow_dispatch':'派工计划','workflow_capture':'记录经验','module_preview':'预览模块组合',
    'reference_search':'检索参考','reference_inspect':'查看来源','reference_fetch':'缓存资料',
    'reference_analyze':'分析参考','reference_compare':'对比参考','reference_select':'生成参考交接材料',
    'find_device':'查询嘉立创真实器件','record_intent':'记录独立引脚意图','prepare_design':'选料并展开模块',
    'draw_native':'绘制工程原理图并同步 PCB','audit_native':'复核原理图、BOM 和焊盘',
    'board_query':'查询位号、引脚与网络','move_candidate':'在候选副本移动器件','generate_schematic':'生成原理图并导出网表',
    'delegate':'同步派工','delegate_background':'后台分析','memory_search':'记忆检索','lookup_record':'查询共享记录',
    'read_input':'读取检查输入','check_review':'签认核验','check_handoff':'查询调研交接状态','check_netlist':'网表核验','check_drc':'电气规则检查',
    'verify_voltage':'电压兼容性','verify_power':'功耗预算','verify_placement':'布局距离','verify_footprint':'封装核验',
    'verify_fabrication':'制造包检查','save_lesson':'保存经验','find_lessons':'检索经验','publish_record':'发布记录',
    'cite_record':'引用记录','request_change':'提出变更','review_output':'提交复核','resume_change':'恢复工序',
    'shared_status':'共享状态','python_calc':'数值计算','draft_edit':'编辑草稿','draft_read':'读取草稿',
    'draft_check':'检查草稿','draft_repair':'修复草稿','draft_restore':'恢复草稿','file_read':'读取文件',
    'file_search':'搜索文件','evidence_search':'检索证据','evidence_read':'读取证据','research_search':'检索资料',
    'task_plan':'执行分析计划','task_status':'查看计划','task_resume':'续跑计划','delegate_parallel':'并行派工',
    'engineering_sweep':'数值工况扫描','engineering_compare':'工程候选比较',
    'hardware_system_check':'整机接口与变更影响复核',
    'hardware_screen_parts':'候选料手册复核',
    'hardware_module_plan':'模块参数预览','hardware_module_apply':'生成参数化模块副本',
    'engineering_decide':'待决定与证据复核',
    'engineering_progress':'工程状态与证据复核',
    'job_result':'查看后台任务','reda_probe':'模型探测',
}
GROUP_LABELS = {'master':'流程与派工','memory':'记忆','stage':'工序工具','check':'检查','native':'原生原理图',
                'pcb':'PCB','shared':'共享记录','probe':'探测','P1':'参考检索'}


def _config(name):
    return settings_path().with_name(name)


def _read_config(name, default):
    path = _config(name)
    if not path.exists():
        return default
    try:
        value = load_json(path)
    except (OSError, ValueError):
        return default
    return value if isinstance(value,type(default)) else default


def _write_config(name, data):
    path = _config(name)
    path.parent.mkdir(parents=True,exist_ok=True)
    with exclusive(path.with_suffix('.lock')):
        store(path,data)


def _load_defaults():
    data = _read_config('skill-defaults.json', {})
    return {k:v for k,v in data.items() if isinstance(v,dict) and isinstance(v.get('skills'),list)
            and isinstance(v.get('disabled'),list)}


def _load_presets():
    return _read_config('capability-presets.json', {})


def _template_id(project, stage):
    from reda.pipeline import stages as stage_mod
    if stage == 'project':
        return None
    if stage in stage_mod.IDS:
        template = templates.builtin_for(stage)
        return template['id'] if template else templates.DEFAULT
    card = catalog.custom(project).get(stage) or {}
    return card.get('template') or templates.DEFAULT


def _defaults_for(project, stage):
    """Resolve template defaults, then global overrides keyed by template or legacy stage key."""
    template_id = _template_id(project, stage)
    template = templates.get(template_id) if template_id else None
    base = dict(skills=list(template['skills'])[:4], disabled=list(template['disabled'])) if template else dict(skills=[], disabled=[])
    defaults = _load_defaults()
    raw = defaults.get(template_id) or defaults.get(stage)
    if isinstance(raw, dict):
        return dict(skills=list(raw.get('skills', []))[:4], disabled=list(raw.get('disabled', [])))
    return base


def _filter_defaults(project, stage, prefs):
    allowed_skills, allowed_tools = _allowed(project, stage)
    skills, disabled, skipped = [], [], []
    for value in prefs.get('skills', []) if isinstance(prefs.get('skills'), list) else []:
        if isinstance(value, str) and value in allowed_skills and value not in skills and len(skills) < 4:
            skills.append(value)
        elif value not in skipped:
            skipped.append(value)
    for value in prefs.get('disabled', []) if isinstance(prefs.get('disabled'), list) else []:
        if isinstance(value, str) and value in allowed_tools and value not in disabled:
            disabled.append(value)
        elif value not in skipped:
            skipped.append(value)
    return dict(skills=skills, disabled=disabled), skipped


def _has_prefs(project, stage):
    path = project/'.pipeline/extensions.json'
    if not path.exists():
        return False
    try:
        data = load_json(path)
    except (OSError, ValueError):
        return False
    return isinstance(data, dict) and stage in data


def apply_stage_defaults(project, stage, skills=None, disabled=None, overwrite=True):
    """Write validated default capabilities for one stage and keep an audit trail."""
    template_id = _template_id(project, stage)
    if skills is not None or disabled is not None:
        prefs = _validate_prefs(project, stage, dict(
            skills=list(skills or []), disabled=list(disabled or [])))
        skipped, source = [], 'override'
    else:
        resolved = _defaults_for(project, stage)
        prefs, skipped = _filter_defaults(project, stage, resolved)
        source = 'template:' + str(template_id)
    if not overwrite and _has_prefs(project, stage):
        return dict(prefs, skipped=[], source='kept', template=template_id, written=False)
    _save_prefs(project, stage, prefs)
    _record_project_audit(project, stage, 'defaults_inject',
                          dict(template=template_id, source=source, after=prefs, skipped=skipped))
    return dict(prefs, skipped=skipped, source=source, template=template_id, written=True)


def _stage_list(project):
    from reda.pipeline import stages as stage_mod, catalog as cat
    result = [dict(id='project',label='P0 项目主代理',number='P0',name='项目主代理')]
    for key in catalog.ids(project):
        card = stage_mod.card_for(project,key)
        number = cat.label(key,project)
        result.append(dict(id=key,label=f'{number} {card["name"]}',number=number,name=card['name']))
    return result


def _tool_names(project, stage):
    from reda.model.tool_registry import MASTER
    if stage=='project':
        return list(MASTER)
    from reda.model.stage_tools import catalog
    return [*catalog(stage,project,unfiltered=True)['tools'],'memory_search']


def _category(name, tool):
    if name.startswith(('check_','verify_')):
        return 'check','检查'
    if tool is not None and (tool.group=='master' or name.startswith(('task_','delegate','job_','workflow_','draft_'))):
        return 'flow','流程'
    if tool is not None and tool.action in ('read','analysis','local'):
        return 'read','只读'
    return 'write','写入'


def _tool_info(project, stage):
    from reda.model.tool_registry import TOOLS
    info = {}
    for name in _tool_names(project,stage):
        tool = TOOLS.get(name)
        description = tool.description if tool else ''
        label = TOOL_LABELS.get(name) or (description.split('。')[0][:28] if description else name)
        category, category_label = _category(name,tool)
        info[name] = dict(name=name,label=label,description=description,
                          group=(tool.group if tool else 'other'),
                          group_label=GROUP_LABELS.get(tool.group if tool else 'other','其他'),
                          action=(tool.action if tool else 'unknown'),
                          readonly=bool(tool and tool.action in ('read','analysis','local')),
                          stages=list(tool.stages) if tool else [],
                          batch=bool(tool and tool.batch),
                          category=category,category_label=category_label)
    return info


def _review_pack(pack):
    try:
        return packages.review(pack)
    except (ValueError,OSError,KeyError):
        return dict(scripts=[],blocked=[],license_known=False,manual=False,
                    warnings=['无法读取技能快照'],suspicious=[])


def _skill_entries(project, stage, selected):
    result = []
    legacy = skills()
    extension_ids = extensions()
    for id_,(name,body) in legacy.items():
        if id_ in BUILTIN:
            kind = 'builtin'
        elif id_ in extension_ids:
            kind = 'extension'
        else:
            kind = 'custom'
        result.append(dict(id=id_,name=name,title=name,body=body,description=body,kind=kind,
                           slug=id_,version='',license='',manual=False,deps=[],stages=[],tags=[],
                           keywords=[],source='内置指令' if kind=='builtin' else
                           ('文件扩展' if kind=='extension' else '自定义'),
                           origin='',blocked=[],digest='',chain=[id_],
                           risk=dict(scripts=[],blocked=[],license_known=True,manual=False,
                                     warnings=[],suspicious=[]),
                           selected=id_ in selected))
    for key,m,manual,group in runtime.entries(stage, catalog.tags(stage, project)):
        pack = group[m['name']]
        full = packages.full(pack)
        result.append(dict(id=key,name=m['title'],title=m['title'],body=m['description'],
                           description=m['description'],kind='pack',slug=m['name'],
                           version=m['version'],license=m['license'],manual=manual,
                           deps=m['deps'],stages=m['stages'],tags=m.get('tags',[]),
                           keywords=m.get('keywords',[]),source=m['source'],origin=m['origin'],
                           blocked=m['blocked'],digest=pack.digest,chain=list(group),
                           risk=_review_pack(full),selected=key in selected))
    return result


def _stale_selection(stage, selected, entry_list):
    keys = {e['id'] for e in entry_list}
    current = {e['slug']:e['id'] for e in entry_list if e['kind']=='pack'}
    stale = []
    for key in selected:
        if key.startswith('pack:') and key not in keys:
            slug = key.split(':',2)[1]
            stale.append(dict(id=key,slug=slug,current=current.get(slug)))
    return stale


def _installed_packs():
    builtin_packs = []
    for name,pack in packages.builtin().items():
        builtin_packs.append(dict(name=name,title=pack.meta['title'],version=pack.meta['version'],
                                  digest=pack.digest,license=pack.meta['license'],
                                  manual=pack.meta['manual'],deps=pack.meta['deps'],
                                  stages=pack.meta['stages'],source='内置',
                                  origin=pack.meta.get('origin',''),blocked=pack.meta['blocked'],
                                  description=pack.meta['description'],
                                  keywords=pack.meta.get('keywords',[]),risk=_review_pack(pack)))
    installed = []
    if not packages.db_path().exists():
        return builtin_packs, installed
    with packages.database(False) as db:
        rows = db.execute('SELECT name,digest,meta,source,at FROM packs ORDER BY rowid DESC').fetchall()
        active = {r['name']:r['digest'] for r in db.execute('SELECT name,digest FROM active')}
        history_rows = db.execute(
            "SELECT name,digest,previous,at,COALESCE(via,'activate') AS via "
            "FROM history ORDER BY rowid DESC").fetchall()
    grouped, hist = {}, {}
    for row in rows:
        try:
            meta = json.loads(row['meta'])
        except ValueError:
            continue
        grouped.setdefault(row['name'],[]).append(
            dict(meta,digest=row['digest'],root=row['source'],at=row['at']))
    for row in history_rows:
        hist.setdefault(row['name'],[]).append(dict(row))
    for name,versions in grouped.items():
        top = versions[0]
        installed.append(dict(name=name,title=top.get('title',name),version=top.get('version',''),
                              license=top.get('license','unknown'),manual=top.get('manual',False),
                              deps=top.get('deps',[]),stages=top.get('stages',[]),
                              keywords=top.get('keywords',[]),description=top.get('description',''),
                              origin=top.get('origin',''),blocked=top.get('blocked',[]),
                              active=active.get(name),versions=versions[:30],
                              history=hist.get(name,[])[:30]))
    return builtin_packs, installed


def _view(project, stage):
    prefs = preferences(project,stage)
    selected = set(prefs['skills'])
    tags = catalog.tags(stage, project)
    packs = menu(stage, tags)
    entry_list = _skill_entries(project,stage,selected)
    tool_info = _tool_info(project,stage)
    builtin_packs, installed = _installed_packs()
    return dict(skills={**skills(),**packs},tools=list(tool_info),tool_info=tool_info,
                prefs=prefs,builtin=[*BUILTIN,*packs,*extensions()],entries=entry_list,
                stale=_stale_selection(stage,prefs['skills'],entry_list),
                agents=_stage_list(project),defaults=_defaults_for(project,stage),
                template=_template_id(project,stage),
                builtin_packs=builtin_packs,installed_packs=installed)


def _allowed(project, stage):
    return {**skills(),**menu(stage, catalog.tags(stage, project))}, _tool_names(project,stage)


def _save_prefs(project, stage, prefs):
    path = project/'.pipeline/extensions.json'
    with exclusive(path.with_suffix('.lock')):
        data = load_json(path) if path.exists() else {}
        data[stage] = dict(skills=list(prefs['skills']),disabled=list(prefs['disabled']))
        store(path,data)


def _audit_path(project):
    return project/'.pipeline/library-audit.jsonl'


def _record_project_audit(project, stage, action, detail):
    path = _audit_path(project)
    path.parent.mkdir(parents=True,exist_ok=True)
    with exclusive(path.with_suffix('.lock')):
        with path.open('a',encoding='utf8') as stream:
            stream.write(json.dumps(dict(at=int(time.time()),stage=stage,action=action,
                                         detail=detail),ensure_ascii=False)+'\n')


def _project_audit(project, limit=100):
    path = _audit_path(project)
    if not path.exists():
        return []
    lines = path.read_text(encoding='utf8').splitlines()[-max(1,min(int(limit),500)):]
    result = []
    for line in lines:
        try:
            item = json.loads(line)
        except ValueError:
            continue
        if isinstance(item,dict):
            result.append(item)
    return list(reversed(result))


def apply_defaults(project):
    """Apply resolved template defaults to every active stage that has no preferences yet."""
    result = {}
    for stage in catalog.ids(project):
        info = apply_stage_defaults(project, stage, overwrite=False)
        if info.get('written'):
            result[stage] = dict(skills=info['skills'], disabled=info['disabled'])
    return result


def _validate_prefs(project, stage, prefs):
    allowed_skills, allowed_tools = _allowed(project,stage)
    if (not isinstance(prefs.get('skills'),list) or not isinstance(prefs.get('disabled'),list)
            or not all(isinstance(v,str) for v in prefs['skills'])
            or not all(isinstance(v,str) for v in prefs['disabled'])):
        raise ValueError('无效的技能或插件')
    if len(prefs['skills'])>4:
        raise ValueError('每个代理最多同时启用 4 个技能')
    if (not all(v in allowed_skills for v in prefs['skills'])
            or not all(v in allowed_tools for v in prefs['disabled'])):
        raise ValueError('无效的技能或插件')
    return dict(skills=list(prefs['skills']),disabled=list(prefs['disabled']))


def _preview(stage, args):
    id_, digest = args.get('id'), args.get('digest')
    chain_names = []
    if digest:
        pack = packages.by_digest(digest)
        chain_names = [pack.meta['name']]
        key = None
    else:
        found = None
        for key,m,manual,group in runtime.entries(stage):
            if key==id_:
                found = (key,m,group)
                break
        if not found:
            raise ValueError('技能版本、附件或查询操作无效')
        key,m,group = found
        pack = packages.full(group[m['name']])
        chain_names = list(group)
    file = args.get('file','SKILL.md')
    if not isinstance(file,str) or file not in pack.text:
        raise ValueError('技能版本、附件或查询操作无效')
    return dict(text=pack.text[file],files=sorted(pack.text),digest=pack.digest,
                chain=chain_names,blocked=pack.meta['blocked'],
                origin=pack.meta.get('origin',''),source=pack.meta.get('source',''),
                meta={k:pack.meta.get(k) for k in ('name','title','description','version','license',
                                                    'manual','deps','tags','keywords','stages')},
                risk=_review_pack(pack),
                tests=packages.self_test(pack) if args.get('test') else None)


def _find_pack(name, digest=None):
    if digest:
        return packages.by_digest(digest)
    pool = packages.catalog()
    if name not in pool:
        raise ValueError('未找到该技能')
    return packages.full(pool[name])


def inspect_library(project,stage,args):
    packages.user_only()
    if stage not in ('project',*catalog.ids(project)) or not isinstance(args,dict):
        raise ValueError('请选择有效代理')
    action = args.get('action','preview')
    if action=='report':
        return metrics.report(project,stage)
    if action=='summary':
        return metrics.summary(project,stage)
    if action=='export':
        return dict(rows=metrics.export_rows(project,stage,args.get('limit',5000)))
    if action=='preview':
        return _preview(stage,args)
    if action in ('scan','updates'):
        root = args.get('root')
        if not isinstance(root,str) or not root.strip():
            raise ValueError('请填写技能库目录')
        return packages.updates(root.strip())
    if action=='versions':
        name = args.get('name')
        if not isinstance(name,str) or not name:
            raise ValueError('缺少技能名称')
        return packages.versions(name)
    if action=='diff':
        name = args.get('name')
        old, new = args.get('old'), args.get('new')
        if not isinstance(name,str) or not isinstance(old,str) or not isinstance(new,str):
            raise ValueError('需要技能名称和两个版本摘要')
        return packages.diff(name,old,new)
    if action=='test':
        name, digest = args.get('name'), args.get('digest')
        pack = _find_pack(name if isinstance(name,str) else '', digest if isinstance(digest,str) else None)
        return dict(name=pack.meta['name'],digest=pack.digest,**packages.self_test(pack))
    if action=='audit':
        limit = args.get('limit',100)
        return dict(project=_project_audit(project,limit),global_=packages.recent_audit(limit))
    if action=='defaults':
        return _load_defaults()
    if action=='presets':
        return _load_presets()
    if action=='templates':
        return templates.list_all()
    raise ValueError('技能版本、附件或查询操作无效')


def manage(project,stage,args=None):
    packages.user_only()
    if stage not in ('project',*catalog.ids(project)):
        raise ValueError('请选择有效代理')
    if args is not None:
        action = args.get('action')
        if action=='feedback':
            metrics.feedback(project,stage,args['run'],args['outcome'],args['note'])
            return dict(saved=True)
        if action=='set':
            prefs = _validate_prefs(project,stage,args)
            targets = args.get('targets') or []
            if not isinstance(targets,list) or not all(isinstance(t,str) for t in targets):
                raise ValueError('无效的目标代理')
            agents = {a['id'] for a in _stage_list(project)}
            if any(t not in agents for t in targets):
                raise ValueError('无效的目标代理')
            before = preferences(project,stage)
            _save_prefs(project,stage,prefs)
            _record_project_audit(project,stage,'set',dict(before=before,after=prefs))
            for target in targets:
                if target==stage:
                    continue
                allowed_skills, allowed_tools = _allowed(project,target)
                target_prefs = dict(
                    skills=[v for v in prefs['skills'] if v in allowed_skills][:4],
                    disabled=[v for v in prefs['disabled'] if v in allowed_tools])
                _save_prefs(project,target,target_prefs)
                _record_project_audit(project,target,'copy',dict(source=stage,after=target_prefs))
            return _view(project,stage)
        if action=='add':
            path = settings_path().with_name('skills.json')
            with exclusive(path.with_suffix('.lock')):
                data = load_json(path) if path.exists() else {}
                name,body = args['name'].strip(),args['body'].strip()
                if not 0<len(name)<=60 or not 0<len(body)<=1500:
                    raise ValueError('请填写名称和技能内容')
                if any(n==name for n,_ in {**skills(),**menu(stage, catalog.tags(stage, project))}.values()):
                    raise ValueError('技能名称已存在')
                data[uuid4().hex] = [name,body]
                store(path,data)
            _record_project_audit(project,stage,'add',dict(name=name))
            return _view(project,stage)
        if action=='remove':
            id_ = args.get('id')
            if not isinstance(id_,str):
                raise ValueError('缺少技能编号')
            if id_ in BUILTIN:
                raise ValueError('不能删除内置技能')
            extension_ids = extensions()
            if id_ in extension_ids:
                root = settings_path().parent/'skills'
                removed = False
                for path in sorted(root.glob('*.json')):
                    try:
                        if linked(path) or not path.is_file() or path.stat().st_size>8192:
                            continue
                        data = load_json(path)
                    except (OSError,ValueError):
                        continue
                    if (isinstance(data,dict) and set(data)=={'name','body'}
                            and 'local-'+fingerprint(data)==id_):
                        path.unlink()
                        removed = True
                        break
                if not removed:
                    raise ValueError('未找到扩展技能文件')
            else:
                path = settings_path().with_name('skills.json')
                with exclusive(path.with_suffix('.lock')):
                    data = load_json(path) if path.exists() else {}
                    if id_ not in data:
                        raise ValueError('不能删除内置技能')
                    name = data[id_][0]
                    del data[id_]
                    store(path,data)
            _record_project_audit(project,stage,'remove',dict(id=id_))
            return _view(project,stage)
        if action=='import':
            root = args.get('root')
            if not isinstance(root,str) or not root.strip():
                raise ValueError('请填写技能库目录')
            report = packages.scan_report(root.strip())
            items = report['items']
            names = args.get('names')
            if names is not None:
                if not isinstance(names,list) or not all(isinstance(n,str) for n in names):
                    raise ValueError('无效的技能名称列表')
                by_name = {item.meta['name']:item for item in items}
                missing = set(names)-by_name.keys()
                if missing:
                    raise ValueError('目录没有这些技能 '+'、'.join(sorted(missing)))
                items = [by_name[name] for name in names]
            packages.install(items,Path(root.strip()).resolve())
            _record_project_audit(project,stage,'import',dict(root=root.strip(),
                                                              names=[i.meta['name'] for i in items]))
            return dict(imported=[dict(name=i.meta['name'],digest=i.digest,version=i.meta['version'])
                                  for i in items],errors=report['errors'],count=len(items))
        if action=='activate':
            digest = args.get('digest')
            if not isinstance(digest,str):
                raise ValueError('缺少版本摘要')
            result = packages.activate(digest)
            _record_project_audit(project,stage,'activate',dict(digest=digest,name=result.get('name')))
            return result
        if action=='deactivate':
            name = args.get('name')
            if not isinstance(name,str):
                raise ValueError('缺少技能名称')
            result = packages.deactivate(name)
            _record_project_audit(project,stage,'deactivate',dict(name=name))
            return result
        if action=='rollback':
            name = args.get('name')
            if not isinstance(name,str):
                raise ValueError('缺少技能名称')
            digest = args.get('digest')
            result = packages.rollback(name,digest if isinstance(digest,str) else None)
            _record_project_audit(project,stage,'rollback',dict(name=name,digest=digest))
            return result
        if action=='uninstall':
            name,digest = args.get('name'),args.get('digest')
            if not isinstance(name,str) or not isinstance(digest,str):
                raise ValueError('需要技能名称和版本摘要')
            result = packages.uninstall(name,digest)
            _record_project_audit(project,stage,'uninstall',dict(name=name,digest=digest))
            return result
        if action=='defaults_set':
            prefs = _validate_prefs(project,stage,args)
            template_id = _template_id(project,stage) or stage
            data = _load_defaults()
            data[template_id] = prefs
            _write_config('skill-defaults.json',data)
            packages.record_audit('defaults_set',template_id,'',prefs)
            _record_project_audit(project,stage,'defaults_set',dict(template=template_id,**prefs))
            return dict(prefs,template=template_id)
        if action=='defaults_reset':
            result = apply_stage_defaults(project,stage)
            return _view(project,stage) if result.get('written') else dict(_view(project,stage),skipped=result.get('skipped',[]))
        if action=='template_save':
            tid = args.get('id')
            if not isinstance(tid,str) or not tid:
                raise ValueError('缺少模板编号')
            result = templates.save_user(tid,dict(name=args.get('name'),description=args.get('description',''),
                rule=args.get('rule'),skills=args.get('skills',[]),disabled=args.get('disabled',[]),
                tags=args.get('tags',[tid])))
            packages.record_audit('template_save',tid,'',{'name':result['name']})
            return result
        if action=='template_delete':
            tid = args.get('id')
            result = templates.delete_user(tid)
            packages.record_audit('template_delete',tid,'',{})
            return result
        if action=='preset_save':
            name = args.get('name')
            if not isinstance(name,str) or not 1<=len(name.strip())<=60:
                raise ValueError('请填写 1 至 60 字预设名称')
            name = name.strip()
            agents = {a['id'] for a in _stage_list(project)}
            stages_arg = args.get('stages')
            if stages_arg is None:
                stages_arg = {stage:preferences(project,stage)}
            if not isinstance(stages_arg,dict) or not stages_arg:
                raise ValueError('预设没有代理配置')
            saved = {}
            for key,prefs in stages_arg.items():
                if key not in agents or not isinstance(prefs,dict):
                    raise ValueError('预设包含无效代理')
                saved[key] = _validate_prefs(project,key,prefs)
            presets = _load_presets()
            presets[name] = dict(stages=saved,created=int(time.time()))
            _write_config('capability-presets.json',presets)
            packages.record_audit('preset_save',name,'',{'stages':sorted(saved)})
            return dict(name=name,stages=sorted(saved))
        if action=='preset_apply':
            name = args.get('name')
            presets = _load_presets()
            if not isinstance(name,str) or name not in presets:
                raise ValueError('未找到该预设')
            preset = presets[name]
            if not isinstance(preset,dict) or not isinstance(preset.get('stages'),dict):
                raise ValueError('预设格式无效')
            agents = {a['id'] for a in _stage_list(project)}
            applied = []
            for key,prefs in preset['stages'].items():
                if key not in agents or not isinstance(prefs,dict):
                    continue
                allowed_skills, allowed_tools = _allowed(project,key)
                filtered = dict(
                    skills=[v for v in prefs.get('skills',[]) if isinstance(v,str) and v in allowed_skills][:4],
                    disabled=[v for v in prefs.get('disabled',[]) if isinstance(v,str) and v in allowed_tools])
                _save_prefs(project,key,filtered)
                _record_project_audit(project,key,'preset_apply',dict(name=name,after=filtered))
                applied.append(key)
            return dict(name=name,applied=applied)
        if action=='preset_delete':
            name = args.get('name')
            presets = _load_presets()
            if not isinstance(name,str) or name not in presets:
                raise ValueError('未找到该预设')
            del presets[name]
            _write_config('capability-presets.json',presets)
            packages.record_audit('preset_delete',name,'',{})
            return dict(name=name,deleted=True)
        raise ValueError('无效的操作')
    return _view(project,stage)


def instructions(project,stage):
    keys = preferences(project,stage)['skills']
    if not keys: return ''
    pool = skills()
    return '\n'.join(pool[k][1] for k in keys if k in pool)
