"""AO-02/04/06. Real draft files, decisions and desktop gates, offline."""
import json
from unittest.mock import patch

from reda.core import security
from reda.core.database import session
from reda.engine.dashboard import dashboard
from reda.model import assertions, inline_actions, orchestrator, recall, turn_goals
from reda.pipeline import shared_drafts
from .test_ac_shared_drafts import ProjectCase


class ChangeTests(ProjectCase):
    def setUp(self):
        super().setUp()
        self.doc = dict(key='SPEC', value='试开一分钟\n关门看灯', evidence='首次讨论')
        self.publish(**self.doc)
        self.path = self.project/'spec.md'

    def change(self, **updates):
        data = dict(self.doc, version=1, reason='补充测试')
        data.update(updates)
        return self.act('P0', 'request_change', **data)

    def desktop(self, action='shared_status', stage='project', **args):
        return dashboard(action, self.project.name, stage, json.dumps(args))

    def test_body_and_evidence_are_independent_and_noop_has_no_candidate(self):
        before = self.path.read_bytes()
        for body, evidence in ((False, False), (True, False), (False, True), (True, True)):
            with self.subTest(body=body, evidence=evidence):
                data = self.change(value='开门三分钟\n关门看灯' if body else self.doc['value'],
                                   evidence='门磁手册' if evidence else self.doc['evidence'])
                diff = data['difference']
                self.assertEqual((diff['body_changed'], diff['evidence_changed']), (body, evidence))
                self.assertEqual((data['key'], data['base']), ('SPEC', 1))
                if not (body or evidence):
                    self.assertEqual(data['status'], 'unchanged')
                    self.assertNotIn('id', data)
                    self.assertEqual(self.act('project')['changes'], [])
                    continue
                self.assertEqual((data['target_version'],data['status']), (2,'proposed'))
                if body:
                    self.assertEqual(diff['added'], ['开门三分钟'])
                    self.assertEqual(diff['removed'], ['试开一分钟'])
                self.assertEqual(self.path.read_bytes(), before)
                self.decide(data['id'], False)
        history = self.desktop()['changes']
        self.assertEqual([c['status'] for c in history], ['rejected']*3)
        self.assertEqual(self.path.read_bytes(), before)

    def test_receipt_replaces_unfounded_claims_and_keeps_safe_advice(self):
        change = self.change(evidence='仅依据勘误')
        step = dict(tool='request_change', status='proposed', result=change, targets=['SPEC'])
        result = dict(answer='正文第 6 节已补上强制超时，已加入录像。建议量门缝。')
        assertions.verify(result, [step])
        self.assertIn('正文未改', result['answer'])
        self.assertIn('仅依据变化', result['answer'])
        self.assertIn('待审', result['answer'])
        self.assertIn('建议量门缝', result['answer'])
        self.assertNotIn('录像', result['answer'])
        self.assertNotIn('保存', result['observed'])
        result = dict(answer='第六节加上了录像。三款里乙更合适，甲有强制定时。关门时用手机录像就能看出是否熄灭。')
        assertions.verify(result,[step])
        self.assertNotIn('加上了',result['answer'])
        self.assertIn('乙更合适',result['answer'])
        self.assertIn('是否熄灭',result['answer'])
        result = dict(answer='已写入 spec.md，已签认。')
        assertions.verify(result, [step])
        self.assertNotIn('已写入', result['answer'])
        self.assertNotIn('已签认', result['answer'])

    def test_approval_preview_distinguishes_append_and_replace(self):
        for name,key in (('publish_record','SPEC_FINISHED'), ('request_change','SPEC')):
            args = dict(self.doc, key=key, value='贴装成品')
            if name=='request_change':
                args.update(version=1, reason='改为成品')
            row = dict(resource=name, agent='P0', digest=security.policy_digest(args))
            frame = dict(reply=dict(call=(name,args)))
            preview = inline_actions._preview(row, dict(frame=frame), self.project)
            if name=='request_change':
                self.assertEqual(preview['sections'], ['SPEC v2'])
                self.assertTrue(preview['difference']['body_changed'])
            else:
                self.assertEqual(preview['sections'], ['SPEC v1','SPEC_FINISHED v1'])
            self.assertEqual(preview['path'], 'spec.md')
            self.assertIsNone(inline_actions._preview(dict(row, digest='bad'), dict(frame=frame), self.project))
        self.assertNotIn('贴装成品', self.path.read_text(encoding='utf8'))

    def test_unsafe_followup_does_not_hide_a_real_pending_proposal(self):
        args = dict(self.doc,version=1,reason='核对开关',evidence='补充出处')
        answers = iter([json.dumps(dict(tool='request_change',args=args)),'再反装电池测试。'])
        result = orchestrator.respond(self.project,'P0',{},lambda *_:dict(answer=next(answers)),None,
                                      question='核对依据，如何试装？',profile=dict(tool_mode='text'))
        text = result['answer'].split('执行回执')[0]
        self.assertIn('正文未改，仅依据变化',text)
        self.assertIn('待审',text)
        self.assertIn('正负标记',text)
        self.assertNotIn('再反装',text)

    def test_cross_owner_preview_does_not_fetch_another_stages_document(self):
        args = dict(self.doc,version=1,reason='请复核',value='核对延时')
        row = dict(resource='request_change',agent='P3',digest=security.policy_digest(args))
        state = dict(frame=dict(reply=dict(call=('request_change',args))))
        preview = inline_actions._preview(row,state,self.project)
        self.assertNotIn('difference',preview)
        self.assertNotIn('sections',preview)
        self.assertNotIn('试开一分钟',str(preview))

    def test_revision_means_one_explicit_target_and_allows_separate_additions(self):
        self.publish(key='SIZE',value='八十厘米')
        visible = recall.brief(self.act('P0'),'SPEC')
        target = lambda q: turn_goals.revision_target('P0',q,visible)
        for request in ('别修改原需求，帮我看看行不行？','怎么修改原来的需求？先别动。','请更新电池报价。',
                        '请修改 SPEC 和 SIZE 两条记录。','修改需求并新增一份独立附录。','不要改正文，新增附录。'):
            self.assertIsNone(target(request),request)
        self.assertEqual(target('帮我把这版重新整理好，留一份我能看懂的草稿。')['key'],'SPEC')
        self.assertEqual(target('请更新 SIZE v1 的宽度。')['key'],'SIZE')
        self.assertEqual(target('把原来的需求换成成品，不要另建文件。')['key'],'SPEC')
        for text,only in [('SPEC 只改依据，不要改正文。','依据'),('修改原需求，只改正文，依据别动。','正文'),
                          ('把原需求的正文整体重写，请别改依据。','正文'),('只改原需求的依据，正文不动。','依据'),
                          ('修改 SPEC，正文和依据都要改。',None)]:
            self.assertEqual(target(text).get('only'),only,text)
        for text in ('请不要修改 SPEC。','先别改正文。','不要修改原需求，只解释依据。'):
            self.assertIsNone(target(text),text)

    def test_explicit_stale_base_prevents_inference_and_a_silent_rebase(self):
        self.decide(self.change(value='当前版本')['id'],True)
        current = self.path.read_bytes()
        visible = recall.brief(self.act('P0'),'SPEC')
        for request in ('请修改 SPEC v1 的正文。','请基于 SPEC 第1版，修改试装单。','基于 v1 修改原需求。',
                        '请修改 SPEC v1. 先发我确认。','请修改 SPEC，改成 v3，以 v1 为基版。'):
            reply = orchestrator.respond(self.project,'P0',dict(shared=visible),
                lambda *_:self.fail('不得对未确认的新版发起调用'),None,question=request)
            self.assertIn('SPEC v1',reply['answer'])
            self.assertIn('v2',reply['answer'])
            self.assertEqual(reply['status'],'unverified')
        for request in ('把原来的需求改成 SPEC v3。','修改 SPEC v2，提出 v3 提案。','请更新原需求。'):
            answer = orchestrator.respond(self.project,'P0',dict(shared=visible),
                lambda *_:dict(answer='先量尺寸。'),None,question=request)
            self.assertEqual(answer['answer'],'先量尺寸。')
        self.assertEqual(self.path.read_bytes(),current)
        self.assertEqual(len(self.act('P0')['changes']),1)

    def test_mandatory_body_edit_retries_before_proposing_without_duplicate(self):
        def run(question,values):
            menus = []
            calls = iter(values)
            def infer(ctx,guide):
                menus.append(ctx['capabilities']['tools'])
                value = next(calls,None)
                if not value:
                    return dict(answer='补上了录像，待审批。')
                args = dict(self.doc,version=1,reason='更正',value=value,evidence='改正一处描述')
                return dict(answer=json.dumps(dict(tool='request_change',args=args)))
            result = orchestrator.respond(self.project,'P0',dict(shared=recall.brief(self.act('P0'),question)),
                                          infer,None,question=question,profile=dict(tool_mode='text'))
            self.assertNotIn('publish_record',menus[0])
            return result
        result = run('请修改原需求，正文和依据都写清楚。不要另开文件。',[self.doc['value'],'增加录像'])
        self.assertEqual(result['steps'][0]['code'],'invalid_arguments')
        self.assertEqual(result['steps'][1]['status'],'proposed')
        self.assertEqual(len(self.act('P0')['changes']),1)
        self.decide(result['steps'][1]['result']['id'],False)
        result = run('请修改原需求，只改依据，正文保持不变。',[self.doc['value']])
        self.assertEqual(result['steps'][0]['status'],'proposed')
        self.assertIn('仅依据变化',result['answer'])
        self.assertNotIn('录像',result['answer'].split('执行回执')[0])

    def test_restrict_an_explicit_one_field_correction_to_the_requested_field(self):
        for scope,field in [('只改依据','evidence'),('仅修正正文','value')]:
            question = f'请修改 SPEC v1，{scope}。'
            args = dict(self.doc,version=1,reason='勘误')
            bad = dict(args,value='完全改写',evidence='两项都变')
            good = dict(args,**{field:'只改一项'})
            replies = iter([json.dumps(dict(tool='request_change',args=payload)) for payload in (bad,good)]+['请核对。'])
            reply = orchestrator.respond(self.project,'P0',dict(shared=recall.brief(self.act('P0'),question)),
                lambda *_:dict(answer=next(replies)),None,question=question,profile=dict(tool_mode='text'))
            self.assertEqual([s['status'] for s in reply['steps']],['error','proposed'])
            self.assertEqual(reply['steps'][0]['code'],'invalid_arguments')
            proposal, = [c for c in self.act('P0')['changes'] if c['status']=='proposed']
            self.assertEqual([proposal[k] for k in self.doc],[good[k] for k in self.doc])
            self.decide(proposal['id'],False)

    def test_replace_intent_blocks_parallel_spec_but_append_is_allowed(self):
        def run(question):
            args = dict(self.doc, key='SPEC_FINISHED', value='采用成品')
            ask = {'tool':'publish_record','args':args}
            edit = {'tool':'request_change','args':dict(args,key='SPEC',version=1,reason='成品')}
            steps = iter([ask, edit] if '附录' not in question else [ask])
            def infer(ctx, guide):
                request = next(steps, None)
                return dict(answer=json.dumps(request) if request else '请核对。')
            ctx = dict(shared=recall.brief(self.act('P0'),question))
            return orchestrator.respond(self.project,'P0',ctx,infer,None,question=question,
                                        profile=dict(tool_mode='text'))
        result = run('请把原来的需求换成成品，重新整理好留一份草稿，不要另建。')
        self.assertEqual(result['steps'][0]['code'],'invalid_arguments')
        self.assertEqual(result['steps'][1]['status'],'proposed')
        self.assertNotIn('SPEC_FINISHED',self.path.read_text(encoding='utf8'))
        self.decide(result['steps'][1]['result']['id'], True)
        self.assertEqual(self.path.read_text(encoding='utf8').count('## SPEC '), 1)
        self.assertEqual(self.act('P0','lookup_record',key='SPEC',version=1)['value'],self.doc['value'])
        run('另建一份独立附录，保留原来的需求。')
        self.assertIn('SPEC_FINISHED', self.path.read_text(encoding='utf8'))

    def test_current_export_is_checked_and_only_origin_can_close_locally(self):
        first = self.change(evidence='仅改依据')
        second = self.change(value='竞争提案')
        accepted = self.decide(first['id'],True)
        self.assertTrue(accepted['draft']['verified'])
        self.assertEqual(accepted['version'],2)
        with self.assertRaisesRegex(ValueError,'过期'):
            self.decide(second['id'],True)
        row, stale = self.desktop()['changes']
        self.assertTrue(row['export_verified'])
        self.assertFalse(row['signed'])
        self.assertTrue(stale['stale'])
        args = dict(id=first['id'],key='SPEC',version=2)
        with self.assertRaises(ValueError):
            self.desktop('resume_change','P1',**args)
        with self.assertRaises(ValueError):
            self.desktop('resume_change','P0',**dict(args,version=3))
        original = self.path.read_bytes()
        self.path.write_text('人工编辑',encoding='utf8')
        self.assertFalse(self.desktop()['changes'][0]['export_verified'])
        with self.assertRaises(ValueError):
            self.desktop('resume_change','P0',**args)
        self.path.write_bytes(original)
        self.assertEqual(self.desktop('resume_change','P0',**args)['status'],'closed')
        self.assertEqual(self.path.read_bytes(),original)
        self.assertFalse((self.project/'reviews').exists())
        with self.assertRaises(ValueError):
            self.desktop('resume_change','P0',**args)

    def test_local_close_obeys_policy_and_dependencies(self):
        change = self.change(value='开门常亮')
        self.act('P3','cite_record',key='SPEC',version=1,evidence='电源')
        self.decide(change['id'],True)
        args = dict(id=change['id'],key='SPEC',version=2)
        with self.assertRaises(ValueError):
            self.desktop('resume_change','P0',**args)
        self.act('P3','cite_record',key='SPEC',version=2,evidence='新版')
        self.act('P3','review_output',id=change['id'],key='SPEC',evidence='已核对')
        with self.assertRaises(ValueError):
            self.desktop('resume_change','P0',**args)
        security.manage(self.project,'P0','security_policy',dict(mode='read'))
        with self.assertRaises(security.AccessDenied):
            self.desktop('resume_change','P0',**args)
        self.assertEqual(self.act('P0')['changes'][0]['status'],'review')

    def test_protected_draft_keeps_personal_copy(self):
        self.path.write_text('个人原稿',encoding='utf8')
        proposal = self.change(value='门开保持')
        self.assertEqual(self.desktop()['changes'][0]['path'],'stages/P0/spec.draft.md')
        result = self.decide(proposal['id'],True)
        self.assertTrue(result['draft']['alternate'])
        self.assertTrue(result['draft']['verified'])
        self.assertEqual(self.path.read_text(encoding='utf8'),'个人原稿')
        self.assertEqual(shared_drafts.managed_bytes(self.project,'P0',result['draft']['path']),
                         (self.project/result['draft']['path']).read_bytes())

    def test_other_origin_cannot_verify_export_without_owner_read_access(self):
        change = self.act('P3','request_change',**dict(self.doc,version=1,value='建议修改',reason='需求变更'))
        self.decide(change['id'],True)
        self.assertTrue(self.desktop()['changes'][0]['export_verified'])
        security.manage(self.project,'P0','security_policy',dict(mode='custom',rules={'read':'deny'}))
        self.assertFalse(self.desktop()['changes'][0].get('export_verified'))
        with self.assertRaises(ValueError):
            self.desktop('resume_change','P3',id=change['id'],key='SPEC',version=2)
        self.assertEqual(self.act('P3')['changes'][0]['status'],'review')

    def test_missing_version_column_on_import_is_not_proof_of_export(self):
        self.decide(self.change(value='待查')['id'],True)
        with session(shared_drafts.database_path(self.project)) as db:
            db.execute('ALTER TABLE shared_drafts DROP COLUMN versions')
        self.assertFalse(self.desktop()['changes'][0].get('export_verified'))
        self.assertIsNone(shared_drafts.managed_bytes(self.project,'P0','spec.md'))

    def test_signature_is_live_and_wrong_manifest_never_verifies(self):
        cid = self.change(value='持续亮')['id']
        self.decide(cid,True)
        def status():
            return self.desktop()['changes'][0]
        with patch('reda.model.review_status.visible_documents',return_value=[
                dict(file='spec.md',key='P0',status='signed')]):
            self.assertTrue(status()['signed'])
        self.assertFalse(status()['signed'])
        with session(shared_drafts.database_path(self.project)) as db:
            db.execute("UPDATE shared_drafts SET versions='{}' WHERE stage='P0'")
        self.assertFalse(status()['export_verified'])
        self.assertIsNone(shared_drafts.managed_bytes(self.project,'P0','spec.md'))
        with self.assertRaises(ValueError):
            self.desktop('resume_change','P0',id=cid,key='SPEC',version=2)
