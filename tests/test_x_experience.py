"""Read-only replay tests for the X engineering experience checker."""
from copy import deepcopy
import json
import unittest

from reda.knowledge import experience


def card(data, suffix):
    return next(c for c in experience.evaluate(data) if c['id'] == 'experience.' + suffix)


def declared_waiver():
    data = experience.example()
    data['waivers'][0]['review'] = deepcopy(data['feedback'][0]['review'])
    return data


class ExperienceTests(unittest.TestCase):
    def test_public_contract_and_purity(self):
        data = experience.example()
        original = deepcopy(data)
        rows = experience.evaluate(data)
        self.assertEqual(data, original)
        self.assertEqual(original, experience.example())
        self.assertEqual(rows, experience.evaluate(json.loads(json.dumps(data))))
        self.assertEqual(len({r['id'] for r in rows}), len(rows))
        self.assertEqual(json.loads(json.dumps(rows, allow_nan=False)), rows)
        for row in rows:
            self.assertRegex(row['id'], r'^experience\.[a-z0-9_.-]+$')
            for field in ('title', 'reason', 'next'):
                self.assertRegex(row[field], '[一-龥]')
            self.assertIn(row['status'], ('advice', 'unknown', 'conditional', 'conflict'))
            self.assertIn(row['level'], ('decision', 'verification', 'experience'))
            self.assertIn(row['risk'], ('high', 'medium', 'low'))
            self.assertTrue(all(type(k) is int and 1 <= k <= 66 for k in row['rules']))
            self.assertTrue(all(type(k) is str for k in row['subjects']))
            self.assertIn(row['cost'], range(1, 7))
        self.assertEqual(card({}, 'profile')['status'], 'unknown')

    def test_failure_modes_are_triggered_by_block_not_diagnoses(self):
        roles = 'mcu power analog interface clock thermal assembly test supply isolation'.split()
        cards = experience.evaluate({'blocks': {role: ['U1'] for role in roles}})
        self.assertEqual({c['id'] for c in cards}, {'experience.mode.' + r for r in roles})
        self.assertTrue(all(c['status'] == 'advice' for c in cards))
        self.assertIn('BOOT', card(experience.example(), 'mode.mcu')['next'])

    def test_context_is_conjunctive_and_counterexamples_do_not_refute(self):
        data = experience.example()
        case = data['cases'][0]
        self.assertEqual(card(data, 'case.droop')['status'], 'unknown')
        self.assertIn('历史反例', card(data, 'case.droop')['reason'])
        case['kind'] = 'case'
        self.assertEqual(card(data, 'case.droop')['status'], 'advice')
        del data['context']['load']
        self.assertIn('load', card(data, 'case.droop')['question'])
        self.assertEqual(card(data, 'feedback.move')['status'], 'unknown')
        for context in ({}, {'load': 'MCU', 'rail': '5V'}, {'other': 'MCU'}):
            data['context'] = context
            self.assertNotIn('experience.case.droop', {c['id'] for c in experience.evaluate(data)})
            self.assertIn('不匹配', card(data, 'feedback.move')['reason'])

    def test_retains_specific_cases_and_limits_replay(self):
        data = experience.example()
        base = data['cases'][0]
        cases = [dict(base, id=f'c{i}', context={'rail': '3V3'}) for i in range(63)]
        data['cases'].extend(cases)
        data['blocks'] = {k: ['U1'] for k in experience._MODES}
        data['feedback'] = [dict(data['feedback'][0], id=f'f{i}',
                                 after=dict(data['feedback'][0]['after'], source=f'loc{i}'))
                            for i in range(8)]
        data['waivers'] = [dict(data['waivers'][0], id=f'w{i}') for i in range(8)]
        cards = experience.evaluate(data)
        self.assertLessEqual(len(cards), 40)
        self.assertEqual(len({c['id'] for c in cards}), len(cards))
        selected = [c['id'] for c in cards if '.case.' in c['id']]
        self.assertEqual(len(selected), 8)
        self.assertEqual(selected[0], 'experience.case.droop')
        self.assertIn('64', card(data, 'case_limit')['reason'])
        data['cases'].reverse()
        self.assertEqual(cards, experience.evaluate(data))
        data['cases'].append(dict(base, id='overflow'))
        with self.assertRaises(ValueError):
            experience.evaluate(data)

    def test_invalid_even_when_case_would_not_be_selected(self):
        data = experience.example()
        case = data['cases'][0]
        for invalid in (None, [], {'blocks': {'typo': ['U1']}}, {'blocks': {'mcu': []}},
                        {'context': {'rail': 5}}, {'as_of': '2026-02-29'}, {'approved': True},
                        {'cases': [case, case]}, {'cases': [dict(case, context={})]},
                        {'cases': [dict(case, source='a' * 129)]},
                        {'cases': [dict(case, id='空格 编号')]},
                        {'cases': [dict(case, status='proven')]},
                        {'cases': [dict(case, review={'reviewer': '甲'})]},
                        {'waivers': [{}] * 9}, {'feedback': [{}] * 9}, {'findings': [{}] * 33}):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                experience.evaluate(invalid)


