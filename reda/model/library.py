"""Global instruction library, package lifecycle and project-local agent switches."""
from contextlib import nullcontext
from uuid import uuid4
import json
import time

from reda.core.arguments import reject_if, require
from reda.core.jsonio import append_audit, edit, load_json, optional_settings, read_audit, store
from reda.core.locks import exclusive
from reda.core.config import settings_path
from reda.core.preferences import preferences
from reda.pipeline import catalog, templates
from reda.pipeline.stages import StageCards
from reda.skill_engine.instructions import BUILTIN, skills, extensions, extension_files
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


def _load_defaults():
    data = optional_settings(settings_path().with_name('skill-defaults.json'))
    return {k:v for k,v in data.items() if isinstance(v,dict) and isinstance(v.get('skills'),list)
            and isinstance(v.get('disabled'),list)}


def _load_presets():
    return optional_settings(settings_path().with_name('capability-presets.json'))


def _defaults_for(template_id, stage, defaults):
    """Apply global overrides keyed by template or legacy stage key."""
    source = defaults.get(template_id) or defaults.get(stage) or templates.get(template_id) or {}
    return dict(skills=list(source.get('skills',[]))[:4],disabled=list(source.get('disabled',[])))


def _capabilities(cards):
    """Resolve installed versions once per user operation. Check every dependency for each stage."""
    legacy = set(skills())
    packs = list(runtime.entries('project'))

    def allowed(stage):
        tags = {stage,*catalog.tags(stage,cards=cards.custom)}
        keys = {key for key,_,_,group in packs if runtime.applies(group,stage,tags)}
        return legacy | keys, set(_tool_names(cards,stage))
    return allowed


def _prepare_defaults(cards, stage, allowed, defaults, override=None):
    template = catalog.template_id(stage,cards.custom)
    if override is not None:
        prefs = _validate_prefs(allowed,override)
        return prefs, dict(template=template,source='override',skipped=[])
    resolved = _defaults_for(template,stage,defaults)
    prefs, skipped = dict(skills=[],disabled=[]), []
    for key,choices in (('skills',allowed[0]),('disabled',allowed[1])):
        kept = prefs[key]
        for value in resolved[key]:
            if isinstance(value,str) and value in choices and value not in kept:
                kept.append(value)
            elif value not in skipped:
                skipped.append(value)
    return prefs, dict(template=template,source='template:'+str(template),skipped=skipped)


def _apply_prefs(project, changes, *, overwrite=True):
    """Commit all affected agents together, retaining a separate audit entry for each."""
    path = project/'.pipeline/extensions.json'
    writes, audit = {}, []
    with exclusive(path.with_suffix('.lock')):
        data = load_json(path) if path.exists() else {}
        for stage,prefs,action,detail in changes:
            if not overwrite and stage in data:
                continue
            if action=='set':
                detail = dict(before=data.get(stage,dict(skills=[],disabled=[])))
            data[stage] = writes[stage] = prefs
            audit.append((stage,action,dict(**detail,after=prefs)))
        if writes:
            store(path,data)
    for stage,action,detail in audit:
        _record_project_audit(project,stage,action,detail)
    return writes


def apply_stage_defaults(project, stage, skills=None, disabled=None, overwrite=True):
    override = None
    if skills is not None or disabled is not None:
        override = dict(skills=list(skills or []),disabled=list(disabled or []))
    cards = StageCards(project)
    allowed = _capabilities(cards)
    prefs, detail = _prepare_defaults(cards,stage,allowed(stage),_load_defaults(),override)
    written = _apply_prefs(project,[(stage,prefs,'defaults_inject',detail)],overwrite=overwrite)
    if not written:
        detail.update(source='kept',skipped=[])
    return dict(prefs,**detail,written=bool(written))


def apply_defaults(project):
    cards = StageCards(project)
    allowed,defaults = _capabilities(cards),_load_defaults()
    changes = []
    for stage in cards:
        prefs,detail = _prepare_defaults(cards,stage,allowed(stage),defaults)
        changes.append((stage,prefs,'defaults_inject',detail))
    return _apply_prefs(project, changes, overwrite=False)


