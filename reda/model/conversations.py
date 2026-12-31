"""One durable conversation per project and stage, with editable scoped memory."""
from contextlib import closing
from datetime import datetime, timezone
from .thread_store import connection, finish
import json
from reda.core.digest import policy_digest
from reda.model import continuations, segments, coordination, team_budget, mailbox, cloud_tasks
from . import action_claims, review_status, turn_history, turn_evidence

from reda.model import providers, orchestrator, request_errors, request_recovery
from reda.model.profiles import binding, assignment
from reda.pipeline import stages

SECTIONS = ('长期事实', '决定与理由', '踩过的坑', '未完成的事', '偏好与约束', '操作步骤')


def snapshot(db, stage):
    segment = segments.current(db, stage)
    turns = [dict(row) for row in db.execute('''SELECT t.*,u.data AS usage_json,s.data AS steps_json,o.data AS outcome_json
             , g.tokens AS team_tokens,g.gap AS team_gap FROM turns t LEFT JOIN turn_usage u ON t.id=u.turn_id
             LEFT JOIN team_turns tt ON tt.turn=t.id LEFT JOIN team_usage g ON g.id=tt.team
             LEFT JOIN turn_outcomes o ON t.id=o.turn_id
             LEFT JOIN turn_tools s ON t.id=s.turn_id WHERE t.stage=? AND t.id>? ORDER BY t.id''', (stage,segment['start_id']))]
    receipts = segments.receipts(db,stage,segment['number'])
    for turn in turns:
        usage = turn.pop('usage_json')
        total,gap = turn.pop('team_tokens'),turn.pop('team_gap')
        if usage:
            turn['usage'] = json.loads(usage)
            if total is not None:
                turn['usage']['team_tokens'] = None if gap else total
        steps = turn.pop('steps_json')
        if steps: turn['steps'] = json.loads(steps)
        outcome = turn.pop('outcome_json')
        if outcome: turn['outcome'] = json.loads(outcome)
    _legacy_source(db, stage, turns)
    return _with_notes(db, stage, dict(turns=turns, segment=segment, receipts=receipts))


def _legacy_source(db, stage, turns, *, mark=False):
    if stage!='project' and any('source' not in t.get('outcome',{}) for t in turns):
        # AH.1 kept the original task text but no turn-to-dispatch foreign key.
        # Match both sides, never infer the speaker from the prompt alone.
        legacy = {(r['task'],r['answer']):r for r in db.execute("""SELECT d.id,d.task,j.id AS job,
            CASE WHEN json_valid(d.result) THEN json_extract(d.result,'$.answer') END AS answer
            FROM dispatches d LEFT JOIN jobs j USING(id) WHERE d.target=? AND d.delivered IS NOT NULL
            ORDER BY d.rowid DESC LIMIT 128""",(stage,)) if isinstance(r['answer'],str)}
        known = {(q,a.split('\n\n执行回执\n')[0]):r for (q,a),r in legacy.items()}
        for turn in turns:
            match = known.get((turn['question'],turn['answer']))
            if match and 'source' not in turn.get('outcome',{}):
                turn.setdefault('outcome',{}).update(source='background' if match['job'] else 'delegate',
                                                       dispatch_id=match['id'])
                if mark:
                    turn['inferred_source'] = True


def _with_notes(db, stage, view):
    note = db.execute('SELECT body,version FROM notes WHERE stage=?', (stage,)).fetchone()
    return dict(view, memory=note['body'] if note else '', version=note['version'] if note else 0, sections=SECTIONS)


def _recent(project, db, stage, allowed):
    identity = turn_history.history_id(project)
    db.execute('BEGIN')
    schema = turn_history.tables(db)
    number = segments.current(db, stage)['number']
    view = turn_history.window(db, schema, stage, number, {}, identity)
    view.update(turn_history.receipts(db, schema, stage, number, allowed))
    _legacy_source(db, stage, view['turns'], mark=True)
    turn_history.protect(view['turns'], allowed)
    view = _with_notes(db, stage, view)
    db.commit()
    return view


