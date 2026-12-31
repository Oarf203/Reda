"""X-06..11 contract and counterexamples; no projects, downloads or native tools."""
from copy import deepcopy
import json
import unittest

from reda.knowledge.design import evaluate, example


def section(data, prefix):
    return [row for row in evaluate(data) if row['id'].startswith('design.' + prefix)]


def one(data, prefix):
    row, = section(data, prefix)
    return row


class Contract(unittest.TestCase):
    def test_example_repeatable_bounded_and_pure(self):
        data = example()
        before = deepcopy(data)
        rows = evaluate(data)
        self.assertEqual(data, before)
        self.assertEqual(rows, evaluate(example()))
        self.assertEqual(rows, json.loads(json.dumps(rows, allow_nan=False)))
        self.assertLessEqual(len(rows), 40)
        self.assertEqual(len(rows), len({row['id'] for row in rows}))
        for row in rows:
            self.assertRegex(row['id'], r'^design\.[a-z0-9_.]+$')
            for key in ('title', 'reason', 'next'):
                self.assertTrue(row[key])
            self.assertTrue(row['subjects'])
            self.assertTrue(all(type(s) is str for s in row['subjects']))
            self.assertTrue(row['rules'])
            self.assertTrue(all(type(i) is int and 1 <= i <= 66 for i in row['rules']))
            self.assertIn(row['status'], {'unknown', 'refuted', 'conditional', 'conflict', 'advice'})
            self.assertIn(row['level'], {'hard', 'conditional', 'objective', 'experience', 'verification', 'decision'})
            self.assertIn(row['risk'], {'high', 'medium', 'low'})
            self.assertIn(row['cost'], range(1, 7))
            self.assertIn(row['action'], {'ask_requirement', 'search_reference', 'plan_schematic',
                                          'inspect_part_fit', 'select_topology'})
        for key in ('references', 'blocks', 'parts'):
            data[key].reverse()
        self.assertCountEqual(rows, evaluate(data))

    def test_invalid_values_fail_closed_and_other_sections_survive(self):
        invalid = [
            {'text': 'x' * 8001}, {'confirmed': {'isolation': 1}},
            {'requirements': {'input_v': [12, 5]}}, {'parts': [{'ref': 'U1', 'supply_v': True}]},
            {'references': [{'id': 'a'}] * 2}, {'blocks': [{'id': 'n', 'depends_on': [None]}]},
            {'parts': [{'ref': 'U1', 'quantity': 1.5}]},
            {'parts': [{'ref': 'U1', 'offers': [{}] * 17}]},
            {'requirements': {'input_v': float('nan')}}, {'requirements': {'temp_c': float('inf')}},
            {'schematic': {'nets': {'NET': ['not_a_pin']}}},
            {'schematic': {'pages': []}}, {'blocks': [{'id': str(i)} for i in range(65)]},
        ]
        for data in invalid:
            with self.subTest(data=list(data)):
                self.assertEqual(one(data, 'invalid.')['status'], 'unknown')
        data = {'text': '逆变器', 'blocks': [{'id': 'x'}, {'id': 'x'}]}
        self.assertTrue(section(data, 'ask.'))
        self.assertEqual(one(data, 'invalid.blocks')['risk'], 'high')

    def test_truncation_explicit_and_preserves_late_conflict(self):
        parts = [{'ref': f'U{i}'} for i in range(50)]
        data = {'parts': parts, 'schematic': {'nets': {'A': ['U1.1'], 'B': ['U1.1']}}}
        rows = evaluate(data)
        self.assertEqual(len(rows), 40)
        self.assertEqual(rows[-1]['id'], 'design.limit')
        self.assertEqual(rows[0]['status'], 'conflict')


