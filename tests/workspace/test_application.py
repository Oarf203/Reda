import unittest
from tests.workflow import test_skills

from reda import application
from reda.core import security
from reda.core.jsonio import store
from reda.references import service


class Workflow(unittest.TestCase):
    def setUp(self):
        self.fixture = test_skills.Skills()
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.setUp()
        self.project = self.fixture.project
        self.text = 'Type-C，闪烁，输入5V，成本10元，板尺寸30x20mm'

    def call(self,name,**params):
        return application.run(self.project,name,params)

    def test_dashboard_and_stage_agent(self):
        import json
        from reda.engine.dashboard import dashboard
        from reda.model.stage_tools import execute
        result = dashboard('workflow','demo','project',json.dumps(dict(name='plan',params=dict(text=self.text))))
        agent = execute(self.project,'P0','workflow_plan',dict(text=self.text))
        self.assertEqual(result['execution_plan']['ready'],agent['ready'])
        self.assertFalse(agent['authorized'])
        with self.assertRaises(ValueError):
            execute(self.project,'P4','workflow_plan',dict(text=self.text))
        with self.assertRaises(ValueError):
            dashboard('workflow','demo','project','{"name":"apply","params":{}}')
        with self.assertRaisesRegex(ValueError,'duplicate'):
            dashboard('workflow','demo','project','{"name":"plan","name":"plan","params":{}}')

    def test_boundaries(self):
        with security.session(self.project.parent,'project'),self.assertRaises(security.AccessDenied):
            self.call('plan',text=self.text)
        with security.session(self.project,'P1'),self.assertRaises(security.AccessDenied):
            self.call('apply',folder='proposal',request='0'*64)
        with self.assertRaises(security.AccessDenied):
            self.call('hardware.apply')
        with self.assertRaises(ValueError):
            self.call('preview',folder='proposal',request='0'*64)

    def test_local_handoff_through_learning(self):
        s = self.fixture
        data = self.call('plan',text=self.text)
        self.assertEqual(data['requirements'],s.req)
        self.assertEqual(data['acceptance'],s.criteria)
        s.prepare()
        self.assertEqual(data['execution_plan'],s.plan)
        self.assertEqual(self.call('hardware.inspect_hardware',source=s.source)['snapshot'],s.initial['snapshot'])
        reviewed = self.call('propose',text=self.text,execution=s.proposal['execution'])
        self.assertEqual(reviewed['changes'],s.proposal)
        self.assertFalse(reviewed['review']['authorized'])
        preview = self.call('preview',folder='proposal')
        with self.assertRaises(security.ApprovalRequired):
            self.call('apply',folder='proposal',request=preview['request'])
        s.decide()
        result = self.call('apply',folder='proposal',request=preview['request'])
        report = self.call('verify',folder='proposal',receipt=result,propose=True)
        self.assertEqual(report['status'],'UNVERIFIED')
        store(self.project/'receipt.json',result)
        store(self.project/'verification.json',report)
        delivered = self.call('export',folder='proposal',receipt='receipt.json',
                              verification_file='verification.json',out='draft')
        self.assertEqual(self.call('check',folder='draft'),delivered)
        self.assertFalse(delivered['authorized'])
        self.assertTrue(self.call('capture',folder='draft')['inserted'])
        self.assertTrue(self.call('find',query='证据缺口')['cards'])
        self.assertTrue(any(c.get('origin')=='H8' for c in service.history(self.project,'P1','证据缺口')))
