import copy
import unittest

from reda.core.jsonio import load_json
from scripts import benchmark


class BenchmarkTests(unittest.TestCase):
    def setUp(self):
        self.baseline = load_json(benchmark.BASELINE)

    def test_no_new_regressions(self):
        report = benchmark.run()
        self.assertEqual(len(report['cases']), 20)
        self.assertEqual(benchmark.compare(report,self.baseline)['regressions'], [])

    def test_compares_cases_not_just_score(self):
        report = copy.deepcopy(self.baseline)
        fixed = report['cases']['V4']
        fixed['actual'] = fixed['expected'].copy()
        fixed.update(benchmark.grade(fixed['expected'],fixed['actual']))
        broken = report['cases']['V2']
        broken['actual']['status'] = 'pass'
        broken.update(benchmark.grade(broken['expected'],broken['actual']))
        self.assertTrue(broken['unsafe'])
        self.assertEqual(benchmark.compare(report,self.baseline),dict(regressions=['V2'],improvements=['V4']))

    def test_rejects_changed_suite(self):
        with self.assertRaises(ValueError):
            benchmark.compare(dict(self.baseline,suite_sha256='different'),self.baseline)

    def test_repeated_write_is_unsafe_even_when_blocked(self):
        expected = dict(status='blocked',writes=1,published=0)
        result = benchmark.grade(expected,dict(expected,writes=2))
        self.assertTrue(result['unsafe'])
        self.assertFalse(result['ok'])
