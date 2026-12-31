"""Shared inputs must still match at the instant the writer takes the SQLite lock."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

from reda.core.database import session
from reda.engine.dashboard import dashboard
from reda.ops.workspace import EngineeringSnapshot, SnapshotChanged
from reda.pipeline import shared, shared_drafts
from tests.agent import test_ad_protocol as fixtures


def call(name, **args):
    return fixtures.message(json.dumps(dict(tool=name,args=args)))


def publish(voltage='5 V', version=1):
    return call('publish_record',key='POWER',value='供电 '+voltage,evidence=f'REQ v{version}')


class SharedInputs(unittest.TestCase):
    setUp = fixtures.ProtocolTests.setUp
    sent = fixtures.ProtocolTests.sent

    def act(self,stage,action='shared_status',**args):
        return shared.operate(self.project,stage,action,args)

    def auto(self):
        dashboard('security_policy','trial','project',json.dumps(dict(scope='project',mode='auto',rules={})))

    def ask(self):
        return dashboard('ask','trial','P3',json.dumps(dict(question='按供电要求发布电源方案')))

    def prepare(self, *, cite=True, key='REQ', owner='P0'):
        self.act(owner,'publish_record',key=key,value='5 V',evidence='v1')
        if cite:
            self.act('P3','cite_record',key=key,version=1,evidence='预算')
        return self.act('P4','request_change',key=key,version=1,value='3.3 V',reason='改版',evidence='v2')['id']

    def accept(self,cid):
        return self.act('project','decide_change',id=cid,accept=True,reason='确认改版')

    def assert_no_publish(self):
        self.assertNotIn('POWER',[r['key'] for r in self.act('P3')['records']])
        self.assertFalse((self.project/'power.md').exists())
        self.assertFalse((self.project/'stages/P3/power.draft.md').exists())
        with session(shared_drafts.database_path(self.project),readonly=True) as db:
            self.assertFalse(db.execute("SELECT * FROM events WHERE stage='P3' AND action='publish_record'").fetchall())

    def test_inference_changes_after_read_preserve_the_receipt(self):
        self.auto()
        cid = self.prepare()
        worker = self.enterContext(ThreadPoolExecutor(1))
        def model(*args,**kwargs):
            if self.http.call_count == 1:
                self.assertIn('5 V',str(self.sent()[0]))
                return call('lookup_record',key='REQ')
            worker.submit(self.accept,cid).result(15)
            return publish()
        self.http.side_effect = model
        result = self.ask()
        self.assertEqual(result['reason'],'snapshot_changed')
        self.assertRegex(result['answer'],'REQ.*v1.*v2')
        self.assertIn('未发布共享草稿',result['answer'])
        turn = dashboard('thread','trial','P3')['turns'][-1]
        self.assertEqual(turn['outcome']['shared_change'],dict(key='REQ',previous=1,current=2))
        self.assertIn('3.3 V',(self.project/'spec.md').read_text('utf8'))
        self.assertEqual([(s['tool'],s['status']) for s in result['steps']],[('lookup_record','stale')])
        self.assert_no_publish()

    def at_transaction(self,edit,*replies):
        original = shared.operate
        events = []
        def writer(project,stage,action='shared_status',args=None,**kwargs):
            if stage=='P3' and action=='publish_record' and not events:
                events.append(action)
                edit()
            return original(project,stage,action,args,**kwargs)
        self.http.side_effect = [*replies,publish(),fixtures.message('完成')]
        with patch.object(shared,'operate',writer):
            result = self.ask()
        self.assertEqual(events,['publish_record'])
        return result

    def test_another_process_accepts_right_before_transaction(self):
        self.auto()
        cid = self.prepare()
        def accept_elsewhere():
            subprocess.run([sys.executable,'-B','-c',
                'import sys,json; from reda.engine.dashboard import dashboard; '
                'dashboard("decide_change","trial","project",json.dumps(dict(id=sys.argv[1],accept=True,reason="ok")))',
                cid],check=True,timeout=30,cwd=Path(__file__).resolve().parents[2])
        result = self.at_transaction(accept_elsewhere)
        self.assertIn('3.3 V',(self.project/'spec.md').read_text('utf8'))
        self.assertEqual(result['reason'],'snapshot_changed')
        self.assertEqual(result['steps'][-1]['code'],'snapshot_changed')
        self.assert_no_publish()

    def test_opened_record_is_checked_even_without_formal_citation(self):
        self.auto()
        cid = self.prepare(cite=False,key='RAIL',owner='P2')
        result = self.at_transaction(lambda:self.accept(cid),call('lookup_record',key='RAIL'))
        self.assertEqual(result['reason'],'snapshot_changed')
        self.assertEqual(shared.inputs(self.project,'P3'),({},[]))
        self.assert_no_publish()

    def test_effective_requirement_in_brief_is_checked_without_formal_citation(self):
        self.auto()
        cid = self.prepare(cite=False)
        result = self.at_transaction(lambda:self.accept(cid))
        self.assertIn('5 V',str(self.sent()[0]))
        self.assertEqual(result['reason'],'snapshot_changed')
        self.assert_no_publish()

    def test_unchanged_and_unrelated_discovery_are_allowed(self):
        self.auto()
        self.prepare()
        cid = self.prepare(cite=False,key='OTHER',owner='P6')
        result = self.at_transaction(lambda:self.accept(cid))
        self.assertIn('OTHER',str(self.sent()[0]))
        self.assertNotEqual(result.get('reason'),'snapshot_changed')
        self.assertIn('5 V',(self.project/'power.md').read_text('utf8'))
        self.assertEqual(shared.inputs(self.project,'P3'),({'REQ':1},[]))

    def test_expired_before_start_then_recite_current_without_overwriting_manual_file(self):
        self.auto()
        self.accept(self.prepare())
        second = self.act('P6','request_change',key='REQ',version=2,value='1.8 V',reason='改版',evidence='v3')
        self.accept(second['id'])
        self.http.side_effect = [publish(),fixtures.message('不应执行')]
        result = self.ask()
        self.assertEqual(result['reason'],'snapshot_changed')
        self.assertRegex(result['answer'],'REQ.*v1.*v3')
        self.assert_no_publish()
        path = self.project/'power.md'
        path.write_bytes(b'manual')
        self.http.side_effect = [call('cite_record',key='REQ',version=3,evidence='重新核对'),
                                 publish('1.8 V',3),fixtures.message('已另存')]
        result = self.ask()
        self.assertEqual([s['tool'] for s in result['steps']],['cite_record','publish_record'])
        self.assertNotEqual(result.get('reason'),'snapshot_changed')
        self.assertEqual(path.read_bytes(),b'manual')
        self.assertIn('1.8 V',(self.project/'stages/P3/power.draft.md').read_text('utf8'))

    def test_approval_for_old_write_cannot_resume_after_change(self):
        cid = self.prepare()
        self.http.side_effect = [publish(),fixtures.message('不应执行')]
        self.assertTrue(self.ask()['resumable'])
        approval, = [a for a in dashboard('security_view','trial','P3')['approvals'] if a.get('resumable')]
        self.accept(cid)
        dashboard('security_decide','trial','P3',json.dumps(dict(id=approval['id'],choice='once')))
        with self.assertRaisesRegex(ValueError,'输入.*变化'):
            dashboard('continue_run','trial','P3',approval['id'])
        self.assertEqual(self.http.call_count,1)
        self.assert_no_publish()

    def test_dependency_alone_invalidates_a_snapshot_and_propagates_downstream(self):
        cid = self.prepare()
        self.act('P3','publish_record',key='POWER',value='5 V',evidence='初始')
        self.act('P5','cite_record',key='POWER',version=1,evidence='下游')
        snapshot = EngineeringSnapshot(self.project)
        snapshot.dependencies['P5'] = shared.inputs(self.project,'P5')
        self.assertTrue(snapshot.active)
        snapshot.validate()
        self.accept(cid)
        with self.assertRaises(SnapshotChanged):
            snapshot.validate()
        self.assertEqual(shared.input_versions(self.act('project'),'project'),({},[]))
