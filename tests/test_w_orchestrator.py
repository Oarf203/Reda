"""Preview boundary tests with only trusted, in-memory plugin doubles."""
from copy import deepcopy
import json
from threading import Barrier, Event, Lock
from time import monotonic
import unittest
from unittest.mock import patch

from reda.caba import decision
from reda.generation import catalog, orchestrator


def goal(kind='run_study', claims=('pitch',), **params):
    return dict(kind=kind, claim_ids=list(claims), params=params)


def request(*goals, **limits):
    report = decision.evaluate(decision.example())
    return dict(snapshot=report['snapshot'], context_digest='context-A', cards=report['cards'],
                goals=list(goals), available=['study', 'board'], limits=limits, llm=[])


def candidate(g):
    return dict(plugin=g['kind'], intent='verify', claim_ids=g['claim_ids'],
                actions=[dict(type=g['kind'], params=g['params'])], cost=dict(compute=1),
                risk='low', assumptions=[], expected_effects=['narrow_scope'],
                constraints_ref=[], suggested_checks=['check_inputs'],
                rollback_policy='retain_baseline', hypothesis='复核输入工况', confidence=.4,
                provenance=dict(version='1', via_llm=g.get('via_llm', False)))


def echo(kind, req, goals):
    return [candidate(g) for g in goals]


def run(req, plugin=echo):
    return orchestrator.generate(req, plugin_generate=plugin)


class Boundary(unittest.TestCase):
    def test_action_catalog_and_no_implicit_permission(self):
        self.assertIsInstance(catalog.KINDS, tuple)
        self.assertEqual(len(set(catalog.KINDS)), 14)
        goals = [goal(k, target='R1', reference='J1', constraint_ref='fixture-65')
                 if k == 'place_near' else goal(k) for k in catalog.KINDS]
        report = run(request(*goals, top=14))
        self.assertEqual(report['rejected'], [])
        self.assertEqual([p['actions'][0]['type'] for p in report['proposals']], list(catalog.KINDS))
        self.assertEqual(len({p['id'] for p in report['proposals']}), 14)
        self.assertEqual(json.loads(json.dumps(report)), report)
        for item in report['proposals']:
            self.assertFalse({'access', 'authorized', 'verdict', 'evidence'} & item.keys())

    def test_envelope_and_limits_fail_before_dispatch(self):
        for change in (dict(authorized=True), dict(plugin='other'), dict(inputs={}),
                       dict(snapshot=''), dict(context_digest=None), dict(cards=[]),
                       dict(goals={}), dict(llm='yes'), dict(available=['../parts']),
                       dict(limits=dict(parallel=True)), dict(limits=dict(k=0)),
                       dict(limits=dict(timeout_ms=-1)), dict(limits=dict(top=10**8)),
                       dict(limits=dict(cost=1)), dict(limits=dict(top=2.0))):
            with self.subTest(change=change), self.assertRaises(ValueError):
                run(dict(request(goal()), **change))

    def test_invalid_goals_never_dispatched(self):
        placement = goal('place_near', target='R1', reference='J1', constraint_ref='fixture')
        bad = [goal('pcb_apply'), goal(claims=()), goal(claims=('missing',)),
               goal(claims=('ref', 'ref')), goal('place_near', target='R1', reference='J1'),
               goal('place_near', **placement['params'], x=0), goal(target='R1'),
               goal(net=12), goal(choice='a' * 129), goal(ref='C:\\tmp\\b'),
               goal(ref='../data'), goal(net='net;exit'), goal(choice='a..b'),
               dict(goal(), via_llm=True), dict(goal(), access='copy')]
        seen = []

        def record(kind, req, goals):
            seen.extend(goals)
            return echo(kind, req, goals)

        result = run(request(*bad, placement), record)
        self.assertEqual(seen, [placement])
        self.assertEqual(len(result['rejected']), len(bad))
        self.assertEqual(len(result['proposals']), 1)

    def test_llm_can_only_select_whole_approved_goals(self):
        a = goal('inspect_part_fit', ('ref', 'pitch'), ref='U2', choice='A')
        b = goal(net='+3V3')
        req = request(a, b)
        req['llm'] = [dict(a, claim_ids=['pitch', 'ref']), a,
                      dict(a, params=dict(ref='U1', choice='A')), dict(a, claim_ids=['pitch']),
                      dict(a, params=dict(ref='U2')), goal('plan_route'), goal(net='../bad'),
                      dict(b, authorized=True)]
        before = deepcopy(req)
        result = run(req)
        self.assertEqual(req, before)
        self.assertEqual([p['provenance']['via_llm'] for p in result['proposals']], [True, False])
        self.assertEqual(len(result['rejected']), 6)
        self.assertTrue(all(row['source'] == 'llm' for row in result['rejected']))
        self.assertFalse(run(dict(req, goals=[]))['proposals'])

    def test_malformed_rows_and_forged_fields_rejected_independently(self):
        g = goal(ref='R1')
        valid = candidate(g)
        bad = [dict(valid, **{key: True}) for key in
               ('id', 'authorized', 'access', 'verdict', 'evidence', 'PASS', 'required_checks')]
        bad += [None, dict(valid, risk='safe'), dict(valid, intent='execute'),
                dict(valid, claim_ids=['fit']), dict(valid, actions=[]),
                dict(valid, actions=valid['actions'] * 2),
                dict(valid, actions=[dict(type='run_study', params={'x': 1})]),
                dict(valid, actions=[dict(type='run_study', params=dict(ref='R2'))]),
                dict(valid, actions=[dict(type='pcb_apply', params={})]),
                dict(valid, actions=[dict(valid['actions'][0], access='read')]),
                dict(valid, suggested_checks=[dict(verdict='PASS')]),
                dict(valid, hypothesis='PASS'), dict(valid, expected_effects=['approved']),
                dict(valid, constraints_ref=['../design']),
                dict(valid, provenance=dict(via_llm=True)),
                dict(valid, provenance=dict(authorized=True)),
                dict(valid, provenance=dict(source=dict(status='PASS'))),
                dict(valid, confidence=float('nan')), dict(valid, confidence=True),
                dict(valid, confidence=1.1), dict(valid, cost={}),
                dict(valid, cost=dict(compute=0)), dict(valid, cost=dict(compute=True)),
                dict(valid, cost=dict(compute=1, money=float('inf'))),
                dict(valid, cost=dict(compute=1, override=0))]
        result = run(request(g), lambda *_: bad + [valid])
        self.assertEqual(len(result['rejected']), len(bad))
        self.assertEqual(len(result['proposals']), 1)
        self.assertNotIn('id', valid)
        valid['actions'][0]['params']['ref'] = 'R9'
        self.assertEqual(result['proposals'][0]['actions'][0]['params']['ref'], 'R1')

    def test_dispatcher_only_uses_fixed_package(self):
        with patch('reda.generation.registry.builtin', side_effect=echo) as builtin:
            report = orchestrator.generate(request(goal(), goal('os.system')))
        self.assertEqual(builtin.call_count, 1)
        self.assertEqual(builtin.call_args.args[0], 'run_study')
        self.assertEqual(len(report['proposals']), 1)


