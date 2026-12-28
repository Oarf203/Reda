"""Exercise real H-01–H-04 readers against a locally published F-06 snapshot."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from reda import acceptance, planning, review
from reda.core.jsonio import load_json, store
from reda.pipeline import stages
from reda.references import changes, service
from reda.requirements import parse
from reda.requirements.spec import render


class ReferenceChanges(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        env = patch.dict(os.environ,REDA_CONFIG_HOME=str(self.root/'config'),REDA_REFERENCE_ROOTS='')
        env.start()
        self.addCleanup(env.stop)
        self.project = self.root/'example'
        stages.init(self.project)
        self.design = self.project/'reference-board'
        self.design.mkdir()
        store(self.design/'test.enet.json',dict(components={'1':dict(
            props={'Designator':'U1','Manufacturer Part':'TLC555QDRG4'},
            pinInfoMap={'1':dict(net='GND'),'8':dict(net='VCC')})}))
        store(self.design/'test.topology.json',dict(source='fixture',rails_v={'VCC':[5,5]}))

    def publish(self,text='Type-C，闪烁，输入5V，成本10元，板尺寸30x20mm',license_id='MIT',query=None):
        req = parse(text)
        criteria = acceptance.build(req)
        (self.project/'spec.md').write_bytes(render(req).encode())
        store(self.design/'reference.json',dict(title='S6-test Type-C LED 呼吸灯',
                                               license=license_id,input_v=[4.5,5.5]))
        def run(op,**params):
            return service.run(self.project,'P1','reference_'+op,params)
        search = run('search',**(query or req['reference_search']))
        cid = next(c['id'] for c in search['candidates'] if c['title'].startswith('S6-test'))
        run('analyze',id=cid)
        result = run('compare',search=search['search'])
        run('select',comparison=result['comparison'],id=cid,reason='对照输入条件')
        return req,criteria

    def test_replay(self):
        req,criteria = self.publish()
        plan,proposal,report = changes.prepare(self.project,req,criteria)
        self.assertEqual(plan['mode'],'plan_only')
        self.assertEqual(proposal['scope'],'candidate_copy')
        self.assertEqual(proposal['schema'],'reda.changes.v1')
        self.assertEqual(report['status'],'pending_review',report['findings'])
        self.assertFalse(report['authorized'])
        self.assertEqual(report,review.build(req,criteria,plan,project=self.project,
                                             refs=self.project/'refs',changes=proposal))
        self.assertEqual([i['basis'] for i in proposal['items']],[0,1])
        self.assertTrue(all(row['linked'] for row in report['coverage']))
        self.assertEqual(stages.read_stage(self.project,'P1')['scope'],'research_handoff')

    def test_open_questions_and_restricted_license(self):
        req,criteria = self.publish('呼吸灯，周期约4秒',license_id='unknown')
        _,proposal,report = changes.prepare(self.project,req,criteria)
        self.assertFalse(report['authorized'])
        self.assertEqual(report['status'],'blocked')
        codes = {f['code'] for f in report['findings']}
        self.assertTrue({'research_only','questions_open','ramp_missing'}<=codes,codes)
        self.assertTrue(any(not item['verify'] for item in proposal['items']))

    def test_stale_inputs(self):
        req,criteria = self.publish()
        plan = planning.build(req,criteria,project=self.project)
        plan['tasks'][0]['title'] = 'changed'
        with self.assertRaises(ValueError):
            changes.prepare(self.project,req,criteria,plan)
        spec = self.project/'spec.md'
        spec.write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError,'spec.md'):
            changes.prepare(self.project,req,criteria)
        spec.write_bytes(render(req).encode())
        (self.project/'refs/differences.json').write_bytes(b'{}')
        with self.assertRaisesRegex(ValueError,'摘要'):
            changes.prepare(self.project,req,criteria)

    def test_search_mismatch(self):
        req,criteria = self.publish(query={'query':'S6-test'})
        with self.assertRaisesRegex(ValueError,'检索条件'):
            changes.prepare(self.project,req,criteria)

    def test_command(self):
        req,criteria = self.publish()
        paths = [self.root/'requirements.json',self.root/'acceptance.json']
        store(paths[0],req)
        store(paths[1],criteria)
        args = [sys.executable,'-B','-m','reda.references.changes',*paths,'--project',self.project,'--out']
        result = subprocess.run(args+['proposals/v1'],capture_output=True)
        self.assertEqual(result.returncode,0,result.stderr)
        folder = self.project/'proposals/v1'
        self.assertFalse(load_json(folder/'review.json')['authorized'])
        rerun = subprocess.run([sys.executable,'-B','-m','reda.review',*paths,folder/'execution_plan.json',
                                '--project',self.project,'--refs',self.project/'refs',
                                '--changes',folder/'changes.json','--check',folder/'review.json'],capture_output=True)
        self.assertEqual(rerun.returncode,0,rerun.stderr)
        for out in ('proposals/v1','../escape','refs/unsafe','.pipeline/unsafe'):
            self.assertEqual(subprocess.run(args+[out],capture_output=True).returncode,2)
        self.assertFalse((self.root/'escape').exists())
