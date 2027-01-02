"""Reproduce stale manual compositions and bounded power distribution offline."""
import itertools
import json
import random
import unittest
from unittest.mock import patch

from reda.core import security
from reda.core.contracts import ExecutionContext
from reda.core.jsonio import load_json, store
from reda.engine.dashboard import dashboard
from reda.hardware_ir import matching
from reda.model import dispatch, stage_tools
from reda.references import sources
from tests.eda import test_synthesis as fixture


def port(direction, ma):
    return dict(direction=direction, type='power', voltage=[3.3, 3.3], ma=ma)


def bank(capacities, loads):
    parts = {f'P{i}': dict(ports={'OUT': port('out', ma)}) for i, ma in enumerate(capacities)}
    parts.update({f'L{i}': dict(ports={'IN': port('in', ma)}) for i, ma in enumerate(loads)})
    return parts


class Distribution(unittest.TestCase):
    def test_first_attempt_with_ten_loads(self):
        options = matching.wiring(bank([100, 100], [20] * 10), {})
        first = next(options)
        self.assertEqual(sum(src == 'P0.OUT' for src, _ in first), 5)
        self.assertEqual(len(list(options)) + 1, 252)

    def test_feasible_wirings_against_exhaustive_oracle(self):
        randomizer = random.Random(1160)
        for _ in range(200):
            sizes = [randomizer.randint(1, 9) for _ in range(randomizer.randint(1, 3))]
            loads = [randomizer.randint(1, 5) for _ in range(randomizer.randint(1, 6))]
            valid = {seq for seq in itertools.product(range(len(sizes)), repeat=len(loads))
                     if all(sum(x for x, owner in zip(loads, seq) if owner == i) <= cap
                            for i, cap in enumerate(sizes))}
            choices = list(matching.wiring(bank(sizes, loads), {}))
            if not valid:
                self.assertEqual(len(choices), 1)  # one failing witness for diagnostics
                continue
            actual = {tuple(int(src[1]) for src, _ in sorted(links, key=lambda p: p[1])) for links in choices}
            self.assertEqual(actual, valid, (sizes, loads))

    def test_fixed_wiring_keeps_bad_connection_visible(self):
        parts = bank([1, 100], [20, 20])
        links, = matching.wiring(parts, {'L0.IN': 'P0.OUT'})
        self.assertIn(['P0.OUT', 'L0.IN'], links)
        self.assertEqual(next(matching.wiring(parts, {})),
                         [['P1.OUT', 'L0.IN'], ['P1.OUT', 'L1.IN']])

    def test_decimal_currents_and_bounded_search(self):
        parts = bank([0.3], [0.1, 0.2])
        self.assertEqual(len(next(matching.wiring(parts,{}))),2)
        with patch.object(matching,'MAX_STEPS',1), self.assertRaises(matching.SearchLimited):
            next(matching.wiring(parts,{}))