class Scheduling(unittest.TestCase):
    def test_duplicate_goals_logged_before_dispatch(self):
        first = goal(claims=('ref', 'pitch'), net='VCC', ref='U1')
        repeat = goal(claims=('pitch', 'ref'), ref='U1', net='VCC')
        result = run(request(first, repeat))
        self.assertEqual(result['stats']['generated'], 1)
        self.assertEqual(result['stats']['duplicates'], 1)
        self.assertEqual(result['rejected'], [
            dict(source='goals', kind='run_study', index=1, reason='duplicate_goal')])

    def test_fingerprint_context_dedup_and_multi_claim_coverage(self):
        req = request(goal(net='VCC', ref='R1'), goal(claims=('ref',), ref='R1', net='VCC'), k=1)

        def duplicate(kind, req, goals):
            first, second = echo(kind, req, goals)
            return [first, dict(first, confidence=.99, cost=dict(compute=3)),
                    dict(second, risk='high', suggested_checks=['replay'], cost=dict(compute=2, tokens=5))]

        report = run(req, duplicate)
        self.assertEqual(report, run(req, duplicate))
        self.assertEqual(report['stats']['duplicates'], 2)
        self.assertEqual(len(report['proposals']), 1)
        item = report['proposals'][0]
        self.assertEqual(item['claim_ids'], ['pitch', 'ref'])
        self.assertEqual(item['risk'], 'high')
        self.assertEqual(item['cost'], dict(compute=3, tokens=5))
        self.assertEqual(item['suggested_checks'], ['check_inputs', 'replay'])
        self.assertEqual(item['confidence'], .4)
        self.assertEqual(item['id'], run(req)['proposals'][0]['id'])
        for change in (dict(snapshot='next'), dict(context_digest='new'),
                       dict(goals=[goal(net='GND', ref='R1')])):
            self.assertNotEqual(item['id'], run(dict(req, **change))['proposals'][0]['id'])

    def test_quota_and_diversity(self):
        req = request(goal(ref='A'), goal(ref='B'), goal(ref='C'),
                      goal('plan_route'), goal('check_assembly'), top=3, k=2)
        result = run(req)
        self.assertEqual([p['actions'][0]['type'] for p in result['proposals']],
                         ['run_study', 'plan_route', 'check_assembly'])
        self.assertEqual([r['reason'] for r in result['rejected']], ['plugin_limit', 'top_limit'])
        self.assertEqual(result['stats']['baseline'], 'keep_baseline')
        self.assertFalse(run(request())['proposals'])

    def test_no_candidates_keeps_baseline_and_no_verdict(self):
        result = run(request(goal()), lambda *_: [])
        self.assertEqual(result['proposals'], [])
        self.assertEqual(result['stats']['baseline'], 'keep_baseline')
        self.assertEqual(result['rejected'], [dict(kind='run_study', reason='no_candidates')])
        self.assertEqual(set(result), {'proposals', 'rejected', 'stats'})

    def test_bad_placement_from_plugin_cannot_replace_approved_action(self):
        placement = goal('place_near', target='R1', reference='J1', constraint_ref='fixture')
        raw = candidate(placement)
        bad = [dict(raw, actions=[dict(type='place_near', params=dict(placement['params'], **extra))])
               for extra in (dict(x=1, y=2), dict(target='J2'), dict(reference='../J1'))]
        result = run(request(placement), lambda *_: bad)
        self.assertEqual(result['proposals'], [])
        self.assertEqual([r['reason'] for r in result['rejected']],
                         ['invalid_placement', 'outside_goal', 'invalid_identifier'])

    def test_parallel_bound_and_deterministic_order(self):
        gate = Barrier(2, timeout=2)
        lock = Lock()
        active = peak = 0
        kinds = catalog.KINDS[:4]

        def rendezvous(kind, req, goals):
            nonlocal active, peak
            with lock:
                active += 1
                peak = max(peak, active)
            gate.wait()
            with lock:
                active -= 1
            return echo(kind, req, goals)

        result = run(request(*(goal(k) for k in kinds), parallel=2, top=4, timeout_ms=3000),
                     rendezvous)
        self.assertEqual(peak, 2)
        self.assertEqual([p['plugin'] for p in result['proposals']], list(kinds))

    def test_worker_cannot_change_authorized_targets_or_peers(self):
        req = request(goal(ref='R1'), goal('check_assembly'))
        before = deepcopy(req)
        changed = Event()

        def mutate(kind, local, goals):
            if kind == 'run_study':
                local['cards'].clear()
                goals[0]['params']['ref'] = 'R2'
                changed.set()
            else:
                changed.wait(1)
                if not local['cards']:
                    return []
            return echo(kind, local, goals)

        result = run(req, mutate)
        self.assertEqual(req, before)
        self.assertEqual([p['plugin'] for p in result['proposals']], ['check_assembly'])
        self.assertEqual(result['rejected'][0]['reason'], 'outside_goal')

    def test_timeout_failure_empty_and_bad_return_are_local(self):
        release, done = Event(), Event()

        def faulty(kind, req, goals):
            if kind == 'plan_route':
                release.wait(3)
                done.set()
            if kind == 'run_study':
                raise RuntimeError('private message')
            if kind == 'repair_claim':
                return {}
            if kind == 'check_assembly':
                return []
            return echo(kind, req, goals)

        req = request(goal('plan_route'), goal(), goal('repair_claim'), goal('check_assembly'),
                      goal('inspect_part_fit'), parallel=2, timeout_ms=150)
        started = monotonic()
        try:
            result = run(req, faulty)
            self.assertLess(monotonic() - started, 1.5)
            saved = deepcopy(result)
        finally:
            release.set()
        self.assertTrue(done.wait(1))
        self.assertEqual(saved, result)
        self.assertEqual([p['plugin'] for p in result['proposals']], ['inspect_part_fit'])
        self.assertEqual([r['reason'] for r in result['rejected']],
                         ['timeout', 'plugin_error', 'invalid_plugin_result', 'no_candidates'])
        self.assertNotIn('private message', json.dumps(result))
        self.assertEqual(result['stats']['timed_out'], 1)
        self.assertEqual(result['stats']['failed'], 2)


if __name__ == '__main__':
    unittest.main()
