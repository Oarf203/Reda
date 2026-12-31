import tempfile
import unittest
import unittest.mock
from pathlib import Path

from reda import simulation

MODEL = Path(r'D:\ngspice\Spice64\examples\p-to-n-examples\TLC555.LIB')
SPICE = Path(simulation.DEFAULT)
GOOD = '.SUBCKT TLC555 THRES CONT TRIG RESET OUT DISC VCC GND\nR1 OUT GND 1k\n.ENDS TLC555\n'


class Simulation(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def model(self, text, name='m.lib'):
        path = self.root / name
        path.write_bytes(text.encode('utf-8'))
        return path

    def test_model_must_be_plain_and_match_pins(self):
        self.assertEqual(simulation.read_model(self.model(GOOD))[1], GOOD.encode())
        for text in (GOOD + '.include other.lib\n', GOOD + '.control\nshell dir\n.endc\n',
                     GOOD.replace('OUT DISC', 'DISC OUT'), '* empty\n', GOOD.replace('TLC555', 'LM555')):
            with self.subTest(text=text), self.assertRaises(simulation.SimulationError):
                simulation.read_model(self.model(text))

    def test_values_are_bounded_before_any_process_starts(self):
        for ra, rb, c, vcc in ((float('nan'), 47e3, 10e-9, 3.7), (10e3, 0, 10e-9, 3.7), (10e3, 47e3, 1, 3.7),
                               (10e3, 47e3, 10e-9, 100), (True, 47e3, 10e-9, 3.7), ('1k', 47e3, 10e-9, 3.7)):
            with self.subTest(ra=ra, rb=rb, c=c, vcc=vcc), self.assertRaises(simulation.SimulationError):
                simulation.timer(MODEL, ra, rb, c, vcc, ngspice=self.root / 'missing.exe')

    def test_missing_simulator_is_refused(self):
        with self.assertRaises(simulation.SimulationError):
            simulation.timer(self.model(GOOD), 10e3, 47e3, 10e-9, 3.7, ngspice=self.root / 'none.exe')

    def test_netlist_is_fixed_template(self):
        text = simulation.netlist(10e3, 47e3, 10e-9, 3.7, 7.2e-4)
        self.assertIn('.include model.lib', text)
        self.assertNotIn(str(self.root), text)
        self.assertEqual(text.count('.control'), 1)

    def test_periods_use_rising_edges_only(self):
        rows = [(t, 0.0 if t % 2 == 0 else 3.0) for t in range(10)]
        self.assertEqual(simulation._periods(rows, 1.5), [2, 2, 2, 2])

    def test_sweep_orders_corners_and_rejects_bad_tolerance(self):
        def fake(model, ra, rb, c, vcc, **kw):
            return dict(status='MEASURED', reason=None, period_s=(ra + 2 * rb) * c)
        with unittest.mock.patch.object(simulation, 'timer', side_effect=fake):
            out = simulation.sweep('m', 1e4, 1e5, 1e-6, 3.7, dict(r=0.1, c=0.2))
        self.assertEqual(out['status'], 'MEASURED')
        self.assertLess(out['range_s'][0], out['nominal']['period_s'])
        self.assertLess(out['nominal']['period_s'], out['range_s'][1])
        for bad in (dict(r=-1), dict(r=0.9), dict(c=float('nan')), dict(x=1), 'x', dict(c=True)):
            with self.subTest(bad=bad), self.assertRaises(simulation.SimulationError):
                simulation.sweep('m', 1e4, 1e5, 1e-6, 3.7, bad)

    def test_failed_corner_makes_whole_sweep_unverified(self):
        seen = []
        def fake(model, ra, rb, c, vcc, **kw):
            seen.append(c)
            bad = len(seen) == 3
            return dict(status='UNVERIFIED' if bad else 'MEASURED', reason='不收敛' if bad else None, period_s=1.0)
        with unittest.mock.patch.object(simulation, 'timer', side_effect=fake):
            out = simulation.sweep('m', 1e4, 1e5, 1e-6, 3.7, dict(r=0.1, c=0.2))
        self.assertEqual((out['status'], out['range_s']), ('UNVERIFIED', None))
        self.assertIn('不收敛', out['reason'])

    @unittest.skipUnless(SPICE.is_file() and MODEL.is_file(), '本机没有 ngspice 或 TLC555 模型')
    def test_real_timer_matches_formula_and_is_bound_to_inputs(self):
        first = simulation.timer(MODEL, 10e3, 47e3, 10e-9, 3.7)
        self.assertEqual(first['status'], 'MEASURED')
        self.assertLess(abs(first['deviation']), 0.05)
        self.assertGreaterEqual(first['periods'], 4)
        again = simulation.timer(MODEL, 10e3, 47e3, 10e-9, 3.7)
        self.assertEqual((first['netlist_sha256'], first['model']['sha256']),
                         (again['netlist_sha256'], again['model']['sha256']))
        other = simulation.timer(MODEL, 10e3, 100e3, 10e-9, 3.7)
        self.assertNotEqual(first['netlist_sha256'], other['netlist_sha256'])
        self.assertGreater(other['period_s'], first['period_s'])
        self.assertIn('不代表整板验收', first['note'])


if __name__ == '__main__':
    unittest.main()
