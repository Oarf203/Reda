"""Desktop dashboard operations over the local projects directory."""
import json
import os
import sys
from pathlib import Path

from reda.core.jsonio import load_json
from reda.pipeline import stages
from reda.engine import recycle

from reda.core import security

def dashboard(action, project='', stage='', artifact=''):
    root = Path(os.environ.get('REDA_PROJECTS', stages.CARDS.parent / 'projects')).resolve()
    if action=='gateway':
        if project or stage:
            raise ValueError('实时 EDA 只能由桌面只读面板发起')
        from reda.integrations.live import run
        return run(root, artifact)
    if action=='understand':
        if project or stage:
            raise ValueError('外部只读分析不能绑定工程或工序')
        from reda.understanding.desktop import run
        return run(root,artifact)
    if action in ('activate','configure','save_profile','delete_profile','save_model_scheme'):
        # For model edits project and stage carry names, not filesystem paths.
        with security.guard(root,'project','note',action,[project,stage,artifact]):
            return _dashboard(action,project,stage,artifact)
    directory=(root/project).resolve()
    if action=='continue_run':
        if (not project or directory.parent!=root or directory.name!=project or recycle.hidden(directory)
                or stage not in ('project',*stages.catalog.ids(directory))):
            raise ValueError('无效的续跑项目或工序')
        from reda.model.continuations import resume
        from reda.model import jobs, conversations
        return resume(directory,stage,artifact,retry=jobs.manage,handle=conversations.handle)
    if action.startswith('security_'):
        if project and (directory.parent!=root or directory.name!=project):raise ValueError('无效项目')
        result=security.manage(directory, stage or 'project',action,json.loads(artifact or '{}'))
        if project and action=='security_view':
            from reda.model.continuations import annotate
            annotate(directory,result['approvals'])
        if action=='security_stop' and root.is_dir():
            from reda.model.jobs import stop_all
            for folder in root.iterdir():
                if folder.resolve().parent==root and (folder/'.pipeline/conversations.sqlite3').is_file():
                    stop_all(folder)
        return result
    if action in ('list','recycle_list','providers','model_scheme','cancel_job'):
        return _dashboard(action,project,stage,artifact)
    if action=='model_health':
        from reda.model.providers import health_summary
        return health_summary()
    if action=='model_probe':
        if project and (directory.parent!=root or directory.name!=project):raise ValueError('无效项目')
        from reda.model import providers
        from reda.engine.operations import record_request
        with security.guard(directory,'project','analysis','model_probe',artifact):
            rates = providers.settings()['profiles'].get(artifact, {})
            result = providers.probe(directory, artifact)
            if project:
                record_request(directory, 'project', result, rates, result['latency_ms'], 'probe')
            return result
    if not project or directory.parent!=root or directory.name!=project:raise ValueError('无效项目')
    actor=stage if stage and action!='add_stage' else 'project'
    if action in ('archify_preview','archify_export'):
        from reda.integrations.archify import desktop
        if (not (directory/'.pipeline/P0.json').is_file() or recycle.hidden(directory)
                or actor not in ('project',*stages.catalog.ids(directory))):
            raise ValueError('无效的图解项目或工序')
        return desktop(directory,actor,action,artifact)
    if action in ('draw_native','draw_draft','schematic_summary'):
        if stage!='P4' or not (directory/'.pipeline/P4.json').is_file():
            raise ValueError('仅原理图工序可绘制工程副本')
        if recycle.hidden(directory) or stages.read_stage(directory,stage)['status']=='skipped':
            raise ValueError('工序不可用')
        from reda.model.stage_tools import execute
        from reda.core.jsonio import parse_json
        if action=='schematic_summary':
            from reda.schematic.tools import summary
            with security.guard(directory,stage,'read',action):
                return summary(directory)
        from reda.model.activation import lease
        with security.session(directory,stage),lease(directory,action):
            return execute(directory,stage,action,parse_json(artifact))
    if action=='create':
        with security.guard(root,'project','project','create: '+project,artifact):
            return _dashboard(action,project,stage,artifact)
    resource=action
    if action in ('files','evidence'):
        resource=security.safe_path(directory,artifact).relative_to(directory).as_posix()
    if action=='import_board':
        resource=action+': '+Path(artifact).name
    permission = security.classify(action)
    if action == 'engineering_session':
        from reda.core.jsonio import parse_json
        data = parse_json(artifact)
        if isinstance(data,dict) and data.get('op') in ('get','recent'):
            permission = 'read'
    with security.guard(directory,actor,permission,resource,[stage,artifact]):
        return _dashboard(action,project,stage,artifact)


