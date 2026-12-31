"""Y-16: offline paired preflight measurement and rollout gates."""
from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys
import time
import unittest
from unittest.mock import patch

from reda import caba, knowledge
from scripts.acceptance import y_benchmark as bench


class Benchmark(unittest.TestCase):
    def test_cli_smoke(self):
        proc = subprocess.run([sys.executable, '-B', '-X', 'utf8', '-m', 'scripts.acceptance.y_benchmark',
                               '--repeat', '1'], cwd=Path(__file__).resolve().parents[2],
                              capture_output=True, timeout=90)
        report = json.loads(proc.stdout)
        self.assertEqual(proc.returncode, 0, proc.stderr or [
            (goal, scenario, case['mismatched_pairs'], case['full']['first_error'],
             case['adaptive']['first_error'])
            for goal, cases in report['goals'].items() for scenario, case in cases.items()
            if not case['correct']])
        self.assertTrue(report['ok'])
        self.assertFalse(report['gate_passed'])
        self.assertEqual(set(report['goals']), {'compare', 'acceptance'})
        for group in report['goals'].values():
            self.assertEqual(set(group), set(bench.SCENARIOS))
            self.assertEqual(group['cold']['projection_sha256'], group['warm_preview']['projection_sha256'])
            self.assertNotEqual(group['local_edit']['projection_sha256'], group['warm_preview']['projection_sha256'])
            self.assertNotEqual(group['local_edit']['projection_sha256'], group['global_invalidation']['projection_sha256'])
            for case in group.values():
                self.assertEqual(case['pairs'], 1)
                self.assertFalse(case['full_verdict']['authorized'])
                self.assertEqual(case['full_verdict']['production'], 'BLOCKED')
                self.assertFalse(case['gate_passed'])
                for policy in bench.POLICIES:
                    row = case[policy]
                    self.assertEqual(row['external_calls'], 0)
                    self.assertEqual(row['failures'], 0)
                    self.assertGreater(row['wall_ms']['median'], 0)
                    self.assertGreaterEqual(row['cpu_ms']['p95'], 0)
                    self.assertGreater(row['peak_python_bytes'], 0)

    def test_projection_excludes_counters_preserves_verdict_and_evidence(self):
        out = caba.evaluate(dict(knowledge.example(), mode='knowledge', adaptive=dict(policy='full')))
        altered = deepcopy(out)
        altered.update(stats={}, summary={}, input_digest='different')
        altered['scheduling'].update(stats={}, policy='adaptive')
        self.assertEqual(bench._projection(out), bench._projection(altered))
        for key, value in [('authorized', True), ('production', 'PASS'), ('blockers', [])]:
            self.assertNotEqual(bench._projection(out), bench._projection(dict(altered, **{key:value})))
        altered['findings'][0]['status'] = 'conditional'
        self.assertNotEqual(bench._projection(out), bench._projection(altered))

    def test_inputs_and_failed_attempt(self):
        requests = []
        evaluate = caba.evaluate

        def capture(request):
            requests.append(deepcopy(request))
            if len(requests) == 3:
                raise ValueError('local edit failed')
            return evaluate(request, project='y-benchmark-input-test')

        with patch.object(caba, 'evaluate', capture):
            samples = bench._sequence('acceptance', 'full', time.perf_counter_ns(), False)
        base = dict(knowledge.example(), mode='knowledge', adaptive=dict(goal='acceptance', policy='full'))
        self.assertEqual(requests[:2], [base, base])
        base['production']['thermal'][0]['limit_c'] += 1
        self.assertEqual(requests[2], base)
        self.assertEqual(requests[3], dict(base, snapshot='demo-r3'))
        self.assertIn('local edit failed', samples['local_edit']['error'])
        self.assertIn('wall_ms', samples['local_edit'])
        self.assertNotIn('error', samples['global_invalidation'])

    def test_receipt_guards_even_if_both_policies_agree(self):
        result = caba.evaluate(dict(knowledge.example(), mode='knowledge', adaptive=dict(policy='full')))
        schedule = result['scheduling']
        schedule['stats']['subtask_hits'] = 0
        clean = {}
        bench._receipt(clean, result, 'compare', 'full', 'global_invalidation')
        self.assertNotIn('error', clean)
        for section, key, value in [(result, 'authorized', True), (schedule, 'external_calls', 1),
                                    (schedule, 'pending', ['domain.power']),
                                    (schedule['stats'], 'subtask_hits', 1)]:
            with self.subTest(key=key), patch.dict(section, {key:value}):
                sample = {}
                bench._receipt(sample, result, 'compare', 'full', 'global_invalidation')
                self.assertIn('error', sample)

    def test_alternation_and_thresholds(self):
        order = []

        def worker(goal, policy, memory):
            order.append((goal, policy, memory))
            rows = {}
            for scenario in bench.SCENARIOS:
                target = goal == 'compare' and scenario in bench.TARGETS
                ms = 100 if policy == 'full' else 80 if target else 105
                metrics = dict(peak_python_bytes=900) if memory else dict(wall_ms=ms, cpu_ms=ms/2)
                rows[scenario] = dict(projection='same', **metrics)
            return rows

        with patch.object(bench, '_worker', worker):
            report = bench.run(30)
        self.assertEqual(len(order), 30 * 2 * 2 * 2)
        for goal in bench.GOALS:
            for memory in (True, False):
                self.assertEqual([p for g, p, m in order if g == goal and m == memory],
                                 ['full', 'adaptive', 'adaptive', 'full'] * 15)
        self.assertTrue(report['gate_passed'])
        self.assertEqual(report['goals']['compare']['local_edit']['median_saved_pct'], 20)
        self.assertEqual(report['goals']['acceptance']['warm_preview']['p95_regression_pct'], 5)
        for invalid in (0, -1, True, 2.5):
            with self.assertRaises(ValueError):
                bench.run(invalid)

    def test_failure_mismatch_and_noise_block_gates(self):
        self.assertEqual(bench._distribution(range(1, 21)), dict(median=10.5, p95=19))
        rows = {p: [dict(projection='a', wall_ms=ms, cpu_ms=1) for _ in range(30)]
                for p, ms in [('full', 100), ('adaptive', 80)]}
        memory = deepcopy(rows)
        rows['adaptive'][0].update(error='failed', wall_ms=200, projection='b')
        rows['adaptive'][1].update(wall_ms=200)
        case = bench._compare('acceptance', 'cold', rows, memory)
        self.assertEqual(case['mismatched_pairs'], [1])
        self.assertEqual(case['adaptive']['failure_rate'], 1/30)
        self.assertEqual(case['adaptive']['wall_ms']['p95'], 200)
        self.assertFalse(case['gate_passed'])
        for i, sample in enumerate(rows['adaptive']):
            sample.clear()
            sample.update(projection='a', wall_ms=40 if i % 2 else 120)
        case = bench._compare('compare', 'warm_preview', rows, memory)
        self.assertTrue(case['correct'])
        self.assertFalse(case['noise_clear'])
        self.assertFalse(case['gate_passed'])
