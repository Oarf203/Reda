"""Y-13 read-only scheduling for assembly, fill and return path checks."""
from copy import deepcopy
from importlib.util import find_spec
import json
import unittest
from unittest.mock import patch

from reda import caba
from reda.pcb import assembly

if find_spec('shapely'):
    from reda.pcb import copper, local_copper


def options(goal='feasible', policy='adaptive', **budget):
    return dict(goal=goal, policy=policy, budget=budget)


def pair(bind=True):
    p = assembly.example()
    p['obstacles'] = []
    if bind:
        for row in p['parts']:
            row.update(mpn='A', footprint='F', step_version='v1')
            row['model'] = dict(format='STEP', unit='mm', mpn='A', footprint='F',
                                version='v1', sha256='a'*64, origin=[0, 0, 0])
    return p


class AssemblySchedule(unittest.TestCase):
    def test_caba_dispatch_and_shadow_requests(self):
        data = dict(pair(), mode='assembly', adaptive=options(policy='shadow', external_calls=0))
        out = caba.evaluate(data)
        plan = out['scheduling']
        self.assertEqual(plan['stats']['solid_requests'], 0)
        self.assertEqual(plan['stats']['would_request'], 1)
        self.assertEqual(plan['stats']['step_limit'], assembly.MAX_PAIRS)
        self.assertEqual(plan['external_calls'], 0)
        self.assertEqual(out['status'], 'BLOCKED')

    def test_legacy_full_and_shadow(self):
        data = assembly.example()
        original = deepcopy(data)
        legacy = assembly.evaluate(data)
        self.assertNotIn('scheduling', legacy)
        self.assertEqual(legacy['status'], 'BLOCKED')
        for policy in ('shadow', 'full'):
            result = assembly.evaluate(data, adaptive=options('blocker', policy))
            plan = result.pop('scheduling')
            self.assertEqual(result, legacy)
            self.assertEqual((plan['policy'], plan['goal']), (policy, 'blocker'))
            self.assertEqual(plan['stats']['steps'], 5)
        self.assertEqual(data, original)

    def test_clear_envelopes_and_missing_models(self):
        p = pair(False)
        p['parts'][1]['origin'][0] = 6.8
        p.update(status='SCREENED', authorized=True, coverage={'ratio': 1})
        out = assembly.evaluate(p, adaptive=options('acceptance'))
        plan = out['scheduling']
        self.assertFalse(plan['solid_review'])
        self.assertEqual(plan['stats']['excluded'], 1)
        self.assertEqual(plan['model_gaps'], ['J1', 'U1'])
        self.assertEqual(out['status'], 'UNVERIFIED')
        self.assertFalse(out['authorized'])
        self.assertEqual(out['coverage']['real'], 0)

    def test_unresolved_pair_requires_real_models(self):
        for bound, state in ((False, 'needs_model'), (True, 'requested')):
            p = pair(bound)
            original = deepcopy(p)
            with patch('builtins.open', side_effect=AssertionError):
                out = assembly.evaluate(p, adaptive=options('compare'))
            plan = out['scheduling']
            self.assertEqual(plan['solid_review'], [
                dict(ref='J1', other='U1', code='TOLERANCE_INTERFERENCE', state=state)])
            self.assertEqual(plan['stats']['solid_requests'], int(bound))
            self.assertEqual(plan['stats']['solid_checks'], 0)
            self.assertEqual(plan['stats']['external_calls'], 0)
            self.assertEqual(out['status'], 'UNVERIFIED')
            self.assertEqual(p, original)
            json.dumps(out, allow_nan=False)

    def test_hard_risks_and_stale_models(self):
        p = pair()
        p['expected_snapshot'] = 'old'
        out = assembly.evaluate(p, adaptive=options())
        self.assertEqual(out['scheduling']['solid_review'][0]['state'], 'stale_snapshot')
        self.assertEqual(out['status'], 'BLOCKED')
        p.pop('expected_snapshot')
        p['parts'][0]['model']['version'] = 'old'
        out = assembly.evaluate(p, adaptive=options())
        self.assertEqual(out['scheduling']['stats']['solid_requests'], 0)
        self.assertEqual(out['status'], 'BLOCKED')
        self.assertIn('MODEL_BINDING_MISMATCH', [i['code'] for i in out['issues']])

    def test_step_and_solid_budgets(self):
        p = pair()
        p['solid_budget'] = 0
        for steps in (0, 1, 2):
            out = assembly.evaluate(p, adaptive=options(steps=steps))
            stats = out['scheduling']['stats']
            self.assertEqual((stats['steps'], stats['unexamined_pairs']), (steps, 2-steps))
            self.assertEqual(stats['solid_requests'], 0)
            self.assertEqual(out['status'], 'UNVERIFIED')
            if steps:
                self.assertEqual(out['scheduling']['solid_review'][0]['state'], 'deferred')
        p['pair_budget'] = 0
        self.assertEqual(assembly.evaluate(p, adaptive=options(steps=5001))['cost']['pairs'], 0)

    def test_invalid_data_and_schedule(self):
        out = assembly.evaluate({}, adaptive=options())
        self.assertEqual(out['status'], 'INVALID')
        self.assertTrue(out['scheduling']['reason'])
        for bad in (options(steps=False), options(steps=-1), options(steps=None),
                    options('other'), options(policy='skip'), {'budget': []}):
            with self.assertRaises(ValueError):
                assembly.evaluate(pair(), adaptive=bad)


