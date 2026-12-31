"""Offline Q regression: exercise the actual project and job stores without provider traffic."""
import os
import tempfile
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from reda.core.digest import sha
from reda.checks import netlist
from reda.core.jsonio import load_json, store
from reda.engine.dashboard import dashboard
from reda.engine.versions import manage
from reda.model import agent_tasks, jobs
from reda.pipeline import stages
from reda.pipeline.progress import _reviews, report


class Progress(unittest.TestCase):
    def setUp(self):
        root = self.enterContext(TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, REDA_CONFIG_HOME=root, REDA_PROJECTS=root))
        self.project = Path(root)/'board'
        stages.init(self.project, skip=['P11'])

    def sign(self,key):
        from reda.pipeline import human_review
        report = self.project/'refs/refs.md'
        report.parent.mkdir(parents=True,exist_ok=True)
        report.write_bytes(b'research')
        file = self.project/stages.card_for(self.project,key)['rule']['files'][0]
        file.parent.mkdir(parents=True,exist_ok=True)
        file.write_bytes(b'v1')
        revision = human_review.preview(self.project,key)['revision']
        state = human_review.submit(self.project,key,dict(reviewer='tester',approved=True,revision=revision))
        self.assertEqual(state['status'],'passed')
        return file

    def test_progress_no_promotion(self):
        v = dashboard('engineering_progress','board','','research')
        self.assertEqual(v['next_check'],'P1')
        self.assertEqual(v['sample'],'UNVERIFIED')
        self.assertFalse(v['authorized'])
        self.assertEqual(v['production'],'BLOCKED')
        self.assertTrue(v['stages'][6]['explore'])
        self.assertFalse(v['stages'][10]['explore'])
        self.assertEqual(v['stages'][11]['execution'],'skipped')
        self.assertEqual(report(self.project,'manufacturing')['trial_review'],'BLOCKED')
        with self.assertRaises(ValueError):
            report(self.project,'grant')

    def test_disabled_sample_and_reordered_gates(self):
        directory = {number:pair for number,pair in stages.catalog.directory(self.project).items()
                     if pair[0]!='P11'}
        with patch.object(stages.catalog, 'directory', return_value=directory):
            result = report(self.project)
            self.assertIn('停用工序：首件验证',result['review_warnings'])
            self.assertEqual(result['sample'],'UNVERIFIED')
            self.assertEqual(result['trial_review'],'BLOCKED')
        items = [dict(key=k,number=f'P{i}',verification='PASS',scope='review')
                 for i,k in enumerate(stages.IDS,1)]
        self.assertEqual(_reviews(items)['production'],'PENDING_REVIEW')
        for rows in (items[1:], [items[11],*items[:11],items[12]]):
            self.assertEqual(_reviews(rows)['production'],'BLOCKED')
            self.assertEqual(_reviews(rows)['trial_review'],'BLOCKED')
        items[11]['verification']='UNVERIFIED'
        self.assertEqual(_reviews(items)['trial_review'],'PENDING_REVIEW')
        self.assertEqual(_reviews(items)['production'],'BLOCKED')

    def test_stale_signoff_and_impact(self):
        file = self.sign('P0')
        initial = report(self.project)
        self.assertEqual(initial['next_check'],'P3')
        self.assertEqual(initial['stages'][1]['approval'],'approved')
        file.write_bytes(b'v2')
        changed = report(self.project)
        self.assertNotEqual(changed['revision'],initial['revision'])
        self.assertEqual(changed['next_check'],'P2')
        self.assertEqual(changed['stages'][1]['changed'],['spec.md'])
        self.assertEqual(changed['stages'][1]['verification'],'BLOCKED')
        self.assertEqual(changed['stages'][2]['blocked_by'],'P0')
        self.assertEqual(changed['stages'][1]['approval'],'pending')
        file.unlink()
        self.assertEqual(report(self.project)['stages'][1]['evidence'],'missing')
        file.write_bytes(b'v1')
        self.assertEqual(report(self.project)['revision'],initial['revision'])

    def test_custom_stage_invalidates_dependencies(self):
        self.sign('P0')
        stages.catalog.add(self.project,'extra','P1')
        rows = report(self.project)['stages']
        self.assertEqual(rows[2]['number'],'P3')
        self.assertEqual(rows[2]['key'],'P0')
        self.assertIn('工序模板',rows[2]['changed'])

    def test_restore_r3_netlist_in_separate_copy(self):
        self.enterContext(patch.object(tempfile,'tempdir',str(self.project.parent)))
        self.sign('P0')
        approval = self.project/'reviews/P0.json'
        signed = approval.read_bytes()
        base = Path(__file__).resolve().parents[2]/'projects/BREATH-555-R3/checks'
        board, intent = self.project/'schematic.net', self.project/'intent.json'
        actual = load_json(base/'actual.json')
        store(board,actual)
        store(intent,load_json(base/'intent.json'))
        manage(self.project,'version_mode',{'mode':'full'})
        baseline = manage(self.project,'version_save',{})['history'][0]['id']
        work = Path(manage(self.project,'version_restore',{'id':baseline})['path'])
        component = next(c for c in actual['components'].values() if c['props']['Designator']=='U3')
        component['pinInfoMap']['1']['net']='DRIVE'
        store(work/board.name,actual)
        difference = netlist.check(work/board.name,work/intent.name)['differences']
        self.assertEqual([r['pin'] for r in difference],['U3.1'])
        recovered = Path(manage(self.project,'version_restore',{'id':baseline})['path'])
        self.assertNotEqual(work,recovered)
        self.assertEqual(netlist.check(recovered/board.name,recovered/intent.name)['status'],'pass')
        self.assertEqual(netlist.check(board,intent)['status'],'pass')
        self.assertEqual(approval.read_bytes(),signed)
        self.assertEqual(report(self.project)['stages'][1]['approval'],'approved')
        self.assertFalse((recovered/'.pipeline').exists())

    def queue(self):
        self.enterContext(patch('reda.model.providers.settings',
                                return_value=dict(active='mock',profiles={'mock':{}})))
        return self.enterContext(patch('reda.model.jobs.subprocess.Popen'))

    def test_retry_partial_after_completed(self):
        popen = self.queue()
        tasks = {'P1':'search','P2':'requirements','P3':'review'}
        directory = stages.catalog.directory(self.project)
        busy = jobs.enqueue(self.project,'P0','other')
        a = jobs.parallel(self.project,tasks,directory,'run-1')
        self.assertEqual([x['status'] for x in a['items']],['queued','failed','not_attempted'])
        first = a['jobs'][0]['id']
        with patch('reda.model.providers.ask',return_value=dict(provider='mock',model='mock',answer='ok')):
            jobs.run(self.project,first)
        self.assertEqual(jobs.result_page(self.project,first)['state'],'done')
        jobs.manage(self.project,'cancel_job',busy['id'])
        b = jobs.parallel(self.project,tasks,directory,'run-1')
        self.assertEqual([x['status'] for x in b['items']],['existing','queued','queued'])
        self.assertEqual(b['jobs'][0]['id'],first)
        self.assertEqual(jobs.parallel(self.project,tasks,directory,'run-1')['state'],'existing')
        self.assertEqual(popen.call_count,4)
        with self.assertRaises(ValueError):
            jobs.parallel(self.project,dict(tasks,P1='different'),directory,'run-1')
        stages.catalog.add(self.project,'extra','P0')
        with self.assertRaises(ValueError):
            jobs.parallel(self.project,tasks,stages.catalog.directory(self.project),'run-1')

    def test_reject_changed_worker_input(self):
        self.queue()
        tasks = {'P2':'spec','P1':'refs'}
        directory = stages.catalog.directory(self.project)
        result = jobs.parallel(self.project,tasks,directory)
        key = next(r['id'] for r in result['jobs'] if r['target']=='P0')
        (self.project/'spec.md').write_bytes(b'changed')
        with self.assertRaises(ValueError):
            jobs.parallel(self.project,tasks,directory,result['batch'])
        with patch('reda.model.providers.ask') as infer:
            jobs.run(self.project,key)
            infer.assert_not_called()
        self.assertEqual(jobs.result_page(self.project,key)['state'],'failed')

    def test_directory_changed_after_enqueue(self):
        self.queue()
        result = jobs.parallel(self.project,{'P2':'spec','P1':'refs'},stages.catalog.directory(self.project))
        key = result['jobs'][0]['id']
        stages.catalog.add(self.project,'extra','P9')
        with patch('reda.model.providers.ask') as infer:
            jobs.run(self.project,key)
            infer.assert_not_called()
        self.assertEqual(jobs.result_page(self.project,key)['state'],'failed')

    def test_task_dependencies(self):
        def step(key,after):
            return dict(id=key,tool='python_calc',args=dict(code='2+3'),after=after)
        rows = agent_tasks.validate([step('b',['a']),step('a',[]),step('c',[])])
        info = agent_tasks.summary(dict(steps=rows,id='plan',attempts=1,done=[],state='paused',results={}))
        self.assertEqual(info['next'],['a','c'])
        self.assertEqual(info['next_step'],'a')
        self.assertEqual(info['waiting'],{'b':['a']})
        for deps in (['b'],['a','a'],['missing']):
            with self.assertRaises(ValueError):
                agent_tasks.validate([step('a',[]),step('b',deps)])
        with self.assertRaises(ValueError):
            agent_tasks.validate([step('a',['b']),step('b',['a'])])