def _stage_list(project, cards=None):
    cards = cards or StageCards(project)
    result = [dict(id='project',label='P0 项目主代理',number='P0',name='项目主代理')]
    for index,key in enumerate(cards,1):
        name = cards[key]['name']
        result.append(dict(id=key,label=f'P{index} {name}',number=f'P{index}',name=name))
    return result


def _tool_names(cards, stage):
    from reda.model.tool_registry import MASTER
    if stage=='project':
        return list(MASTER)
    from reda.model.stage_tools import catalog
    return [*catalog(stage,cards.project,unfiltered=True,cards=cards)['tools'],'memory_search']


def _category(name, tool):
    if name.startswith(('check_','verify_')):
        return 'check','检查'
    if tool is not None and (tool.group=='master' or name.startswith(('task_','delegate','job_','workflow_','draft_'))):
        return 'flow','流程'
    if tool is not None and tool.action in ('read','analysis','local'):
        return 'read','只读'
    return 'write','写入'


def _tool_info(cards, stage):
    from reda.model.tool_registry import TOOLS
    info = {}
    for name in _tool_names(cards,stage):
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


def _skill_entries(legacy, extension_ids, selected, available, db):
    result, packs = [], {}
    for id_,(name,body) in legacy.items():
        kind = 'builtin' if id_ in BUILTIN else 'extension' if id_ in extension_ids else 'custom'
        result.append(dict(id=id_,name=name,title=name,body=body,description=body,kind=kind,
                           slug=id_,version='',license='',manual=False,deps=[],stages=[],tags=[],
                           keywords=[],source='内置指令' if kind=='builtin' else
                           ('文件扩展' if kind=='extension' else '自定义'),
                           origin='',blocked=[],digest='',chain=[id_],
                           risk=dict(scripts=[],blocked=[],license_known=True,manual=False,
                                     warnings=[],suspicious=[]),
                           selected=id_ in selected))
    for key,m,manual,group in available:
        packs[key] = runtime.menu_item(m,manual,group)
        pack = packages.full(group[m['name']],db)
        result.append(dict(id=key,name=m['title'],title=m['title'],body=m['description'],
                           description=m['description'],kind='pack',slug=m['name'],
                           version=m['version'],license=m['license'],manual=manual,
                           deps=m['deps'],stages=m['stages'],tags=m.get('tags',[]),
                           keywords=m.get('keywords',[]),source=m['source'],origin=m['origin'],
                           blocked=m['blocked'],digest=pack.digest,chain=list(group),
                           risk=_review_pack(pack),selected=key in selected))
    return result, packs


def _stale_selection(selected, entry_list):
    current = {e['slug']:e['id'] for e in entry_list if e['kind']=='pack'}
    keys = {e['id'] for e in entry_list}
    stale = []
    for key in selected:
        if key.startswith('pack:') and key not in keys:
            slug = key.split(':',2)[1]
            stale.append(dict(id=key,slug=slug,current=current.get(slug)))
    return stale


def _pack_details(name, meta):
    return dict(name=name,title=meta.get('title',name),version=meta.get('version',''),
                license=meta.get('license','unknown'),manual=meta.get('manual',False),
                deps=meta.get('deps',[]),stages=meta.get('stages',[]),
                keywords=meta.get('keywords',[]),description=meta.get('description',''),
                origin=meta.get('origin',''),blocked=meta.get('blocked',[]))


