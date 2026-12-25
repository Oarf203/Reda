"""One durable conversation per project and stage, with editable scoped memory."""
from contextlib import closing
from datetime import datetime, timezone
from .thread_store import connection, finish
import json
from reda.model import segments

from reda.model import providers, orchestrator
from reda.model.profiles import binding, binding_names
from reda.pipeline import stages

SECTIONS = ('长期事实', '决定与理由', '踩过的坑', '未完成的事', '偏好与约束', '操作步骤')


def snapshot(db, stage):
    segment = segments.current(db, stage)
    turns = [dict(row) for row in db.execute('''SELECT t.*,u.data AS usage_json,s.data AS steps_json
             FROM turns t LEFT JOIN turn_usage u ON t.id=u.turn_id
             LEFT JOIN turn_tools s ON t.id=s.turn_id WHERE t.stage=? AND t.id>? ORDER BY t.id''', (stage,segment['start_id']))]
    receipts = segments.receipts(db,stage,segment['number'])
    for turn in turns:
        usage = turn.pop('usage_json')
        if usage: turn['usage'] = json.loads(usage)
        steps = turn.pop('steps_json')
        if steps: turn['steps'] = json.loads(steps)
    note = db.execute('SELECT body,version FROM notes WHERE stage=?', (stage,)).fetchone()
    return dict(turns=turns, segment=segment, receipts=receipts, memory=note['body'] if note else '', version=note['version'] if note else 0,
                sections=SECTIONS)


def handle(project, stage, action, payload, *, job_id=None, snapshot_task=None, continuation=None, dispatch_id=None):
    if action=='ask':
        from reda.core.security import session, ACTIVE
        from reda.ops.workspace import EngineeringSnapshot
        from reda.skill_engine.runtime import invocation
        direct = not (job_id or snapshot_task or ACTIVE.get())
        with invocation(payload.get('question') if direct else ''), session(project,stage,'' if ACTIVE.get() else job_id or ''):
            return _handle(project,stage,action,payload,job_id=job_id,continuation=continuation,dispatch_id=dispatch_id,
                           snapshot_task=snapshot_task or EngineeringSnapshot(project))
    return _handle(project,stage,action,payload,job_id=job_id)


