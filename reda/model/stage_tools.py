"""Built-in stage plugins. Only the installed template selects the checker and inputs."""
from functools import partial
import json

from reda.core import security
from reda.core.arguments import reject_if, require
from reda.core.jsonio import parse_json
from reda.model.pages import board_receipt, board_page, input_page
from reda.model import tool_registry as registry

from reda.checks import engineering
from reda.pipeline import stages, shared, lessons


def catalog(stage, project=None, *, unfiltered=False, cards=None):
    rule = (cards[stage] if cards is not None else stages.card_for(project,stage))['rule']
    names = registry.stage_names(stage,rule['kind'])
    inputs = list(rule['files'])
    if stage==stages.catalog.REQUIREMENTS:
        inputs.append('refs/refs.md')
    if stage in ('P3','P4','P5'):
        inputs.extend(['design.json','native-schematic.json'])
    if stage=='P2':
        inputs.append('engineering-intent.json')
    if project is not None and stage=='P5' and (project/'native-schematic.json').is_file():
        from reda.core.jsonio import load_json
        import re
        path=project/'native-schematic.json'
        if path.resolve()==project.resolve()/path.name:
            try:
                key=load_json(path).get('name','')
                if isinstance(key,str) and re.fullmatch('G-[0-9a-f]{16}',key):
                    inputs.append(f'engineering/{key}/parts.csv')
            except (OSError,ValueError,AttributeError):
                pass
    if stage in ('P4','P5'):
        inputs.append('schematic-parts.json')
    if stage in engineering.REGISTRY:
        inputs.append(f'checks/{engineering.REGISTRY[stage].__name__}.json')
    if project is not None and not unfiltered:
        from reda.core.preferences import preferences
        disabled = preferences(project,stage)['disabled']
        names = [n for n in names if n not in disabled]
    return dict(plugin=rule['kind'],inputs=inputs,tools=names)


def input_status(project,stage,inputs):
    """Presence is a hint only. Do not inspect hidden sign-offs or bypass a job snapshot."""
    from .job_inputs import input_path
    if security.denied_actions(project,stage,{'read'},include_approval=True):
        return {}
    available, missing = [], []
    for file in inputs:
        if file.startswith('reviews/'):
            continue
        try:
            path = security.safe_path(project,file)
            if path!=project.resolve()/file:
                continue
            source = input_path(project,stage,file,path)
            (available if source.is_file() else missing).append(file)
        except FileNotFoundError:
            missing.append(file)
        except (OSError,ValueError):
            continue
    return dict(available_inputs=available,missing_inputs=missing)


def execute(project, stage, name, args, *, snapshot=None, pages=None, deadline=None, turn_id=None, revision=None):
    args = registry.validate(name,args)
    resource=name
    if name=='publish_record':
        shared.validate_new_key(args['key'])
    if name=='read_input':
        resource=security.safe_path(project,args.get('file','')).relative_to(project.resolve()).as_posix()
    # The paired copy/project check for pcb_build binds the resolved PCB
    # snapshot in board_tools after this read-only lookup.
    action='analysis' if name=='pcb_build' else security.classify(name)
    with security.guard(project,stage,action,resource,args):
        if name=='find_devices' and deadline is not None:
            import time
            from reda.schematic.native import find_devices
            security.deny_if(name not in catalog(stage,project)['tools'], '此工序未启用批量查料')
            return find_devices(args['queries'],timeout_s=min(90,deadline-time.monotonic()))
        reject_if(snapshot is not None and snapshot.project != project.resolve(), '工程快照不属于当前项目')
        if pages is None or name not in ('board_query','read_input'):
            if 'cursor' in args:
                raise registry.InvalidArguments('续读仅限原问答')
            return _execute(project,stage,name,args,snapshot,turn_id=turn_id,pages=pages,revision=revision)
        params = dict(args)
        cursor = params.pop('cursor',None)
        source = (snapshot,stage,name,params)
        issue = partial(pages.issue,source)
        state = pages.resolve(source,cursor) if cursor else ()
        if name=='board_query':
            if state:
                security.deny_if(name not in catalog(stage,project)['tools'], '此代理已停用该插件')
                return board_page(issue,*state)
            return board_receipt(_execute(project,stage,name,params,snapshot),issue)
        result = _execute(project,stage,name,dict(params,_position=state),snapshot)
        if result['truncated']:
            result['next'] = dict(excerpt=issue(result['end_byte'],result['sha256']))
        return result