def _installed_packs(db):
    builtin = [dict(_pack_details(name,pack.meta),digest=pack.digest,source='内置',risk=_review_pack(pack))
               for name,pack in packages.builtin().items()]
    if db is None:
        return builtin, []
    active = dict(db.execute('SELECT name,digest FROM active'))
    installed = {}
    # Limit the display per skill, without truncating stored versions or rollback history.
    for row in db.execute('SELECT name,digest,meta,source,at FROM packs ORDER BY rowid DESC'):
        name = row['name']
        if name in installed and len(installed[name]['versions']) >= 30:
            continue
        try:
            meta = json.loads(row['meta'])
        except ValueError:
            continue
        if name not in installed:
            installed[name] = dict(_pack_details(name,meta),active=active.get(name),versions=[],history=[])
        installed[name]['versions'].append(dict(meta,digest=row['digest'],root=row['source'],at=row['at']))
    for row in db.execute("SELECT name,digest,previous,at,COALESCE(via,'activate') AS via "
                          "FROM history ORDER BY rowid DESC"):
        item = installed.get(row['name'])
        if item and len(item['history']) < 30:
            item['history'].append(dict(row))
    return builtin, list(installed.values())


def _view(project, stage, cards):
    prefs = preferences(project,stage)
    local = extensions()
    legacy = skills(local=local)
    tags = catalog.tags(stage,cards=cards.custom)
    # Scope selection, digests and displayed details to the same read transaction.
    with packages.database(False) if packages.db_path().exists() else nullcontext() as db:
        if db is not None:
            db.execute('BEGIN')
        pool = packages.catalog(db) if db is not None else packages.builtin()
        available = runtime.entries(stage,tags,pool=pool)
        entry_list,packs = _skill_entries(legacy,local,set(prefs['skills']),available,db)
        builtin_packs,installed = _installed_packs(db)
    tool_info = _tool_info(cards,stage)
    template = catalog.template_id(stage,cards.custom)
    return dict(skills={**legacy,**packs},tools=list(tool_info),tool_info=tool_info,
                prefs=prefs,builtin=[*BUILTIN,*packs,*local],entries=entry_list,
                stale=_stale_selection(prefs['skills'],entry_list),
                agents=_stage_list(project,cards),defaults=_defaults_for(template,stage,_load_defaults()),
                template=template,builtin_packs=builtin_packs,installed_packs=installed)


def _copy_prefs(allowed,prefs):
    skills,tools = allowed
    return dict(skills=[v for v in prefs.get('skills',[]) if isinstance(v,str) and v in skills][:4],
                disabled=[v for v in prefs.get('disabled',[]) if isinstance(v,str) and v in tools])


def _record_project_audit(project, stage, action, detail):
    append_audit(project/'.pipeline/library-audit.jsonl',stage=stage,action=action,detail=detail)


def _validate_prefs(allowed, prefs):
    allowed_skills, allowed_tools = allowed
    reject_if(not isinstance(prefs.get('skills'),list) or not isinstance(prefs.get('disabled'),list)
              or not all(isinstance(v,str) for v in prefs['skills'])
              or not all(isinstance(v,str) for v in prefs['disabled']), '无效的技能或插件')
    reject_if(len(prefs['skills'])>4, '每个代理最多同时启用 4 个技能')
    reject_if(not all(v in allowed_skills for v in prefs['skills'])
              or not all(v in allowed_tools for v in prefs['disabled']), '无效的技能或插件')
    return dict(skills=list(prefs['skills']),disabled=list(prefs['disabled']))


def _preview(stage, args):
    id_, digest = args.get('id'), args.get('digest')
    if digest:
        pack = packages.by_digest(digest)
        chain_names = [pack.meta['name']]
    else:
        found = next(((m,group) for key,m,_,group in runtime.entries(stage) if key==id_), None)
        require(found, '技能版本、附件或查询操作无效')
        meta,group = found
        pack = packages.full(group[meta['name']])
        chain_names = list(group)
    file = args.get('file','SKILL.md')
    reject_if(not isinstance(file,str) or file not in pack.text, '技能版本、附件或查询操作无效')
    return dict(text=pack.text[file],files=sorted(pack.text),digest=pack.digest,
                chain=chain_names,blocked=pack.meta['blocked'],
                origin=pack.meta.get('origin',''),source=pack.meta.get('source',''),
                meta={k:pack.meta.get(k) for k in ('name','title','description','version','license',
                                                    'manual','deps','tags','keywords','stages')},
                risk=_review_pack(pack),
                tests=packages.self_test(pack) if args.get('test') else None)