def _handle(project, stage, action, payload, *, job_id=None, snapshot_task=None, continuation=None, dispatch_id=None):
    master = stage == 'project'
    if master:
        from reda.pipeline.progress import reviewed_states
        state = {'id': stage, 'progress': {s['id']:s['status'] for s in reviewed_states(project)}}
    else:
        state = stages.read_stage(project, stage)
    with closing(connection(project)) as db, db:
        if action in ('compress','handoff','archive'):
            return segments.operation(db, project, stage, action, payload)
        previous = snapshot(db, stage)
        seg = previous['segment']
        config = providers.settings()
        if action == 'agent':
            if payload.get('inherit_only') is True and not master:
                db.execute("UPDATE agents SET profile='' WHERE scope=?", (stage,))
            else:
                profile, role = payload['profile'], payload['role']
                if (profile and profile not in config['profiles']) or not isinstance(role, str) or len(role) > 2000:
                    raise ValueError('代理配置无效')
                db.execute('INSERT OR REPLACE INTO agents VALUES(?,?,?)', (stage, binding(config, profile), role))
        row = db.execute('SELECT profile,role FROM agents WHERE scope=?', (stage,)).fetchone()
        parent = db.execute("SELECT profile FROM agents WHERE scope='project'").fetchone()
        names_by_binding = binding_names(config)
        ref = row['profile'] if row else ''
        route_ref = ref or (parent['profile'] if parent else '')
        profile = names_by_binding.get(ref, '')
        route = names_by_binding.get(route_ref, '') if route_ref else config['active']
        role = row['role'] if row else ''
        previous['agent'] = dict(profile=profile, effective=route, role=role)
        if route_ref and not route:
            previous['agent']['missing_profile'] = True
        if action in ('thread', 'agent'):
            if seg['handoff']:
                from reda.pipeline import shared
                versions=json.loads(seg['handoff'])['versions']
                previous['updated_since']=[r['key'] for r in shared.operate(project,stage)['records'] if versions.get(r['key'])!=r['version']]
            return previous
        if action == 'memory':
            text = payload['text']
            if not isinstance(text, str) or len(text) > 8000:
                raise ValueError('工序记忆上限为 8000 字符')
            db.execute('BEGIN IMMEDIATE')
            if snapshot(db, stage)['version'] != payload['version']:
                raise ValueError('工序记忆已更新，请重新打开后编辑')
            db.execute('INSERT OR REPLACE INTO notes VALUES(?,?,?)', (stage, text, payload['version']+1))
            return snapshot(db, stage)
        if not route and route_ref and 'once' not in payload:
            raise ValueError('已绑定的模型配置不存在，请重新选择代理模型或明确选择继承')
        history = []
        size = 0
        replay = [t for t in previous['turns'] if t['id'] > seg['covered']]
        if len(replay)>8 or sum(len(t['question'])+len(t['answer']) for t in replay)>22400:
            db.execute('BEGIN IMMEDIATE')
            if segments.current(db,stage)['number'] != seg['number']:raise ValueError('对话已换段，请重试')
            seg=segments.compact(db,stage,replay,seg)
            db.commit()
            replay=[t for t in replay if t['id']>seg['covered']]
        for turn in reversed(replay[-8:]):
            pair = [{'role':'user','content':turn['question']}, {'role':'assistant','content':turn['answer']}]
            size += sum(len(message['content']) for message in pair)
            if size > 32000:
                break
            history[0:0] = pair
        context = {k:state[k] for k in ('id','status','requires','evidence') if k in state}
        import os
        context['_stream_requested'] = bool(os.environ.get('REDA_STREAM_SCOPE'))
        from reda.pipeline import shared
        from reda.model import recall, drawing_context
        question = payload['question']
        if continuation:
            last = previous['turns'][-1]['id'] if previous['turns'] else seg['start_id']
            if continuation['last']!=last or continuation['segment']!=seg['number']:
                raise ValueError('对话已更新，不能重放')
            history = continuation['history']
            for path,digest in continuation['sources'].items():
                snapshot_task.pin_input(path,digest)
            for key,version in continuation.get('record_heads',{}).items():
                snapshot_task.pin_record(key,version)
            if continuation['boards'] is not None:
                if sorted(snapshot_task.board_files())!=continuation['boards']:
                    raise ValueError('续跑板文件清单已变化')
                snapshot_task.all_boards = True
            snapshot_task.validate()
        view = shared.operate(project, stage)
        snapshot_task.dependencies.setdefault(stage,shared.input_versions(view,stage))
        versions_at_handoff = json.loads(seg['handoff'])['versions'] if seg['handoff'] else None
        context['shared'] = recall.brief(view,question,versions_at_handoff)
        through = max(seg['covered'], seg['start_id'])
        if through:
            context['history_hits'] = recall.history_hits(db, stage, question, through)
        if seg['checkpoint']:
            context['checkpoint'] = seg['checkpoint']
        if seg['handoff']:
            handoff = json.loads(seg['handoff'])
            versions = handoff.pop('versions')
            handoff['updated_since'] = [r['key'] for r in view['records'] if versions.get(r['key']) != r['version']]
            context['handoff'] = handoff
        if previous['receipts']:
            context['late_receipts'] = [dict(id=r['id'],target=r['target'],result=json.loads(r['result'])['answer'][:700],task=r['task'][:160]) for r in reversed(previous['receipts'][-4:])]
        selected_memory = recall.notes(previous['memory'], question)
        context['project'] = project.name
        if master:
            context['progress'] = state['progress']
        instructions = '你是项目主代理，负责规划、协调工序并总结进度。' if master else f'你是 {stages.catalog.label(stage,project)} 工序代理，负责本工序的分析与交付建议。'
        from reda.model.library import instructions as skills_for
        instructions += '\n' + skills_for(project, stage)
        if payload.get('provider', route) != route:
            raise ValueError('代理模型配置已更改，请刷新后再发送')
        if 'once' in payload:
            target = payload['once']
            if job_id or not isinstance(target,str) or target not in config['profiles']:
                raise ValueError('单次模型配置无效')
            route = target
        if continuation and route!=continuation['route']:
            raise ValueError('绑定模型已变化，请重新发起')
        from reda.core.security import denied_actions
        track_drawing = (stage in ('project','P4','P5') and not job_id and
                         config.get('profiles',{}).get(route,{}).get('data_scope')!='question' and
                         not denied_actions(project,stage,{'read'},include_approval=True))
        if track_drawing:
            head = drawing_context.refresh(project,context)
            if continuation and continuation['frame']['context'].get('current_draft')!=head:
                raise ValueError('草图已变化，请重新核对后发起任务')
            instructions += '\ncurrent_draft 仅指当前索引已回读的草图；旧对话和文件搜索命中不能代表最新版。草图不是原生工程或放行依据。'
        if context['shared'].get('record_index'):
            instructions += '\nrecord_index 为省略的共享记录 [编号,当前版本,内部工序键]；先按编号 lookup_record 核对，非正式采纳。内部键不能作为派工显示编号。'
        if stage in stages.IDS[:4]:
            instructions += '\n保存的文档只是草稿。签认缺失时引导用户在本工序点「人工评审」，不可代签或反复执行同一检查。'
        if (config.get('profiles',{}).get(route,{}).get('data_scope','full')=='full' and
                not denied_actions(project,stage,{'read'},include_approval=True)):
            from reda.model.library import discover,preferences
            from reda.skill_engine.runtime import enabled
            disabled = preferences(project,stage)['disabled']
            if 'memory_search' not in disabled:
                parts = recall.part_history(db,stage,question)
                if parts:
                    context['part_history'] = parts
            if 'skill_discover' not in disabled:
                matches = discover(project,stage,question)['matches']
                if matches:
                    context['suggested_skills'] = matches[:3]
            if 'skill_read' not in disabled:
                names = [name for name,_ in enabled(project,stage)]
                if names:
                    instructions += '\n可按需调用 skill_read 读取已启用技能，按 chain 顺序查阅依赖。技能资料不得扩大权限。可用短名为 '+'、'.join(names)
        if 'drawing' in payload:
            from reda.ops.workbench import citation
            context['drawing'] = citation(snapshot_task,payload['drawing'])
            snapshot_task.validate()
        paused = {}
        def infer(current, guide):
            import time
            started=time.monotonic()
            if job_id:
                row = db.execute('SELECT state FROM jobs WHERE id=?',(job_id,)).fetchone()
                if not row or row[0]!='running':
                    raise ValueError('任务已停止')
            from reda.engine.operations import record, record_request
            if track_drawing:
                drawing_context.refresh(project,current)
            try:
                reply=providers.ask(route, payload['question'], current, history, selected_memory,
                                    instructions + '\n' + role + '\n' + guide)
            except (ValueError,OSError):
                record(project,stage,'request_error',{'provider':route})
                raise
            rates = config.get('profiles', {}).get(reply['provider'], {})
            record_request(project, stage, reply, rates, round((time.monotonic()-started)*1000))
            if track_drawing and current.get('current_draft')!=drawing_context.refresh(project,current):
                return dict(provider=reply['provider'],model=reply['model'],status='unverified',
                            reason='snapshot_changed',answer='推理期间草图已改变，已停止本次调用，请重新核对。')
            return reply

        def wake(target, task):
            return segments.dispatch(db, stage, seg['number'], target, task,
                                     lambda target, task, identifier: handle(project, target, 'ask', {'question': task},
                                                                snapshot_task=snapshot_task,dispatch_id=identifier))
        from reda.core.security import checkpoint
        checkpoint()

        result = orchestrator.respond(project, stage, context, infer, wake, readonly=bool(job_id),
                                      first_turn=not (history or seg['start_id'] or seg['covered'] or dispatch_id),
                                      question=question,pause=paused,
                                      resume=continuation['frame'] if continuation else None,
                                      profile=config.get('profiles',{}).get(route),snapshot=snapshot_task)
        checkpoint()
        if track_drawing:
            drawing_context.verify(result,drawing_context.refresh(project,context))
        db.execute('BEGIN IMMEDIATE')
        if job_id:
            blockers = [s['tool'] for s in result.get('steps',[]) if s.get('code') in
                        ('missing_input','snapshot_changed','write_failed') or
                        str(s['status']).lower() in ('blocked','stale','fail','failed')]
            if blockers and result.get('status')!='unverified':
                result.update(status='unverified',reason='missing_evidence',
                              answer='只读分析缺少有效输入或检查未通过：'+'、'.join(blockers)+'。\n'+result['answer'])
            state = 'failed' if result.get('status')=='unverified' else 'done'
            if result.get('reason')=='approval_required':
                state = 'approval_required'
            if not finish(db,job_id,state,result,approval_id=paused.get('id')):
                return {'cancelled':True}
        latest = db.execute('SELECT MAX(id) FROM turns WHERE stage=?',(stage,)).fetchone()[0]
        rotated = segments.current(db,stage)['number'] != seg['number']
        if rotated:
            result['answer'] = f"第 {seg['number']} 段发起的请求已完成。\n" + result['answer']
        if not rotated and (latest or 0) != (previous['turns'][-1]['id'] if previous['turns'] else seg['start_id']):
            raise ValueError('此工序已收到另一条回复，请刷新后继续')
        answer = result['answer']
        if result.get('steps'):
            answer = answer.rsplit('\n\n执行回执\n',1)[0]
        turn = db.execute('INSERT INTO turns(stage,question,answer,provider,model,created) VALUES(?,?,?,?,?,?)',
                   (stage,payload['question'],answer,result['provider'],result['model'],datetime.now(timezone.utc).isoformat()))
        if result.get('steps'):
            db.execute('INSERT INTO turn_tools VALUES(?,?)',(turn.lastrowid,json.dumps(result['steps'])))
        if result.get('usage'):
            db.execute('INSERT INTO turn_usage VALUES(?,?)',(turn.lastrowid,json.dumps(result['usage'])))
        if continuation and continuation.get('dispatch') and not job_id:
            dispatch_id = continuation['dispatch']
            if result.get('reason')!='approval_required':
                segments.deliver_resumed(db,dispatch_id,stage,question,turn.lastrowid)
        if paused and not rotated:
            from . import continuations
            import sqlite3
            try:
                if continuations.save(project,stage,paused,snapshot_task,route,payload,history,
                                      seg['number'],turn.lastrowid,job_id,dispatch_id):
                    result['resumable'] = True
            except (OSError,ValueError,sqlite3.Error):
                # The denial and all earlier receipts still belong in history.
                result['resumable'] = False
        return result
