"""X-12..15: evidence-scoped PCB preflight, independent of the EDA runtime."""
from copy import deepcopy
import json
import unittest

from reda.knowledge import power


class PowerTest(unittest.TestCase):
    def setUp(self):
        self.data = power.example()
        self.layers = self.data['stackup']['layers']
        self.feed = self.data['paths']['feed']
        self.rail = self.data['rails'][0]
        self.signal = self.data['signals'][0]

    def get(self, key):
        return {r['id']: r for r in power.evaluate(self.data)}['power.' + key]

    def test_example_is_pure_bounded_and_serializable(self):
        for group in ('loops', 'rails', 'signals'):
            self.data[group] *= 8
        before = deepcopy(self.data)
        result = power.evaluate(self.data)
        self.assertEqual(self.data, before)
        self.assertEqual(result, power.evaluate(json.loads(json.dumps(before))))
        self.assertEqual(len(result), 34)
        self.assertEqual(len({r['id'] for r in result}), len(result))
        json.dumps(result, allow_nan=False)
        for row in result:
            for field in ('title', 'reason', 'next'):
                self.assertTrue(row[field])
            self.assertIn(row['status'], {'unknown', 'refuted', 'conditional', 'conflict', 'advice'})
            self.assertIn(row['level'], {'hard', 'conditional', 'objective', 'experience',
                                         'verification', 'decision'})
            self.assertIn(row['risk'], {'low', 'medium', 'high'})
            self.assertTrue(all(isinstance(s, str) for s in row['subjects']))
            self.assertTrue(row['rules'] and all(type(i) is int and 1 <= i <= 66 for i in row['rules']))

    def test_stack_geometry_and_mirrored_thickness_are_separate(self):
        self.data['stackup']['max_gap_delta_mm'] = 0
        self.assertEqual(self.get('stackup')['bounds']['gap_delta_mm'], 0)
        self.layers[1]['z_mm'] = 0.25
        self.assertEqual(self.get('stackup')['status'], 'refuted')
        self.layers[0]['copper_um'] = [33, 37]
        self.layers[-1]['copper_um'] = [34, 36]
        copper = self.get('copper')
        self.assertEqual(copper['bounds']['copper_delta_um'], [0, 3])
        self.assertEqual(copper['status'], 'unknown')
        self.layers[-1]['copper_um'] = [40, 45]
        self.assertEqual(self.get('copper')['status'], 'refuted')
        del self.data['stackup']['source']
        self.assertEqual(self.get('stackup')['status'], 'unknown')
        self.assertEqual(self.get('copper')['status'], 'unknown')

    def test_loop_same_pads_different_detour(self):
        self.data['centers'] = {'U1': [0, 0], 'U2': [0, 0]}
        loop = self.get('loop.0')
        self.assertEqual(loop['status'], 'refuted')
        self.assertEqual(loop['bounds']['loop_mm'], 9)
        self.assertEqual(loop['bounds']['xy_algebraic_area_mm2'], 7.5)
        del self.feed['points'][1:3]
        loop = self.get('loop.0')
        self.assertEqual(loop['status'], 'conditional')
        self.assertEqual(loop['bounds']['loop_mm'], 6)
        self.assertEqual(loop['bounds']['xy_algebraic_area_mm2'], 3)

    def test_net_pad_and_closure_must_match(self):
        for change in ('net', 'at', 'pin', 'reverse'):
            with self.subTest(change=change):
                self.data = power.example()
                path = self.data['paths']['feed']
                if change == 'net':
                    path['net'] = 'GND'
                if change == 'at':
                    self.data['pads']['U1.OUT']['at'][0] = 0.1
                if change == 'pin':
                    self.data['pads']['U3.OUT'] = self.data['pads'].pop('U1.OUT')
                    path['from'] = 'U3.OUT'
                if change == 'reverse':
                    path['from'], path['to'] = path['to'], path['from']
                    path['points'].reverse()
                for key in ('loop.0', 'drop.0'):
                    self.assertEqual(self.get(key)['status'], 'unknown')

    def test_vertical_geometry_and_via_resistance_not_counted_twice(self):
        self.feed['points'] = [[0, 0, 'Top'], [0, 0, 'Bottom'],
                               [3, 0, 'Bottom'], [3, 0, 'Top']]
        loop = self.get('loop.0')
        self.assertEqual(loop['bounds']['loop_mm'], 8)
        self.assertEqual(loop['bounds']['via_count'], 2)
        self.assertEqual(self.get('drop.0')['status'], 'unknown')
        self.assertIn('单孔', self.get('drop.0')['reason'])
        self.feed['via_mohm'] = [1, 2]
        bounds = self.get('drop.0')['bounds']
        self.assertAlmostEqual(bounds['drop_mv'][0], 8)
        self.assertAlmostEqual(bounds['drop_mv'][1], 20)
        self.feed['points'][1][0] = 0.1
        self.assertEqual(self.get('loop.0')['status'], 'unknown')

    def test_series_bounds_and_straddling_do_not_assume_worst_case_failure(self):
        self.assertEqual(self.get('drop.0')['status'], 'unknown')
        self.rail['current_a'] = 1
        self.rail['max_drop_mv'] = 9
        self.assertEqual(self.get('drop.0')['status'], 'conditional')
        self.rail['current_a'] = [2, 3]
        self.assertEqual(self.get('drop.0')['status'], 'refuted')
        self.rail['topology'] = 'parallel'
        self.assertEqual(self.get('drop.0')['status'], 'unknown')

    def test_drop_scales_monotonically_with_dimensions_and_material(self):
        self.layers[0]['copper_um'] = [35, 70]
        self.feed['width_mm'] = [0.25, 0.5]
        self.rail['rho_ohm_mm2_m'] = [0.0175, 0.035]
        lo, hi = self.get('drop.0')['bounds']['drop_mv']
        self.assertAlmostEqual(lo, 4.5)
        self.assertAlmostEqual(hi, 60)
        for bad in (0, -1, True, [2, 1], [0, 2], float('nan'), float('inf'), 10**400):
            self.feed['width_mm'] = bad
            self.assertEqual(self.get('drop.0')['status'], 'unknown')

    def test_void_between_endpoints_and_second_trace(self):
        self.layers[1]['voids_mm'] = [[2, 3.9, 2.5, 4.1]]
        ref = self.get('reference.0')
        self.assertEqual(ref['status'], 'refuted')
        self.assertEqual(ref['bounds']['reference_hits'], 1)
        self.assertEqual(self.get('skew.0')['status'], 'conditional')
        del self.layers[2]['voids_mm']
        self.assertEqual(self.get('reference.0')['status'], 'refuted')
        self.layers[1]['voids_mm'] = []
        self.assertEqual(self.get('reference.0')['status'], 'unknown')

    def test_diagonal_not_just_bounding_box(self):
        self.signal.update(kind='clock', path='feed')
        self.feed['points'] = [[0, 0, 'Top'], [1.5, 1.5, 'Top'], [3, 0, 'Top']]
        self.layers[1]['voids_mm'] = [[0.1, 1, 0.2, 1.1]]
        self.assertEqual(self.get('reference.0')['status'], 'conditional')
        self.layers[1]['voids_mm'] = [[0.5, 0.4, 0.7, 0.6]]
        self.assertEqual(self.get('reference.0')['status'], 'refuted')

    def test_return_via_must_span_planes_on_same_net(self):
        self.data['return_vias'].append(dict(net='VDD', span=['Top', 'Bottom'], xy_mm=[5, 3]))
        self.data['return_vias'][0]['span'] = ['Top', 'G1']
        self.assertEqual(self.get('reference.0')['status'], 'unknown')
        self.data['return_vias'][0].update(span=['G2', 'G1'], xy_mm=[5, 5])
        self.assertEqual(self.get('reference.0')['status'], 'refuted')
        self.layers[2]['net'] = 'AGND'
        ref = self.get('reference.0')
        self.assertEqual(ref['status'], 'unknown')
        self.assertIn('不能假设共地', ref['reason'])

    def test_reference_must_be_adjacent_and_explicit(self):
        self.layers[0]['reference'] = 'G2'
        self.assertEqual(self.get('reference.0')['status'], 'unknown')
        self.signal.clear()
        self.signal.update(kind='general', path='DP')
        self.assertEqual(self.get('reference.0')['status'], 'advice')
        self.signal['kind'] = 'clock'
        self.assertEqual(self.get('reference.0')['status'], 'unknown')

    def test_duplicate_pair_and_self_reference_are_not_valid_evidence(self):
        self.signal['mate'] = 'DP'
        for key in ('skew.0', 'reference.0'):
            self.assertEqual(self.get(key)['status'], 'unknown')
        self.signal['mate'] = 'DN'
        self.layers[1]['net'] = 'DP'
        self.assertEqual(self.get('reference.0')['status'], 'unknown')
        self.assertEqual(self.get('skew.0')['status'], 'conditional')

    def test_no_generic_skew_limit_or_self_declared_proof(self):
        self.data['paths']['DN']['points'][1:1] = [[2, 5, 'Top']]
        self.assertEqual(self.get('skew.0')['status'], 'refuted')
        self.signal['max_skew_mm'] = 1
        self.assertEqual(self.get('skew.0')['status'], 'conditional')
        del self.signal['max_skew_mm']
        self.assertEqual(self.get('skew.0')['status'], 'unknown')
        self.signal['max_skew_mm'] = 0
        self.rail['max_drop_mv'] = 0
        self.layers[1]['voids_mm'] = [[2, 2, 3, 5]]
        for row in (self.signal, self.rail, self.data['loops'][0]):
            del row['source']
            row.update(status='proven', passed=True, evidence='measured')
        for key in ('skew.0', 'reference.0', 'drop.0', 'loop.0'):
            self.assertEqual(self.get(key)['status'], 'unknown')

    def test_bad_input_and_resource_caps(self):
        for item in (None, True, [], {}, {'unit': 'mil'}, dict(self.data, loops=[{}] * 9),
                     dict(self.data, pads={'P' + str(i): {} for i in range(97)})):
            self.assertEqual(power.evaluate(item)[0]['status'], 'unknown')
        self.feed['points'] *= 33
        self.assertEqual(self.get('loop.0')['status'], 'unknown')
        self.layers[1]['voids_mm'] = [[0, 1, 1, 2]] * 33
        self.assertEqual(self.get('reference.0')['status'], 'unknown')
        self.layers[1]['id'] = 'Top'
        self.assertEqual(self.get('input')['status'], 'unknown')


if __name__ == '__main__':
    unittest.main()
