"""Y-05/07: offline evidence, scope boundaries and selective recomputation."""
from copy import deepcopy
from datetime import date
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from reda.checks.topology import from_netlist
from reda.knowledge import design
from reda.references import analysis, service


def fixture():
    physical = dict(package='SO8', pads=['1', '8'], pins={'1': 'GND', '8': 'VDD'})
    sheet = dict(mpn='DEMO-Q', source='manual section 4', revision='K',
                 recommended_v=[5, 15], **deepcopy(physical))
    quote = dict(mpn='DEMO-Q', vendor='A', stock=100, lead_days=3, pack=10,
                 valid_until='2026-09-10', source='quote A9',
                 tiers=[dict(min_qty=100, unit_cny=1.1), dict(min_qty=1, unit_cny=2)])
    part = dict(ref='U2', mpn='DEMO-Q', quantity=90, offers=[quote], lifecycle='active',
                datasheet=sheet, supply=dict(topology='direct', source='netlist A'), **physical)
    return dict(as_of='2026-09-10', requirements=dict(battery_v=[3, 4.2]), parts=[part])


def results(data, scope=None):
    rows = design.evaluate(data, scope=scope)
    return tuple(next(row for row in rows if row['id'].startswith('design.' + key + '.'))
                 for key in ('part', 'supply'))


class Rail(unittest.TestCase):
    def test_r3_real_enet_and_profile_via_reference(self):
        root = Path(__file__).resolve().parents[2]
        document = json.loads((root / 'projects/BREATH-555-R3/checks/actual.json').read_bytes())
        profile = json.loads((root / 'projects/BREATH-555-R3/checks/offline/r3.topology.json').read_bytes())
        graph = from_netlist(document, profile).describe()
        board = dict(graph, file='actual.json', sha256='a' * 64)
        entry, = service.design_inputs(dict(boards=[board]))
        self.assertEqual(entry['file'], 'actual.json')
        part, = [p for p in entry['design']['parts'] if p['ref'] == 'U2']
        self.assertEqual(part['mpn'], 'TLC555QDRG4')
        row, _ = results(dict(text='电池供电', parts=[part]))
        self.assertEqual(row['status'], 'refuted')
        self.assertNotIn('question', row)
        self.assertEqual(row['manual']['revision'], 'SLFS043K')
        self.assertEqual(row['manual']['recommended_v'], [5, 15])
        rail = row['rail']
        self.assertEqual(rail['topology'], 'direct')
        self.assertEqual(rail['actual_v'], [3, 4.2])
        self.assertEqual(rail['witness_v'], 3)
        self.assertEqual(rail['evidence'][0]['pins'], {'1': 'GND', '8': 'BAT'})
        self.assertEqual(rail['evidence'][0]['source'], profile['source'])
        self.assertIn('SLFS043K', row['reason'])
        self.assertIn('U2.8 接 BAT', row['reason'])

    def test_direct_regulated_unknown_conflicting(self):
        data = fixture()
        part = data['parts'][0]
        direct = part['supply']
        fit, _ = results(data)
        self.assertEqual(fit['status'], 'refuted')
        self.assertNotIn('question', fit)
        regulated = dict(topology='regulated', output_v=[5, 5.3], source='power diagram')
        part['supply'] = regulated
        fit, _ = results(data)
        self.assertEqual(fit['status'], 'conditional')
        self.assertEqual(fit['rail']['actual_v'], [5, 5.3])
        self.assertNotIn('question', fit)
        del part['supply']
        fit, _ = results(data)
        self.assertEqual(fit['status'], 'unknown')
        self.assertIsNone(fit['rail']['actual_v'])
        self.assertIn('U2 直接接电池', fit['question'])
        part['supply'] = [direct, regulated]
        fit, _ = results(data)
        self.assertEqual(fit['status'], 'conflict')
        self.assertEqual(fit['checks']['supply_v'], 'conflict')
        self.assertIsNone(fit['rail']['actual_v'])
        self.assertTrue({'netlist A', 'power diagram'} <= {e['source'] for e in fit['rail']['evidence']})

    def test_only_ask_for_missing_information(self):
        data = fixture()
        part = data['parts'][0]
        part['supply'] = dict(topology='regulated')
        fit, _ = results(data)
        self.assertIn('稳压输出', fit['question'])
        self.assertNotIn('电池', fit['question'])
        self.assertIsNone(fit['rail']['actual_v'])
        part['supply'] = dict(topology='direct')
        del data['requirements']
        self.assertIn('带载', results(data)[0]['question'])
        del part['supply']
        data['text'] = '这块板能否用电池供电？'
        self.assertIn('稳压', results(data)[0]['question'])
        self.assertIn('U2', design.evaluate(data)[0]['question'])
        part['supply_v'] = 5
        self.assertNotIn('question', results(data)[0])

    def test_voltage_sources_and_pins_can_disagree(self):
        data = fixture()
        data['confirmed'] = dict(battery_v=5)
        row, _ = results(data)
        self.assertEqual(row['status'], 'conflict')
        self.assertEqual([e.get('actual_v') for e in row['rail']['evidence']], [None, [3, 4.2], [5, 5]])
        data['parts'][0]['supply'] = [dict(source=k, pins={'8': k}) for k in ('BAT', 'V5')]
        self.assertEqual(results(data)[0]['status'], 'conflict')

    def test_replaced_device_cannot_inherit_pin_voltage_or_reference_status(self):
        check = dict(ref='U2', model='OLD', status='pass', source='old rule',
                     recommended_v=[5, 6], actual_v=[3, 4])
        part = analysis.design_part(check, source='export A')
        self.assertEqual(results(dict(parts=[part]))[0]['status'], 'refuted')
        part.update(mpn='NEW', datasheet=dict(mpn='NEW', recommended_v=[2, 6]))
        fit, _ = results(dict(parts=[part]))
        self.assertIsNone(fit['rail']['actual_v'])
        self.assertFalse(fit['rail']['evidence'][0]['applicable'])
        self.assertEqual(fit['checks']['supply_v'], 'unknown')