def inspect_library(project,stage,args):
    packages.user_only()
    reject_if(stage not in ('project',*catalog.ids(project)) or not isinstance(args,dict), '请选择有效代理')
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
        require(isinstance(root,str) and root.strip(), '请填写技能库目录')
        return packages.updates(root.strip())
    if action=='versions':
        name = args.get('name')
        require(isinstance(name,str) and name, '缺少技能名称')
        return packages.versions(name)
    if action=='diff':
        name = args.get('name')
        old, new = args.get('old'), args.get('new')
        require(isinstance(name,str) and isinstance(old,str) and isinstance(new,str), '需要技能名称和两个版本摘要')
        return packages.diff(name,old,new)
    if action=='test':
        name, digest = args.get('name'), args.get('digest')
        return packages.test_version(name if isinstance(name,str) else '', digest if isinstance(digest,str) else None)
    if action=='audit':
        limit = args.get('limit',100)
        return dict(project=read_audit(project/'.pipeline/library-audit.jsonl',limit),global_=packages.recent_audit(limit))
    if action=='defaults':
        return _load_defaults()
    if action=='presets':
        return _load_presets()
    if action=='templates':
        return templates.list_all()
    raise ValueError('技能版本、附件或查询操作无效')


def manage(project,stage,args=None):
    packages.user_only()
    cards = StageCards(project)
    require(stage=='project' or stage in cards, '请选择有效代理')
    if args is None:
        return _view(project,stage,cards)
    action = args.get('action')
    if action=='feedback':
        metrics.feedback(project,stage,args['run'],args['outcome'],args['note'])
        return dict(saved=True)
    if action=='set':
        allowed = _capabilities(cards)
        prefs = _validate_prefs(allowed(stage),args)
        targets = args.get('targets') or []
        require(isinstance(targets,list) and all(isinstance(t,str) for t in targets), '无效的目标代理')
        agents = {a['id'] for a in _stage_list(project,cards)}
        reject_if(any(t not in agents for t in targets), '无效的目标代理')
        changes = [(stage,prefs,'set',{})]
        changes.extend((target,_copy_prefs(allowed(target),prefs),'copy',dict(source=stage))
                       for target in targets if target!=stage)
        _apply_prefs(project,changes)
        return _view(project,stage,cards)
    if action=='add':
        with edit(settings_path().with_name('skills.json')) as data:
            name,body = args['name'].strip(),args['body'].strip()
            require(0<len(name)<=60 and 0<len(body)<=1500, '请填写名称和技能内容')
            if any(n==name for n,_ in {**skills(),**menu(stage, catalog.tags(stage,cards=cards.custom))}.values()):
                raise ValueError('技能名称已存在')
            data[uuid4().hex] = [name,body]
        _record_project_audit(project,stage,'add',dict(name=name))
        return _view(project,stage,cards)
    if action=='remove':
        id_ = args.get('id')
        require(isinstance(id_,str), '缺少技能编号')
        reject_if(id_ in BUILTIN, '不能删除内置技能')
        if id_ in extensions():
            path = next((path for key,path,_ in extension_files() if key==id_),None)
            require(path is not None, '未找到扩展技能文件')
            path.unlink()
        else:
            with edit(settings_path().with_name('skills.json')) as data:
                require(id_ in data, '不能删除内置技能')
                del data[id_]
        _record_project_audit(project,stage,'remove',dict(id=id_))
        return _view(project,stage,cards)
    if action=='import':
        root = args.get('root')
        require(isinstance(root,str) and root.strip(), '请填写技能库目录')
        report = packages.import_directory(root.strip(),args.get('names'))
        items = report['items']
        _record_project_audit(project,stage,'import',dict(root=root.strip(),
                                                          names=[i.meta['name'] for i in items]))
        return dict(imported=[dict(name=i.meta['name'],digest=i.digest,version=i.meta['version'])
                              for i in items],errors=report['errors'],count=len(items))
    if action in ('activate','deactivate','rollback','uninstall'):
        name,digest = args.get('name'),args.get('digest')
        if action=='activate':
            require(isinstance(digest,str), '缺少版本摘要')
            result = packages.activate(digest)
            detail = dict(digest=digest,name=result.get('name'))
        elif action=='uninstall':
            require(isinstance(name,str) and isinstance(digest,str), '需要技能名称和版本摘要')
            result = packages.uninstall(name,digest)
            detail = dict(name=name,digest=digest)
        else:
            require(isinstance(name,str), '缺少技能名称')
            detail = dict(name=name)
            if action=='rollback':
                detail['digest'] = digest
                result = packages.rollback(name,digest if isinstance(digest,str) else None)
            else:
                result = packages.deactivate(name)
        _record_project_audit(project,stage,action,detail)
        return result
    if action=='defaults_set':
        allowed = _capabilities(cards)
        prefs = _validate_prefs(allowed(stage),args)
        template_id = catalog.template_id(stage,cards.custom) or stage
        with edit(settings_path().with_name('skill-defaults.json'),load=_load_defaults) as data:
            data[template_id] = prefs
        packages.record_audit('defaults_set',template_id,'',prefs)
        _record_project_audit(project,stage,'defaults_set',dict(template=template_id,**prefs))
        return dict(prefs,template=template_id)
    if action=='defaults_reset':
        apply_stage_defaults(project,stage)
        return _view(project,stage,cards)
    if action=='template_save':
        tid = args.get('id')
        require(isinstance(tid,str) and tid, '缺少模板编号')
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
        require(isinstance(name,str) and 1<=len(name.strip())<=60, '请填写 1 至 60 字预设名称')
        name = name.strip()
        agents = {a['id'] for a in _stage_list(project,cards)}
        stages_arg = args.get('stages')
        if stages_arg is None:
            stages_arg = {stage:preferences(project,stage)}
        require(isinstance(stages_arg,dict) and stages_arg, '预设没有代理配置')
        saved,allowed = {},_capabilities(cards)
        for key,prefs in stages_arg.items():
            reject_if(key not in agents or not isinstance(prefs,dict), '预设包含无效代理')
            saved[key] = _validate_prefs(allowed(key),prefs)
        with edit(settings_path().with_name('capability-presets.json'),load=_load_presets) as presets:
            presets[name] = dict(stages=saved,created=int(time.time()))
        packages.record_audit('preset_save',name,'',{'stages':sorted(saved)})
        return dict(name=name,stages=sorted(saved))
    if action=='preset_apply':
        name = args.get('name')
        presets = _load_presets()
        reject_if(not isinstance(name,str) or name not in presets, '未找到该预设')
        preset = presets[name]
        require(isinstance(preset,dict) and isinstance(preset.get('stages'),dict), '预设格式无效')
        agents = {a['id'] for a in _stage_list(project,cards)}
        allowed = _capabilities(cards)
        changes = [(key,_copy_prefs(allowed(key),prefs),action,dict(name=name))
                   for key,prefs in preset['stages'].items() if key in agents and isinstance(prefs,dict)]
        return dict(name=name,applied=list(_apply_prefs(project,changes)))
    if action=='preset_delete':
        name = args.get('name')
        with edit(settings_path().with_name('capability-presets.json'),load=_load_presets) as presets:
            reject_if(not isinstance(name,str) or name not in presets, '未找到该预设')
            del presets[name]
        packages.record_audit('preset_delete',name,'',{})
        return dict(name=name,deleted=True)
    raise ValueError('无效的操作')


def instructions(project,stage):
    keys = preferences(project,stage)['skills']
    if not keys: return ''
    pool = skills()
    return '\n'.join(pool[k][1] for k in keys if k in pool)
