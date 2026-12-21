"""X-16/17: local model witnesses, not product release tests."""
from copy import deepcopy
import json
import unittest

from reda.knowledge import production


class Production(unittest.TestCase):
    def setUp(self):
        self.data = production.example()

    def review(self):
        before = deepcopy(self.data)
        rows = production.evaluate(self.data)
        self.assertEqual(self.data, before)
        self.assertEqual(rows, production.evaluate(self.data))
        self.assertTrue(0 < len(rows) <= 40)
        self.assertEqual(len({r['id'] for r in rows}), len(rows))
        for row in rows:
            self.assertRegex(row['id'], r'^production\.[A-Za-z0-9_.-]+$')
            self.assertIn(row['status'], ('unknown', 'refuted', 'conditional', 'conflict', 'advice'))
            self.assertIn(row['level'], ('hard', 'conditional', 'objective', 'experience', 'verification', 'decision'))
            self.assertIn(row['risk'], ('high', 'medium', 'low'))
            self.assertTrue(row['rules'] and all(type(n) is int and 1 <= n <= 66 for n in row['rules']))
            self.assertTrue(row['title'] and row['reason'] and row['next'])
            self.assertIsInstance(row['subjects'], list)
            self.assertTrue(all(type(s) is str for s in row['subjects']))
            self.assertIn(row['cost'], range(1, 7))
        json.dumps(rows, allow_nan=False)
        return {row['id'].removeprefix('production.'): row for row in rows}

    def test_model_refutation_ignores_asserted_proof(self):
        self.data.update(status='PASS', verified=True)
        self.data['thermal'][0].update(status='proven', measured=True)
        row = self.review()['thermal.Q1']
        self.assertEqual(row['status'], 'refuted')
        self.assertEqual(row['bounds']['junction_c'], [130, 190])
        self.assertEqual(row['bounds']['margin_c'], [-65, -5])
        self.assertIn('非实测', row['reason'])

    def test_thermal_uncertainty_and_inclusive_limit(self):
        item = self.data['thermal'][0]
        item.update(ambient_c=[-20, 40], loss_w=3, theta_ja_c_per_w=30)
        self.assertEqual(self.review()['thermal.Q1']['status'], 'unknown')
        item.update(limit_c=130)
        self.assertEqual(self.review()['thermal.Q1']['status'], 'conditional')
        item.update(loss_w=0, limit_c=40)
        self.assertEqual(self.review()['thermal.Q1']['bounds']['junction_c'], [-20, 40])

    def test_height_and_side_specific_envelopes(self):
        rows = self.review()
        self.assertEqual(rows['height.Q1']['status'], 'unknown')
        self.assertEqual(rows['overlap.C1.Q1']['status'], 'advice')
        self.assertEqual(rows['overlap.C1.Q1']['bounds']['overlap_mm2'], 1)
        self.data['bodies'][0]['height_limit_mm'] = 2
        self.data['bodies'][1]['side'] = 'top'
        rows = self.review()
        self.assertEqual(rows['height.Q1']['status'], 'refuted')
        self.assertEqual(rows['overlap.C1.Q1']['status'], 'conflict')
        self.data['bodies'][1]['rect_mm'] = [6, 2, 8, 3]
        self.assertNotIn('overlap.C1.Q1', self.review())

    def test_roundoff_at_inclusive_boundaries(self):
        self.data['thermal'][0].update(ambient_c=0, loss_w=0.1, theta_ja_c_per_w=3, limit_c=0.3)
        self.data['test_points'][0].update(xy_mm=[6.6, 3], exposed_mm=0.6)
        rows = self.review()
        self.assertEqual(rows['thermal.Q1']['status'], 'conditional')
        self.assertEqual(rows['thermal.Q1']['bounds']['margin_c'], [0, 0])
        self.assertEqual(rows['probe.GND']['bounds'], dict(pad_margin_mm=0, access_margin_mm=0))

    def test_windows_distinguish_limits_from_yield_targets(self):
        w = self.data['windows'][0]
        for direction, value, expected in [
                ('min', [0.07, 0.09], 'refuted'), ('min', [0.09, 0.11], 'unknown'),
                ('min', 0.1, 'advice'), ('min', 0.15, 'conditional'),
                ('max', [0.17, 0.19], 'refuted'), ('max', [0.08, 0.16], 'unknown'),
                ('max', 0.15, 'advice'), ('max', 0.1, 'conditional')]:
            with self.subTest(direction=direction, value=value):
                lower = direction == 'min'
                w.update(value_mm=value, direction=direction, limit_mm=0.1 if lower else 0.15,
                         preferred_mm=0.15 if lower else 0.1)
                self.assertEqual(self.review()['window.track']['status'], expected)
        w.pop('preferred_mm')
        self.assertEqual(self.review()['window.track']['status'], 'unknown')
        w.update(preferred_mm=0.17)
        self.assertEqual(self.review()['window.track']['status'], 'unknown')

    def test_probe_obstruction_and_alternatives(self):
        rows = self.review()
        self.assertEqual(rows['probe.BOOT']['status'], 'conditional')
        row = rows['probe.GND']
        self.assertEqual(row['status'], 'refuted')
        self.assertAlmostEqual(row['bounds']['access_margin_mm'], -0.3)
        self.assertIn('Q1', row['reason'])
        other = dict(self.data['test_points'][1], ref='TP3', net='GND', exposed_mm=None)
        self.data['test_points'].append(other)
        self.assertEqual(self.review()['probe.GND']['status'], 'unknown')
        other['exposed_mm'] = 0.6
        row = self.review()['probe.GND']
        self.assertEqual(row['status'], 'conditional')
        self.assertEqual(row['subjects'], ['GND', 'TP3'])

    def test_vertical_sweep_uses_side_and_corner_distance(self):
        p = self.data['test_points'][0]
        p.update(xy_mm=[6.5, 5.5])
        self.assertEqual(self.review()['probe.GND']['status'], 'conditional')
        p.update(xy_mm=[3.5, 3.5], side='bottom')
        self.assertEqual(self.review()['probe.GND']['status'], 'refuted')
        self.data['probe']['sides'].append('bottom')
        self.assertIn('C1', self.review()['probe.GND']['reason'])
        p.update(xy_mm=[5, 3.5])
        self.assertEqual(self.review()['probe.GND']['status'], 'conditional')
        p.update(exposed_mm=0.5)
        self.assertEqual(self.review()['probe.GND']['status'], 'refuted')

    def test_absent_vs_explicitly_unmapped_and_missing_geometry(self):
        del self.data['bodies']
        self.assertEqual(self.review()['probe.BOOT']['status'], 'unknown')
        self.data['test_points'] = []
        self.assertEqual(self.review()['probe.BOOT']['status'], 'refuted')
        del self.data['test_points']
        self.assertEqual(self.review()['probe']['status'], 'unknown')

    def test_invalid_or_missing_inputs_are_not_evidence(self):
        for data in [None, [], {}, {'authorized': True, 'status': 'PASS'}]:
            self.data = data
            self.assertEqual({r['status'] for r in self.review().values()}, {'unknown'})
        self.data = production.example()
        for bad in [True, '3', None, -0.1, float('nan'), float('inf'), [3, 1], [0], 10**500]:
            self.data['thermal'][0]['loss_w'] = bad
            self.assertEqual(self.review()['thermal.Q1']['status'], 'unknown')
        self.data['bodies'][0]['rect_mm'] = [0, 0, 0, 1]
        self.assertEqual(self.review()['probe.GND']['status'], 'unknown')
        self.data['probe']['offset_mm'] = False
        self.assertEqual(self.review()['probe.BOOT']['status'], 'unknown')

    def test_identity_and_budgets(self):
        self.data['required_nets'] += ['+3V3', '测试/1']
        rows = self.review()
        for k in ('required_nets', 'test_points', 'bodies'):
            self.data[k].reverse()
        self.assertEqual(rows, self.review())
        self.data['windows'] *= 2
        self.assertEqual(self.review()['window']['status'], 'unknown')
        self.data['windows'] *= 33
        self.assertIn('64', self.review()['window']['reason'])
        self.data['thermal'] = [dict(self.data['thermal'][0], ref=f'U{i}', loss_w=0) for i in range(64)]
        rows = self.review()
        self.assertEqual(len(rows), 40)
        self.assertEqual(rows['input']['status'], 'unknown')
        self.assertEqual(rows['probe.GND']['status'], 'refuted')


if __name__ == '__main__':
    unittest.main()