def handle(project, stage, action, payload, *, job_id=None, snapshot_task=None, continuation=None, dispatch_id=None):
    if action=='ask':
        from reda.core.security import session, ACTIVE
        from reda.ops.workspace import EngineeringSnapshot
        from reda.skill_engine.runtime import invocation
        direct = not (job_id or snapshot_task or ACTIVE.get())
        with session(project,stage,'' if ACTIVE.get() else job_id or ''):
            if direct and not continuation and str(payload.get('question','')).strip().rstrip('。！!') in ('重试','请重试','再试一次'):
                continuation = continuations.interrupted(project,stage,payload)
                payload = continuation['payload']
            with coordination.lease(project,stage,job_id), invocation(payload.get('question') if direct else ''):
                if continuation and '_claim' in continuation:
                    continuation.pop('_claim')()
                with cloud_tasks.scope(project,stage,continuation,job_id,dispatch_id) as grant:
                    result = _handle(project,stage,action,payload,job_id=job_id,continuation=continuation,dispatch_id=dispatch_id,
                                     snapshot_task=snapshot_task or EngineeringSnapshot(project))
                    grant.paused = any(result.get(k) for k in ('resumable','retry_turn','awaiting_input'))
                    return result
    return _handle(project,stage,action,payload,job_id=job_id)


