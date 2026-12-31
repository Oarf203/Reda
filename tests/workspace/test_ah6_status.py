"""Offline reproductions of stale sign-offs, approval prompts and phantom assignments."""
from contextlib import closing
import json
from unittest import TestCase
from unittest.mock import patch

from reda.engine.dashboard import dashboard
from reda.model import action_claims, assertions, coordination, jobs, recall, receipts, review_status
from reda.caba import project as project_review
from reda.model.thread_store import connection
from reda.pipeline import progress, stages
from tests.agent.test_ad_protocol import message
from tests.agent import test_ah_dialogue as fixtures


GATE = '待审批：cloud · demo · demo-model · https://example.invalid · 历史、记忆、工序上下文和问题。请在对话卡片或安全中心核对并处理。'
PHANTOM = '派了 P0（项目主代理）一条补交任务，任务已入队（状态 queued）。'


class ActionClaims(TestCase):
    def test_negated_application_is_not_a_request(self):
        for text in ('本轮仅研发复盘，未写入、未代签、未申请批准。','没有申请批准。','无需申请审批。'):
            reply = dict(answer=text)
            assertions.verify(reply,[])
            self.assertNotIn('reason',reply)
        for text in ('未申请批准、请批准该操作。','请批准该操作，未申请批准。','已申请批准。'):
            self.assertEqual(action_claims.unsupported(text,[]),'approval')
        self.assertEqual(action_claims.unsupported('未申请批准但已获批准。',[]),'grant')

    def test_require_local_receipts(self):
        for answer in [GATE, '请先批准该操作。', '当前还在等待审批。', '用户已授权。', '审批已通过。',
                       PHANTOM, '已派给 P2', '已派发任务', '任务已进入后台队列', 'P1 已入队',
                       '已委派 P2', '任务状态 queued', '任务状态为 queued', '任务入队成功']:
            with self.subTest(answer):
                reply = dict(answer=answer)
                assertions.verify(reply,[])
                self.assertEqual(reply.get('reason'),'missing_receipt')
                self.assertIn('unsupported_action',reply)
                self.assertNotIn('待审批：',reply['answer'])

    def test_preserve_explanations_questions_and_negatives(self):
        for answer in ['没有待审批的操作。', '尚未派工，当前没有新任务。', '并没有派了任务这一说。',
                       '审批后再继续。', '等待审批后才能执行。', '如果需要审批，请核对范围。',
                       '这类云端操作通常需要审批。', '你是否已经批准？', '上轮已派给 P2。',
                       '尚未入队。', '如何查看待审批的记录？', '已停止派工。', '已取消派工。',
                       '当前没有任何待审批事项。', '已确认无需派工。', '系统不会仅凭模型说“已授权”就执行。']:
            with self.subTest(answer):
                reply = dict(answer=answer)
                assertions.verify(reply,[])
                self.assertNotIn('reason',reply)
                self.assertEqual(reply['answer'],answer)

    def test_queue_target_reuse_and_delivery(self):
        job = dict(tool='delegate_background',status='queued',result=dict(id='a',stage='P2'))
        self.assertIsNone(action_claims.unsupported('P2 任务已入队',[job]))
        self.assertEqual(action_claims.unsupported('P1 任务已入队',[job]),'queue')
        self.assertEqual(action_claims.unsupported('任务已入队',[dict(job,reused=True)]),'queue')
        self.assertEqual(action_claims.unsupported('任务已入队',[dict(job,result=dict(job['result'],reused=True))]),'queue')
        for tool in ['followup_task','send_message']:
            sent = dict(tool=tool,status='sent',result=dict(job='a',id='b',stage='P2'))
            self.assertEqual(action_claims.unsupported('已派给 P2',[sent]),'dispatch')
        fresh = dict(tool='delegate',status='completed',result=dict(stage='P3',dispatch_id='d'))
        self.assertIsNone(action_claims.unsupported('已派给 P3',[fresh]))
        self.assertEqual(action_claims.unsupported('任务已入队',[fresh]),'queue')
        batch = dict(tool='schedule_stages',status='partial',result=dict(items=[
            dict(number='P2',id='a',status='queued'),dict(number='P3',id='b',status='existing',reused=True)]))
        self.assertIsNone(action_claims.unsupported('P2 已入队',[batch]))
        self.assertEqual(action_claims.unsupported('P3 已入队',[batch]),'queue')
        self.assertEqual(action_claims.unsupported('P2 和 P3 已入队',[batch]),'queue')

    def test_real_local_pauses_and_proposals(self):
        paused = dict(status='unverified',reason='approval_required',answer=GATE)
        assertions.verify(paused,[])
        self.assertEqual(paused['answer'],GATE)
        proposal = dict(tool='request_change',status='proposed',result=dict(id='c1'))
        self.assertIsNone(action_claims.unsupported('变更提案待审批。',[proposal]))
        self.assertEqual(action_claims.unsupported(GATE,[proposal]),'approval')
        background = dict(tool='job_result',status='approval_required',result=dict(id='j1'))
        self.assertIsNone(action_claims.unsupported('后台任务等待审批。',[background]))
        self.assertEqual(action_claims.unsupported(GATE,[background]),'approval')


