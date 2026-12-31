import json
import unittest
from unittest.mock import patch

from tests.workflow import test_skills
from reda.model import orchestrator


class EvaluationTests(unittest.TestCase):
    def test_offline_and_blocked(self):
        from scripts.agent_eval import evaluate
        with patch('reda.model.providers.ask') as provider:
            report = evaluate()
            self.assertEqual(report['status'],'PASS',report)
            self.assertFalse(report['live'])
            with patch('reda.model.providers.settings',return_value=dict(active='',profiles={})):
                self.assertEqual(evaluate(live=True)['status'],'BLOCKED')
            provider.assert_not_called()

    def test_handoff(self):
        sample = test_skills.Skills()
        self.addCleanup(sample.doCleanups)
        sample.setUp()
        sample.prepare()

        def call(name,**params):
            replies = iter([json.dumps(dict(tool='workflow_'+name,args=dict(params=json.dumps(params)))),'done'])
            return orchestrator.respond(sample.project,'project',{},lambda *_:dict(answer=next(replies)),None)['steps'][0]['result']

        proposal = call('propose',text='Type-C，闪烁，输入5V，成本10元，板尺寸30x20mm',execution=sample.proposal['execution'])
        self.assertIn('evidence_id',proposal)
        from reda.core import security
        self.assertEqual(call('materialize',evidence_id=proposal['evidence_id'])['code'],'approval_required')
        row, = security.manage(sample.project,'project','security_view',{})['approvals']
        security.manage(sample.project,'project','security_decide',dict(id=row['id'],choice='once'))
        saved_folder = call('materialize',evidence_id=proposal['evidence_id'])
        self.assertIn('folder',saved_folder)
        folder = saved_folder['folder']
        preview = call('preview',folder=folder)
        self.assertIn('request',preview)
        self.assertEqual(call('apply',folder=folder,request=preview['request'])['code'],'approval_required')
        sample.decide()
        saved = call('apply',folder=folder,request=preview['request'])
        self.assertEqual(saved['code'],'approval_required')
        row, = security.manage(sample.project,'project','security_view',{})['approvals']
        self.assertEqual(row['resource'],'hardware.apply')
        security.manage(sample.project,'project','security_decide',dict(id=row['id'],choice='once'))
        self.assertEqual(call('apply',folder=folder,request=preview['request'])['code'],'approval_required')
        sample.decide()
        saved = call('apply',folder=folder,request=preview['request'])
        self.assertIn('evidence_id',saved)
        report = call('verify',folder=folder,receipt_id=saved['evidence_id'],propose=True)
        self.assertEqual(report['status'],'UNVERIFIED',report)
        self.assertFalse(report['authorized'])