def _dashboard(action, project='', stage='', artifact=''):
    root = Path(os.environ.get('REDA_PROJECTS', stages.CARDS.parent / 'projects')).resolve()
    if action == 'recycle_list':
        return recycle.entries(root)
    if action == 'list':
        from reda.model.jobs import recover
        import sqlite3
        names = sorted(p.name for p in root.iterdir() if p.is_dir() and not p.is_symlink() and not recycle.hidden(p)
                      and (p / '.pipeline/P0.json').is_file()) if root.is_dir() else []
        for name in names:
            try:
                recover(root/name)
                stages.recover_checks(root/name)
            except (OSError, ValueError, sqlite3.Error) as exc:
                print(f'{name}: {exc}', file=sys.stderr)
        return names
    if action in ('providers', 'activate', 'configure', 'save_profile', 'delete_profile'):
        from reda.model import providers, profiles
        if action == 'providers':
            return providers.settings()
        if action == 'delete_profile':
            return profiles.delete(project, json.loads(artifact or '{}').get('confirm'))
        return providers.activate(project, json.loads(artifact) if action != 'activate' else None,
                                  set_active=action != 'save_profile', original=stage if action == 'save_profile' else None)
    if action in ('model_scheme','save_model_scheme'):
        from reda.model import schemes
        return schemes.get() if action == 'model_scheme' else schemes.save(json.loads(artifact))
    directory = (root / project).resolve()
    if not project or directory.parent != root or directory.name != project:
        raise ValueError('请输入有效的项目目录名')
    if action in ('archive_item','restore_item'):
        confirm = bool(json.loads(artifact or '{}').get('confirm')) if artifact else False
        result = recycle.change(directory,stage,action=='archive_item',confirm=confirm)
        if action=='restore_item' and stage:
            from reda.model.library import apply_stage_defaults
            apply_stage_defaults(directory, stage, overwrite=False)
        return result
    if recycle.hidden(directory):
        raise ValueError('项目已移入回收站')
    if action in ('design_model','reuse_plan','reuse_save','workbench_status',
                  'module_register','module_list','parts_review','synthesis_plan','synthesis_publish',
                  'engineering_check','engineering_native','schematic_plan','schematic_apply',
                  'pcb_plan','pcb_apply','pcb_compare','pcb_export','pcb_drc','pcb_ibom','pcb_dfm'):
        from reda.core.jsonio import unique_object
        from reda.ops import workbench
        if stage and stage!='project' and stage not in stages.catalog.ids(directory):
            raise ValueError('工序不存在')
        return workbench.run(directory,stage or 'project',action,json.loads(artifact or '{}',object_pairs_hook=unique_object))
    if action.startswith('canvas_'):
        from reda.core.jsonio import unique_object
        from reda.ops import canvas
        if stage and stage!='project' and stage not in stages.catalog.ids(directory):
            raise ValueError('工序不存在')
        return canvas.handle(directory,stage or 'project',action,json.loads(artifact or '{}',object_pairs_hook=unique_object))
    if action=='workflow':
        from reda.application import ANALYSIS,run
        from reda.core.jsonio import unique_object
        from reda.engine.operations import record
        data = json.loads(artifact,object_pairs_hook=unique_object)
        if (not isinstance(data,dict) or set(data)!={'name','params'} or
                not isinstance(data['name'],str) or data['name'] not in ANALYSIS or
                (stage and stage!='project' and stage not in stages.catalog.ids(directory))):
            raise ValueError('需要已登记的工作流分析操作')
        result = run(directory,data['name'],data['params'],actor=stage or 'project')
        record(directory,stage or 'project','tool',dict(name='workflow_'+data['name'],
               status=result.get('status','completed'),operation_id=result.get('operation_id')))
        return result
    from reda.references.service import FIELDS
    if action in FIELDS or action in ('doctor','timeline','project_index','resume_checks','import_board','evaluate','ack_edit'):
        from reda.engine.operations import perform
        return perform(directory,stage or 'project',action,artifact)
    if action in ('sim_plan','sim_run','sim_status','sim_read','sim_models','sim_import_model','sim_remove_model'):
        from reda.core.jsonio import parse_json
        from reda.simulation import report, models as sim_models
        scope = stage or 'project'
        args = parse_json(artifact) if artifact else {}
        if not isinstance(args,dict):
            raise ValueError('仿真参数必须为 JSON 对象')
        if action=='sim_plan':
            return report.plan(directory, scope, args)
        if action=='sim_run':
            return report.execute(directory, scope, args)
        if action=='sim_status':
            if args.get('run_id'):
                return report.check(directory, scope, args['run_id'])
            return report.list_runs(directory, scope)
        if action=='sim_read':
            if not args.get('run_id'):
                raise ValueError('缺少仿真记录编号')
            return report.read(directory, scope, args['run_id'], args.get('file','result.json'))
        if action=='sim_models':
            return sim_models.list_models()
        if action=='sim_remove_model':
            return sim_models.remove_model(args.get('name'))
        return sim_models.import_model(**args)
    if action in ('library','library_save'):
        from reda.core.jsonio import unique_object
        from reda.model.library import manage,inspect_library
        if action=='library' and artifact:
            return inspect_library(directory,stage,json.loads(artifact,object_pairs_hook=unique_object))
        return manage(directory,stage,json.loads(artifact) if action=='library_save' else None)
    if action in ('jobs','cancel_job','retry_job'):
        from reda.model.jobs import manage
        return manage(directory,action,artifact)
    if action in ('shared_status', 'decide_change'):
        from reda.pipeline import shared
        return shared.operate(directory, stage, action, json.loads(artifact) if artifact else {})
    if action in ('ask', 'thread', 'memory', 'agent', 'compress', 'handoff', 'archive'):
        from reda.model.conversations import handle
        return handle(directory, stage, action, json.loads(artifact) if artifact else {})
    if action == 'create':
        from reda.model import schemes
        if artifact.lstrip().startswith('{'):
            from reda.core.jsonio import parse_json
            from reda.model.project_security import validate_project_security, initialize_project_security
            data = parse_json(artifact)
            if not isinstance(data,dict) or set(data)!={'scheme','security'} or security.ACTIVE.get():
                raise ValueError('请核对新项目模型方案和安全选项')
            options = validate_project_security(data['security'])
            result = schemes.create(directory,data['scheme'])
            try:
                result['security'] = initialize_project_security(directory,options)
            except (OSError,ValueError) as exc:
                # Never destroy an initialized project to undo an optional grant.
                result['security_error']='项目已创建，安全选项未应用，请先在安全中心核对：'+str(exc)
            return result
        return schemes.create(directory, artifact or 'default')
    if action == 'add_stage':
        options = json.loads(stage) if stage else {}
        if not isinstance(options,dict):
            raise ValueError('无效的工序选项')
        options = dict(options)
        skills, disabled = options.pop('skills',None), options.pop('disabled',None)
        card = stages.catalog.add(directory, artifact, **options)
        from reda.model.library import apply_stage_defaults
        card['defaults'] = apply_stage_defaults(directory, card['id'], skills=skills, disabled=disabled)
        return card
    if action == 'edit_stage':
        options = json.loads(artifact) if artifact else {}
        if not isinstance(options,dict):
            raise ValueError('无效的工序选项')
        options = dict(options)
        skills, disabled = options.pop('skills',None), options.pop('disabled',None)
        reset = options.pop('reset_defaults',False)
        card = stages.catalog.update(directory, stage, **options)
        from reda.model.library import apply_stage_defaults
        if skills is not None or disabled is not None:
            apply_stage_defaults(directory, stage, skills=skills, disabled=disabled)
        elif reset:
            apply_stage_defaults(directory, stage)
        return card
    if action == 'purge_stage':
        return stages.catalog.purge(directory, stage)
    if action == 'stage_templates':
        from reda.pipeline import templates
        return templates.list_all()
    if action == 'stage_audit':
        return stages.catalog.audit(directory, artifact or 100)
    if action in ('engineering_session','engineering_apply_candidate'):
        from reda.application.candidate_flow import handle
        from reda.core.jsonio import parse_json
        if stage and stage != 'project':
            raise ValueError('候选操作仅限项目级待决定面板')
        return handle(directory,parse_json(artifact),apply=action=='engineering_apply_candidate')
    if action == 'engineering_decide':
        from reda.caba import evaluate
        from reda.core.jsonio import parse_json
        if stage and stage!='project':
            raise ValueError('请使用项目级待决定面板')
        with security.session(directory,'project'):
            return evaluate(parse_json(artifact),project=directory)
    if action == 'engineering_progress':
        from reda.pipeline.progress import report
        return report(directory,artifact or 'engineering')
    if action == 'view':
        from reda.pipeline.progress import reviewed_states
        states = reviewed_states(directory)
        for state in states:
            card = stages.card_for(directory,state['id'])
            state['custom'] = state['id'] not in stages.IDS
            state['name'] = card['name'] if state['custom'] else stages.catalog.NAMES[stages.IDS.index(state['id'])]
            state['number'] = stages.catalog.label(state['id'],directory)
            state['rule'] = card['rule']
            state['template'] = card.get('template') or (stages.catalog.BUILTIN_KEYS.get(state['id']) if state['id'] in stages.catalog.BUILTIN_KEYS else 'review')
            if state['id']=='P4':
                marker=directory/'native-schematic.json'
                state['can_draw']=(directory/'design.json').is_file() and any(
                    (directory/k).is_file() for k in ('engineering-intent.json','intent.json'))
                if marker.resolve()==marker and marker.is_file():
                    from reda.ops.driver import sha
                    state['current_revision']=sha(marker)
            if state.get('native_revision') and state['id'] in ('P4','P5'):
                files=['design.json','native-schematic.json'] if state['id']=='P4' else [
                    next((k for k in state.get('artifacts',{}) if k.endswith('/parts.csv')),'parts.csv'),'reviews/P5.json']
                state['rule']=dict(state['rule'],files=files)
        ledger = directory / '.pipeline/ledger.jsonl'
        from reda.engine.files import deliverable_index
        return dict(stages=states,deliverables=deliverable_index(directory),
                    files=sorted(str(f.relative_to(directory)) for f in directory.rglob('*.eprj3')
                    if f.relative_to(directory).parts[0] not in ('.pipeline','native-attempts')),
                    decisions=[json.loads(line) for line in ledger.read_text(encoding='utf8').splitlines() if line.strip()])
    if action in ('version_status','version_mode','version_save','version_files','version_preview','version_diff','version_restore'):
        from reda.engine.versions import manage
        return manage(directory, action, json.loads(artifact) if artifact else {})
    if action in ('files','stage_dir'):
        from reda.engine.files import files
        return files(directory,action,stage,artifact)
    if action == 'run':
        return stages.run(directory, stage)
    if action == 'evidence':
        state = stages.read_stage(directory, stage)
        path = (directory / artifact).resolve()
        if artifact not in state.get('artifacts', {}) or not path.is_relative_to(directory):
            raise ValueError('未登记的工序产物')
        with path.open('rb') as stream:
            data = stream.read(32769)
        return data[:32768].decode('utf-8-sig', errors='replace') + ('\n…' if len(data) > 32768 else '')
    raise ValueError('未知操作')


def main():
    try:
        args = sys.argv[1:]
        if len(args)==4 and args[0] in ('gateway','understand','engineering_decide','engineering_session','engineering_apply_candidate','sim_plan','sim_run','sim_import_model','save_profile','configure','archify_preview','archify_export') and args[-1]=='--stdin':
            data = sys.stdin.buffer.read(524289)
            if len(data)>524288:
                raise ValueError('请求输入超过 512 KiB')
            args[-1] = data.decode('utf-8')
        print(json.dumps(dashboard(*args)))
    except (OSError, ValueError, KeyError) as error:
        print(json.dumps(str(error)))
        sys.exit(2)


if __name__ == '__main__':
    main()