class QuestionsAndReferences(unittest.TestCase):
    def test_raw_text_drives_specific_questions_and_confirmations_skip(self):
        wish = {'text': '帮我做一台48W逆变器'}
        rows = section(wish, 'ask.')
        self.assertEqual(len(rows), 3)
        self.assertIn('48 W', rows[0]['question'])
        self.assertIn('交流端', rows[0]['question'])
        self.assertTrue(all(r['action'] == 'ask_requirement' for r in rows))
        for confirmed in (['power_boundary', 'input_v', 'isolation'],
                          {'power_boundary': '交流输出', 'input_v': [9, 14], 'isolation': False}):
            ids = {r['id'] for r in section(dict(wish, confirmed=confirmed), 'ask.')}
            self.assertTrue(ids.isdisjoint(r['id'] for r in rows))
        led = section({'text': '想做一块红色 LED 呼吸灯'}, 'ask.')
        self.assertFalse(any('power_boundary' in r['id'] for r in led))

    def test_rank_by_disjoint_pairs_not_title_matches_or_eliminated_candidates(self):
        data = {'text': '48W逆变器', 'references': [
            {'id': 'a', 'input_v': [9, 12], 'output_w': [1, 50]},
            {'id': 'b', 'input_v': [13, 18], 'output_w': [1, 30]},
        ]}
        self.assertEqual(section(data, 'ask.')[0]['id'], 'design.ask.input_v')
        data['requirements'] = {'output_w': 48}
        self.assertEqual(section(data, 'ask.')[0]['id'], 'design.ask.power_boundary')
        data['text'] += '，输入电压12V，输入电压24V'
        self.assertEqual(section(data, 'ask.')[0]['status'], 'conflict')

    def test_text_answer_suppresses_prompt_but_does_not_fabricate_range(self):
        data = {'text': '48W逆变器', 'confirmed': {'input_v': '标称 12V', 'isolation': '待定'},
                'references': [{'id': 'A', 'input_v': [9, 10]}]}
        self.assertFalse(section(data, 'ask.input_v'))
        self.assertTrue(section(data, 'ask.isolation'))
        self.assertEqual(one(data, 'reference.')['status'], 'unknown')
        data.update(confirmed={'input_v': [10, 14]}, requirements={'input_v': [9, 10]})
        self.assertEqual(one(data, 'requirement.')['status'], 'conflict')
        self.assertEqual(one(data, 'reference.')['status'], 'unknown')

    def test_full_coverage_not_overlap_and_no_claim_from_untrusted_flags(self):
        data = {'confirmed': {'input_v': [9, 16], 'isolation': True},
                'references': [{'id': 'partial', 'input_v': [10, 20], 'verified': True},
                               {'id': 'wrong', 'input_v': [9, 16], 'isolation': False},
                               {'id': 'missing', 'isolation': True, 'pass': True},
                               {'id': 'ok', 'input_v': [9, 16], 'isolation': True}]}
        by_ref = {r['reason'].split('：')[0]: r for r in section(data, 'reference.')}
        self.assertIn('9V', by_ref['partial']['reason'])
        self.assertEqual(by_ref['partial']['status'], 'refuted')
        self.assertEqual(by_ref['wrong']['status'], 'refuted')
        self.assertEqual(by_ref['missing']['status'], 'unknown')
        self.assertEqual(by_ref['ok']['status'], 'conditional')
        del data['confirmed']
        self.assertTrue(all(r['status'] == 'unknown' for r in evaluate(data)))


class Architecture(unittest.TestCase):
    def test_only_startup_scc_blocks_not_downstream_or_signal_feedback(self):
        data = {'blocks': [
            {'id': 'A', 'depends_on': ['B'], 'provides': ['RUN'], 'requires': ['FB']},
            {'id': 'B', 'depends_on': ['A'], 'provides': ['FB'], 'requires': ['RUN']},
            {'id': 'C', 'depends_on': ['A']},
            {'id': 'D', 'depends_on': ['aux']},
        ]}
        cycle = one(data, 'startup.cycle.')
        self.assertEqual(cycle['subjects'], ['A', 'B'])
        self.assertEqual(cycle['status'], 'conflict')
        self.assertEqual(one(data, 'startup.missing.')['subjects'], ['D', 'aux'])
        data['blocks'].pop()
        del data['blocks'][0]['depends_on']
        self.assertEqual(one(data, 'startup.order')['status'], 'conditional')
        self.assertFalse(section(data, 'signal.'))

    def test_self_wait_and_ambiguous_external_inputs(self):
        data = {'blocks': [{'id': 'a', 'provides': ['CLK']}, {'id': 'b', 'provides': ['CLK']},
                           {'id': 'c', 'depends_on': ['c'], 'requires': ['CLK', 'RST']}]}
        self.assertEqual(one(data, 'startup.cycle.')['subjects'], ['c'])
        self.assertEqual(len(section(data, 'signal.')), 2)
        self.assertTrue(all(r['status'] == 'unknown' for r in section(data, 'signal.')))


