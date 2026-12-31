"""Exercise the receipt boundary with real T evaluators and temporary projects."""
from importlib.util import find_spec
import json
import unittest

from reda import caba
from reda.caba import decision, study
from reda.caba.receipts import assess, evidence, study_claim
from reda.core.digest import fingerprint
from reda.hardware_ir import selection
from reda.pcb import assembly
from reda.verification.candidate_contracts import build


def contract(kind, **params):
    return build(dict(claim_ids=['grid'], actions=[dict(type=kind, params=params)],
                      suggested_checks=['PASS'], required=[], access='read', outcome='supported'))


class Contracts(unittest.TestCase):
    def test_independent_and_closed(self):
        kinds = ('ask_requirement derive_constraints search_reference select_topology '
                 'inspect_part_fit plan_schematic choose_process place_near plan_route '
                 'inspect_local_copper check_assembly run_study repair_claim combine_candidates').split()
        for kind in kinds:
            with self.subTest(kind=kind):
                c = contract(kind)
                self.assertTrue(c['version'] and c['required'])
                self.assertNotIn('PASS', c['required'])
                self.assertEqual(assess(kind, dict(status='PASS', authorized=False), c)['outcome'],
                                 'unknown')
                c['required'].clear()
                self.assertTrue(contract(kind)['required'])
        with self.assertRaises(ValueError):
            contract('pcb_apply')
        with self.assertRaises(ValueError):
            build(dict(actions=[dict(type='place_near'), dict(type='run_study')]))

    def test_wrong_tool_and_contract(self):
        raw = caba.evaluate(dict(study.example(), mode='study'))
        c = contract('run_study')
        for bad in (dict(c, required=[]), dict(c, version='older'), contract('inspect_part_fit')):
            self.assertEqual(assess('run_study', raw, bad)['outcome'], 'unknown')
        for result in (None, {}, dict(raw, mode='parts'), dict(raw, authorized=True),
                       dict(raw, status='TIMEOUT'), dict(raw, error='timeout')):
            self.assertEqual(assess('run_study', result, c)['outcome'], 'unknown')
        for kind in ('repair_claim', 'ask_requirement', 'combine_candidates'):
            self.assertEqual(assess(kind, raw, contract(kind))['outcome'], 'unknown')


class Study(unittest.TestCase):
    def check(self, params, expected):
        claim = study_claim(params)
        raw = caba.evaluate(dict(params, mode='study'))
        snapshot = fingerprint(params)
        self.assertEqual(raw['snapshot'], snapshot)
        a = assess('run_study', raw, contract('run_study'))
        self.assertEqual(a['outcome'], expected, a)
        ctx = dict(model='t17')
        item = evidence(claim, snapshot, ctx, json.loads(json.dumps(a)), 'receipt-1')
        self.assertEqual(item is None, expected == 'unknown')
        result = decision.evaluate(dict(claims=[claim], snapshot=snapshot, context=ctx,
                                        evidence=[item] if item else []))
        self.assertEqual(result['cards']['grid']['verdict'], expected)
        return raw, claim, a

    def test_grid_limits_and_budget(self):
        p = study.example()
        raw, claim, a = self.check(p, 'refuted')
        self.assertIn(a['counterexample']['point'], raw['failures'])
        self.assertGreater(a['counterexample']['value'], p['limit'])
        self.check(dict(p, limit=1), 'supported')
        self.check(dict(p, budget=1), 'unknown')
        _, _, partial = self.check(dict(p, budget=1, limit=0), 'refuted')
        self.assertIn('grid_coverage', partial['missing'])
        p['x'].clear()
        self.assertTrue(claim['condition']['x'])

    def test_exact_predicate_binding(self):
        raw, claim, a = self.check(study.example(), 'refuted')
        snap = raw['snapshot']
        p = claim['condition']
        for change in (dict(target='U2'), dict(criterion='供电安全'), dict(id='other'),
                       dict(assumptions=['physical']), dict(unit='V'), dict(scopes=['measurement']),
                       dict(condition=dict(p, formula='x+y')), dict(condition=dict(p, limit=4)),
                       dict(condition=dict(p, x=[10, 20])), dict(condition='指定公式和网格')):
            self.assertIsNone(evidence(dict(claim, **change), snap, None, a, 'receipt'))
        self.assertIsNone(evidence(claim, 'other', None, a, 'receipt'))
        self.assertIsNone(evidence(claim, snap, None, a, '  '))
        self.assertIsNone(evidence(claim, snap, None, dict(outcome='supported'), 'receipt'))
        self.assertIsNone(evidence(claim, snap, None, dict(a, outcome='supported'), 'receipt'))

    def test_malformed_and_predicted_points(self):
        p = dict(study.example(), limit=1)
        raw = study.evaluate(p)
        for bad in (dict(raw, samples=[]), dict(raw, samples=raw['samples'][:-1]),
                    dict(raw, samples=raw['samples'][:-1]+raw['samples'][:1]),
                    dict(raw, status='COUNTEREXAMPLE', failures=[[0, 0]]),
                    dict(raw, cost=dict(raw['cost'], exact=0, predictions=49))):
            self.assertEqual(assess('run_study', bad, contract('run_study'))['outcome'], 'unknown')