def _execute(project,stage,name,args,snapshot,*,turn_id=None,pages=None,revision=None):
    spec = catalog(stage,project)
    reject_if(name not in spec['tools'] or not isinstance(args, dict), '该工序未登记此工具或参数无效')
    if name in ('activate_tools','query_detail','ask_user_question'):
        raise registry.InvalidArguments('此工具需要本轮会话')
    if name in ('engineering_sweep','engineering_compare'):
        from reda.checks import study
        operation = study.sweep if name=='engineering_sweep' else study.compare
        return operation(parse_json(args['params']))
    if registry.TOOLS[name].group=='search':
        from reda.references import hub
        if name=='engineering_search' and 'module_query' in parse_json(args['params']):
            security.deny_if('module_preview' not in spec['tools'], '此工序未启用模块组合预览')
        return hub.execute(project,stage,name,args['params'])
    if name=='find_devices':
        from reda.schematic.native import find_devices
        return find_devices(args['queries'])
    if registry.TOOLS[name].handler == 'skill':
        from reda.skill_engine.runtime import execute as skill
        return skill(project,stage,name,args)
    if name in ('workflow_plan','workflow_find'):
        from reda.application import run
        data = run(project,name.removeprefix('workflow_'),args,actor=stage)
        if name=='workflow_plan':
            criteria = data['acceptance']
            return dict(questions=criteria['questions'],criteria=[c['id'] for c in criteria['criteria']],
                        next_questions=data.get('suggestions',{}).get('questions',[]),
                        ready=data['execution_plan']['ready'],authorized=False)
        return dict(data,cards=data['cards'][:3],limited=data['limited'] or len(data['cards'])>3)
    if name in registry.REFERENCE_FIELDS:
        from reda.references.service import agent
        return agent(project,stage,name,args)
    if name=='module_preview':
        from reda.hardware_ir import matching
        from reda.hardware_ir.service import execute as hardware
        slots = matching.named_slots(args['query'])
        plan = hardware(project,'synthesis_plan',dict(slots=slots,budget=12),actor=stage)
        best = plan['candidate'] or {}
        gaps, incomplete = matching.search_gaps(plan,slots)
        return dict(status=plan['status'],scope=plan['scope'],missing=plan['missing'],
                    gaps=gaps,search_limited=plan['search_limited'],incomplete=incomplete,
                    attempts=len(plan['attempts']),choice=best.get('choice'),authorized=False,
                    issues=[(r['failures']+r['unknown']+r['blocked'])[:3] for r in plan['attempts'][:3]])
    if name=='pcb_build' or name=='pcb_quality' and 'constraints' in args:
        from .board_tools import run_board
        return run_board(project,stage,name,args,snapshot)
    if name=='pcb_quality':
        from reda.ops.workspace import EngineeringSnapshot
        from reda.ops.workbench import run
        index=snapshot or EngineeringSnapshot(project)
        info,*_=index.drawing(args['board_file'])
        index.validate()
        spec={k:info[k] for k in ('file','snapshot')}
        result=run(project,stage,'pcb_plan',dict(board=spec,options={'iterations':1,'budget':2000}))
        index.validate()
        base=result['baseline']
        return dict(board=spec,scope=base['scope'],status=base['status'],score=base['score'],
                    failures=base['failures'][:10],unknown=base['unknown'][:10],
                    blockers=result['blockers'][:8],candidate=result['selected'],
                    native_drc='UNVERIFIED',authorized=False)
    if name in ('board_query','move_candidate'):
        from reda.ops import workspace
        if name=='board_query':
            if snapshot is not None:
                return snapshot.query(**args,full=True,stage=stage)
            return workspace.index(project, **args,stage=stage)
        return workspace.move(project,args,snapshot=snapshot)
    if name in ('find_device','record_intent','prepare_design','draw_draft','draw_native','audit_native'):
        from reda.schematic.tools import execute as native_execute
        if name=='prepare_design':
            data = parse_json(args['data'])
            if isinstance(data,dict) and ('sheets' in data or 'query_ids' in data):
                from .catalog_design import expand_rows
                if pages is None or not {'find_devices','query_detail'} <= set(spec['tools']):
                    raise registry.InvalidArguments('紧凑设计需要本轮查料及详情读取能力')
                with security.guard(project,stage,'read','query_detail',data.get('query_ids')):
                    expanded = expand_rows(data,pages.device_history())
                raw = json.dumps(expanded,ensure_ascii=False,separators=(',',':'))
                if len(raw.encode())>512*1024:
                    raise registry.InvalidArguments('展开设计过大，请拆分模块')
                args = dict(args,data=raw)
        result=native_execute(project,name,args)
        if name=='prepare_design' and stage=='P4':
            from reda.schematic.preflight import assess, guide
            return guide(result,assess(project.resolve())[1])
        return result
    if name=='generate_schematic':
        from reda.ops.schematic_generation import generate
        return generate(project,args['wiring'])
    if name.startswith('verify_'):
        return engineering.check(project,stage,snapshot=snapshot)
    if name in registry.SHARED:
        if snapshot is None:
            return shared.operate(project,stage,name,args,turn_id=turn_id,revision=revision)
        try:
            return shared.operate(project,stage,name,args,turn_id=turn_id,revision=revision,
                                  basis=(snapshot.dependencies,snapshot.record_heads))
        except shared.InputChanged as error:
            snapshot.reject_shared(error)
    if name in ('save_lesson', 'find_lessons'):
        return lessons.access(project, stage, name, args)
    if name == 'read_input':
        file = args.get('file')
        require(file in spec['inputs'], '文件不属于本工序的输入')
        path = (project / file).resolve()
        require(path.is_relative_to(project.resolve()), '文件超出项目目录')
        from reda.model.job_inputs import input_path
        source = input_path(project,stage,file,path)
        position = args.get('_position',())
        if stage==stages.catalog.REQUIREMENTS and file=='refs/refs.md':
            from .reference_turn import research_input
            from reda.ops.workspace import SnapshotChanged
            digest,_ = research_input(project,snapshot)
            if position and position[1]!=digest:
                raise SnapshotChanged()
            position = (position[0] if position else 0,digest)
        return input_page(source,file,*position)
    reject_if(registry.TOOLS[name].group!='check', '缺少工序工具执行入口')
    if name=='check_handoff':
        from .reference_turn import check_handoff
        return check_handoff(project)
    # Public numbers can move. Keep the durable state keys for dispatch/replay.
    labels = {key:dict(number=number,name=title)
              for number,(key,title) in stages.catalog.directory(project).items()}
    state = stages.run(project, stage)
    result = dict(labels[stage])
    result.update((key,state[key]) for key in ('id','status','requires','evidence') if key in state)
    required = [dict(labels[k],id=k) for k in state.get('requires',[]) if isinstance(k,str) and k in labels]
    if required:
        result['required_stages'] = required
    if stage=='P4' and name=='check_netlist' and state['status'] in ('blocked','failed'):
        from reda.schematic.preflight import assess, guide
        return guide(result,assess(project.resolve())[1])
    return result