class ApplicationAndSupply(unittest.TestCase):
    def setUp(self):
        self.data = {'parts': example()['parts']}
        self.part = self.data['parts'][0]

    def test_rating_bound_to_full_mpn_not_absolute_maximum(self):
        row = one(self.data, 'part.')
        self.assertEqual(row['status'], 'refuted')
        self.assertIn('3V', row['reason'])
        sheet = self.part['datasheet']
        sheet.update(mpn='DEMO-B', verified=True)
        self.assertEqual(one(self.data, 'part.')['status'], 'unknown')
        sheet.update(mpn='DEMO-A', absolute_max_v=9)
        del sheet['recommended_v']
        self.assertEqual(one(self.data, 'part.')['status'], 'unknown')
        sheet.update(recommended_v=[3, 3.6])
        self.assertEqual(one(self.data, 'part.')['status'], 'conditional')
        self.part.update(temp_c=[-30, 60], package='SO16')
        sheet.update(temp_c=[-10, 85])
        row = one(self.data, 'part.')
        self.assertIn('-30℃', row['reason'])
        self.assertIn('SO16', row['reason'])

    def test_total_order_cost_deadline_and_stock_not_unit_price(self):
        row = one(self.data, 'supply.')
        self.assertEqual(row['bounds']['lot_cny'], 96)
        self.part.update(quantity=81, lifecycle='active')
        self.assertEqual(one(self.data, 'supply.')['bounds']['order_qty'], 90)
        self.part['offers'][1]['lead_days'] = 15
        row = one(self.data, 'supply.')
        self.assertEqual(row['bounds']['lot_cny'], 190)
        self.assertIn('预算', row['reason'])
        self.part['offers'][0]['stock'] = 199
        row = one(self.data, 'supply.')
        self.assertEqual(row['status'], 'unknown')
        self.assertIn('库存不足 1', row['reason'])
        self.assertIn('超过交期 1', row['reason'])

    def test_invalid_quote_cannot_hide_electrical_counterexample(self):
        self.part['offers'][0]['unit_cny'] = True
        self.assertEqual(one(self.data, 'invalid.supply.')['subjects'], ['U2'])
        self.assertEqual(one(self.data, 'part.')['status'], 'refuted')
        self.part.update(package='SOIC-8', supply_v=3.3)
        self.assertEqual(one(self.data, 'part.')['status'], 'conflict')
        self.part['mpn'] = []
        self.assertEqual(len(section(self.data, 'invalid.')), 2)

    def test_deduplicate_vendors_and_reject_unchecked_substitution(self):
        quotes = self.part['offers']
        quotes.append(dict(quotes[1], vendor='b'))
        quotes[0]['mpn'] = 'DEMO-X'
        self.part['lifecycle'] = 'EOL'
        row = one(self.data, 'supply.')
        self.assertEqual(row['bounds']['vendors'], 1)
        self.assertIn('非同料号', row['reason'])
        self.assertIn('eol', row['reason'])
        self.assertEqual(row['risk'], 'high')


class Schematic(unittest.TestCase):
    def test_page_ports_local_labels_and_single_pin(self):
        doc = example()['schematic']
        data = {'schematic': doc}
        self.assertIn('bias', one(data, 'net.')['reason'])
        doc['ports']['RESET'].append('bias')
        self.assertEqual(evaluate(data), [])
        doc['pages']['U2'] = 'bias'
        doc['labels'] = ['RESET']
        self.assertEqual(one(data, 'wire.')['level'], 'experience')
        doc['nets']['BOOT'] = ['U2.4']
        self.assertIn('BOOT', one(data, 'net.')['subjects'])
        self.assertTrue(section(data, 'schematic.extra'))

    def test_mismatch_blocks_cosmetic_suggestion_and_intentional_nc_is_distinct(self):
        doc = example()['schematic']
        doc['intent']['pins'].update({'U2.1': 'BOOT', 'U2.2': None, 'U2.3': 'GND'})
        doc['pages']['U2'] = 'bias'
        doc['labels'] = ['RESET']
        rows = evaluate({'schematic': doc})
        self.assertEqual(len(rows), 2)
        self.assertTrue(all(r['status'] == 'conflict' for r in rows))
        self.assertFalse(any('U2.2' in r['subjects'] for r in rows))


if __name__ == '__main__':
    unittest.main()
