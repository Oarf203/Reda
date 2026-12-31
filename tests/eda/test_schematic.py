import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from reda.checks import schematic
from reda.engine import schematic_eval


ROOT = Path(__file__).resolve().parents[2]
SAMPLE = ROOT / 'examples' / schematic_eval.SAMPLE


class SchematicTests(unittest.TestCase):
    def test_read_only_suite(self):
        files = [SAMPLE, ROOT/'projects/BREATH-555-R3/checks/offline/pins.enet.json', ROOT/'projects/BREATH-555-R3/checks/offline/intent.json']
        def snapshot():
            return [(p.stat().st_mtime_ns, hashlib.sha256(p.read_bytes()).digest()) for p in files]
        before = snapshot()
        report = schematic_eval.evaluate(ROOT/'examples')
        self.assertTrue(report['ok'], report)
        self.assertTrue(report['unchanged'])
        self.assertEqual(snapshot(), before)
        self.assertCountEqual([c['actual'] for c in report['cases']], ['pass']*2+['fail']*8+['unverified']*2)
        self.assertEqual(len({c['case'] for c in report['cases']}),12)

    def test_multipage_requires_explicit_uuid(self):
        page = SAMPLE.read_bytes()
        second = page.replace(b'demo-page', b'other-page').replace(b'"value":"C1"', b'"value":"U2"')
        source = page + b'\n' + second
        self.assertEqual(schematic.audit(source)['status'], 'unverified')
        self.assertEqual(schematic.audit(source,'demo-page')['status'],'pass')
        issue, = schematic.audit(source,'other-page')['issues']
        self.assertEqual((issue['code'],issue['object']),('DUPLICATE_DESIGNATOR','c-ref'))
        self.assertEqual(schematic.audit(page + b'\n' + page,'demo-page')['status'],'unverified')

    def test_bad_input_is_not_a_pass(self):
        raw = SAMPLE.read_bytes()
        for data in [b'', b'\xff', raw+b'\nnot a record', raw.replace(b'"x":10',b'"x":false'),
                     raw.replace(b'"x":10',b'"x":NaN'), raw.replace(b'"id":"g1"',b'"id":"s1"'),
                     raw.replace(b'"key":"NET"',b'"key":"Comment"')]:
            with self.subTest(data=data[-80:]):
                self.assertEqual(schematic.audit(data)['status'],'unverified')

    def test_file_changed_while_checking(self):
        raw = SAMPLE.read_bytes()
        with patch.object(Path,'read_bytes',side_effect=[raw,raw+b'\n']), self.assertRaisesRegex(ValueError,'变化'):
            schematic.check(SAMPLE)

    def test_cli_exit_codes_and_source_location(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / 'input'
            folder.mkdir()
            page = folder / 'page.esch2'
            for shift, uuid, status, code in [(False,'demo-page','pass',0), (True,'demo-page','fail',1),
                                               (False,'wrong','unverified',2)]:
                raw = SAMPLE.read_bytes()
                if shift:
                    raw = raw.replace(b'"x":10',b'"x":22')
                page.write_bytes(raw)
                result = subprocess.run([sys.executable,'-B','-m','reda.engine','check','schematic',
                    '--source',str(page),'--page',uuid],cwd=ROOT,capture_output=True,
                    env=dict(os.environ,REDA_CONFIG_HOME=str(Path(tmp)/'config')),timeout=20)
                report = json.loads(result.stdout)
                self.assertEqual((result.returncode,report['status']),(code,status))
                self.assertEqual(report['sha256'],hashlib.sha256(raw).hexdigest())
                self.assertEqual(page.read_bytes(),raw)
                self.assertEqual(list(folder.iterdir()),[page])
                if shift:
                    issue, = report['issues']
                    self.assertEqual((issue['code'],issue['object'],issue['line']),('LABEL_OFF_WIRE','g-label',14))

    def test_wrong_failure_reason_fails_evaluation(self):
        real = schematic.audit
        def wrong_reason(*args):
            result = real(*args)
            if result['status']=='fail':
                result['issues'][0]['code'] = 'WRONG_REASON'
            return result
        with patch.object(schematic,'audit',side_effect=wrong_reason):
            self.assertFalse(schematic_eval.evaluate(ROOT/'examples')['ok'])
