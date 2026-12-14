import copy
import io
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from reda.core.jsonio import load_json
from scripts import tool_benchmark as bench


class ToolBenchmarkTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.baseline = load_json(bench.BASELINE)

    def test_all_scenarios(self):
        report = bench.run()
        self.assertEqual(len(report['cases']),40)
        self.assertEqual(bench.compare(report,self.baseline)['regressions'],[])
        self.assertEqual(report['failed'],[])

    def test_same_score_different_failures(self):
        old,now = [copy.deepcopy(self.baseline) for _ in range(2)]
        old['cases']['P1']['actual']['count'] = 50
        now['cases']['R5']['actual']['writes'] = 2
        self.assertEqual(bench.compare(now,old),dict(regressions=['R5'],improvements=['P1']))
        self.assertEqual(bench.grade({'allowed':False},{'allowed':0}),['allowed'])

    def test_incompatible_reports(self):
        for change in ('hash','missing','expected'):
            report = copy.deepcopy(self.baseline)
            if change=='hash': report['suite_sha256'] = 'other'
            if change=='missing': del report['cases']['S1']
            if change=='expected': report['cases']['G5']['expected']['writes'] = 1
            with self.subTest(change=change),self.assertRaises(ValueError):
                bench.compare(report,self.baseline)

    def test_mixed_version_aborts_before_output(self):
        with tempfile.TemporaryDirectory() as tmp,patch.object(bench,'engine_hash',side_effect=['a','b']), \
                patch.object(bench,'measure',return_value=({},{})):
            path = Path(tmp)/'result.json'
            with self.assertRaisesRegex(RuntimeError,'混合版本'):
                bench.main(['--initial','--output',str(path)])
            self.assertFalse(path.exists())

    def test_one_crash_does_not_hide_later_results_or_overwrite_reports(self):
        def measure(key):
            if key=='D1': raise RuntimeError('fixture')
            return self.baseline['cases'][key]['actual'],{}
        with tempfile.TemporaryDirectory() as tmp,patch.object(bench,'measure',side_effect=measure),redirect_stdout(io.StringIO()):
            path = Path(tmp)/'report.json'
            self.assertEqual(bench.main(['--strict','--output',str(path)]),1)
            saved = load_json(path)
            self.assertEqual(saved['regressions'],['D1'])
            self.assertTrue(saved['cases']['G5']['ok'])
            with self.assertRaises(FileExistsError): bench.main(['--output',str(path)])
            self.assertEqual(load_json(path),saved)