class Composition(unittest.TestCase):
    setUp = fixture.Synthesis.setUp
    register = fixture.Synthesis.register
    call = fixture.Synthesis.call

    def test_changed_enet_never_passes_manual_or_automatic(self):
        slots = dict(P=[self.good], S=[self.load])
        args = dict(instances=dict(P=self.good, S=self.load),
                    connections=[['P.OUT', 'S.VIN'], ['P.GND', 'S.GND']])
        self.assertEqual(self.call('compose_modules', **args)['status'], 'PASS')
        path = self.p/'engineering/supplyB/board.enet.json'
        path.write_bytes(path.read_bytes() + b'\n')
        for operation, params in [('compose_modules', args), ('match_modules', dict(slots=slots)),
                                  ('synthesis_plan', dict(slots=slots))]:
            with self.subTest(operation):
                result = self.call(operation, **params)
                self.assertEqual(result['status'], 'BLOCKED')
                self.assertNotIn('design', result)
                self.assertIsNone(result.get('candidate'))

    def preview(self, query='supplyA,sensor'):
        return stage_tools.execute(self.p, 'P1', 'module_preview', dict(query=query))

    def lookup(self, **changes):
        args = dict(query='supplyA', kind='module', module_query='supplyA,sensor',
                    external='github', public_query='public regulator')
        args.update(changes)
        return stage_tools.execute(self.p, 'P1', 'engineering_search', args)

    def test_insufficient_current_explicit_public_search_only(self):
        preview = self.preview()
        self.assertEqual(preview['status'], 'FAIL')
        gap = next(g for g in preview['gaps'] if g['code'] == 'capacity' and g['port'] == 'OUT')
        self.assertEqual((gap['slot'], gap['load_ma'], gap['capacity_ma']), ('M1', 20, 5))
        with patch.object(sources, 'github', return_value=[]) as remote:
            local = stage_tools.execute(self.p, 'P1', 'engineering_search', gap['search'])
            self.assertEqual(local['reason'], 'module_gap')
            self.assertFalse(local['external_attempted'])
            with self.assertRaises(security.ApprovalRequired) as pending:
                self.lookup()
            remote.assert_not_called()
            self.assertNotIn('supplyA', str(pending.exception))
            dashboard('security_decide', 'demo', 'P1',
                      json.dumps(dict(id=pending.exception.approval_id, choice='once')))
            result = self.lookup()
            self.assertEqual(result['reason'], 'module_gap')
            self.assertTrue(result['external_attempted'])
            self.assertEqual(remote.call_args.args[0], 'public regulator')
            self.assertEqual(remote.call_count, 1)

    def test_good_unrelated_and_stale_sources_do_not_trigger_cloud(self):
        with patch.object(sources, 'github', side_effect=AssertionError('unwanted request')):
            good = self.lookup(query='supply', module_query='supply,sensor')
            self.assertEqual(good['external_status'], 'not_needed')
            self.assertEqual(self.preview('supply,sensor')['gaps'], [])
            unrelated = self.lookup(query='sensor')
            self.assertFalse(unrelated['external_attempted'])
            with self.assertRaises(ValueError):
                self.lookup(query='unrelated')
            (self.p/'engineering/supplyA/board.enet.json').write_bytes(b'{}')
            self.assertEqual(self.lookup()['external_status'], 'local_incomplete')
            self.assertFalse(self.lookup(module_query='supplyA,sensor')['external_attempted'])

    def test_turn_dispatch_respects_plugin_scope_and_background_limits(self):
        params = dict(query='supplyA', kind='module', module_query='supplyA,sensor')
        def invoke(stage, tools, readonly=False, **options):
            return dispatch.execute(ExecutionContext(self.p,stage,readonly,None),'engineering_search',
                     dict(params,**options),'full',allowed=tools,spec={},snapshot=None,pages=None,
                     directory=None,wake=None,budget=None,context={})
        tools = ['engineering_search','module_preview']
        with patch('reda.references.hub.execute',side_effect=AssertionError('blocked before lookup')):
            self.assertEqual(invoke('P1',tools[:1])['code'],'access_denied')
            self.assertEqual(invoke('P1',tools,True,external='auto',public_query='regulator')['code'],'access_denied')
            store(self.p/'.pipeline/extensions.json',dict(P1=dict(disabled=['module_preview'],skills=[])))
            self.assertEqual(invoke('P1',tools)['code'],'access_denied')
            with self.assertRaises(security.AccessDenied):
                self.lookup()

    def test_search_bounds_do_not_prove_a_module_is_missing(self):
        with patch.object(matching,'MAX_STEPS',0),patch.object(sources,'github') as remote:
            plan = self.preview('supplyB,sensor')
            self.assertTrue(plan['search_limited'])
            self.assertFalse(plan['gaps'])
            result = self.lookup(query='supplyB',module_query='supplyB,sensor')
            self.assertEqual(result['external_status'],'local_incomplete')
            remote.assert_not_called()

    def test_missing_plus_stale_is_not_a_confirmed_search_gap(self):
        args = dict(query='converter',module_query='converter,sensor')
        self.assertIn('search',self.preview(args['module_query'])['gaps'][0])
        (self.p/'engineering/sensor/board.enet.json').write_bytes(b'{}')
        with patch.object(sources,'github') as remote:
            item = self.preview(args['module_query'])
            self.assertEqual(item['missing'],['M1'])
            self.assertTrue(item['incomplete'])
            self.assertNotIn('search',item['gaps'][0])
            self.assertEqual(self.lookup(**args)['external_status'],'local_incomplete')
            remote.assert_not_called()

    def test_missing_output_type_points_to_one_unambiguous_producer(self):
        path = self.p/'checks/supplyB.json'
        evidence = load_json(path)
        evidence['ports']['OUT']['type'] = 'trigger'
        store(path,evidence)
        from reda.hardware_ir import modules
        self.call('save_module',name='wrong-output',source='engineering/supplyB/board.enet.json',
                  snapshot=evidence['snapshot'],refs=['J1'],license='owned',ports=evidence['ports'],
                  records=modules.report_records(self.p,['checks/supplyB.json']))
        result = self.preview('wrong-output,sensor')
        gap, = [r for r in result['gaps'] if r['code']=='missing_output']
        self.assertEqual((gap['slot'],gap['required'],gap['target']),('M1','power','M2.VIN'))
        self.assertEqual(gap['search']['query'],'wrong-output')
        # Neither consumer has any outputs. Do not blame the receiving part.
        result = self.preview('sensor,sensor')
        self.assertFalse(any(g.get('search') for g in result['gaps']))
