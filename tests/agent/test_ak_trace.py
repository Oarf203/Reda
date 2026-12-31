"""Provenance tests exercise production writes and direct reads of pre-index transcripts."""
from contextlib import closing
import json
import unittest
from unittest.mock import patch

from reda.core import security
from reda.engine.dashboard import dashboard
from reda.model import jobs, stage_tools, thread_store, turn_evidence, turn_history
from tests.agent import test_ah_dialogue as ah
from tests.agent import test_ag_recovery as ag


class Trace(unittest.TestCase):
    def fixture(self, cls=ah.Dialogue):
        case = cls()
        self.addCleanup(case.doCleanups)
        case.setUp()
        self.project = case.project
        return case

    def trace(self, stage, turn_id=None, **extra):
        if turn_id is not None:
            extra['turn_id'] = turn_id
        return dashboard('turn_trace',self.project.name,stage,json.dumps(extra))

    def test_approval_question_dispatch_and_read_only_return(self):
        c = self.fixture()
        c.http.side_effect = [ah.call('delegate',dict(stage='P2',task='整理需求草稿')),
                              ah.call(ah.questions.NAME,ah.ASK),ah.message(ah.SAVE),ah.message('完成草稿')]
        self.assertEqual(c.ask()['reason'],'input_required')
        question, = c.thread()['pending']
        self.assertEqual(c.reply(question,answers=ah.CHOICE)['reason'],'approval_required')
        approval, = dashboard('thread','trial','project','{"page":true}')['pending']
        c.reply(approval,choice='once',digest=approval['digest'])
        path = c.project/'.pipeline'/'conversations.sqlite3'
        original = path.read_bytes()
        final = self.trace('P0',4,number=1)
        self.assertEqual(final['turn']['inherited'],1)
        self.assertEqual(final['turn']['steps'][1]['tool'],'publish_record')
        self.assertEqual([(t['id'],t['role']) for t in final['links']],[(3,'approved_turn')])
        task, = final['tasks']
        self.assertEqual((task['parent'],task['target'],task['origin'],task['delivered']),('project','P0',1,1))
        self.assertEqual([(t['role'],t['id']) for t in task['links']],[('sent',2),('received',1),('resumed',4)])
        self.assertEqual(task['links'][0]['status'],'input_required')
        self.assertEqual(task['links'][2]['delivered'],1)
        self.assertEqual(self.trace('project',2)['tasks'],[task])
        self.assertEqual(self.trace('project',dispatch_id=task['id'])['tasks'],[task])
        before = self.trace('P0',3)
        self.assertEqual(before['turn']['history_flag'],'approval_record')
        self.assertEqual([(t['id'],t.get('reverse',False)) for t in before['links']],[(1,False),(4,True)])
        self.assertEqual(before['tasks'],[])
        self.assertEqual(before['turn']['outcome']['answers'][0]['status'],'user_draft')
        self.assertNotIn(approval['id'],str(before))
        self.assertEqual(path.read_bytes(),original)
        self.assertEqual(c.thread()['pending'],[])
        self.assertFalse((c.project/'reviews/P0.json').exists())
        item, = final['turn']['deliveries']
        self.assertEqual((item['kind'],item['path'],item['step']),('draft','spec.md',2))
        def check():
            return dashboard('turn_delivery','trial','P0',json.dumps(dict(history_id=final['history_id'],
                            turn_id=4,number=1,step=2,part='draft')))
        fresh = check()
        self.assertEqual(fresh['status'],'current')
        self.assertFalse(fresh['signed'])
        self.assertIn('需求确认草稿',fresh['preview']['text'])
        (c.project/'spec.md').write_text('已经修改',encoding='utf8')
        self.assertEqual(check()['status'],'changed')
        self.assertNotIn('preview',check())
        with self.assertRaises(ValueError):
            c.reply(approval,choice='once',digest=approval['digest'])
        self.assertEqual(c.http.call_count,4)
        for args in (dict(turn_id=True),dict(turn_id=4,number=2),dict(turn_id=4,history_id='old')):
            with self.assertRaises(ValueError):
                self.trace('P0',**args)
        with self.assertRaises(ValueError):
            self.trace('project',4)
        with self.assertRaises(ValueError):
            self.trace('P1',dispatch_id=task['id'])

    def test_real_job_and_interruption(self):
        c = self.fixture()
        c.http.side_effect = [ah.call('delegate_background',dict(stage='P1',task='核对资料')),
                              ah.message('已提交'), ah.message('检查完成')]
        with patch.object(jobs,'_launch') as launch:
            c.ask()
            job = launch.call_args.args[-1]
            jobs.run(c.project,job)
        task, = self.trace('P1',2)['tasks']
        self.assertEqual((task['state'],task['id']),('done',job))
        self.assertEqual([(t['id'],t['role']) for t in task['links']],[(1,'sent'),(2,'received')])

    def test_real_retry_never_replays(self):
        c = self.fixture(ag.Recovery)
        c.profile.update(tool_mode='native',max_tools=2)
        c.http.side_effect = [ah.message('合成请求',('a','shared_status',{})), ag.http(400),
                              ah.message('',('b','shared_status',{})),ah.message('完成')]
        with patch.object(stage_tools,'execute',wraps=stage_tools.execute) as execute:
            first = c.ask()
            c.ask('重试',retry_turn=first['retry_turn'])
            last = self.trace('P0',2)
            self.assertEqual(execute.call_count,1)
        self.assertEqual(last['turn']['inherited'],1)
        self.assertEqual(last['turn']['steps'][1]['reused_from'],1)
        self.assertEqual([(t['id'],t['role']) for t in last['links']],[(1,'resumed_from')])

    @staticmethod
    def put(db, stage, question='问题', outcome=None, steps=None):
        tid = db.execute("""INSERT INTO turns(stage,question,answer,provider,model,created)
                         VALUES(?,?,'回答','local','test','then')""",(stage,question)).lastrowid
        if outcome:
            db.execute('INSERT INTO turn_outcomes VALUES(?,?)',(tid,json.dumps(outcome)))
        if steps:
            db.execute('INSERT INTO turn_tools VALUES(?,?)',(tid,json.dumps(steps)))
        return tid

    def test_legacy_matches_and_unavailable_agents_do_not_invent_links(self):
        c = self.fixture()
        with closing(thread_store.connection(c.project)) as db, db:
            for key in ('first','second'):
                self.put(db,'P0')
                db.execute("INSERT INTO dispatches VALUES(?,'project',1,'P0','问题',?,1)",
                           (key,json.dumps(dict(answer='回答'))))
            self.put(db,'P0','不可见工序正文',dict(dispatch_id='first',source='delegate'))
            self.put(db,'project',steps=[dict(tool='delegate',status='completed',
                    result=dict(dispatch_id='first',stage_key='P0',answer='不可见工序正文'))])
        self.assertTrue(c.thread('P0')['turns'][0]['outcome']['dispatch_id'])
        self.assertEqual(self.trace('P0',1)['tasks'],[])
        self.assertEqual(self.trace('P0',2)['tasks'],[])
        self.assertIn('不可见工序正文',str(self.trace('project',4)))
        with security.database() as db:
            db.execute("INSERT OR REPLACE INTO policy VALUES(?, 'P0','custom',?)",
                       (security.key(self.project),'{"read":"deny"}'))
        trace = self.trace('project',4)
        self.assertFalse(trace['tasks'])
        self.assertIn('unavailable',trace['warnings'])
        self.assertNotIn('不可见工序正文',str(trace))
        for entry,args in [('thread',dict(page=True)),('turn_page',dict(number=1)),('turn_page',dict(query='问题'))]:
            self.assertNotIn('不可见工序正文',str(dashboard(entry,'trial','project',json.dumps(args))))
        with self.assertRaises(security.AccessDenied):
            self.trace('P0',3)

    def test_legacy_step_413_and_index_hints_rechecked(self):
        c = self.fixture()
        step = dict(tool='delegate',status='completed',result=dict(dispatch_id='test-id',stage_key='P0'))
        with closing(thread_store.connection(c.project)) as db, db:
            db.execute("INSERT INTO dispatches VALUES('test-id','project',1,'P0','任务','{}',2)")
            for n in range(1,1001):
                steps = [step] if n==413 else [dict(tool='read_input',result=dict(content='x'*500))]
                self.put(db,'project',steps=steps)
            self.put(db,'project',steps=[dict(step,reused=True),dict(step,result=dict(step['result'],stage_key='P1'))])
            self.put(db,'project',outcome={'prior_steps':1},steps=[step])
            tid = self.put(db,'P0',outcome=dict(source='delegate',dispatch_id='test-id'))
        with patch.object(turn_history,'decode',wraps=turn_history.decode) as decoder:
            before, = self.trace('P0',tid)['tasks']
            self.assertLess(decoder.call_count,10)
        self.assertEqual([link['id'] for link in before['links']],[413,tid])
        self.assertEqual((before['origin'],before['delivered']),(1,2))
        with closing(thread_store.connection(c.project)) as db, db:
            turn_evidence.index(db,413,{},[step])
            turn_evidence.index(db,990,{},[step])  # invalid extra hint, original is read_input
        self.assertEqual(self.trace('P0',tid)['tasks'],[before])

    def test_damaged_continuation_is_not_a_second_dispatch(self):
        c = self.fixture()
        step = dict(tool='delegate',status='completed',result=dict(dispatch_id='only',stage_key='P0'))
        with closing(thread_store.connection(c.project)) as db, db:
            db.execute("INSERT INTO dispatches VALUES('only','project',1,'P0','任务','{}',1)")
            self.put(db,'project',steps=[step])
            self.put(db,'project',steps=[step])
            db.execute("INSERT INTO turn_outcomes VALUES(2,'{')")
            self.put(db,'P0',outcome=dict(dispatch_id='only',source='delegate'))
        bad = self.trace('project',2)
        self.assertIn('incomplete',bad['warnings'])
        self.assertFalse(bad['tasks'])
        self.assertEqual(bad['turn']['steps'],[step])
        task, = self.trace('P0',3)['tasks']
        self.assertEqual([r['id'] for r in task['links']],[1,3])

    def test_retired_job_retry_and_parallel_submission(self):
        c = self.fixture()
        with closing(thread_store.connection(c.project)) as db, db:
            for key,prior,state,delivery in [('job1',None,'resumed',0),('job2','job1','running',None)]:
                db.execute("INSERT INTO dispatches VALUES(?,'project',1,'P1','调查',NULL,?)",(key,delivery))
                db.execute("INSERT INTO jobs VALUES(?,?,1,?,'local')",(key,state,prior))
            self.put(db,'project',steps=[dict(tool='delegate_parallel',status='partial',result=dict(items=[
                dict(status='queued',id='job1',target='P1'), dict(status='queued',id='job2',target='P1',reused=True)]))])
        task, = self.trace('project',1)['tasks']
        self.assertTrue(task['retired'])
        self.assertIsNone(task['delivered'])
        self.assertEqual(task['attempts'],[dict(id='job2',state='running',previous=False)])
        second, = self.trace('P1',dispatch_id='job2')['tasks']
        self.assertTrue(second['origin_only'])
        self.assertEqual(second['attempts'][0]['id'],'job1')

    def test_message_is_not_a_dispatch_and_delivery_is_verified(self):
        c = self.fixture()
        with closing(thread_store.connection(c.project)) as db, db:
            self.put(db,'project',steps=[dict(tool='followup_task',status='sent',result=dict(state='sent',id='msg'))])
            self.put(db,'P1')
            db.execute("INSERT INTO agent_messages VALUES('msg','project','P1','私信','now',NULL,NULL)")
        pending = self.trace('project',1)
        self.assertEqual(pending['tasks'],[])
        self.assertTrue(pending['messages'][0]['pending'])
        with closing(thread_store.connection(c.project)) as db, db:
            db.execute("UPDATE agent_messages SET received=2")
        self.assertEqual(self.trace('project',1)['messages'][0]['id'],2)
        self.assertEqual(self.trace('P1',2)['messages'],[dict(stage='project',incoming=True)])
