from copy import deepcopy
import json

from tests.workflow import test_delivery
from reda import delivery,learning,skills,verification
from reda.core import security
from reda.core.jsonio import store
from reda.pipeline import stages


class Learning(test_delivery.Project):
    def corrected(self):
        self.setup_delivery(partial=True)
        delivery.export(self.project,'before',self.report)
        folder = 'verified/repair'
        preview = skills.run(self.project,folder)
        with self.assertRaises(security.ApprovalRequired):
            skills.run(self.project,folder,request=preview['request'])
        self.case.fixture.decide()
        receipt = skills.run(self.project,folder,request=preview['request'])
        store(self.project/'fixed.json',receipt)
        store(self.project/'recheck.json',verification.verify(self.project,folder,receipt))
        final = delivery.build(self.project,folder,'fixed.json','recheck.json')
        delivery.export(self.project,'after',final)
        return final

    def test_repair_roundtrip_cli(self):
        final = self.corrected()
        self.assertEqual(final['status'],'UNVERIFIED')
        result = self.cli('learning','capture','after','--prior','before')
        self.assertTrue(result['inserted'])
        found = self.cli('learning','find','--stage','P4','--query','漏同步')
        card, = found['cards']
        self.assertEqual(card['kind'],'correction')
        self.assertEqual(card['evidence']['added'],['R1.1'])
        self.assertIs(card['authorized'],False)
        self.assertEqual(card['snapshot'],final['binding']['snapshot'])
        (self.project/'before/test_plan.md').write_bytes(b'changed')
        stale = learning.find(self.project)
        self.assertEqual(stale['cards'],[])
        self.assertEqual(stale['excluded'],1)

    def test_rejects_unrelated_revisions(self):
        final = self.corrected()
        with self.assertRaises(ValueError): learning._derive(final,final)
        for key in ('original','source'):
            fake = deepcopy(final)
            fake['binding'][key] = 'other'
            with self.subTest(key=key), self.assertRaisesRegex(ValueError,'原工程快照'):
                learning._derive(fake,self.report)
        for key in ('acceptance','snapshot'):
            fake = deepcopy(final)
            fake['binding'][key] = self.report['binding']['snapshot']
            with self.assertRaises(ValueError): learning._derive(fake,self.report)
        fake = deepcopy(final)
        fake['checks']['pins']['enet_sha256']='other'
        with self.assertRaises(ValueError): learning._derive(fake,self.report)

    def test_isolation_deduplication_and_filter(self):
        self.setup_delivery()
        delivery.export(self.project,'draft',self.report)
        data = learning.inspect(self.project,'draft')
        self.assertEqual(learning.find(self.project)['cards'],[])
        self.assertTrue(learning.capture(self.project,'draft')['inserted'])
        self.assertFalse(learning.capture(self.project,'draft')['inserted'])
        self.assertEqual(learning.find(self.project,stage='P4')['cards'],[])
        self.assertEqual(learning.find(self.project,'证据',stage='P10')['cards'],data['cards'])
        other = self.project.parent/'other'
        stages.init(other)
        self.assertEqual(learning.find(other)['cards'],[])
        with security.session(other,'project'),self.assertRaises(security.AccessDenied): learning.find(self.project)

    def test_sample_observations_are_not_design_rules(self):
        self.setup_delivery()
        sample = self.sample(6)
        store(self.project/'sample.json',sample)
        report = self.build(sample='sample.json')
        delivery.export(self.project,'sample-rev',report)
        learning.capture(self.project,'sample-rev')
        result = learning.find(self.project,stage='P11')
        card, = result['cards']
        self.assertEqual(card['kind'],'sample_outside')
        self.assertFalse(card['authorized'])
        self.assertNotIn(sample['operator'],json.dumps(card))
        (self.project/'reading.txt').write_bytes(b'changed')
        self.assertEqual(learning.find(self.project)['excluded'],1)

    def test_policy_denial(self):
        self.setup_delivery()
        delivery.export(self.project,'draft',self.report)
        security.manage(self.project,'project','security_policy',dict(mode='read'))
        with self.assertRaises(security.AccessDenied): learning.capture(self.project,'draft')
        self.assertEqual(learning.find(self.project)['cards'],[])
