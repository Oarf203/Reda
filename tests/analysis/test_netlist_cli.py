import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
SAMPLE = ROOT / 'projects/BREATH-555-R3/checks/offline'


class NetlistCliTests(unittest.TestCase):
    def run_check(self, path):
        cmd = [sys.executable, '-B', '-m', 'reda.engine', 'check', 'P4-netlist',
               '--netlist', str(path), '--intent', str(SAMPLE / 'intent.json')]
        result = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
        return result.returncode, json.loads(result.stdout)

    def test_board(self):
        code, report = self.run_check(SAMPLE / 'pins.enet.json')
        self.assertEqual((code, report['actual_pins'], report['differences']), (0, 104, []))

    def test_changes(self):
        for pin, mode, want, got in [('U3.1', 'wire', 'BUF', 'DRIVE'),
                                     ('J1.4', 'delete', '', None),
                                     ('J1.99', 'add', None, '')]:
            with self.subTest(pin=pin), tempfile.TemporaryDirectory() as tmp:
                data = json.loads((SAMPLE / 'pins.enet.json').read_text())
                ref, number = pin.split('.')
                pins = data['components'][ref]['pinInfoMap']
                if mode == 'delete':
                    del pins[number]
                else:
                    pins[number] = {'net': got}
                path = Path(tmp) / 'edited.net'
                path.write_text(json.dumps(data))
                code, report = self.run_check(path)
                self.assertEqual(code, 1)
                self.assertEqual(report['differences'], [{'pin': pin, 'expected': want, 'actual': got}])

    def test_unreadable_input(self):
        with tempfile.TemporaryDirectory() as tmp:
            code, report = self.run_check(Path(tmp) / 'missing.net')
            self.assertEqual((code, report['status']), (2, 'unverified'))
