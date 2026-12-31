"""Desktop approval paths with isolated projects, simulated models and no network."""
import json
import time
import unittest
from unittest.mock import patch

from reda.core import security
from reda.core.digest import policy_digest
from reda.core.locks import Busy, agent_lock
from reda.engine.dashboard import dashboard
from reda.model import cloud_tasks, providers, questions
from tests.agent.test_ad_protocol import message, SAVE
from tests.agent import test_ah_dialogue as fixtures


def delegate(number):
    return fixtures.call('delegate',dict(stage=number,task='核对本工序缺项'))


class Consent(unittest.TestCase):
    ask = fixtures.Dialogue.ask
    thread = fixtures.Dialogue.thread
    reply = fixtures.Dialogue.reply

    def setUp(self):
        fixtures.Dialogue.setUp(self)
        self.profile.update(base_url='https://example.invalid/v1')

    def rows(self):
        return dashboard('security_view','trial','project')['approvals']

    def begin(self):
        self.assertTrue(self.ask()['resumable'])
        card, = self.thread()['pending']
        self.assertIn('team',card)
        return card

    def allow(self,card,*agents):
        return self.reply(card,digest=card['digest'],choice='team',
                          team=dict(snapshot=card['team']['snapshot'],agents=list(agents)))

    def pause(self):
        self.http.side_effect = [fixtures.call(questions.NAME,fixtures.ASK)]
        self.assertTrue(self.allow(self.begin(),'P0')['awaiting_input'])
        question, = self.thread()['pending']
        grant, = self.rows()
        return question,grant

    def test_two_delegates_and_five_requests_use_one_explicit_decision(self):
        self.http.side_effect = [delegate('P2'),message('缺少需求'),delegate('P1'),message('缺少参考'),message('已核对')]
        card = self.begin()
        row, = self.rows()
        self.assertEqual(row['inline'],card)
        self.assertEqual(card['team']['members'][0],dict(agent='P1',label='P1 调研和可行性分析'))
        self.http.assert_not_called()
        result = self.allow(row['inline'],'P0','P1')
        self.assertEqual([s['status'] for s in result['steps']],['completed','completed'])
        self.assertTrue(result['answer'].startswith('已核对'))
        self.assertEqual(self.http.call_count,5)
        self.assertFalse(self.rows())
        self.assertFalse(self.thread()['pending'])
        self.assertFalse(cloud_tasks.PARENT.get())
        for req in self.http.call_args_list:
            for private in (row['task'],card['team']['snapshot'],card['id']):
                self.assertNotIn(private,req.args[0].data.decode())
        with security.database() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM approvals WHERE action='cloud'").fetchone()[0],1)
            self.assertEqual(db.execute('SELECT state FROM approvals WHERE id=?',(card['id'],)).fetchone()[0],'used')
        with self.assertRaises(ValueError):
            self.allow(card,'P0')
        self.assertTrue(self.ask('P0')['resumable'])
        self.assertEqual(self.http.call_count,5)

    def test_unselected_stage_pauses_and_does_not_inherit_the_parent(self):
        self.http.side_effect = [delegate('P2'),message('已核对'),delegate('P1')]
        result = self.allow(self.begin(),'P0')
        self.assertEqual(result['reason'],'approval_required')
        self.assertEqual(self.http.call_count,3)
        child, = self.thread()['pending']
        self.assertEqual(child['agent'],'P1')
        self.assertNotIn('team',child)
        self.assertTrue(child['delegated'])
        row, = self.rows()
        self.assertEqual(row['inline'],child)
        with self.assertRaises(ValueError):
            self.reply(child,choice='team',digest=child['digest'],team={'snapshot':'x','agents':['P1']})
        self.assertTrue(self.reply(child,choice='rejected',digest=child['digest'])['rejected'])
        self.assertFalse(self.rows())

    def test_write_has_a_separate_preview_and_child_resume_is_independent(self):
        self.http.side_effect = [delegate('P2'),message(SAVE)]
        self.allow(self.begin(),'P0')
        write, = self.rows()
        card = write['inline']
        self.assertFalse(card['task_allowed'])
        self.assertNotIn('team',card)
        self.assertEqual(card['preview']['path'],'spec.md')
        self.assertEqual(card['preview']['content'],fixtures.WRITE['value'])
        self.assertFalse((self.project/'spec.md').exists())
        self.assertTrue(self.reply(card,digest=card['digest'],choice='once')['resumable'])
        self.assertTrue((self.project/'spec.md').exists())
        self.assertFalse((self.project/'reviews/P0.json').exists())
        child, = self.rows()
        self.assertEqual(child['action'],'cloud')
        self.assertEqual(child['agent'],'P0')
        self.assertNotIn('team',child['inline'])
        self.assertEqual(self.http.call_count,2)

    def test_no_empty_duplicate_unknown_broader_or_forged_selection(self):
        card = self.begin()
        snapshot = card['team']['snapshot']
        for value in [[],['P0','P0'],['P0','unknown'],['project'],['*'],[True],[{}],'P0',None]:
            with self.subTest(value=value),self.assertRaises(ValueError):
                self.reply(card,choice='team',digest=card['digest'],team=dict(snapshot=snapshot,agents=value))
        for extra in [dict(snapshot='old',agents=['P0']),dict(snapshot=snapshot,agents=['P0'],days=1)]:
            with self.assertRaises(ValueError):
                self.reply(card,choice='team',digest=card['digest'],team=extra)
        with self.assertRaises(ValueError):
            self.reply(card,choice='task',digest=card['digest'],team=dict(snapshot=snapshot,agents=['P0']))
        with self.assertRaises(ValueError):
            self.reply(card,choice='team',digest=card['digest'])
        with security.session(self.project,'project'),self.assertRaises(security.AccessDenied):
            self.allow(card,'P0')
        with agent_lock(self.project,'project'),self.assertRaises(Busy):
            self.allow(card,'P0')
        self.assertEqual(self.rows()[0]['state'],'pending')
        with security.database() as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM approval_delegates').fetchone()[0],0)
        self.http.assert_not_called()

    def test_changed_binding_rejects_old_membership_without_consuming(self):
        card = self.begin()
        config = providers.settings()
        config['profiles']['second'] = dict(self.profile,model='another')
        dashboard('agent','trial','P0',json.dumps(dict(profile='second',role='其他配置')))
        with self.assertRaisesRegex(ValueError,'工序名单'):
            self.allow(card,'P0')
        row, = self.rows()
        self.assertNotIn('P0',{m['agent'] for m in row['inline']['team']['members']})
        self.assertEqual(row['state'],'pending')
        self.http.assert_not_called()
        self.profile['model']='changed'
        with self.assertRaises(ValueError):
            self.allow(row['inline'],'P1')
        self.http.assert_not_called()

    def test_changed_agent_model_hides_quick_action_and_preserves_checkpoint(self):
        card = self.begin()
        providers.settings()['profiles']['other'] = dict(self.profile,model='second')
        dashboard('agent','trial','project',json.dumps(dict(profile='other',role='')))
        self.assertFalse(self.thread()['pending'])
        row, = self.rows()
        self.assertTrue(row['superseded'])
        self.assertNotIn('inline',row)
        for choice in ('once','task'):
            with self.assertRaisesRegex(ValueError,'模型已变化'):
                self.reply(card,digest=card['digest'],choice=choice)
        self.http.assert_not_called()
        dashboard('agent','trial','project',json.dumps(dict(profile='test',role='')))
        row, = self.rows()
        self.assertEqual(row['inline'],card)
        self.assertEqual(row['state'],'pending')
        self.http.return_value = message('已核对')
        self.assertEqual(self.reply(card,digest=card['digest'],choice='once')['answer'],'已核对')
        self.assertFalse(self.rows())

    def test_rebind_before_lease_cannot_consume_pending_grant(self):
        from contextlib import contextmanager
        from reda.model import coordination
        original = coordination.lease
        card = self.begin()
        providers.settings()['profiles']['other'] = dict(self.profile,model='second')

        @contextmanager
        def changed(*args):
            dashboard('agent','trial','project',json.dumps(dict(profile='other',role='')))
            with original(*args):
                yield

        with patch.object(coordination,'lease',changed),self.assertRaisesRegex(ValueError,'模型已变化'):
            self.allow(card,'P0')
        row, = self.rows()
        self.assertEqual(row['state'],'pending')
        self.http.assert_not_called()

    def test_skipped_denied_and_disabled_are_not_offered(self):
        filename = self.project/'.pipeline/P0.json'
        filename.write_text(json.dumps(dict(id='P0',status='skipped')),encoding='utf8')
        rules = dict(read='allow',analysis='allow',dispatch='allow',cloud='deny')
        dashboard('security_policy','trial','P1',json.dumps(dict(mode='custom',rules=rules)))
        card = self.begin()
        members = {m['agent'] for m in card['team']['members']}
        self.assertTrue(members.isdisjoint({'P0','P1'}))
        (self.project/'.pipeline/extensions.json').write_text(
            json.dumps(dict(project=dict(skills=[],disabled=['delegate']))),encoding='utf8')
        self.assertNotIn('team',self.thread()['pending'][0])
        with self.assertRaises(ValueError):
            self.allow(card,'P2')
        self.http.assert_not_called()

    def test_listing_eligible_stages_does_not_revalidate_design_artifacts(self):
        from reda.pipeline import stages
        card = self.begin()
        with patch.object(stages,'read_stage',side_effect=AssertionError('read the skip flag only')):
            self.assertEqual(self.rows()[0]['inline']['team'],card['team'])
        self.http.assert_not_called()

    def test_questions_keep_grant_until_lead_finishes(self):
        question,grant = self.pause()
        self.assertEqual(grant['delegates'],[dict(agent='P0',label='P2 需求确认')])
        self.assertNotIn('inline',grant)
        self.assertNotIn('resumable',grant)
        self.http.side_effect = [delegate('P2'),message('核对完成'),message('已收到')]
        self.assertTrue(self.reply(question,answers=fixtures.CHOICE)['answer'].startswith('已收到'))
        self.assertEqual(self.http.call_count,4)
        self.assertFalse(self.rows())

    def test_new_chat_and_non_model_calls_do_not_inherit_while_lead_waits(self):
        _,grant = self.pause()
        self.assertTrue(self.ask('P0')['resumable'])
        self.assertEqual(self.http.call_count,1)
        with security.session(self.project,'project'),security.session(self.project,'P0'):
            for action,resource in [('cloud',grant['resource']),('cloud','联网检索'),('project','publish_record')]:
                with self.assertRaises(security.ApprovalRequired):
                    security.authorize(self.project,'P0',action,resource,{},task=grant['task'])
            with cloud_tasks.scope(self.project,'project',dict(cloud_task=grant['task']),None):
                with cloud_tasks.scope(self.project,'P0',None,'worker','dispatch'):
                    self.assertFalse(cloud_tasks.PARENT.get())
                with cloud_tasks.scope(self.project,'P0',None,None):
                    self.assertFalse(cloud_tasks.PARENT.get())
                with cloud_tasks.scope(self.project.parent/'other','P0',None,None,'dispatch'):
                    self.assertFalse(cloud_tasks.PARENT.get())

    def test_matching_grant_never_overrides_a_rejection_or_another_profile(self):
        _,grant = self.pause()
        resource = grant['resource']
        child = 'chat:child'
        args = (self.project,'P0','cloud',resource,{'value':1},child)
        pair = (grant['task'],policy_digest(['test',self.profile]))
        with security.session(self.project,'project'),security.session(self.project,'P0'):
            with self.assertRaises(security.ApprovalRequired) as error:
                security.authorize(*args,delegation=(grant['task'],'old-profile'))
            security.manage(self.project,'P0','security_decide',dict(id=error.exception.approval_id,choice='rejected'))
            with self.assertRaises(security.AccessDenied):
                security.authorize(*args,delegation=pair)
            for root,who,target in ((self.project.parent/'other','P0',resource),
                                    (self.project,'P1',resource),(self.project,'P0',resource+'changed')):
                with self.assertRaises(security.ApprovalRequired):
                    security.authorize(root,who,'cloud',target,{},task=child,delegation=pair)

    def test_member_policy_change_invalidates_whole_task(self):
        question,grant = self.pause()
        for stage,count in (('P2',0),('P0',1),('project',1)):
            preview=dashboard('security_policy_preview','trial',stage,json.dumps(dict(mode='read')))
            self.assertEqual(preview['affected'],count)
        dashboard('security_policy','trial','P0',json.dumps(dict(mode='read')))
        self.assertFalse(self.rows())
        with self.assertRaises(ValueError):
            self.reply(question,answers=fixtures.CHOICE)
        self.http.assert_called_once()

    def test_revoke_or_stop_prevents_dispatch(self):
        for action in ('revoke','stop'):
            question,grant = self.pause()
            if action=='revoke':
                dashboard('security_decide','trial','project',json.dumps(dict(id=grant['id'],choice='revoked')))
            else:
                dashboard('security_stop')
            self.assertFalse(self.rows())
            with self.assertRaises(ValueError):
                self.reply(question,answers=fixtures.CHOICE)
        self.assertEqual(self.http.call_count,2)

    def test_expiry_between_dispatch_and_first_child_request(self):
        def expire(*args,**kwargs):
            with security.database() as db:
                db.execute("UPDATE approvals SET expires=0 WHERE state='task'")
            return delegate('P2')
        self.http.side_effect=expire
        card = self.begin()
        self.assertEqual(self.allow(card,'P0')['reason'],'approval_required')
        self.assertEqual(self.rows()[0]['agent'],'P0')
        self.http.assert_called_once()

    def test_old_dialogue_is_not_a_quick_action(self):
        first = self.begin()
        second = self.ask(text='另一个完全独立的请求')
        self.assertTrue(second['resumable'])
        newest,old = self.rows()
        self.assertTrue(old['superseded'])
        self.assertNotIn('inline',old)
        self.assertNotIn('resumable',old)
        self.assertEqual(newest['inline']['task'],'另一个完全独立的请求')
        with self.assertRaises(ValueError):
            self.allow(first,'P0')
        self.http.assert_not_called()

    def test_delayed_task_decision_never_extends_the_shown_deadline(self):
        card = self.begin()
        now = int(time.time())
        with patch.object(time,'time',return_value=now+900):
            dashboard('security_decide','trial','project',json.dumps(dict(id=card['id'],choice='task')))
            row, = self.rows()
            self.assertEqual(row['expires'],card['expires'])
            self.assertTrue(row['resumable'])
            self.assertNotIn('delegates',row)
        self.http.assert_not_called()
