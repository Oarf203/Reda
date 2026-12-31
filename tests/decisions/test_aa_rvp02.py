"""AA-32 regression tests. No projects, native tools or output files."""
from contextlib import redirect_stdout
from copy import deepcopy
from importlib.util import find_spec
from io import StringIO
from itertools import product
import json
import math
import unittest
from unittest.mock import patch

from reda.acceptance import rvp02 as lab
from scripts.acceptance.rvp02 import main


HAS_PCB = find_spec('shapely') is not None


class Rvp02(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = lab.run()
        cls.a = cls.report['revisions']['A']
        cls.b = cls.report['e01']['revisions']['B']

    def test_e01_adc_concrete_counterexample_and_repair(self):
        case = self.report['e01']
        self.assertEqual(case['status'], 'detected')
        a, b = (case['revisions'][v] for v in 'AB')
        self.assertEqual(a['netlist']['differences'],
                         [dict(pin='R3.1', expected='3V3', actual='5V')])
        self.assertEqual(a['tach'], b['tach'])
        self.assertEqual(a['ntc']['NTC2'], b['ntc']['NTC2'])
        self.assertEqual(a['ntc']['NTC1']['evidence']['5V'], ['R3.1'])
        self.assertIn('U2.3', a['ntc']['NTC1']['endpoints'])
        for key, voltage in [('counterexample', 5.25), ('control', 3.4)]:
            c = case[key]
            self.assertEqual((c['temp_c'], c['beta_k'], c['r25_ohm'], c['upper_ohm']),
                             (0, 4000, 10500, 9900))
            ntc = 10500 * math.exp(4000*(1/273.15-1/298.15))
            self.assertAlmostEqual(c['ntc_ohm'], ntc)
            self.assertAlmostEqual(c['adc_v'], voltage*ntc/(9900+ntc))
        self.assertGreater(case['counterexample']['adc_v'], 3.6)
        self.assertLess(case['control']['adc_v'], 3.2)
        self.assertEqual(b['ntc']['NTC1']['status'], 'conditional')
        self.assertIsNone(b['ntc']['NTC1']['counterexample'])
        self.assertEqual(a['ntc']['NTC1']['corners_checked'], 32)

    def test_e01_wiring_conflict_alone_is_not_overvoltage(self):
        data = lab.inject('E01')
        data['limits']['temp_c'] = [25, 70]
        report = lab.evaluate(data)
        self.assertEqual(report['netlist']['status'], 'fail')
        self.assertIsNone(report['ntc']['NTC1']['counterexample'])
        self.assertLess(report['ntc']['NTC1']['worst_corner']['adc_v'], 3.6)
        with self.assertRaises(ValueError):
            lab.inject('E02')

    def test_fixture_contract_and_purity(self):
        data = lab.build_fixture()
        original = deepcopy(data)
        self.assertEqual(len(set(data['placement'].values())), 5)
        self.assertEqual(data['board']['layers'], [1, 15, 16, 2])
        self.assertEqual(set(t['layer'] for t in data['board']['traces']), {1, 15, 16, 2})
        self.assertEqual(len(data['board']['pads']), 44)
        self.assertEqual(lab.evaluate(data), self.b)
        self.assertEqual(original, data)
        data['enet']['components']['R7']['props']['Value'] = '1'
        self.assertEqual(original, lab.build_fixture())
        self.assertEqual(json.loads(json.dumps(self.report, allow_nan=False)), self.report)
        with self.assertRaises(ValueError):
            lab.build_fixture('C')
        with self.assertRaises(ValueError):
            lab.inject('F00')

    def test_pair_and_independent_checks(self):
        self.assertEqual(self.a['netlist']['differences'],
                         [dict(pin='R7.1', expected='3V3', actual='5V')])
        self.assertIn('R7.1', self.a['schematic'][0]['subjects'])
        self.assertEqual(self.a['tach']['status'], 'refuted')
        self.assertAlmostEqual(self.a['tach']['high_v'][0], 4.60253)
        self.assertLess(self.a['tach']['abs_margin_v'], 0)
        self.assertEqual(self.b['netlist']['status'], 'pass')
        self.assertFalse(self.b['schematic'])
        self.assertEqual(self.b['model_status'], 'conditional')
        self.assertEqual(self.b['tach']['evidence']['3V3'], ['R7.1'])
        self.assertAlmostEqual(self.b['tach']['high_v'][1], 3.44747)
        for report in (self.a, self.b):
            self.assertFalse(report['pad_netlist']['differences'])
            self.assertFalse(report['release'] or report['measured'])
            self.assertTrue(all(c['independent_rd'] for c in report['cc'].values()))
        self.assertTrue(self.report['repair_verified_in_model'])
        self.assertFalse(self.report['release'] or self.report['authorized'])
        self.assertTrue(self.report['pending'])
        self.assertEqual(self.report['status'], 'unverified')

    def test_wiring_drives_math_even_with_unchanged_label(self):
        data = lab.build_fixture('B')
        data['enet']['components']['R7']['pinInfoMap']['1']['net'] = '5V'
        r = lab.evaluate(data)
        self.assertEqual(r['tach'], self.a['tach'])
        self.assertEqual(r['pad_netlist']['status'], 'fail')
        data['enet']['components']['R7']['pinInfoMap']['2']['net'] = ''
        self.assertEqual(lab.evaluate(data)['tach']['status'], 'unknown')

    def test_limit_overlap_missing_evidence_and_low_side(self):
        data = lab.build_fixture()
        data['limits']['abs_max_v'] = 3.41
        self.assertEqual(lab.evaluate(data)['tach']['checks']['high'], 'unknown')
        data['enet']['components']['R7']['props']['Value'] = 'missing'
        self.assertEqual(lab.evaluate(data)['tach']['status'], 'unknown')
        missing = lab.evaluate(lab.inject('F03'))
        self.assertEqual(missing['model_status'], 'unknown')
        self.assertEqual(missing['ntc']['NTC1']['status'], 'unknown')
        sink = lab.evaluate(lab.inject('F02'))['tach']
        self.assertGreater(sink['sink_ma'][0], 2)
        self.assertEqual(sink['checks']['sink'], 'refuted')

    def test_invalid_conditions_cannot_pass(self):
        for key, value, group in [('leakage_ua', -1, 'tach'), ('sink_ma', True, 'tach'),
                                  ('beta_k', [4100, 3900], 'ntc'), ('temp_c', [-274, 10], 'ntc')]:
            data = lab.build_fixture()
            data['limits'][key] = value
            report = lab.evaluate(data)
            row = report['tach'] if group == 'tach' else report['ntc']['NTC1']
            self.assertEqual(row['status'], 'unknown', key)
            self.assertEqual(report['model_status'], 'unknown', key)

    def test_cross_page_and_cc_faults(self):
        cc = lab.evaluate(lab.inject('F04'))['cc']
        self.assertFalse(cc['CC1']['independent_rd'] or cc['CC2']['independent_rd'])
        missing = lab.evaluate(lab.inject('F06'))
        self.assertEqual(missing['netlist']['status'], 'pass')
        self.assertEqual(missing['model_status'], 'unknown')
        self.assertIn('TACH', missing['schematic'][0]['subjects'])

    def test_ntc_corners_and_independent_channels(self):
        for name, row in self.b['ntc'].items():
            self.assertEqual(row['nominal_25c']['ratio'], 0.5)
            samples = []
            for t, beta, r, fixed in product((0, 25, 70), (3900, 4000),
                                             (9500, 10500), (9900, 10100)):
                resistance = r * math.exp(beta*(1/(273.15+t)-1/298.15))
                samples.append(resistance/(resistance+fixed))
            self.assertEqual(row['adc_ratio'], [min(samples), max(samples)], name)
        data = lab.build_fixture()
        data['enet']['components']['R3']['props']['Value'] = '1M'
        changed = lab.evaluate(data)['ntc']
        self.assertEqual(changed['NTC1']['status'], 'refuted')
        self.assertEqual(changed['NTC2'], self.b['ntc']['NTC2'])

    def test_faults_require_specific_witness_and_clean_control(self):
        rows = self.report['experiments']
        self.assertEqual([r['id'] for r in rows], [f'F{i:02}' for i in range(1, 13)])
        for i, row in enumerate(rows, 1):
            with self.subTest(case=row['id']):
                self.assertFalse(row['control'])
                if i <= 8 or HAS_PCB:
                    self.assertTrue(row['evidence'])
                    self.assertEqual(row['status'], 'detected')
                else:
                    self.assertEqual(row['status'], 'unverified')
        self.assertEqual(self.report['regression_ok'], HAS_PCB)
        with patch.object(lab, 'inject', return_value=lab.build_fixture()), \
                patch.object(lab, 'evaluate', return_value=self.b):
            missed = lab.run()
        self.assertEqual(missed['detected'], 0)
        self.assertFalse(missed['regression_ok'])

    @unittest.skipUnless(HAS_PCB, 'requires requirements-pcb.txt')
    def test_real_copper_audit(self):
        clean = self.b['pcb']
        self.assertFalse(clean['release'])
        self.assertEqual(clean['audit']['open'], [])
        self.assertEqual(clean['audit']['spacing']['count'], 0)
        self.assertEqual(clean['audit']['nets']['TACH']['islands'], 1)
        self.assertTrue(clean['unknown'])
        self.assertEqual(lab.evaluate(lab.inject('F09'))['pcb']['audit']['open'], ['TACH'])
        self.assertGreater(lab.evaluate(lab.inject('F10'))['pcb']['audit']['spacing']['count'], 0)
        self.assertEqual(lab.evaluate(lab.inject('F11'))['pcb']['dimensions']['locks']['status'], 'FAIL')
        self.assertEqual(lab.evaluate(lab.inject('F12'))['pad_netlist']['status'], 'fail')

    def test_json_cli(self):
        for args, expected in [(['--fixture', 'A'], lab.build_fixture('A')),
                               (['--case', 'E01'], self.report['e01']),
                               (['--revision', 'B'], self.b), (['--case', 'F01'], self.a)]:
            out = StringIO()
            with redirect_stdout(out):
                self.assertEqual(main(args), 0)
            self.assertEqual(json.loads(out.getvalue()), expected)


if __name__ == '__main__':
    unittest.main()
