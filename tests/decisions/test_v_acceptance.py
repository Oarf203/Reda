"""V16/M5 real archive replay, with no native tools or project writes."""
import json
import unittest
from unittest.mock import patch

from reda import caba
from reda.core.digest import sha
from scripts.acceptance import vw_acceptance as acceptance


def _manifest():
    return {p.relative_to(acceptance.PROJECTS): sha(p.read_bytes())
            for folder in (acceptance.R3, acceptance.ROUTE)
            for p in (acceptance.PROJECTS / folder).rglob('*') if p.is_file()}


class AcceptanceReplay(unittest.TestCase):
    def setUp(self):
        self.cases = acceptance.build_cases(acceptance.PROJECTS)

    def test_json_replay_is_deterministic_and_read_only(self):
        before = _manifest()
        cases = json.loads(json.dumps(self.cases, allow_nan=False))
        self.assertEqual(set(cases), {'r3', 'route06'})
        for req in cases.values():
            self.assertEqual(req['mode'], 'propose')
            self.assertEqual(req['inputs'], {})
            self.assertEqual(req['llm'], [])
            result = caba.evaluate(req)
            self.assertEqual(result['proposals'], caba.evaluate(req)['proposals'])
            self.assertFalse(result['authorized'])
            self.assertEqual(result['production'], 'BLOCKED')
            plan = result['plan']
            self.assertIsNone(plan['selected'])
            self.assertEqual(plan['ranked'], [])
            proposal, = result['proposals']
            self.assertEqual(plan['reasons'][proposal['id']]['reason'], 'missing_input')
            self.assertCountEqual(proposal['claim_ids'], result['review']['blockers'])
        self.assertEqual(cases, acceptance.build_cases(str(acceptance.PROJECTS)))
        self.assertEqual(before, _manifest())

    def test_r3_full_mpn_and_actual_supply_refute_hard_claim(self):
        result = caba.evaluate(self.cases['r3'])
        card = result['review']['cards']['u2-supply']
        self.assertTrue(card['hard'])
        self.assertEqual(card['verdict'], 'refuted')
        self.assertEqual(card['claim']['condition'], dict(
            model='TLC555QDRG4', pins={'8': 'BAT', '1': 'GND'},
            actual_v=[3.0, 4.2], recommended_v=[5, 15]))
        self.assertEqual(result['plan']['repair'], ['u2-supply'])
        self.assertEqual(result['plan']['verify'], [])
        proposal, = result['proposals']
        self.assertEqual(proposal['intent'], 'repair')
        self.assertEqual(proposal['actions'], [dict(type='inspect_part_fit', params={'ref': 'U2'})])

    def test_retraction_stale_snapshot_or_changed_conditions_remove_counterexample(self):
        for change, reason in [('withdrawn', 'withdrawn'), ('snapshot', 'stale'),
                               ('condition', 'outside_scope')]:
            with self.subTest(change=change):
                req = acceptance.build_cases()['r3']
                data = req['decision']
                if change == 'withdrawn':
                    data['withdrawn'] = [data['evidence'][0]['id']]
                elif change == 'snapshot':
                    data['snapshot'] = self.cases['route06']['decision']['snapshot']
                else:
                    data['claims'][0]['condition']['actual_v'] = [5, 6]
                result = caba.evaluate(req)
                self.assertEqual(result['review']['evidence_log'][0]['reason'], reason)
                self.assertEqual(result['review']['cards']['u2-supply']['verdict'], 'unknown')
                self.assertEqual(result['plan']['repair'], [])
                self.assertEqual(result['plan']['verify'], ['u2-supply'])
                self.assertFalse(result['authorized'])

    def test_route06_retains_five_sites_without_diagnosing_opens(self):
        req = self.cases['route06']
        self.assertEqual(req['decision']['evidence'], [])
        result = caba.evaluate(req)
        cards = result['review']['cards']
        self.assertEqual({row['verdict'] for row in cards.values()}, {'unknown'})
        self.assertEqual({row['claim']['target']: row['claim']['condition']['net']
                          for row in cards.values()},
                         {'trace:15': 'AL', 'trace:111': 'DPA', 'trace:256': 'KILL',
                          'trace:263': 'KILL', 'trace:643': 'V33'})
        self.assertCountEqual(result['plan']['verify'], cards)
        self.assertEqual(result['plan']['repair'], [])
        proposal, = result['proposals']
        self.assertEqual(proposal['intent'], 'verify')
        self.assertEqual(proposal['actions'], [dict(type='inspect_local_copper', params={})])

    def test_unrelated_board_cannot_supply_findings(self):
        boards = acceptance._load(acceptance.PROJECTS.parent / acceptance.PROOF)['boards']
        boards['route-06'] = boards['original']
        with self.assertRaisesRegex(ValueError, '摘要不符'):
            acceptance._route06(acceptance.PROJECTS, boards['route-06'])

    def test_missing_candidate_and_false_release_are_detected(self):
        req = self.cases['route06']
        result = caba.evaluate(req)
        result['proposals'][0]['claim_ids'].pop()
        with patch.object(caba, 'evaluate', return_value=result):
            self.assertFalse(acceptance._measure(req, 'vw')['covered'])
            result['authorized'] = True
            self.assertEqual(acceptance._measure(req, 'vw')['false_releases'], 1)

    def test_equal_coverage_and_separate_cold_warm_samples(self):
        report = acceptance.benchmark(repeat=2)
        self.assertTrue(report['ok'])
        self.assertFalse(report['authorized'])
        for name, unknown, failed in [('r3', 0, 1), ('route06', 5, 0)]:
            case = report['cases'][name]
            self.assertTrue(case['equal_coverage'])
            for strategy in ('t', 'vw'):
                row = case[strategy]
                self.assertEqual(row['steps'], 1)
                self.assertEqual(row['todo_claims'], unknown + failed)
                self.assertEqual(row['unresolved'], unknown)
                self.assertEqual(row['hard_failures'], failed)
                self.assertEqual(row['false_releases'], 0)
                self.assertEqual(len(row['warm_ns']), 2)
                self.assertGreater(row['cold_ns'], 0)
                self.assertGreater(row['warm_median_ns'], 0)


if __name__ == '__main__':
    unittest.main()
