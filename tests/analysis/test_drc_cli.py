import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
SAMPLE = ROOT / 'projects/BREATH-555-R3/checks/offline'


def run_check(path):
    result = subprocess.run([sys.executable, '-B', '-m', 'reda.engine', 'check',
                             'P8-drc', '--report', str(path)], cwd=ROOT,
                            capture_output=True, text=True)
    return result.returncode, json.loads(result.stdout)


class DrcCliTests(unittest.TestCase):
    def test_final_board(self):
        code, result = run_check(SAMPLE / 'pcb-drc-pass.json')
        self.assertEqual((code, result['status'], result['totalCount']), (0, 'pass', 0))

    def test_recorded_spacing_violation(self):
        code, result = run_check(SAMPLE / 'pcb-drc-fail.json')
        self.assertEqual((code, result['status'], result['totalCount']), (1, 'fail', 1))
        violation, = result['violations']
        self.assertEqual(violation['errorType'], 'Safe Spacing')
        self.assertLess(violation['minDistance'], violation['clearance'])

    def test_invalid_reports(self):
        valid = json.loads((SAMPLE / 'pcb-drc-pass.json').read_text())
        cases = [{}, valid | {'state': 'running'}, valid | {'totalCount': False},
                 valid | {'totalCount': 1}, valid | {'failedItems': 1},
                 {k: v for k, v in valid.items() if k != 'violations'}]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'result.json'
            for data in cases:
                with self.subTest(data=data):
                    path.write_text(json.dumps(data))
                    code, result = run_check(path)
                    self.assertEqual((code, result['status']), (2, 'unverified'))