class PartsAndAssembly(unittest.TestCase):
    def test_project_manual_and_actual_rails(self):
        # Reuse the T project's readback fixture, including its PDF extractor double.
        from tests.analysis import test_t_parts
        t = test_t_parts.ProjectSelection()
        self.addCleanup(t.doCleanups)
        t.setUp()
        raw = caba.evaluate(dict(t.data, mode='parts'), project=t.root)
        c = contract('inspect_part_fit', ref='U1', choice='U')
        a = assess('inspect_part_fit', raw, c)
        self.assertEqual(a['outcome'], 'supported', a)
        claim = dict(id='grid', target='U1', criterion='part_supply_within_recommended',
                     unit='V', condition=dict(identity=t.card['identity'], actual_v=[5, 5],
                                              as_of=t.data['as_of']))
        snap = raw['snapshot']
        self.assertEqual(evidence(claim, snap, None, a, 'receipt')['direction'], 'support')
        for change in (dict(target='U2'), dict(unit='mV'), dict(criterion='封装相符'),
                       dict(condition=dict(claim['condition'], actual_v=[4, 5])),
                       dict(condition=dict(claim['condition'], identity={'mpn': 'EX100'}))):
            self.assertIsNone(evidence(dict(claim, **change), snap, None, a, 'receipt'))
        self.assertIsNone(evidence(claim, 'other', None, a, 'receipt'))
        t.records[-1]['name'] = 'Supply voltage EX100QDRG4'
        other = selection.evaluate(t.data, project=t.root)
        self.assertEqual(assess('inspect_part_fit', other, c)['outcome'], 'unknown')

    def test_declared_screen_and_operating_range_are_not_project_evidence(self):
        data = selection.example()
        c = contract('inspect_part_fit', ref='U1')
        raw = selection.evaluate(data)
        self.assertEqual(raw['status'], 'PASS')
        a = assess('inspect_part_fit', raw, c)
        self.assertIn('project_binding', a['missing'])
        self.assertIn('supply', a['missing'])
        data['bom'][0]['conditions']['supply_v'][1] = 9
        a = assess('inspect_part_fit', selection.evaluate(data), c)
        self.assertEqual(a['outcome'], 'unknown')
        self.assertIn('operating_range', str(a['parts'][0]['issues']))

    def test_envelopes_and_stale_model(self):
        p = assembly.example()
        c = contract('check_assembly')
        a = assess('check_assembly', assembly.evaluate(p), c)
        self.assertEqual(a['outcome'], 'unknown')
        self.assertIn('model_coverage', a['missing'])
        self.assertIn('INSERTION_BLOCKED', str(a['issues']))
        p['expected_snapshot'] = 'other'
        self.assertEqual(assess('check_assembly', assembly.evaluate(p), c)['outcome'], 'unknown')


@unittest.skipUnless(find_spec('shapely'), 'requires requirements-pcb.txt')
class Copper(unittest.TestCase):
    def setUp(self):
        from reda.pcb import copper
        self.data = copper.example()
        self.data['fills'][0]['holes'] = []

    def check(self, net='GND'):
        r = caba.evaluate(dict(self.data, mode='copper'))
        return assess('inspect_local_copper', r, contract('inspect_local_copper', net=net))

    def test_known_open_and_fragment_are_distinct(self):
        self.assertEqual(self.check()['outcome'], 'supported')
        self.data['slots'] = [[95, 0, 105, 100]]
        a = self.check()
        self.assertEqual(a['outcome'], 'refuted', a)
        self.assertEqual(a['disconnected'][0]['net'], 'GND')
        self.assertEqual(a['fragments'][0]['code'], 'trace_cut')
        self.assertEqual(self.check('CLK')['outcome'], 'unknown')
        self.data['fills'] = []
        a = self.check()
        self.assertEqual(a['outcome'], 'unknown')
        self.assertIn('missing_fill', str(a['gaps']))

    def test_same_net_via_cannot_decide_open(self):
        self.data['holes'].append(dict(id='V1', kind='via', net='CLK', center=[100, 60],
                                      drill=12, diameter=26, finished=11, tolerance=.2, min_finished=9))
        for code, points in [('trace_cut', [[25, 60], [175, 60]]),
                             ('empty_copper', [[100, 60], [101, 60]])]:
            self.data['traces'][0]['points'] = points
            a = self.check('CLK')
            self.assertEqual(a['outcome'], 'unknown', a)
            self.assertEqual(a['fragments'][0]['code'], code)
            self.assertEqual(a['fragments'][0]['other'], 'V1')
            self.assertIn('annular_ring', a['missing'])
            self.assertIn('interlayer_connectivity', a['missing'])


