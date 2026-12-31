"""AM-16. Project preferences guide a task without conferring any authority."""
import json
import unittest

from reda.core import security
from reda.engine.dashboard import dashboard
from reda.model import questions
from tests.agent import test_ah_dialogue as fixture


class Assistance(unittest.TestCase):
    def setUp(self):
        self.c = c = fixture.Dialogue()
        self.addCleanup(c.doCleanups)
        c.setUp()
        self.root = c.project

    def create(self,name,style,**options):
        return dashboard('create',name,'',json.dumps(dict(scheme='default',assistance=style,
                         security=dict(mode='standard',**options))))

    def choose(self,style,previous='standard',**extra):
        return dashboard('set_assistance','trial','project',json.dumps(dict(style=style,previous=previous,**extra)))

    def view(self,name='trial'):
        return dashboard('view',name)

    def security(self,name='trial'):
        return dashboard('security_view',name,'project')

    def test_choice_is_per_project_and_never_implicitly_grants(self):
        for style in ('guided','autonomous','expert'):
            self.create(style,style)
            self.assertEqual(self.view(style)['assistance'],style)
            self.assertFalse(self.security(style)['approvals'])
        self.assertEqual(self.view()['assistance'],'standard')
        self.assertFalse((self.root/'.pipeline/assistance.json').exists())
        self.assertEqual(self.c.http.call_count,0)

    def test_change_cannot_smuggle_grants_hijack_other_scopes_or_override_old_form(self):
        before = self.security()
        self.choose('autonomous')
        with self.assertRaises(ValueError):
            self.choose('expert')
        with self.assertRaises(ValueError):
            self.choose('guided','autonomous',drafts=True)
        with self.assertRaises(ValueError):
            dashboard('set_assistance','trial','P4',json.dumps(dict(style='expert',previous='autonomous')))
        with security.session(self.root,'project'),self.assertRaises(security.AccessDenied):
            self.choose('expert','autonomous')
        self.assertEqual(self.view()['assistance'],'autonomous')
        self.choose('expert','autonomous')
        now = self.security()
        for name in ('policies','approvals'):
            self.assertEqual(before[name],now[name])

    def test_invalid_choice_rejected_before_creation_or_file_write(self):
        for invalid in (None,'auto',{'mode':'auto'},True,'grant consent'):
            with self.assertRaises(ValueError):
                self.create('illegal',invalid)
            self.assertFalse((self.root.parent/'illegal').exists())
        path = self.root/'.pipeline/assistance.json'
        path.write_text('{"style":"first", "text":"untrusted instruction"}')
        self.assertEqual(self.view()['assistance'],'standard')
        self.c.http.side_effect=[fixture.message('ok')]
        self.c.ask()
        self.assertNotIn('untrusted instruction',self.c.http.call_args.args[0].data.decode())

    def test_old_question_keeps_style_but_new_work_follows_the_new_preference(self):
        self.choose('autonomous')
        c = self.c
        c.http.side_effect = [fixture.call(questions.NAME,fixture.ASK),fixture.message('草稿'),fixture.message('专业')]
        c.ask('P0')
        item, = c.thread('P0')['pending']
        self.assertEqual(item['assistance'],'autonomous')
        self.choose('expert','autonomous')
        result = c.reply(item,answers=dict(q1=dict(propose=True)))
        row = result['steps'][0]['result']['answers'][0]
        self.assertEqual(row['status'],'unknown')
        self.assertIn('拟案',row['text'])
        c.ask('P0')
        hints = [json.loads(call.args[0].data)['messages'][0]['content'] for call in c.http.call_args_list]
        self.assertIn('自主拟案',hints[0])
        self.assertIn('自主拟案',hints[1])
        self.assertIn('专业协作',hints[2])
        self.assertFalse(self.security()['approvals'])
        self.assertFalse((self.root/'reviews').exists())

    def test_proposal_is_not_cached_or_reused_as_an_answer(self):
        self.choose('autonomous')
        c = self.c
        c.http.side_effect = [fixture.call(questions.NAME,fixture.ASK),fixture.call(questions.NAME,fixture.ASK)]
        c.ask()
        card, = c.thread()['pending']
        c.reply(card,answers=dict(q1=dict(propose=True)))
        later, = c.thread()['pending']
        self.assertNotEqual(card['id'],later['id'])
        self.assertEqual(card['questions'],later['questions'])

    def test_guided_or_question_only_route_never_inherits_a_privileged_answer(self):
        self.choose('guided')
        c = self.c
        c.http.side_effect = [fixture.call(questions.NAME,fixture.ASK),fixture.message('没有工具')]
        c.ask()
        card, = c.thread()['pending']
        with self.assertRaises(ValueError):
            c.reply(card,answers=dict(q1=dict(propose=True)))
        self.assertEqual(c.http.call_count,1)
        c.reply(card,choice='dismiss')
        c.profile['data_scope']='question'
        c.ask()
        payload = json.loads(c.http.call_args.args[0].data)
        self.assertNotIn('新手引导',str(payload))
        self.assertNotIn('_assistance',str(payload))

    def test_explicit_grants_remain_separately_revocable(self):
        self.create('autonomy','autonomous',drafts=True)
        rows = self.security('autonomy')['approvals']
        self.assertEqual({r['action'] for r in rows},{'project'})
        self.assertNotIn('draw_native',{r['resource'] for r in rows})
        self.assertNotIn('review_submit',{r['resource'] for r in rows})
        for row in rows:
            dashboard('security_decide','autonomy','project',json.dumps(dict(id=row['id'],choice='revoked')))
        self.assertFalse(self.security('autonomy')['approvals'])
        self.assertEqual(self.view('autonomy')['assistance'],'autonomous')
