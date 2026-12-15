import json
import subprocess
import sys
import unittest
from zipfile import ZipFile

import test_verification
from reda import delivery
from reda.core import security
from reda.core.jsonio import load_json, store
from reda.references.catalog import sha


class Project(unittest.TestCase):
    def setUp(self):
        self.case = test_verification.Verification()
        self.addCleanup(self.case.doCleanups)
        self.case.setUp()
        self.project = self.case.project

    def setup_delivery(self,partial=False):
        self.case.execute(partial=partial)
        self.case.cli(1 if partial else 2,'--propose','--out','verified')
        self.report = delivery.build(self.project,'proposal','receipt.json','verified/verification.json')

    def build(self,**kwargs):
        return delivery.build(self.project,'proposal','receipt.json','verified/verification.json',**kwargs)

    def cli(self,module,*args,code=0):
        p = subprocess.run([sys.executable,'-B','-m','reda.'+module,'--project',self.project,*args],
                           capture_output=True,timeout=90)
        self.assertEqual(p.returncode,code,(p.stdout,p.stderr))
        return json.loads(p.stdout)

    def attachment(self,name):
        return dict(file=name,sha256=sha((self.project/name).read_bytes()))

    def sample(self,value=5):
        (self.project/'reading.txt').write_text('synthetic observation '+str(value),encoding='utf8')
        return dict(schema='reda.sample.v1',binding=self.report['binding'].copy(),sample='synthetic-1',
                    operator='fixture',conditions='not a physical test',readings=[dict(id='H2.input_v',
                    actual=value,unit='V',evidence=self.attachment('reading.txt'))])


class Delivery(Project):
    def test_cli_export_recheck_and_no_overwrite(self):
        self.setup_delivery()
        args = ['build','--folder','proposal','--receipt','receipt.json','--verification','verified/verification.json','--out','draft']
        self.assertEqual(self.cli('delivery',*args),self.report)
        self.assertEqual(self.report['status'],'UNVERIFIED')
        self.assertIs(self.report['authorized'],False)
        self.assertEqual(self.cli('delivery','check','draft'),self.report)
        self.assertEqual(self.cli('delivery',*args,code=2)['status'],'BLOCKED')
        root = self.project/'draft'
        manifest = load_json(root/'manifest.json')
        self.assertEqual(len(manifest),5)
        for name,digest in manifest.items():
            self.assertEqual(sha((root/name).read_bytes()),digest)
        tests = load_json(root/'sample_template.json')['readings']
        self.assertTrue(all(t['actual'] is None for t in tests))
        self.assertEqual(len(tests),len(self.case.fixture.criteria['criteria']))
        self.assertEqual(self.report['binding']['acceptance'],self.case.fixture.plan['acceptance_sha256'])
        (root/'bom.json').write_bytes(b'{}')
        with self.assertRaisesRegex(ValueError,'附件不一致'): delivery.check(self.project,'draft')

    def test_fabrication_evidence(self):
        self.setup_delivery()
        with ZipFile(self.project/'fab.zip','x') as z:
            z.writestr('board.gtl',b'fixture')
        for name in ('bom.csv','pnp.csv'):
            (self.project/name).write_bytes(name.encode())
        data = dict(snapshot=self.report['binding']['snapshot'],gerber=self.attachment('fab.zip'),
                    bom=self.attachment('bom.csv'),pnp=self.attachment('pnp.csv'))
        store(self.project/'fab.json',data)
        report = self.build(fabrication_file='fab.json')
        self.assertEqual(report['fabrication']['status'],'PENDING_REVIEW')
        self.assertEqual(report['status'],'UNVERIFIED')
        (self.project/'pnp.csv').write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError,'摘要'): self.build(fabrication_file='fab.json')
        store(self.project/'fab.json',dict(data,snapshot='other'))
        with self.assertRaisesRegex(ValueError,'版本'): self.build(fabrication_file='fab.json')

    def test_measurements_and_evidence(self):
        self.setup_delivery()
        for actual,outcome,status in [(5,'within','UNVERIFIED'),(6,'outside','FAIL')]:
            store(self.project/'sample.json',self.sample(actual))
            result = self.build(sample='sample.json')
            self.assertEqual(result['sample']['readings'][0]['comparison'],outcome)
            self.assertEqual(result['status'],status)
            self.assertTrue(result['sample']['missing'])
        (self.project/'reading.txt').write_bytes(b'other')
        with self.assertRaisesRegex(ValueError,'摘要'): self.build(sample='sample.json')

    def test_bad_readings(self):
        self.setup_delivery()
        data = self.sample()
        row, = data['readings']
        for change in [dict(binding={}),dict(readings=[row,row]),dict(readings=[dict(row,unit='mV')]),
                       dict(readings=[dict(row,actual=True)]),dict(readings=[dict(row,id='H2.unknown')])]:
            with self.subTest(change=change),self.assertRaises(ValueError):
                store(self.project/'sample.json',dict(data,**change))
                delivery._sample(self.project,'sample.json',data['binding'],self.report['tests'])

    def test_rejects_stale_h6_and_scope(self):
        self.setup_delivery()
        with self.assertRaises(ValueError): delivery.export(self.project,'engineering/test',self.report)
        with security.session(self.project.parent,'project'),self.assertRaises(security.AccessDenied): self.build()
        path = self.project/'verified/verification.json'
        store(path,dict(load_json(path),status='PASS'))
        with self.assertRaisesRegex(ValueError,'H6'): self.build()
        with self.assertRaisesRegex(ValueError,'H6'): delivery.export(self.project,'stale',self.report)
        self.assertFalse((self.project/'stale').exists())

    def test_failed_candidate_not_released(self):
        self.setup_delivery(partial=True)
        self.assertEqual(self.report['status'],'FAIL')
        self.assertIn('pins',self.report['failures'])
        self.assertFalse(self.report['authorized'])