class Procurement(unittest.TestCase):
    def test_quantity_recomputes_only_pricing_and_rechecks_stock(self):
        data = fixture()
        part = data['parts'][0]
        with patch.object(design, '_application', wraps=design._application) as fit_check:
            fit, price = results(data, self.id())
            self.assertEqual(price['bounds']['lot_cny'], 180)
            self.assertEqual(fit['execution'], 'ran')
            part['quantity'] = 91
            fit, price = results(data, self.id())
            self.assertEqual((fit['execution'], price['execution']), ('reused', 'ran'))
            self.assertEqual(price['bounds']['order_qty'], 100)
            self.assertEqual(price['bounds']['lot_cny'], 110)
            self.assertEqual(price['bounds']['source'], 'quote A9')
            part['offers'][0]['tiers'][0]['unit_cny'] = 0.9
            self.assertEqual(results(data, self.id())[1]['bounds']['lot_cny'], 90)
            part['offers'][0]['stock'] = 99
            self.assertFalse(results(data, self.id())[1]['bounds'])
            self.assertEqual(fit_check.call_count, 1)

    def test_expired_future_unpriced_foreign_and_wrong_suffix(self):
        data = fixture()
        offers = data['parts'][0]['offers']
        base = dict(offers[0], tiers=[], unit_cny=0.01)
        offers.extend([dict(base, valid_until='2026-09-09'), dict(base, valid_from='2026-09-11',
                       valid_until='2026-10-10'), dict(base, currency='USD'), dict(base, mpn='DEMO-Q2')])
        del base['valid_until']
        offers.append(base)
        price = results(data)[1]
        self.assertEqual(price['bounds']['lot_cny'], 180)
        self.assertEqual({e['reason'] for e in price['excluded']},
                         {'已过期', '尚未生效', '缺有效期', '币种不匹配'})
        self.assertIn('非同料号', price['reason'])
        data['as_of'] = '2026-10-11'
        self.assertFalse(results(data)[1]['bounds'])

    def test_day_rollover_revalidates_even_with_same_scope(self):
        data = fixture()
        del data['as_of']
        with patch.object(design, 'date', wraps=date) as clock:
            clock.min = date.min
            clock.today.return_value = date(2026, 9, 10)
            self.assertTrue(results(data, self.id())[1]['bounds'])
            clock.today.return_value = date(2026, 9, 11)
            fit, price = results(data, self.id())
            self.assertEqual(fit['execution'], 'reused')
            self.assertEqual(price['status'], 'unknown')
            self.assertEqual(price['bounds'], {})

    def test_invalid_offer_does_not_hide_electrical_witness(self):
        for edit in (dict(valid_until='yesterday'), dict(tiers=[dict(min_qty=True, unit_cny=1)])):
            data = fixture()
            data['parts'][0]['offers'][0].update(edit)
            rows = design.evaluate(data, scope=self.id())
            self.assertTrue(any(r['id'].startswith('design.invalid.supply.') for r in rows))
            self.assertTrue(any(r['status'] == 'refuted' for r in rows))

    def test_suffix_revision_pin_map_pad_and_package_reopen(self):
        data = fixture()
        part = data['parts'][0]
        results(data, self.id())
        part['mpn'] += 'R'
        fit, price = results(data, self.id())
        self.assertEqual((fit['execution'], price['execution']), ('ran', 'ran'))
        for key in ('mpn', 'revision', 'pins', 'pads', 'package', 'supply_v'):
            self.assertEqual(fit['checks'][key], 'unknown')
        self.assertFalse(price['bounds'])
        part['datasheet'].update(mpn=part['mpn'], package='QFN', pins={'1': 'VDD'}, pads=['2'])
        fit, price = results(data, self.id())
        self.assertEqual((fit['execution'], price['execution']), ('ran', 'reused'))
        self.assertEqual(fit['checks']['supply_v'], 'refuted')
        for key in ('pins', 'pads', 'package'):
            self.assertEqual(fit['checks'][key], 'conflict')
        part['datasheet_revision'] = 'L'
        fit, _ = results(data, self.id())
        self.assertEqual(fit['checks']['revision'], 'conflict')
        self.assertEqual(fit['checks']['supply_v'], 'unknown')


