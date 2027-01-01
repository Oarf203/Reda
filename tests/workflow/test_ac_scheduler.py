"""AC-11. Real SQLite jobs, stage snapshots and worker entry points in disposable roots."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from reda.core import security
from reda.core.arguments import InvalidArguments
from reda.core.jsonio import store
from reda.model import jobs, providers, thread_store
from reda.pipeline import catalog, shared, stages


class SchedulerTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.project = root/'projects'/'demo'
        self.enterContext(patch.dict(os.environ, REDA_CONFIG_HOME=str(root/'config'),
                                     REDA_PROJECTS=str(self.project.parent),REDA_REFERENCE_ROOTS=''))
        stages.init(self.project)
        self.directory = catalog.directory(self.project)
        self.enterContext(patch('socket.socket.connect',side_effect=AssertionError('offline only')))
        self.start = self.enterContext(patch.object(jobs.subprocess,'Popen'))
        self.enterContext(patch.object(providers,'settings',return_value=dict(active='mock',profiles={'mock':{}})))
        self.reply = dict(provider='mock',model='offline',answer='仅分析')
        self.ask = self.enterContext(patch.object(providers,'ask',return_value=self.reply))
        self.tasks = {'P4':'电源','P3':'架构','P1':'参考'}

    def submit(self, tasks=None, batch='ac11'):
        return jobs.schedule_stages(self.project,self.tasks if tasks is None else tasks,self.directory,batch)

    def rows(self):
        return jobs.manage(self.project,'jobs')

    def run_target(self, target, expected='done'):
        row, = [r for r in self.rows() if r['target']==target and r['state']=='queued']
        jobs.run(self.project,row['id'])
        state = next(r for r in self.rows() if r['id']==row['id'])
        self.assertEqual(state['state'],expected,state['result'])
        return row['id']

    def test_batch_resolves_all_providers_from_one_configuration(self):
        with patch.object(providers,'settings',return_value=dict(active='mock',profiles={'mock':{}})) as load:
            self.submit()
        load.assert_called_once_with()
        with closing(thread_store.connection(self.project)) as db:
            self.assertEqual(list(map(tuple,db.execute('SELECT provider FROM stage_attempts'))),[('mock',)]*3)

    def test_full_chain_and_replay(self):
        tasks = dict(self.tasks,P2='需求',P5='逻辑')
        first = self.submit(json.dumps(tasks))
        self.assertEqual(first['layers'],[['P1'],['P2'],['P3'],['P4'],['P5']])
        self.assertEqual([r['after'] for r in first['items']],[[],['P1'],['P2'],['P3'],['P4']])
        self.assertEqual([r['target'] for r in first['jobs']],['P1'])
        self.assertEqual(self.submit(tasks)['state'],'existing')
        self.run_target('P1')
        self.assertEqual({r['target'] for r in self.rows() if r['state']=='queued'},{'P0'})
        self.run_target('P0')
        self.assertEqual({r['target'] for r in self.rows() if r['state']=='queued'},{'P2'})
        self.assertEqual(len(self.rows()),3)
        self.assertEqual(self.submit(tasks)['items'][3]['waiting_for'],['P3'])
        self.run_target('P2')
        self.assertEqual(len(self.rows()),4)
        self.run_target('P3')
        self.run_target('P4')
        finished = self.submit(tasks)
        self.assertEqual(finished['state'],'done')
        self.assertFalse(finished['authorized'])
        self.assertEqual((finished['scope'],finished['verification']),('analysis','UNVERIFIED'))
        self.assertTrue(all(row['reused'] for row in finished['jobs']))
        self.assertEqual(self.start.call_count,5)
        self.assertEqual(self.ask.call_count,5)
        self.assertEqual(stages.card_for(self.project,'P2')['requires'],['P0'])
        self.assertTrue(all(stages.read_stage(self.project,k)['status']=='pending' for k in stages.IDS))
        self.assertFalse((self.project/'reviews').exists())
        self.assertEqual((self.project/'.pipeline/ledger.jsonl').read_bytes(),b'')

    def test_parallel_finishers_never_duplicate_successor(self):
        with ThreadPoolExecutor(2) as pool:
            first,second = pool.map(lambda _: self.submit(),range(2))
            self.assertEqual(first['batch'],second['batch'])
            self.assertEqual([r['id'] for r in first['jobs']],[r['id'] for r in second['jobs']])
            list(pool.map(lambda r: jobs.run(self.project,r['id']),first['jobs']))
        self.assertEqual(self.start.call_count,3)
        self.assertEqual([r['target'] for r in self.rows() if r['state']=='queued'],['P3'])
        self.run_target('P3')
        self.assertEqual(self.submit()['state'],'done')

    def test_resubmit_recovers_lost_worker_only_in_this_batch(self):
        unrelated = jobs.enqueue(self.project,'P8','other')
        self.submit()
        ref = self.run_target('P1')
        self.submit()
        with closing(thread_store.connection(self.project)) as db,db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM stage_attempts').fetchone()[0],3)
            db.execute("UPDATE jobs SET updated=0 WHERE state='queued'")
        result = self.submit()
        self.assertEqual(result['items'][0]['id'],ref)
        self.assertEqual([item['status'] for item in result['items']],['done','queued','waiting'])
        self.assertEqual(jobs.result_page(self.project,unrelated['id'])['state'],'queued')
        with closing(thread_store.connection(self.project)) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM jobs WHERE state='interrupted'").fetchone()[0],1)
        self.assertEqual(self.start.call_count,4)

    def test_registered_tool_and_worker_cannot_check_or_write(self):
        from reda.model import orchestrator, tool_registry
        tool = 'schedule_stages'
        self.assertEqual(tool_registry.TOOLS[tool].action,'dispatch')
        self.assertNotIn(tool,tool_registry.BATCH_READS)
        self.assertNotIn(tool,tool_registry.stage_names('P0','review'))
        args = dict(tasks=json.dumps({'P2':'审核规格'}),batch='agent')
        calls = iter([json.dumps(dict(tool=tool,args=args)),'记录编号'])
        result = orchestrator.respond(self.project,'project',{},lambda *_:dict(answer=next(calls)),None)
        receipt = result['steps'][0]['result']
        self.assertEqual((receipt['batch'],receipt['state']),('agent','queued'))
        self.ask.side_effect = [dict(self.reply,answer='{"tool":"check_review","args":{}}'),self.reply]
        with patch.object(stages,'run',side_effect=AssertionError('no checks')):
            self.run_target('P0')
        tools = self.ask.call_args_list[0].args[2]['capabilities']['tools']
        self.assertFalse({tool,'check_review','publish_record','delegate_background'}.intersection(tools))
        self.assertIn('后台分析只允许读取',self.rows()[0]['result'])
        self.assertEqual(stages.read_stage(self.project,'P0')['status'],'pending')

    def test_worker_rechecks_plugin_switch_and_downstream_version(self):
        self.submit()
        self.run_target('P1')
        (self.project/'power.md').write_bytes(b'changed')
        self.run_target('P2')
        self.assertEqual(self.start.call_count,2)
        result = self.submit()
        self.assertEqual([r['status'] for r in result['items']],['done','done','queued'])
        store(self.project/'.pipeline/extensions.json',dict(project=dict(disabled=['schedule_stages'])))
        self.run_target('P3','failed')
        self.assertEqual(self.ask.call_count,2)

    def test_resubmit_only_failed_or_stale_branch_and_dependents(self):
        self.submit()
        self.ask.side_effect = ValueError('模拟分析失败')
        failed = self.run_target('P1','failed')
        self.ask.side_effect = None
        arch = self.run_target('P2')
        self.assertEqual(len(self.rows()),2)
        retry = self.submit()
        self.assertEqual([r['status'] for r in retry['items']],['queued','done','waiting'])
        self.assertEqual(retry['items'][1]['id'],arch)
        with self.assertRaisesRegex(ValueError,'替代'):
            jobs.manage(self.project,'retry_job',failed)
        ref = self.run_target('P1')
        self.run_target('P3')
        (self.project/'arch.md').write_bytes(b'v2')
        fresh = self.submit()
        self.assertEqual([r['status'] for r in fresh['items']],['done','queued','waiting'])
        self.assertEqual(fresh['items'][0]['id'],ref)
        self.assertNotEqual(fresh['items'][1]['id'],arch)
        self.run_target('P2')
        self.run_target('P3')
        self.assertEqual(self.start.call_count,6)

    def test_live_stage_directory_and_custom_barrier(self):
        custom = catalog.add(self.project,'自定义评审','P1')['id']
        with self.assertRaises(InvalidArguments):
            self.submit()
        self.directory = catalog.directory(self.project)
        self.tasks={'P1':'调研','P2':'自定义评审','P4':'架构'}
        first = self.submit()
        self.assertEqual([r['target'] for r in first['items']],['P1',custom,'P2'])
        self.assertEqual([r['after'] for r in first['items']],[[],['P1'],['P2']])
        self.run_target('P1')
        catalog.add(self.project,'另一个工序','P0')
        self.run_target(custom,'failed')
        self.ask.assert_called_once()
        self.assertEqual(len(self.rows()),2)
        self.directory = catalog.directory(self.project)
        with self.assertRaisesRegex(ValueError,'批次'):
            self.submit()

    def test_parallelism_follows_keys_not_display_numbers(self):
        catalog.add(self.project,'预备步骤','P1','before')
        self.directory = catalog.directory(self.project)
        result = self.submit({'P2':'参考','P4':'架构','P5':'电源'})
        self.assertEqual({j['target'] for j in result['jobs']},{'P1','P2'})
        self.assertEqual(result['items'][2]['after'],['P2','P4'])

    def test_input_change_while_queued_during_execution_and_before_retry(self):
        self.submit()
        (self.project/'arch.md').write_bytes(b'new')
        failed = self.run_target('P2','failed')
        self.ask.assert_not_called()
        with self.assertRaisesRegex(ValueError,'输入'):
            jobs.manage(self.project,'retry_job',failed)
        def change(*args):
            (self.project/'refs').mkdir()
            (self.project/'refs/refs.md').write_bytes(b'new')
            return self.reply
        self.ask.side_effect = change
        self.run_target('P1','failed')
        self.assertEqual(len(self.rows()),2)

    def test_changed_upstream_stops_join_and_stale_worker(self):
        self.submit()
        self.run_target('P1')
        (self.project/'refs').mkdir()
        (self.project/'refs/refs.md').write_bytes(b'v2')
        self.run_target('P2')
        self.assertEqual(len(self.rows()),2)
        self.submit()
        self.run_target('P1')
        (self.project/'arch.md').write_bytes(b'v3')
        self.run_target('P3','failed')
        self.assertEqual(self.ask.call_count,3)

    def test_stage_specific_dispatch_revoked_after_enqueue(self):
        self.submit()
        security.manage(self.project,'P1','security_policy',dict(mode='custom',rules=dict(dispatch='deny')))
        self.run_target('P1','failed')
        self.ask.assert_not_called()
        self.run_target('P2')
        self.assertEqual(self.start.call_count,2)

    def test_additional_board_query_input_invalidates_only_its_branch(self):
        self.submit()
        self.ask.side_effect = [dict(self.reply,answer='{"tool":"board_query","args":{}}'),self.reply]
        self.run_target('P1')
        self.assertEqual(self.ask.call_count,2)
        self.ask.side_effect = None
        self.run_target('P2')
        self.run_target('P3')
        self.assertEqual(self.submit()['state'],'done')
        (self.project/'new.epcb2').write_bytes(b'fixture')
        self.assertEqual([r['status'] for r in self.submit()['items']],['queued','done','waiting'])

    def test_effective_uncited_facts_invalidate_both_branches(self):
        shared.operate(self.project,'P0','publish_record',dict(key='REQ-1',value='5V',evidence='user'))
        self.submit()
        self.run_target('P1')
        self.run_target('P2')
        self.run_target('P3')
        change = shared.operate(self.project,'P6','request_change',
                                dict(key='REQ-1',version=1,value='3V',reason='规格',evidence='user'))
        self.assertEqual(self.submit()['state'],'done')
        shared.operate(self.project,'project','decide_change',dict(id=change['id'],accept=True,reason='确认'))
        self.assertEqual(shared.inputs(self.project,'P2'),({},[]))
        self.assertEqual([r['status'] for r in self.submit()['items']],['queued','queued','waiting'])

    def test_approval_pause_explicit_retry_and_join(self):
        from reda.engine.dashboard import dashboard
        def gated(name,question,context,history,*args):
            if question=='参考':
                security.authorize(self.project,'P1','cloud','simulated',
                                   dict(question=question,history=history))
            return self.reply
        self.ask.side_effect = gated
        self.submit()
        blocked = self.run_target('P1','approval_required')
        self.run_target('P2')
        self.assertEqual(self.submit()['items'][0]['status'],'approval_required')
        self.assertEqual(self.start.call_count,2)
        approval, = dashboard('security_view',self.project.name)['approvals']
        self.assertEqual((approval['state'],approval['task']),('pending',blocked))
        self.assertTrue(approval['resumable'])
        with self.assertRaises(ValueError):
            dashboard('continue_run',self.project.name,'P1',approval['id'])
        dashboard('security_decide',self.project.name,'P1',json.dumps(dict(id=approval['id'],choice='once')))
        retry = dashboard('continue_run',self.project.name,'P1',approval['id'])
        self.assertEqual(self.rows()[0]['retry_of'],blocked)
        self.assertEqual(self.run_target('P1'),retry['id'])
        self.run_target('P3')
        self.assertEqual(self.submit()['state'],'done')
        self.assertEqual(self.start.call_count,4)
        self.assertEqual(security.manage(self.project,'project','security_view',{})['approvals'],[])
        with self.assertRaises(ValueError):
            dashboard('continue_run',self.project.name,'P1',approval['id'])

    def test_cancel_requires_explicit_retry(self):
        first = self.submit()
        task = first['jobs'][0]['id']
        jobs.manage(self.project,'cancel_job',task)
        self.run_target('P2')
        self.assertEqual(self.submit()['items'][0]['status'],'cancelled')
        self.assertEqual(self.start.call_count,2)
        retry = jobs.manage(self.project,'retry_job',task)
        self.assertEqual(self.run_target('P1'),retry['id'])
        self.run_target('P3')
        self.assertEqual(self.submit()['state'],'done')

    def test_permissions_and_stop_preflight(self):
        with security.session(self.project,'P2'),self.assertRaises(security.AccessDenied):
            self.submit()
        with security.session(self.project.parent,'project'),self.assertRaises(security.AccessDenied):
            self.submit()
        for disabled in ('schedule_stages','delegate_background'):
            store(self.project/'.pipeline/extensions.json',dict(project=dict(disabled=[disabled])))
            with self.assertRaises(security.AccessDenied):
                self.submit()
        store(self.project/'.pipeline/extensions.json',{})
        for policy,error in [('deny',security.AccessDenied),('ask',security.ApprovalRequired)]:
            security.manage(self.project,'P3','security_policy',dict(mode='custom',rules=dict(dispatch=policy)))
            with self.assertRaises(error):
                self.submit()
        approval, = security.manage(self.project,'project','security_view',{})['approvals']
        self.assertEqual(approval['state'],'pending')
        self.start.assert_not_called()
        security.manage(self.project,'P3','security_policy',dict(mode='standard'))
        self.submit()
        security.manage(self.project,'project','security_stop',{})
        security.manage(self.project,'project','security_resume',{})
        self.run_target('P1','failed')
        self.run_target('P2','failed')
        self.ask.assert_not_called()
        self.assertEqual(self.start.call_count,2)

    def test_capacity_and_failure_to_start(self):
        others = [jobs.enqueue(self.project,'P'+str(i),'other') for i in range(6,9)]
        result = self.submit()
        self.assertEqual(result['state'],'partial')
        self.assertEqual([r['status'] for r in result['items']],['queued','blocked','waiting'])
        self.assertEqual(len(self.rows()),4)
        self.run_target('P1')
        self.assertEqual(len([r for r in self.rows() if r['state']=='queued']),4)
        self.start.side_effect = OSError('模拟启动失败')
        self.run_target('P2')
        self.assertEqual(self.rows()[0]['state'],'failed')
        self.start.side_effect = None
        self.submit()
        self.run_target('P3')
        self.assertEqual({r['id'] for r in self.rows() if r['state']=='queued'},{r['id'] for r in others})

    def test_input_contract_and_legacy_batch_separation(self):
        for value in ({},[],{'P0':'no'}, {'P2':' '}, {'P1':'x'*8001}, '{"P2":"a","P2":"b"}'):
            with self.assertRaises(InvalidArguments):
                self.submit(value)
        with self.assertRaises(InvalidArguments):
            self.submit(batch='../name')
        store(self.project/'.pipeline/P3.json',dict(id='P3',status='skipped'))
        with self.assertRaisesRegex(ValueError,'跳过'):
            self.submit()
        self.start.assert_not_called()
        pair = {'P1':'a','P3':'b'}
        legacy = jobs.parallel(self.project,pair,self.directory,'legacy')
        with self.assertRaisesRegex(ValueError,'批次'):
            self.submit(pair,'legacy')
        for row in legacy['jobs']:
            jobs.manage(self.project,'cancel_job',row['id'])
        self.submit(pair)
        with self.assertRaisesRegex(ValueError,'批次'):
            self.submit(dict(pair,P3='changed'))
        with self.assertRaisesRegex(ValueError,'批次'):
            jobs.parallel(self.project,pair,self.directory,'ac11')
        with closing(thread_store.connection(self.project)) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM jobs').fetchone()[0],4)
