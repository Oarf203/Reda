"""Y-14. Offline checks of bounded sweeps and the frozen R10 archive."""
from pathlib import Path
import unittest
from unittest.mock import patch

from reda import caba
from reda.caba import boundaries, study, study_schedule
from reda.core.digest import encode, fingerprint, sha
from reda.core.jsonio import parse_json

ARCHIVE = Path(__file__).resolve().parents[2]/'projects/INV48-CN/R10/system.json'


def options(goal='blocker', policy='adaptive', **budget):
    return dict(goal=goal, policy=policy, budget=budget)


class R10(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        raw = ARCHIVE.read_bytes()
        cls.raw_digest = sha(raw)
        cls.archive = parse_json(raw)

    def test_fixture(self):
        self.assertEqual(self.raw_digest, '11013b08a738452a3e127db93c323cee7afa6d15b5b552fb6f1647e4cbf8ff6b')
        self.assertEqual(fingerprint(self.archive), study_schedule.R10)

    def test_first_vs_all_and_independent_envelope(self):
        p = dict(archive=self.archive)
        first = study.evaluate(p, adaptive=options())
        self.assertEqual(first['cost']['rows_read'], 4)
        self.assertEqual(first['cost']['exact'], 0)
        self.assertEqual(first['unknown'], list(range(4, 180)))
        self.assertIsNone(first['failure_count'])
        self.assertEqual(first['counterexample']['index'], 3)
        self.assertEqual(first['counterexample']['point'],
                         dict(vin=20, drop_v=1, bulk_uf=22, load_w=4.8, mode='CCM'))
        self.assertAlmostEqual(first['counterexample']['value'], .45909090909)
        self.assertEqual(first['counterexample']['snapshot'], first['snapshot'])
        self.assertEqual(first['sense_envelope']['verdict'], 'unknown')
        self.assertIsNone(first['sense_envelope']['counterexample'])
        self.assertAlmostEqual(first['sense_envelope']['interval'][1], .441257095)
        self.assertFalse(first['authorized'])
        for opt in (options('compare'), options('acceptance'), options(policy='shadow'), options(policy='full')):
            with self.subTest(opt=opt):
                result = study.evaluate(p, adaptive=opt)
                self.assertEqual(result['failure_count'], 15)
                self.assertEqual(result['cost']['rows_read'], 180)
                self.assertEqual(result['unknown'], [])
                self.assertEqual(result['failures'], [i for i, row in enumerate(self.archive['grid'])
                                                      if row['duty_leg'] > .45])
                if opt['policy'] == 'shadow':
                    self.assertEqual(result['scheduling']['shadow']['would_run'], 4)

    def test_checked_json_only(self):
        for data in ('C:/tmp/system.json', dict(self.archive, grid=list(reversed(self.archive['grid']))),
                     dict(self.archive, release='APPROVED')):
            with self.assertRaises(ValueError):
                study.evaluate(dict(archive=data), adaptive=options())

    def test_partial_archive(self):
        p = dict(archive=self.archive)
        first = study.evaluate(p, adaptive=options(steps=3))
        self.assertEqual(first['status'], 'UNVERIFIED')
        resumed = study.evaluate(dict(p, resume=first['scheduling']['resume']), adaptive=options(steps=1))
        self.assertEqual(resumed['cost']['rows_read'], 1)
        self.assertEqual(resumed['scheduling']['stats']['reused'], 3)
        self.assertEqual(resumed['stop'], 'counterexample')
        self.assertEqual(len(resumed['unknown']), 176)


class Grid(unittest.TestCase):
    def setUp(self):
        self.grid = dict(x=[0, 1, 2, 3], y=[0, 1, 2, 3],
                         formula='1-(x-1)*(x-1)-(y-1)*(y-1)', limit=.5)

    def test_corner_checks_escalate_to_interior_and_bind_exact_witness(self):
        short = study.evaluate(self.grid, adaptive=options(steps=5))
        self.assertEqual(short['status'], 'UNVERIFIED')
        self.assertEqual(len(short['unknown']), 11)
        self.assertEqual(short['boundary']['status'], 'overlap')
        self.assertEqual(short['scheduling']['stats']['corners'], 4)
        self.assertEqual(short['scheduling']['escalation'], 'no_corner_witness')
        self.assertIsNone(short['boundary']['counterexample'])
        token = parse_json(encode(short['scheduling']['resume']))
        with patch.object(study, 'calculate', wraps=study.calculate) as calc:
            result = study.evaluate(dict(self.grid, resume=token), adaptive=options())
        self.assertEqual(result['stop'], 'counterexample')
        self.assertEqual(result['counterexample']['point'], [1, 1])
        self.assertEqual(result['counterexample']['value'], 1)
        self.assertEqual(result['counterexample']['snapshot'], fingerprint(self.grid))
        self.assertEqual(result['scheduling']['stats']['steps'], calc.call_count)
        self.assertEqual(calc.call_count+5+len(result['unknown']), 16)
        self.assertIsNone(result['failure_count'])
        self.assertFalse(result['authorized'])

    def test_no_proof_from_enclosure_or_estimates(self):
        p = dict(self.grid, formula='x-x', limit=0)
        result = study.evaluate(p, adaptive=options())
        self.assertEqual(result['boundary']['verdict'], 'unknown')
        self.assertEqual(result['status'], 'GRID_SUPPORTED')
        self.assertEqual(result['cost']['exact'], 16)
        short = study.evaluate(dict(p, formula='x+y', limit=6), adaptive=options(steps=4))
        self.assertEqual(short['boundary']['status'], 'inside')
        self.assertEqual(short['status'], 'UNVERIFIED')
        for formula in ('sin(x)', '1/(x-.5)'):
            r = study.evaluate(dict(p, formula=formula, limit=3), adaptive=options())
            self.assertEqual(r['boundary']['status'], 'unknown')
            self.assertEqual(r['status'], 'GRID_SUPPORTED')

    def test_default_full_and_shadow_match_without_extra_calls(self):
        p = study.example()
        old = study.evaluate(p)
        self.assertNotIn('scheduling', old)
        self.assertEqual(study.evaluate(p, find_violation=True)['stop'], 'counterexample')
        for opt in ({}, options(policy='full'), options(policy='shadow'),
                    options('feasible'), options('compare'), options('acceptance')):
            with self.subTest(opt=opt), patch.object(study, 'calculate', wraps=study.calculate) as calc:
                result = study.evaluate(p, adaptive=opt)
                self.assertEqual(calc.call_count, 49)
                for key in ('status', 'samples', 'snapshot', 'failures', 'validation', 'unknown', 'fallback'):
                    self.assertEqual(result[key], old[key])
                self.assertEqual(result['failure_count'], len(old['failures']))
                if opt.get('policy') == 'shadow':
                    self.assertEqual(result['scheduling']['shadow']['would_run'], 2)

    def test_resuming_fit_and_validation_preserves_order_and_budget(self):
        p = study.example()
        full = study.evaluate(p)
        token = None
        with patch.object(study, 'calculate', wraps=study.calculate) as calc:
            for steps in (3, 10, 1, 4, 31):
                result = study.evaluate(dict(p, resume=token), adaptive=options('compare', steps=steps))
                self.assertEqual(result['scheduling']['stats']['steps'], steps)
                self.assertEqual(result['samples'], full['samples'][:calc.call_count])
                self.assertEqual(calc.call_count+len(result['unknown']), 49)
                token = result['scheduling']['resume']
            self.assertEqual(calc.call_count, 49)
            self.assertIsNone(token)

    def test_parse_once_without_caching_samples(self):
        import ast
        with patch.object(ast, 'parse', wraps=ast.parse) as parse:
            full = study.evaluate(self.grid)
        parse.assert_called_once()
        self.assertEqual(full['cost']['exact'], 16)
        self.assertEqual([s['value'] for s in full['samples']],
                         [1 - (x-1)**2 - (y-1)**2 for x in self.grid['x'] for y in self.grid['y']])
        with patch.object(ast, 'parse', side_effect=AssertionError):
            empty = study.evaluate(self.grid, adaptive=options(steps=0))
        self.assertFalse(empty['samples'])

    def test_zero_does_not_execute(self):
        with patch.object(study, 'calculate', side_effect=AssertionError), \
             patch.object(boundaries, 'screen_grid', side_effect=AssertionError):
            for policy in ('full', 'shadow', 'adaptive'):
                for p in (study.example(), dict(archive=parse_json(ARCHIVE.read_bytes()))):
                    r = study.evaluate(p, adaptive=options(policy=policy, steps=0))
                    self.assertEqual(r['status'], 'UNVERIFIED')
                    self.assertEqual(r['scheduling']['stats']['steps'], 0)
                    self.assertEqual(r['stop'], 'budget_exhausted')
                    self.assertFalse(r['samples'])
                    self.assertEqual(len(r['unknown']), r['cost']['full'])

    def test_dispatcher_resume_and_zero_after_progress(self):
        request = dict(self.grid, mode='study', adaptive=options(steps=3))
        first = caba.evaluate(request)
        request['resume'] = first['scheduling']['resume']
        # JavaScript serializes integral floats as JSON integers.
        request['resume']['values'] = list(map(int, request['resume']['values']))
        request['adaptive'] = options(steps=0)
        with patch.object(study.security, 'checkpoint', side_effect=AssertionError), \
             patch.object(boundaries, 'screen_grid', side_effect=AssertionError):
            same = caba.evaluate(request)
        self.assertEqual(same['samples'], first['samples'])
        self.assertEqual(same['scheduling']['stats']['steps'], 0)
        self.assertEqual(same['scheduling']['resume'], request['resume'])
        request['adaptive'] = options(steps=2)
        later = caba.evaluate(request)
        self.assertEqual(later['scheduling']['stats']['checked'], 5)
        self.assertEqual(later['scheduling']['stats']['steps'], 2)
        self.assertFalse(later['authorized'])

    def test_dispatcher_preserves_boolean_fit(self):
        p = study.example()
        old = caba.evaluate(dict(p, mode='study'))
        new = caba.evaluate(dict(p, mode='study', fit=True, adaptive=options('compare')))
        self.assertNotIn('scheduling', old)
        self.assertEqual(new['samples'], old['samples'])
        self.assertEqual(new['snapshot'], old['snapshot'])
        self.assertGreater(new['cost']['fit'], 0)

    def test_exact_corner_on_unsorted_axes_and_nonblocking_sweep(self):
        p = dict(x=[1, 0, 2], y=[0, 1], formula='x-y', limit=1)
        first = study.evaluate(p, adaptive=options())
        self.assertEqual(first['counterexample']['point'], [2, 0])
        self.assertEqual(first['scheduling']['stats']['steps'], 3)
        self.assertEqual(first['scheduling']['stats']['sweep'], 0)
        partial = study.evaluate(p, adaptive=options('acceptance', steps=5))
        self.assertEqual(partial['status'], 'COUNTEREXAMPLE')
        self.assertEqual(partial['stop'], 'budget_exhausted')
        self.assertIsNone(partial['failure_count'])
        result = study.evaluate(dict(p, resume=partial['scheduling']['resume']),
                                adaptive=options('acceptance', steps=1))
        self.assertEqual(result['failure_count'], 1)
        self.assertEqual(result['unknown'], [])

    def test_changed_bindings_and_tampering_rejected(self):
        result = study.evaluate(self.grid, adaptive=options(steps=4))
        p = dict(self.grid, resume=result['scheduling']['resume'])
        for model, opt in ((dict(p, limit=5), options()), (dict(p, formula='x'), options()),
                           (p, options('compare')), (p, options(policy='shadow'))):
            with self.assertRaises(ValueError):
                study.evaluate(model, adaptive=opt)
        p['resume']['values'][0] = 100
        with self.assertRaises(ValueError):
            study.evaluate(p, adaptive=options())

    def test_input_contract(self):
        for option in (True, options(steps=False), options(steps=-1), options(steps=1.0),
                       dict(budget=3), options('any'), options(policy='anything')):
            with self.assertRaises(ValueError):
                study.evaluate(self.grid, adaptive=option)
        with self.assertRaises(ValueError):
            study.evaluate(dict(self.grid, formula='open("example")'), adaptive=options())

    def test_range_vs_enclosure(self):
        spec = dict(interval=[0, .441257], allowed=[0, .44])
        for params in (spec, dict(spec, kind='enclosure')):
            result = boundaries.propagate(params)
            self.assertEqual(result['status'], 'overlap')
            self.assertIsNone(result['counterexample'])
        required = boundaries.propagate(dict(spec, kind='operating_range'))
        self.assertEqual(required['counterexample']['side'], 'above')
        legacy = boundaries.propagate(dict(interval=[1, 2], allowed=[3, None]))
        self.assertEqual(legacy['counterexample']['side'], 'below')