def request_from(answer):
    text = answer.strip()
    if text.startswith('```json') and text.endswith('```'):
        text = text[7:-3].strip()
    try:
        value = parse_json(text)
    except json.JSONDecodeError:
        return None
    # Some gateways wrap a single read in the function-call envelope. Only
    # these exact shapes are equivalent. Never infer a write or extract prose.
    if isinstance(value,dict) and (set(value) in ({'name','arguments'},{'tool','arguments'})
            or set(value)=={'tool','args'} and isinstance(value.get('args'),str)):
        name = value.get('tool',value.get('name'))
        if not isinstance(name,str) or name not in registry.BATCH_READS | {'workflow_plan','engineering_decide','engineering_progress','ask_user_question'}:
            raise ValueError('工具需要标准请求格式')
        args = value.get('arguments',value.get('args'))
        value = dict(tool=name,args=parse_json(args) if isinstance(args,str) else args)
    if isinstance(value, dict) and 'tool' in value:
        if set(value)!={'tool','args'} or not isinstance(value['tool'], str) or not isinstance(value.get('args'), dict):
            raise ValueError('代理工具请求格式无效')
        name, args = value['tool'], value['args']
        if name in ('engineering_decide','engineering_search'):
            # Equivalent calls need one signature before turn-level duplicate checks.
            # Leave bad arguments intact for dispatch's scope checks and error receipt.
            try:
                args = registry.validate(name,args)
            except registry.InvalidArguments:
                pass
        return name,args
    return None