class CurrentStatus(TestCase):
    setUp = fixtures.Dialogue.setUp
    ask = fixtures.Dialogue.ask
    thread = fixtures.Dialogue.thread
    reply = fixtures.Dialogue.reply

    def research(self):
        file = self.project/'refs/refs.md'
        file.parent.mkdir(exist_ok=True)
        file.write_text('测试调研结论',encoding='utf8')

    def sign(self, key, path):
        if key=='P0':
            self.research()
        file = self.project/path
        file.parent.mkdir(parents=True,exist_ok=True)
        file.write_text('测试草稿，器件资料仍待核验',encoding='utf8')
        view = dashboard('review_preview','trial',key)
        data = dict(reviewer='评审人',approved=True,revision=view['revision'])
        self.assertEqual(dashboard('review_submit','trial',key,json.dumps(data))['status'],'passed')

    def test_human_signoff_is_not_a_missing_worker_deliverable(self):
        report = progress.report(self.project)
        self.assertEqual(report['next_action']['missing'],['refs/refs.md'])
        self.research()
        self.assertEqual(progress.report(self.project)['next_action']['action'],'clarify_requirements')
        (self.project/'spec.md').write_text('待核对的需求',encoding='utf8')
        report = progress.report(self.project)
        summary = receipts.summarize('engineering_progress',report)
        self.assertEqual(summary['next_action']['action'],'human_review')
        self.assertEqual(summary['next_action']['stage'],'P2')
        self.assertEqual(summary['issues'][0]['missing'],[])
        self.assertEqual(summary['issues'][0]['document_status'],'unsigned')
        delivery = coordination.delivery(self.project,'P0')
        self.assertEqual(delivery['missing'],['reviews/P0.json'])
        self.assertEqual(delivery['document']['stage'],'P2')
        step = dict(tool='delegate',status='completed',result=dict(delivery=delivery))
        text = json.loads(recall.encode_context(dict(receipts=[step])))
        self.assertEqual(text['receipts'][0]['result']['delivery']['missing'],[])
        wire = [dict(tool_calls=[{}]),dict(role='tool',content=json.dumps(step['result']))]
        native = receipts._model_wire(wire,[step])
        self.assertEqual(json.loads(native[-1]['content'])['delivery']['missing'],[])
        self.assertEqual(step['result']['delivery']['missing'],['reviews/P0.json'])
        self.assertEqual(json.loads(wire[-1]['content'])['delivery']['missing'],['reviews/P0.json'])
        rows = dashboard('view','trial')['stages']
        self.assertEqual(rows[1]['engineering']['next_action'],report['next_action'])
        self.assertNotIn('reviews/P0.json',str(rows[1]['engineering']['reasons']))
        card = project_review.review(self.project,{},None)['cards'][0]
        self.assertEqual(card['missing'],[])
        self.assertIn('人工评审',card['reason'])

    def test_current_progress_is_local_and_updates_after_changes(self):
        for key,path in [('P0','spec.md'),('P2','arch.md')]:
            self.sign(key,path)
        result = self.ask(text='现在到哪里了？')
        self.assertEqual(result['model'],'本地进度')
        self.assertIn('3 / 13',result['answer'])
        self.assertIn('P4',result['answer'])
        self.assertIn('power.md',result['answer'])
        self.assertNotIn('reviews/',result['answer'])
        (self.project/'spec.md').write_text('更新需求',encoding='utf8')
        changed = self.ask(text='项目进度如何')
        self.assertIn('1 / 13',changed['answer'])
        self.assertIn('P2',changed['answer'])
        self.assertIn('重新核对',changed['answer'])
        self.http.assert_not_called()
        first,second = self.thread()['turns']
        self.assertEqual(first['history_flag'],'progress_changed')
        self.assertNotIn('history_flag',second)

    def test_unreadable_body_or_disabled_check_is_not_ready_for_signing(self):
        from reda.model import library
        self.research()
        path = self.project/'spec.md'
        for sample in [b'',b'\xef\xbb\xbf  \n',b'text\x00',b'\xff',b'a'*(256*1024+1)]:
            path.write_bytes(sample)
            action = progress.report(self.project)['next_action']
            self.assertEqual(action['action'],'recheck')
            self.assertIn('UTF-8',action['hint'])
            with self.assertRaises(ValueError):
                dashboard('review_preview','trial','P0')
        self.assertFalse((self.project/'.pipeline/shared.sqlite3').exists())
        self.assertIn('暂不可签认',self.ask(text='项目进度')['answer'])
        self.http.assert_not_called()
        path.write_text('可读正文',encoding='utf8')
        library.manage(self.project,'P0',dict(action='set',skills=[],disabled=['check_review']))
        action = progress.report(self.project)['next_action']
        self.assertIn('签认核验',action['hint'])
        self.assertEqual(action['action'],'recheck')
        self.assertEqual(project_review.review(self.project,{},None)['cards'][0]['next'],action['hint'])
        library.manage(self.project,'P0',dict(action='set',skills=[],disabled=[]))
        self.assertEqual(progress.report(self.project)['next_action']['action'],'human_review')
        self.assertFalse((self.project/'reviews/P0.json').exists())

    def test_shared_rework_must_precede_the_signature_prompt(self):
        from reda.pipeline import shared
        def act(stage,action,**args):
            return shared.operate(self.project,stage,action,args)
        act('P1','publish_record',key='REQ',value='5 V',evidence='调研结论')
        act('P0','cite_record',key='REQ',version=1,evidence='调研依据')
        act('P0','publish_record',key='SPEC',value='需求规格',evidence='样例')
        request = act('P2','request_change',key='REQ',version=1,value='3 V',reason='改版',evidence='样例')
        act('project','decide_change',id=request['id'],accept=True,reason='新要求')
        def next_action():
            return progress.report(self.project)['next_action']
        self.assertEqual(next_action()['action'],'recheck')
        self.assertIn('共享需求与变更',next_action()['hint'])
        self.assertIn('共享需求与变更',self.ask(text='项目进度')['answer'])
        with self.assertRaisesRegex(ValueError,'请先复核变更'):
            dashboard('review_preview','trial','P0')
        act('P0','cite_record',key='REQ',version=2,evidence='新对标依据')
        self.assertEqual(next_action()['action'],'recheck')
        act('P0','review_output',key='REQ',id=request['id'],evidence='复核完成')
        self.assertEqual(next_action()['action'],'human_review')
        self.assertEqual(dashboard('review_preview','trial','P0')['number'],'P2')

    def test_custom_order_keeps_signature_bound_to_key(self):
        self.sign('P0','spec.md')
        stages.catalog.add(self.project,'自定义','P1')
        docs = review_status.visible_documents(self.project,'project',True)
        doc = next(d for d in docs if d['key']=='P0')
        self.assertEqual((doc['stage'],doc['signoff']),('P3','reviews/P0.json'))
        self.assertIs(review_status.signoff_assignment('产出 refs/refs.md 与 reviews/P0.json',docs),doc)
        self.assertIs(review_status.signoff_assignment('请补交 reviews/P0.json，不代签。',docs),doc)
        self.assertIs(review_status.signoff_assignment('是否把复核单独落成 reviews/P0.json？',docs),doc)
        for task in ['请核对 reviews/P0.json 是否存在', '不要生成 reviews/P0.json',
                     '生成 refs/refs.md，说明 reviews/P0.json 的用途', '签认后由系统自动生成 reviews/P1.json']:
            self.assertIsNone(review_status.signoff_assignment(task,docs))

    def test_reject_signoff_delegations_before_launch(self):
        self.http.side_effect = [
            fixtures.call('delegate',dict(stage='P1',task='补写 reviews/P1.json')),message('只准备正文'),
            fixtures.call('delegate_background',dict(stage='P2',task='补交 reviews/P1.json')),message('等待评审人'),
            fixtures.call('schedule_stages',dict(tasks=json.dumps({'P1':'生成 reviews/P0.json'}))),message('不用代签')]
        with patch.object(jobs,'_launch') as launch:
            for _ in range(3):
                reply = self.ask(text='核对前两道工序')
                self.assertEqual(reply['steps'][0]['code'],'invalid_arguments')
            launch.assert_not_called()
        self.assertFalse(self.thread('P0')['turns'])
        self.assertFalse(jobs.manage(self.project,'jobs'))
        self.assertFalse((self.project/'reviews/P0.json').exists())

    def test_false_actions_are_not_controls_or_history(self):
        self.http.side_effect = [message(GATE),message(PHANTOM),message('已理解')]
        self.assertEqual(self.ask(text='查找项目元器件对应文献')['unsupported_action'],'approval')
        self.assertEqual(self.ask()['unsupported_action'],'dispatch')
        self.assertFalse(self.thread()['pending'])
        self.assertFalse(self.thread()['active_jobs'])
        self.ask()
        sent = json.loads(self.http.call_args.args[0].data)['messages']
        self.assertNotIn('待审批：cloud',str(sent))
        self.assertNotIn('任务已入队',str(sent))

    def test_old_gate_does_not_enter_new_context_or_mutate_transcript(self):
        with closing(connection(self.project)) as db, db:
            for answer in [GATE,PHANTOM]:
                db.execute("INSERT INTO turns(stage,question,answer,provider,model,created) VALUES('project','测试',?,'demo','demo','2026-01-01')",(answer,))
        self.http.return_value = message('只讨论方案')
        self.ask()
        sent = json.loads(self.http.call_args.args[0].data)['messages']
        self.assertNotIn('待审批：cloud',str(sent))
        self.assertNotIn('任务已入队',str(sent))
        turns = self.thread()['turns']
        self.assertEqual([t['answer'] for t in turns[:2]],[GATE,PHANTOM])
        self.assertEqual([t['history_flag'] for t in turns[:2]],['unverified_approval','unverified_dispatch'])
        self.assertFalse(self.thread()['pending'])
        excerpt = recall.retrieve(self.project,'project',dict(kind='turns',id=turns[0]['id']))
        self.assertNotIn('待审批：cloud',excerpt['excerpt'])
        handoff = dashboard('handoff','trial','project',json.dumps(dict(number=1,last=turns[-1]['id'],next='接续')))
        self.assertNotIn('待审批：cloud',handoff['handoff'])
        self.assertNotIn('任务已入队',json.loads(handoff['handoff'])['summary'])
        archive = dashboard('archive','trial','project',json.dumps(dict(number=1)))
        self.assertEqual(archive['turns'][0]['answer'],GATE)

    def test_real_approval_and_echo_are_independent(self):
        self.profile.update(base_url='https://example.invalid/v1')
        self.http.side_effect = [message('审批已通过。可以继续讨论。'),message(GATE)]
        self.assertEqual(self.ask()['reason'],'approval_required')
        item, = self.thread()['pending']
        self.assertEqual(item['action'],'cloud')
        self.http.assert_not_called()
        result = self.reply(item,choice='once',digest=item['digest'])
        self.assertNotIn('unsupported_action',result)
        self.assertIn('审批已通过',result['answer'])
        self.assertFalse(self.thread()['pending'])
        self.assertEqual(self.ask()['reason'],'approval_required')
        another, = self.thread()['pending']
        result = self.reply(another,choice='once',digest=another['digest'])
        self.assertEqual(result['unsupported_action'],'approval')
        self.assertFalse(self.thread()['pending'])
        self.assertEqual(self.http.call_count,2)

    def test_local_checks_keep_the_original_approval_usable_once(self):
        self.profile.update(base_url='https://example.invalid/v1')
        self.http.return_value = message('核对完成')
        self.assertTrue(self.ask()['resumable'])
        before = self.thread()
        item, = before['pending']
        for question,expected in [('项目进度如何','refs/refs.md'),('为什么卡在待审批？',item['policy'])]:
            reply = self.ask(text=question)
            self.assertEqual(reply['preserved_turn'],item['turn'])
            self.assertIn(expected,reply['answer'])
            self.assertEqual(self.thread()['pending'],[item])
            self.assertEqual(self.thread()['turns'],before['turns'])
        self.http.assert_not_called()
        reply = self.reply(item,choice='once',digest=item['digest'])
        self.assertEqual(reply['answer'],'核对完成')
        self.assertEqual(self.thread()['turns'][-1]['outcome']['approved_turn'],item['turn'])
        with self.assertRaises(ValueError):
            self.reply(item,choice='once',digest=item['digest'])
        self.assertEqual(self.http.call_count,1)

    def test_progress_keeps_a_retry_without_replaying_tools(self):
        import io
        from urllib.error import HTTPError
        error = HTTPError('http://localhost',400,'fixture',{},io.BytesIO())
        self.http.side_effect = [fixtures.call('shared_status',{}),error,message('继续核对')]
        first = self.ask()['retry_turn']
        self.assertEqual(self.ask(text='项目进度')['preserved_turn'],first)
        self.assertEqual(self.thread()['retry_turn'],first)
        self.assertEqual(self.http.call_count,2)
        self.assertEqual(self.ask(text='重试')['resumed_from'],first)
        self.assertEqual(self.http.call_count,3)

    def test_punctuation_after_phantom_action_has_no_side_effects(self):
        self.http.return_value = message(GATE)
        self.ask('P1',text='查找芯片资料')
        result = self.ask('P1',text='。。。')
        self.assertEqual(result['model'],'本地诊断')
        self.assertIn('没有收到对应的审批请求',result['answer'])
        self.assertFalse(self.thread('P1')['pending'])
        self.assertEqual(self.thread('P1')['restore_question_turn'],self.thread('P1')['turns'][0]['id'])
        self.assertEqual(self.http.call_count,1)

    def test_signed_body_can_still_lack_data(self):
        self.sign('P0','spec.md')
        self.http.side_effect = [message('spec.md 缺少电流参数，需要补充。'),message('spec.md 仍不存在。')]
        self.assertNotIn('reason',self.ask())
        self.assertEqual(self.ask()['reason'],'review_conflict')

    def test_live_status_beats_draft_seen_before_inference(self):
        self.sign('P0','spec.md')
        def edit_while_thinking(*args,**kwargs):
            (self.project/'spec.md').write_text('改版',encoding='utf8')
            return message('P2 已签认。')
        self.http.side_effect = edit_while_thinking
        result = self.ask()
        self.assertEqual(result['reason'],'review_conflict')
        self.assertIn('重新核对',result['answer'])

    def test_progress_disabled_and_scheduling_malformed(self):
        from reda.model import library
        library.manage(self.project,'project',dict(action='set',skills=[],disabled=['engineering_progress']))
        self.http.side_effect = [message('已停用'),fixtures.call('schedule_stages',dict(tasks='{')),message('重新核对参数'),
                                 fixtures.call('delegate',dict(stage='P1',task='补写 reviews/P0.json')),message('仅准备正文')]
        self.assertEqual(self.ask(text='现在到哪里了')['answer'],'已停用')
        sent = json.loads(self.http.call_args.args[0].data)['messages']
        self.assertNotIn('review_documents',str(sent))
        for _ in range(2):
            self.assertEqual(self.ask()['steps'][0]['code'],'invalid_arguments')
        self.assertFalse(self.thread('P0')['turns'])

    def test_correct_stale_signoff_claims_against_live_files(self):
        self.sign('P0','spec.md')
        self.http.side_effect = [message('reviews/P0.json 实际仍不在交付物里，必须补交。'),
                                 message('P2 尚未签认。'),message('P3 已签认。'),
                                 message('上轮 P2 尚未签认，现在已经签认。')]
        for number in ('P2','P2','P3'):
            reply = self.ask()
            self.assertEqual(reply.get('reason'),'review_conflict')
            self.assertIn(number,reply['answer'])
        self.assertNotIn('reason',self.ask())

    def test_stage_scope_limits_documents_and_question_scope_sends_no_metadata(self):
        self.http.side_effect = [message('讨论'),message('讨论')]
        self.profile['data_scope']='stage'
        self.ask('P1')
        sent = json.loads(self.http.call_args.args[0].data)['messages'][-1]['content']
        self.assertIn('refs/refs.md',sent)
        self.assertNotIn('reviews/P1.json',sent)
        self.assertNotIn('reviews/P0.json',sent)
        self.profile['data_scope']='question'
        self.ask(text='现在到哪里了')
        sent = json.loads(self.http.call_args.args[0].data)['messages']
        self.assertNotIn('review_documents',str(sent))
        self.assertEqual(sent[-1]['content'],'现在到哪里了')