def _handle(project, stage, action, payload, *, job_id=None, snapshot_task=None, continuation=None, dispatch_id=None):
    master = stage == 'project'
    rows = None
    if master:
        from reda.pipeline.progress import reviewed_states
        rows = reviewed_states(project)
        state = {'id': stage, 'progress': {s['id']:s['status'] for s in rows}}
    else:
        state = stages.read_stage(project, stage)
    with closing(connection(project)) as db, db:
        if action in ('compress','handoff','archive'):
            view = segments.operation(db, project, stage, action, payload)
            return turn_history.annotate(view, rows) if action=='archive' else view
        paged = action=='thread' and payload.get('page') is True
        if paged:
            allowed = turn_history.readable_stages(project, stage)
            previous = _recent(project, db, stage, allowed)
        else:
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
        agents = {r['scope']:r for r in db.execute("SELECT * FROM agents WHERE scope IN ('project',?)",(stage,))}
        profile,route,missing = assignment(config,{k:r['profile'] for k,r in agents.items()},stage)
        role = agents[stage]['role'] if stage in agents else ''
        previous['agent'] = dict(profile=profile, effective=route, role=role)
        if missing:
            previous['agent']['missing_profile'] = True
        if action in ('thread', 'agent'):
            if action=='thread':
                from .inline_actions import pending
                previous['pending'] = pending(project,stage,db)
                previous['messages'] = mailbox.letters(db,stage)
                previous['active_jobs'] = mailbox.jobs(db,stage)
                if paged:
                    previous['messages'] = [r for r in previous['messages'] if r['sender'] in allowed]
                    previous['active_jobs'] = [r for r in previous['active_jobs'] if r['target'] in allowed]
                turn_history.annotate(previous, rows)
                if source := action_claims.recovery_source(previous['turns']):
                    previous['restore_question_turn'] = source['id']
                    last = previous['turns'][-1]
                    if last is not source and last['provider']!='Reda':
                        last['history_flag'] = 'no_retry'
            if action=='thread' and previous['turns'] and previous['turns'][-1].get('outcome',{}).get('retry'):
                last = previous['turns'][-1]['id']
                if continuations.resumable(project,stage,last):
                    previous['retry_turn'] = last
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
        if missing and 'once' not in payload:
            raise ValueError('已绑定的模型配置不存在，请重新选择代理模型或明确选择继承')
        history = []
        size = 0
        replay = segments.replay(previous['turns'],seg['covered'])
        if not continuation and (len(replay)>8 or sum(len(t['question'])+len(t['answer']) for t in replay)>22400):
            db.execute('BEGIN IMMEDIATE')
            if segments.current(db,stage)['number'] != seg['number']:raise ValueError('对话已换段，请重试')
            seg=segments.compact(db,stage,replay,seg)
            db.commit()
            replay=[t for t in replay if t['id']>seg['covered']]
        for turn in reversed(replay[-8:]):
            prefix = '主代理委托（非用户授权）\n' if turn.get('outcome',{}).get('source') else ''
            pair = [{'role':'user','content':prefix+turn['question']},
                    {'role':'assistant','content':action_claims.history_answer(turn)}]
            size += sum(len(message['content']) for message in pair)
            if size > 32000:
                break
            history[0:0] = pair
        context = {k:state[k] for k in ('id','status','requires','evidence') if k in state}
        context['_segment'] = seg['number']
        import os
        context['_stream_requested'] = bool(os.environ.get('REDA_STREAM_SCOPE'))
        from reda.pipeline import shared
        from reda.model import recall, drawing_context
        question = payload['question']
        answering = continuation and continuation.get('answer_id')
        if continuation:
            last = previous['turns'][-1]['id'] if previous['turns'] else seg['start_id']
            if (not answering and continuation['last']!=last) or continuation['segment']!=seg['number']:
                raise ValueError('对话已更新，不能重放')
            # A user can leave a question open while adding new requirements.
            # Retain the live history in this case, subject to the normal data scope.
            if not answering or last==continuation['last']:
                history = [dict(m,content=action_claims.history_text(m['content'])) if m['role']=='assistant'
                           else m for m in continuation['history']]
            for path,digest in continuation['sources'].items():
                snapshot_task.pin_input(path,digest)
            for key,version in continuation.get('record_heads',{}).items():
                snapshot_task.pin_record(key,version)
            for target,(versions,pending) in continuation.get('dependencies',{}).items():
                snapshot_task.dependencies.setdefault(target,(versions,pending))
            for target,version in continuation.get('board_selections',{}).items():
                snapshot_task.pin_selection(target,version)
            if continuation['boards'] is not None:
                if sorted(snapshot_task.board_files())!=continuation['boards']:
                    raise ValueError('续跑板文件清单已变化')
                snapshot_task.all_boards = True
            snapshot_task.validate()
        view = shared.operate(project, stage)
        snapshot_task.dependencies.setdefault(stage,shared.input_versions(view,stage))
        versions_at_handoff = json.loads(seg['handoff'])['versions'] if seg['handoff'] else None
        context['shared'] = recall.brief(view,question,versions_at_handoff,snapshot=snapshot_task)
        through = max(seg['covered'], seg['start_id'])
        if through:
            context['history_hits'] = recall.history_hits(db, stage, question, through)
        if seg['checkpoint']:
            context['checkpoint'] = action_claims.history_text(seg['checkpoint'])
        if seg['handoff']:
            handoff = json.loads(seg['handoff'])
            versions = handoff.pop('versions')
            if handoff.get('summary'):
                handoff['summary'] = action_claims.history_text(handoff['summary'])
            handoff['updated_since'] = [r['key'] for r in view['records'] if versions.get(r['key']) != r['version']]
            context['handoff'] = handoff
        selected_memory = recall.notes(previous['memory'], question)
        context['project'] = project.name
        if master:
            context['progress'] = state['progress']
        instructions = '你是项目主代理，负责规划、协调工序并总结进度。' if master else f'你是 {stages.catalog.label(stage,project)} 工序代理，负责本工序的分析与交付建议。'
        from reda.model.library import instructions as skills_for
        instructions += '\n' + skills_for(project, stage)
        from . import assistance
        instructions += assistance.instructions(project,context,continuation)
        if payload.get('provider', route) != route:
            raise ValueError('代理模型配置已更改，请刷新后再发送')
        if 'once' in payload:
            target = payload['once']
            if job_id or not isinstance(target,str) or target not in config['profiles']:
                raise ValueError('单次模型配置无效')
            route = target
        full = config.get('profiles',{}).get(route,{}).get('data_scope','full')=='full'
        show_documents = config.get('profiles',{}).get(route,{}).get('data_scope')!='question'
        if show_documents:
            documents = review_status.visible_documents(project,stage,full,rows)
            if documents:
                context['review_documents'] = documents
        if continuation and route!=continuation['route']:
            raise ValueError('绑定模型已变化，请重新发起')
        context['_question_model'] = continuations._route_digest(route,config)
        from reda.core.security import denied_actions, ApprovalRequired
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
        # Keep the speaker label outside the checkpoint identity. The resumed
        # request has a continuation instead of a new dispatch_id.
        delegated = dispatch_id or job_id or (continuation and continuation.get('dispatch'))
        origin = '\n主代理委托的任务描述不代表用户授权或人工签认。' if delegated else ''
        if stage==stages.catalog.RESEARCH:
            instructions += '\n调研报告保存到 refs/refs.md 后直接交给需求确认，不设单独评审。切勿要求先签认需求。'
        elif stage==stages.catalog.REQUIREMENTS:
            instructions += '\n调研摘要和待定项先向用户说明。用户答复用于整理需求草稿。两份文档在「核对调研和需求」一次签认。'
            if not job_id and show_documents and not continuation:
                from . import reference_turn
                report = reference_turn.handoff(project,stage,context.get('review_documents',[]),snapshot_task)
                if report:
                    context['research_report'] = report
        elif stage in stages.IDS and stages.card_for(project,stage)['rule']['kind']=='review':
            instructions += ('\n保存的文档只是草稿。仅当本工序文档 ready 且为 unsigned 时才引导用户点「人工评审」。'
                             '未就绪时先说明上游或实测缺口，不可代签或反复执行同一检查。')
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
        received = set()
        def refresh_inbox(current):
            for field in ('inbox','active_jobs','late_receipts'):
                current.pop(field,None)
            if not full or denied_actions(project,stage,{'read'},include_approval=True):
                return
            from reda.core.preferences import preferences
            directory = stages.catalog.directory(project)
            if master:
                labels = {key:n for n,(key,_) in directory.items()}
                items = mailbox.notices(db,stage,seg['number'])
                if items:
                    current['late_receipts'] = [dict(r,stage=labels.get(r['target']),historical=True,
                        result=action_claims.history_text(r['result'])) for r in items]
                active = mailbox.jobs(db,stage)
                if active:
                    current['active_jobs'] = [dict(r,stage=labels.get(r['target'])) for r in active]
            if 'send_message' not in preferences(project,stage)['disabled']:
                inbox = mailbox.load(db,stage,job_id,directory)
                if inbox:
                    current['inbox'] = inbox

        def infer(current, guide):
            import time
            started=time.monotonic()
            def check_job():
                if job_id:
                    row = db.execute('SELECT state FROM jobs WHERE id=?',(job_id,)).fetchone()
                    if not row or row[0]!='running':
                        raise ValueError('任务已停止')
            check_job()
            # On resume the frame may contain a prior view. Never use it to
            # attest a new draft or sign-off after a worker has run.
            if current.get('review_documents') and (continuation or current.get('operation_index')):
                current['review_documents'] = review_status.visible_documents(project,stage,full) if show_documents else []
            if current.get('review_documents'):
                guide += '\n'+review_status.guidance(current['review_documents'])
            refresh_inbox(current)
            from reda.engine.operations import record, record_request
            if track_drawing:
                drawing_context.refresh(project,current)
            try:
                def check_retry():
                    check_job()
                    budget_reason = team_budget.stop_reason()
                    if budget_reason:
                        raise ValueError(budget_reason)
                    snapshot_task.validate()
                    profiles = providers.settings()['profiles']
                    primary = config['profiles'][route]
                    if (profiles.get(route)!=primary or
                            profiles.get(primary.get('fallback'))!=config['profiles'].get(primary.get('fallback'))):
                        raise ValueError('模型配置已变化，已停止重试')
                    if track_drawing and current.get('current_draft')!=drawing_context.refresh(project,current):
                        raise ValueError('草图已变化，已停止重试')
                reply=request_recovery.infer(
                    lambda: providers.ask(route,question,current,history,selected_memory,
                                          instructions + origin + '\n' + role + '\n' + guide),
                    current,config.get('profiles',{}).get(route,{}),check_retry,
                    lambda detail: record(project,stage,'request_retry',detail))
            except ApprovalRequired:
                # This was a local pause before sending, not a failed HTTP request.
                raise
            except (ValueError,OSError) as exc:
                if getattr(exc,'uncertain_usage',False):
                    team_budget.account({})
                record(project,stage,'request_error',dict(provider=route,ms=round((time.monotonic()-started)*1000),
                                                          **request_errors.diagnostic(exc)))
                raise
            if current.get('inbox') and reply.get('data_scope','full')=='full' and reply.get('status')!='unverified':
                delivered = json.loads(recall.encode_context(current)).get('inbox')
                if isinstance(delivered,list):
                    received.update(r['id'] for r in delivered)
            team_budget.account(reply)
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
        retrying = continuation and continuation.get('inference')
        def identity(last,created):
            selected = config.get('profiles',{}).get(route,{})
            return policy_digest([last,created,previous['agent'],previous['memory'],instructions,seg['number'],
                                  selected,config.get('profiles',{}).get(selected.get('fallback'))])
        if answering:
            from . import dialogue, questions
            source = next((t for t in previous['turns'] if t['id']==continuation['last']),None)
            if not source or source['question']!=continuation.get('turn_question',question):
                raise ValueError('原问题已变化，请重新核对')
            if not dialogue.claim(project,stage,continuation,identity(source['id'],source['created']),
                                  continuations._inputs(project,stage),continuations._route_digest(route)):
                return dict(answer='已暂存第一组答复，请继续核对下一组。',awaiting_input=True,
                            reason='input_required',status='unverified')
        if retrying:
            from reda.engine.operations import record
            last = previous['turns'][-1]
            continuations.claim_interrupted(project,stage,continuation,identity(last['id'],last['created']))
            record(project,stage,'model_resume',dict(turn=last['id'],steps=len(continuation['frame']['receipts'])))

        from .turn_guidance import explanation
        local = (not (job_id or dispatch_id or continuation or payload.get('drawing') or payload.get('once'))
                 and config.get('profiles',{}).get(route,{}).get('data_scope','full')=='full'
                 and explanation(question,previous['turns'],stage,
                     next((n for n,(key,_) in stages.catalog.directory(project).items() if key==stage),None)
                     if not master and 'p' in str(question).lower() else None))
        if (master and not (job_id or dispatch_id or continuation or payload.get('drawing') or payload.get('once'))
                and review_status.is_status_question(question) and context.get('review_documents')
                and len(context['review_documents'])==sum('document' in r['engineering'] for r in rows)
                and not denied_actions(project,stage,{'analysis','read'},include_approval=True)):
            local = review_status.local_progress(project,rows,mailbox.jobs(db,stage))
        if local and previous['turns']:
            # A checkpoint binds the last turn. Answer read-only questions
            # without appending a turn or changing the resume checks.
            last = previous['turns'][-1]
            outcome = last.get('outcome',{})
            if outcome.get('reason')=='approval_required':
                from .inline_actions import pending
                card = next((c for c in pending(project,stage,db) if c['kind']=='approval'
                             and c['agent']==stage and c['turn']==last['id']),None)
                if card:
                    if local['model']=='本地诊断' and card['state']=='pending':
                        local['answer'] += '\n'+card['policy']
                    return dict(local,preserved_turn=last['id'])
            if outcome.get('retry') and continuations.resumable(project,stage,last['id']):
                return dict(local,preserved_turn=last['id'])
        previous_plan = None
        if master and not (job_id or dispatch_id or continuation) and previous['turns']:
            prior = previous['turns'][-1]
            for step in reversed(prior.get('steps',[])):
                if step.get('tool')=='workflow_plan' and step.get('status')=='completed':
                    # Only the result can be cross-checked against the local observation.
                    previous_plan = prior['id'], dict(tool='workflow_plan',status='completed',result=step['result'])
                    break
        inherited = len(continuation['frame'].get('receipts',())) if continuation else 0
        with team_budget.scope(db,master,job_id,continuation['frame'] if continuation else {},
                               config.get('profiles',{}).get(route,{})) as team:
            result = local or orchestrator.respond(project, stage, context, infer, wake, readonly=bool(job_id),
                                      previous_plan=previous_plan,
                                      first_turn=(continuation['frame'].get('first_turn',False) if continuation else
                                                  not (history or seg['start_id'] or seg['covered'] or dispatch_id)),
                                      question=question,pause=paused,
                                      approval_resumed=bool(continuation and not (answering or retrying)),
                                      resume=continuation['frame'] if continuation else None,
                                      profile=config.get('profiles',{}).get(route),snapshot=snapshot_task)
        if team and paused.get('frame'):
            paused['frame']['team_id'] = team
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
        created = datetime.now(timezone.utc).isoformat()
        displayed = questions.display(continuation['answers']) if answering else '重试' if retrying else question
        turn = db.execute('INSERT INTO turns(stage,question,answer,provider,model,created) VALUES(?,?,?,?,?,?)',
                   (stage,displayed,answer,result['provider'],result['model'],created))
        outcome = {k:result[k] for k in ('reason','request_error','protocol_recovery','shared_change','unsupported_action',
                                        'progress_marker') if k in result}
        if job_id or dispatch_id:
            outcome.update(source='background' if job_id else 'delegate',dispatch_id=job_id or dispatch_id)
        elif delegated and not answering:
            outcome.update(source='delegate',dispatch_id=delegated)
        if continuation:
            outcome['prior_steps'] = inherited
        if answering:
            outcome.update(answered_turn=continuation['last'],answers=continuation['answers'])
        elif continuation and not retrying and not job_id:
            outcome.update(approved_turn=continuation['last'])
        if retrying:
            outcome.update(resumed_from=continuation['last'],prior_steps=len(last.get('steps',[])))
            result.update(resumed_from=continuation['last'],prior_steps=outcome['prior_steps'])
        if result.get('steps'):
            db.execute('INSERT INTO turn_tools VALUES(?,?)',(turn.lastrowid,json.dumps(result['steps'])))
        if received:
            mailbox.delivered(db,stage,received,turn.lastrowid)
        if team and master:
            team_budget.attach(db,team,turn.lastrowid,result)
        if result.get('usage'):
            db.execute('INSERT INTO turn_usage VALUES(?,?)',(turn.lastrowid,json.dumps(result['usage'])))
        if continuation and continuation.get('dispatch') and not job_id:
            dispatch_id = continuation['dispatch']
            if result.get('reason') not in ('approval_required','input_required') and not paused.get('questions'):
                segments.deliver_resumed(db,dispatch_id,stage,question,turn.lastrowid)
        if paused and not rotated:
            import sqlite3
            try:
                paused['turn_question'] = displayed
                if continuations.save(project,stage,paused,snapshot_task,route,payload,history,
                                      seg['number'],turn.lastrowid,job_id,dispatch_id,
                                      identity=identity(turn.lastrowid,created)):
                    if paused.get('questions'):
                        result['awaiting_input'] = outcome['awaiting_input'] = True
                    elif paused['id'] is None:
                        outcome['retry'] = True
                        result['retry_turn'] = turn.lastrowid
                        hint = '\n可在 30 分钟内点“从中断处继续”或输入“重试”，沿用已有回执。'
                        db.execute('UPDATE turns SET answer=? WHERE id=?',(answer+hint,turn.lastrowid))
                        result['answer'] = answer+hint+result['answer'][len(answer):]
                    else:
                        result['resumable'] = True
            except (OSError,ValueError,sqlite3.Error):
                # The denial and all earlier receipts still belong in history.
                result['resumable'] = False
        if paused.get('questions') and not result.get('awaiting_input'):
            hint = '\n未能保存答复断点，请直接在对话里补充。\n'+'\n'.join(q['question'] for q in paused['questions'])
            result['answer'] = answer+hint+result['answer'][len(answer):]
            db.execute('UPDATE turns SET answer=? WHERE id=?',(answer+hint,turn.lastrowid))
        if outcome:
            db.execute('INSERT INTO turn_outcomes VALUES(?,?)',(turn.lastrowid,json.dumps(outcome)))
        turn_evidence.index(db,turn.lastrowid,outcome,result.get('steps',[]))
        return result