class Isolation(unittest.TestCase):
    def test_edit_one_offer_reuses_other_parts_and_matches_full_review(self):
        data = fixture()
        data['parts'].append(dict(deepcopy(data['parts'][0]), ref='U3'))
        design.evaluate(data, scope=self.id())
        data['parts'][0]['offers'][0]['stock'] = 0
        rows = design.evaluate(data, scope=self.id())
        changed = [r for r in rows if r.pop('execution') != 'reused']
        self.assertEqual(len(changed), 1)
        self.assertTrue(changed[0]['id'].startswith('design.supply.'))
        self.assertIn('U2', changed[0]['subjects'])
        self.assertEqual(rows, design.evaluate(data))

    def test_scope_copy_safety_no_approval_and_file_guard(self):
        data = fixture()
        original = deepcopy(data)
        self.assertNotIn('execution', results(data)[0])
        fit, price = results(data, self.id())
        fit['rail']['evidence'][0]['source'] = 'changed'
        price['bounds']['lot_cny'] = 0
        fit, price = results(data, self.id())
        self.assertEqual((fit['execution'], price['execution']), ('reused', 'reused'))
        self.assertEqual(fit['rail']['evidence'][0]['source'], 'netlist A')
        self.assertEqual(price['bounds']['lot_cny'], 180)
        self.assertEqual(data, original)
        self.assertTrue(all(r['execution'] == 'ran' for r in results(data, self.id() + '2')))
        data['parts'][0]['datasheet'].update(source='manual.pdf', approved=True)
        for _ in range(2):
            fit, price = results(data, self.id())
            self.assertEqual(fit['execution'], 'ran')
            self.assertNotIn('approved', fit['manual'])
            self.assertEqual(price['execution'], 'reused')

    def test_delete_and_switch_rail_dependency(self):
        data = fixture()
        results(data, self.id())
        del data['requirements']['battery_v']
        fit, _ = results(data, self.id())
        self.assertEqual(fit['execution'], 'ran')
        self.assertIn('question', fit)
        data['parts'][0]['supply'] = dict(topology='regulated', output_v=5)
        fit, _ = results(data, self.id())
        self.assertEqual(fit['status'], 'conditional')
        data['requirements']['battery_v'] = 3
        self.assertEqual(results(data, self.id())[0]['execution'], 'reused')
        data['parts'][0]['datasheet']['source'] = 'amended'
        self.assertEqual(results(data, self.id())[0]['execution'], 'ran')

    def test_complete_keeps_original_limit_by_default(self):
        data = dict(parts=[dict(ref=f'U{i}') for i in range(50)])
        legacy = design.evaluate(data)
        self.assertEqual(len(legacy), 40)
        self.assertEqual(legacy[-1]['id'], 'design.limit')
        full = design.evaluate(data, complete=True)
        self.assertEqual(len(full), 100)
        self.assertEqual(len({row['id'] for row in full}), 100)
        self.assertEqual(full[:39], legacy[:39])
        self.assertEqual(len(design.evaluate(data, complete=True, scope=self.id())), 100)

    def test_old_design_contract(self):
        data = design.example()
        old = deepcopy(data)
        rows = design.evaluate(data)
        self.assertEqual(rows, json.loads(json.dumps(rows, allow_nan=False)))
        self.assertEqual(data, old)
        fit, price = results(data)
        self.assertEqual(fit['status'], 'refuted')
        self.assertEqual(price['bounds']['lot_cny'], 96)
        self.assertIn('仅作估算', price['reason'])
        data['parts'][0]['datasheet']['recommended_v'] = [3, 3.6]
        self.assertEqual(results(data)[0]['status'], 'conditional')