@unittest.skipUnless(find_spec('shapely'), 'requires requirements-pcb.txt')
class Copies(unittest.TestCase):
    def setUp(self):
        from tests.pcb import test_pcb
        self.t = test_pcb.PCB()
        self.addCleanup(self.t.doCleanups)
        self.t.setUp()

    def apply_copy(self, kind, c, options):
        t = self.t
        before = t.pcb.read_bytes()
        plan = t.call(options=options)
        self.assertEqual(assess(kind, plan, c)['outcome'], 'unknown')
        saved = t.call('pcb_apply', options=options, plan_id=plan['id'])
        self.assertIn('compare', assess(kind, saved, c)['missing'])
        saved['compare'] = t.call('pcb_compare', options=options,
                                  other={k: saved[k] for k in t.base})
        self.assertEqual(before, t.pcb.read_bytes())
        a = assess(kind, saved, c)
        self.assertEqual(a['outcome'], 'unknown', a)
        self.assertEqual(a['missing'], ['native_drc'], a)
        return saved

    def test_spacing_id_and_real_source(self):
        c = contract('place_near', reference='J1', target='R1', constraint_ref='spacing')
        rule = dict(kind='bypass', refs=['J1', 'R1'], source='设计复核表', max_mil=65)
        opts = dict(strategy=dict(roles={'J1': 'connector'}), movable=['R1'], iterations=1,
                    budget=400, electrical=[rule])
        saved = self.apply_copy('place_near', c, opts)
        row = saved['quality']['electrical'][0]
        for rows in ([row, row], [dict(row, source=' ')], [dict(row, refs=['J2', 'R1'])]):
            bad = dict(saved, quality=dict(saved['quality'], electrical=rows))
            self.assertIn('distance', assess('place_near', bad, c)['missing'])
        for rule_id, key in [('设计复核表', 'passed'), ('unrelated', 'missing')]:
            other = contract('place_near', reference='J1', target='R1', constraint_ref=rule_id)
            self.assertIn('distance', assess('place_near', saved, other)[key])
        saved['compare']['changes']['components']['moved'].append(dict(ref='J1'))
        self.assertIn('locked_unchanged', assess('place_near', saved, c)['failures'])

    def test_route_requires_scoped_diff_and_fresh_drc(self):
        c = contract('plan_route', net='SIG')
        saved = self.apply_copy('plan_route', c, {})
        self.assertIn('native_drc', assess('plan_route', dict(saved, native_drc='PASS'), c)['missing'])
        self.assertIn('route_scope', assess('plan_route', saved, contract('plan_route', net='OTHER'))['failures'])
        inputs = saved['compare']['inputs']
        before = inputs[saved['board_file']]
        inputs[saved['board_file']] = '0'*64
        self.assertIn('compare', assess('plan_route', saved, c)['missing'])
        inputs[saved['board_file']] = before
        saved['compare']['comparable'] = False
        self.assertIn('compare', assess('plan_route', saved, c)['missing'])
        saved['quality']['failures'] = ['short']
        self.assertEqual(assess('plan_route', saved, c)['outcome'], 'refuted')

    def test_cached_fill_is_not_native_evidence(self):
        from reda.pcb import copper
        paths = [[1, 1, 9, 1, 9, 20, 1, 20, 1, 1], [31, 1, 39, 1, 39, 20, 31, 20, 31, 1]]
        pour = ('POUR', dict(key='z', netName='SIG', layerId=1,
                             path=[[10, 10, 390, 10, 390, 200, 10, 200, 10, 10]]))
        fill = ('POURED', dict(key=json.dumps(['POURED', 'z']),
                               pourFill=[dict(fill=True, path=[p]) for p in paths]))
        self.t.setup_board(self.t.parts, [pour, fill])
        p = dict(self.t.base, domains={'SIG': 'logic'}, rules=copper.example()['rules'],
                 connections={'J1.1:a': dict(mode='direct'), 'R1.1:a': dict(mode='direct')})
        r = caba.evaluate(dict(p, mode='copper'), project=self.t.project)
        self.assertIn('open', [i['code'] for i in r['findings']])
        a = assess('inspect_local_copper', r, contract('inspect_local_copper', net='SIG'))
        self.assertIn('native_unverified', str(a['gaps']))
        self.assertEqual(a['outcome'], 'unknown')


if __name__ == '__main__':
    unittest.main()