class RevisionTests(unittest.TestCase):
    def test_declared_measurements_only_give_conditional_trend(self):
        data = experience.example()
        row = data['feedback'][0]
        self.assertEqual(card(data, 'feedback.move')['status'], 'conditional')
        self.assertIn('自报', card(data, 'feedback.move')['reason'])
        row['direction'] = 'higher'
        self.assertEqual(card(data, 'feedback.move')['status'], 'conflict')
        row['before'].update(value=0.1, uncertainty=0.1)
        row['after'].update(value=0.4, uncertainty=0.2)
        # Exact touching intervals; binary floats must not yield a false trend.
        self.assertEqual(card(data, 'feedback.move')['status'], 'unknown')
        row['after']['value'] = 0.41
        self.assertEqual(card(data, 'feedback.move')['status'], 'conditional')

    def test_incomparable_feedback_cannot_upgrade(self):
        for changes in (dict(snapshot='demo-r1'), dict(kind='simulated'), dict(kind='estimated'),
                        dict(unit='V'), dict(target='C2'), dict(condition='热态'),
                        dict(metric='峰值电流'), dict(source='demo-r1/记录1'),
                        dict(on='2026-03-07'), dict(on='2026-03-10'), dict(on='2026-03-11')):
            with self.subTest(changes=changes):
                data = experience.example()
                data['feedback'][0]['after'].update(changes)
                self.assertEqual(card(data, 'feedback.move')['status'], 'unknown')
        for field in ('case_review', 'feedback_review', 'uncertainty', 'snapshot', 'as_of'):
            data = experience.example()
            if field == 'case_review':
                del data['cases'][0]['review']
            elif field == 'feedback_review':
                del data['feedback'][0]['review']
            elif field == 'uncertainty':
                del data['feedback'][0]['before'][field]
            else:
                del data[field]
            self.assertEqual(card(data, 'feedback.move')['status'], 'unknown')

    def test_malformed_measurements_and_duplicate_reports(self):
        for key, value in [('value', True), ('value', float('nan')), ('value', float('inf')),
                           ('uncertainty', -1), ('value', 10**100), ('kind', 'verified')]:
            data = experience.example()
            data['feedback'][0]['after'][key] = value
            with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                experience.evaluate(data)
        data = experience.example()
        data['feedback'].append(dict(data['feedback'][0], id='copy'))
        with self.assertRaises(ValueError):
            experience.evaluate(data)

    def test_same_log_different_metric_is_not_a_repeat_or_a_different_fix(self):
        data = experience.example()
        second = deepcopy(data['feedback'][0])
        second['id'] = 'noise'
        for field in ('before', 'after'):
            second[field]['metric'] = '纹波'
        data['feedback'].append(second)
        self.assertEqual(card(data, 'feedback.noise')['status'], 'conditional')
        second['change'] = '换电源芯片'
        self.assertEqual(card(data, 'feedback.noise')['status'], 'unknown')


class WaiverTests(unittest.TestCase):
    def test_waiver_never_suppresses_results(self):
        data = declared_waiver()
        data['waivers'][0]['subjects'].reverse()
        before = experience.evaluate(dict(data, waivers=[]))
        self.assertEqual(before, [c for c in experience.evaluate(data) if '.waiver.' not in c['id']])
        waiver = card(data, 'waiver.layout')
        self.assertEqual(waiver['status'], 'conditional')
        self.assertIn('不改变原结论', waiver['reason'])
        for term in ('demo-r2', '主控供电/顶层/工况A', '复核员乙', '2026-06-30'):
            self.assertIn(term, waiver['reason'])
        self.assertEqual(card(experience.example(), 'waiver.layout')['status'], 'unknown')

    def test_requires_exact_binding_including_current_snapshot(self):
        for field, value in [('finding', 'power.loop.1'), ('snapshot', 'old'),
                             ('basis', '指引v1'), ('subjects', ['U1']), ('rules', [14, 15]),
                             ('scope', '主控供电/底层/工况A')]:
            data = declared_waiver()
            data['waivers'][0][field] = value
            with self.subTest(field=field):
                self.assertEqual(card(data, 'waiver.layout')['status'], 'conflict')
        for level in ('hard', 'verification'):
            data = declared_waiver()
            data['findings'][0]['level'] = level
            self.assertEqual(card(data, 'waiver.layout')['status'], 'conflict')
        data = declared_waiver()
        data['snapshot'] = 'later'
        self.assertEqual(card(data, 'waiver.layout')['status'], 'conflict')

    def test_dates_are_inclusive_and_manual_review_is_not_authority(self):
        data = declared_waiver()
        data['as_of'] = '2026-06-30'
        self.assertEqual(card(data, 'waiver.layout')['status'], 'conditional')
        data['as_of'] = '2026-07-01'
        for key in ('case.droop', 'feedback.move', 'waiver.layout'):
            self.assertIn('过期', card(data, key)['reason'])
            self.assertEqual(card(data, key)['status'], 'unknown')
        for update in (dict(reviewer='设计员甲'), dict(decision='rejected'), dict(on='2026-04-01')):
            data = declared_waiver()
            data['waivers'][0]['review'].update(update)
            self.assertEqual(card(data, 'waiver.layout')['status'], 'unknown')

    def test_rejects_unbounded_or_forged_waiver_fields(self):
        for update in (dict(rules=[]), dict(rules=[True]), dict(rules=[67]),
                       dict(subjects=['U1', 'U1']), dict(scope=''), dict(basis=' '),
                       dict(subjects=['U*']), dict(snapshot='*'), dict(scope='全部'),
                       dict(approved=True), dict(review={'decision': 'approved'})):
            data = experience.example()
            data['waivers'][0].update(update)
            with self.subTest(update=update), self.assertRaises(ValueError):
                experience.evaluate(data)


if __name__ == '__main__':
    unittest.main()