def clean():
    data = copper.example()
    data['fills'][0]['holes'] = []
    return data


def cut():
    p = clean()
    p['holes'].append(dict(id='V', net='CLK', kind='via', center=[100, 60],
                           drill=12, diameter=26, finished=12, tolerance=.1, min_finished=10))
    return p


@unittest.skipUnless(find_spec('shapely'), 'requires requirements-pcb.txt')
class CopperSchedule(unittest.TestCase):
    def test_caba_project_keyword_and_readback_failure(self):
        project = object()
        params = dict(source='board.eprj3', snapshot='current')
        with patch.object(copper, 'native', side_effect=ValueError('stale snapshot')) as read:
            out = caba.evaluate(dict(params, mode='copper', adaptive=options()), project=project)
        read.assert_called_once_with(params, project)
        self.assertEqual(out['status'], 'BLOCKED')
        self.assertEqual(out['scheduling']['external_calls'], 0)
        fixed = dict(clean(), mode='copper', before=copper.example(), adaptive=options())
        out = caba.evaluate(fixed)
        self.assertTrue(out['scheduling']['native_repour_required'])
        self.assertEqual(out['status'], 'UNVERIFIED')

    def test_complete_native_cache_is_not_fresh_repour_evidence(self):
        params = dict(source='board.eprj3', snapshot='current')
        data = dict(clean(), **params, _pcb='board', _files={}, _sha='a'*64, _pours=1)
        data['outline'] = copper.area(data['outline'])
        with patch.object(copper, 'native', return_value=data), \
                patch.object(copper.hardware_ir, 'inventory', return_value={}):
            out = copper.evaluate(params, project='.', adaptive=options())
        self.assertTrue(out['scheduling']['native_repour_required'])
        self.assertEqual(out['scheduling']['evidence']['native_repour'], 'UNVERIFIED')
        self.assertEqual(out['status'], 'UNVERIFIED')

    def test_missing_fill_beyond_visible_window(self):
        p = clean()
        p['fills'] = []
        # All of the first displayed issues should come from other objects.
        p['pads'] = [dict(id=f'P{i}', layer=1, rect=[i*2, 1, i*2+1, 2]) for i in range(251)]
        p['outline'] = [0, 0, 600, 100]
        out = copper.evaluate(p, adaptive=options())
        self.assertTrue(out['truncated'])
        self.assertNotIn('missing_fill', [f['code'] for f in out['unknown']])
        self.assertTrue(out['scheduling']['native_repour_required'])
        self.assertNotEqual(out['status'], 'PASS')

    def test_budget_interruption_preserves_a_known_failure(self):
        p = clean()
        p['holes'][0].update(finished=6)
        out = copper.evaluate(p, adaptive=options(steps=1))
        self.assertEqual(out['status'], 'FAIL')
        self.assertIn('finished_undersize', [f['code'] for f in out['findings']])
        self.assertIn('step_budget', [f['code'] for f in out['unknown']])
        self.assertIn('current.returns', out['scheduling']['deferred'])

    def test_legacy_shadow_and_full_keep_verdict(self):
        p = dict(clean(), before=copper.example())
        original = deepcopy(p)
        legacy = copper.evaluate(p)
        self.assertEqual(legacy['status'], 'PASS')
        self.assertNotIn('scheduling', legacy)
        for policy in ('full', 'shadow'):
            out = copper.evaluate(p, project=None, adaptive=options(policy=policy))
            plan = out.pop('scheduling')
            self.assertEqual(out, legacy)
            self.assertTrue(plan['native_repour_required'])
            self.assertEqual(plan['stats']['native_repours'], 0)
        self.assertEqual(p, original)

    def test_changed_geometry_never_passes_on_old_evidence(self):
        for key in ('fills', 'traces', 'pads'):
            p = clean()
            before = deepcopy(p)
            if key == 'fills':
                before = copper.example()
            elif key == 'traces':
                before[key][0]['width'] = 3
            else:
                before[key].pop()
                before['connections'].pop('J2.1')
            p.update(before=before, copper_changed=False)
            out = copper.evaluate(p, adaptive=options())
            plan = out['scheduling']
            self.assertEqual(out['recheck'], 'full')
            self.assertEqual(out['status'], 'UNVERIFIED')
            self.assertTrue(plan['copper_changed'])
            self.assertIn('native_repour_required', [i['code'] for i in out['unknown']])
            self.assertTrue({'native_repour', 'native_readback', 'native_drc',
                             'full_recheck'} <= set(plan['required']))
            self.assertFalse(out['authorized'])
        unchanged = copper.evaluate(dict(clean(), before=clean()), adaptive=options())
        self.assertFalse(unchanged['scheduling']['native_repour_required'])
        explicit = copper.evaluate(dict(clean(), copper_changed=True), adaptive=options())
        self.assertTrue(explicit['scheduling']['native_repour_required'])

    def test_geometry_scope_and_independent_risks(self):
        out = copper.evaluate(clean(), adaptive=options('acceptance'))
        plan = out['scheduling']
        self.assertEqual(plan['geometry_status'], 'PASS')
        self.assertEqual(out['status'], 'UNVERIFIED')
        for check in ('return_path', 'thermal', 'insulation', 'native_drc'):
            self.assertIn(check, plan['required'])
            self.assertEqual(plan['evidence'][check], 'UNVERIFIED')
        p = copper.example()
        p['connections']['J1.1'] = dict(mode='thermal', gap=5, min_width=2, min_spokes=4)
        p['isolation'] = [[10, 20, 12, 22]]
        out = copper.evaluate(p, adaptive=options('blocker'))
        self.assertEqual(out['status'], 'FAIL')
        self.assertTrue({'split_reference', 'thermal_spokes', 'isolation_crossing'}
                        <= {f['code'] for f in out['findings']})
        self.assertTrue({'return_path', 'thermal', 'insulation'} <= set(out['scheduling']['required']))

    def test_missing_fill_and_untrusted_receipts(self):
        out = copper.evaluate(dict(clean(), fills=[]), adaptive=options())
        self.assertEqual(out['status'], 'UNVERIFIED')
        self.assertTrue(out['scheduling']['native_repour_required'])
        bad = copper.evaluate(dict(clean(), native_repour='PASS'), adaptive=options())
        self.assertEqual(bad['status'], 'BLOCKED')
        self.assertFalse(bad['authorized'])
        self.assertTrue(bad['scheduling']['reason'])

    def test_steps_shared_between_versions(self):
        p = dict(clean(), before=clean())
        one = copper.evaluate(clean())['spent']
        for steps in (0, 1, one, 2*one-1, 2*one):
            out = copper.evaluate(p, adaptive=options(steps=steps))
            plan = out['scheduling']
            self.assertLessEqual(plan['stats']['steps'], steps)
            self.assertEqual(plan['stats']['steps'], out['spent'] + out['before']['spent'])
            if steps < 2*one:
                self.assertEqual(out['status'], 'UNVERIFIED')
                self.assertEqual(out['recheck'], 'incomplete')
                self.assertTrue(plan['deferred'])
            else:
                self.assertEqual(out['recheck'], 'full')
                self.assertFalse(plan['deferred'])

    def test_only_drill_suspects_trigger_local_geometry(self):
        p = cut()
        original = deepcopy(p)
        from reda.pcb import copper_graph
        with patch.object(copper_graph, '_from_review', side_effect=AssertionError):
            self.assertNotIn('local_review', copper.evaluate(clean(), adaptive=options()))
            out = copper.evaluate(p, adaptive=options(policy='shadow'))
            self.assertEqual(out['scheduling']['stats']['local_candidates'], 1)
        out = copper.evaluate(p, adaptive=options())
        self.assertEqual(out['status'], 'FAIL')
        self.assertEqual(out['local_review']['status'], 'UNVERIFIED')
        self.assertEqual(out['local_review']['cases'][0]['hole'], 'V')
        self.assertEqual(out['local_review'], local_copper.assist(p, copper.evaluate(p)))
        self.assertGreater(out['scheduling']['stats']['steps'], out['spent'])
        limited = copper.evaluate(p, adaptive=options(steps=out['spent']))
        self.assertEqual(limited['status'], 'FAIL')
        self.assertIn('local_copper', limited['scheduling']['deferred'])
        self.assertEqual(limited['local_review']['gaps'], ['step_budget'])
        self.assertEqual(p, original)
        json.dumps(out, allow_nan=False)
