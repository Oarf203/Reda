"""Y-16 holdouts. Synthetic declarations and copper only, no native EDA or sign-off."""
from copy import deepcopy
from importlib.util import find_spec
import unittest

from reda import caba
from reda.knowledge import power
from reda.pcb import strategy


def compare(data, mode, steps):
    options = dict(goal='compare', budget=dict(steps=steps, external_calls=0, money=0))
    return [caba.evaluate(dict(deepcopy(data), mode=mode, adaptive=dict(options, policy=policy)))
            for policy in ('full', 'adaptive')]


class PreflightHoldout(unittest.TestCase):
    def review(self, data):
        full, local = compare(data, 'knowledge', 1)
        for key in ('status', 'findings', 'blockers', 'summary', 'selected', 'graph', 'skipped'):
            self.assertEqual(full[key], local[key], key)
        for report in (full, local):
            self.assertFalse(report['authorized'])
            self.assertEqual(report['production'], 'BLOCKED')
            self.assertEqual(report['scheduling']['pending'], [])
        checks = local['scheduling']['tasks'][0]['checks']
        return {row['id']: row['status'] for row in local['findings']}, checks

    def test_pair_and_independent_signal_with_empty_change_hint(self):
        board = power.example()
        data = dict(snapshot='y16-signal', power=board, changed=[],
                    graph=dict(complete=True, edges=[{'from': 'DN', 'to': 'J1', 'kind': 'signal'}]))
        points = [[2, 2, 'Top'], [8, 2, 'Top']]
        for pin, at in zip(('U2.S', 'J1.S'), points):
            board['pads'][pin] = dict(net='SENSE', at=at)
        board['paths']['sense'] = {'net': 'SENSE', 'from': 'U2.S', 'to': 'J1.S', 'points': points}
        board['signals'].append(dict(path='sense', kind='sensitive', require_continuity=True,
                                     source='synthetic sense reference'))
        initial, _ = self.review(data)
        self.assertEqual(initial['power.reference.1'], 'conditional')
        self.assertEqual(initial['power.skew.0'], 'conditional')
        _, repeated = self.review(data)
        self.assertGreater(repeated['hits'], 0)

        board['paths']['DN']['points'].insert(1, [3, 4.75, 'Top'])
        skewed, checks = self.review(data)
        self.assertEqual(skewed['power.skew.0'], 'refuted')
        self.assertGreater(checks['hits'], 0)
        self.assertGreater(checks['computed'], 0)
        board['stackup']['layers'][1]['voids_mm'].append([4, 1.9, 5, 2.1])
        cut, _ = self.review(data)
        self.assertEqual(cut['power.reference.1'], 'refuted')
        self.assertEqual(cut['power.reference.0'], initial['power.reference.0'])

        del board['paths']['DN']
        missing, checks = self.review(data)
        self.assertEqual(missing['power.skew.0'], 'unknown')
        self.assertEqual(missing['power.reference.0'], 'unknown')
        self.assertEqual(missing['power.reference.1'], 'refuted')
        self.assertEqual(checks['bypassed'], 1)
        self.assertEqual(checks['hits'], 0)


def fixture():
    data = strategy.example()
    options = data['options']
    options['strategy']['processes'] = []
    options.update(movable=[], mounts_mm=[], budget=320, electrical=[
        dict(kind='timing', net='ADC', max_mil=310, source='synthetic ADC length')])
    return data


def pair_fixture(*, wired=False):
    data = fixture()
    board, options = data['board'], data['options']
    pair = ['LINK_P', 'LINK_N']
    options.update(pairs=[pair], gap=16, planes={'1': [[0, 0, 400, 240]]})
    for ref, x in (('U7', 40), ('J7', 340)):
        board['parts'][ref] = [x, 47]
        for net, y in zip(pair, (36, 58)):
            board['pads'].append(dict(ref=ref, pin=net, net=net, center=[x, y],
                                      size=[10, 10], layers=[1]))
    board['traces'].append(dict(net='ADC', layer=1, width=6, points=[[40, 90], [340, 90]]))
    if wired:
        for net, y in zip(pair, (36, 58)):
            board['traces'].append(dict(net=net, layer=1, width=6, points=[[40, y], [340, y]]))
    else:
        options['route'] = pair[:]
    return data


@unittest.skipUnless(find_spec('shapely'), 'requires requirements-pcb.txt')
class StrategyHoldout(unittest.TestCase):
    def review(self, data, *, selected=True):
        from reda.pcb.audit import audit
        budget = data['options']['budget']
        full, local = compare(data, 'strategy', budget)
        for report in (full, local):
            self.assertIn('result', report, report['gaps'])
            self.assertFalse(report['authorized'])
            self.assertNotEqual(report['status'], 'PASS')
            self.assertEqual(report['native_drc'], 'UNVERIFIED')
            self.assertLessEqual(report['spent'], budget)
            self.assertEqual(bool(report['selected']), selected, report['gaps'])
            schedule = report['scheduling']
            self.assertEqual(schedule['differences'], [])
            self.assertEqual(schedule['stats']['independent_audits'], int(selected))
            self.assertTrue(report['versions'])
            for trial in report['versions']:
                if 'recheck' in trial:
                    self.assertTrue(trial['recheck']['consistent'], trial)
        self.assertEqual(full['scheduling']['stats']['reused'], 0)
        self.assertEqual(set(full['engines']) - set(local['engines']),
                         set(local['scheduling']['skipped']))
        for key in ('baseline', 'status', 'result', 'selected_engine', 'steps', 'gaps', 'recheck'):
            self.assertEqual(full[key], local[key], key)
        for name, engine in local['engines'].items():
            for key in ('candidate', 'quality', 'issues', 'margin_mil'):
                self.assertEqual(full['engines'][name][key], engine[key], (name, key))

        # Rebuild from plain input traces without the strategy replay helper or shared index.
        board = deepcopy(data['board'])
        for step in local['steps']:
            self.assertNotIn(step['net'], board['locked_nets'])
            if step['op'] == 'remove_routes':
                board['traces'] = [t for t in board['traces'] if t['net'] != step['net']]
            else:
                self.assertEqual(step['op'], 'route_pcb')
                board['traces'].append({k: step[k] for k in ('net', 'points', 'layer', 'width')})
        self.assertEqual(audit(*strategy._board(board, data['options'])), local['result'])
        if selected:
            self.assertEqual(local['recheck']['mode'], 'incremental')
            self.assertIn('HOLD', local['recheck']['reused'])
            self.assertGreater(local['scheduling']['stats']['reused'], 0)
        else:
            self.assertEqual(local['steps'], [])
            self.assertEqual(local['result'], local['baseline'])
            self.assertFalse(any(v['eligible'] for v in local['versions']))
        return local

    def test_three_terminal_clock_and_adc(self):
        data = fixture()
        board = data['board']
        for i, x in enumerate((58, 174, 312)):
            ref = f'TP{i}'
            board['parts'][ref] = [x, 132]
            board['pads'].append(dict(ref=ref, pin='1', net='AUX_CLK', center=[x, 132],
                                      size=[10, 10], layers=[1]))
        data['options']['route'].append('AUX_CLK')
        report = self.review(data)
        self.assertEqual(set(report['baseline']['open']), {'AUX_CLK', 'ADC'})
        self.assertEqual(report['result']['open'], [])
        self.assertEqual(report['result']['nets']['AUX_CLK']['pins'], 3)
        self.assertIn('AUX_CLK 无参考平面证据', report['result']['unknown'])
        self.assertEqual(report['result']['status'], 'UNVERIFIED')

    def test_pair_with_two_unchanged_nets(self):
        report = self.review(pair_fixture())
        self.assertEqual(report['recheck']['reused'], ['ADC', 'HOLD'])
        self.assertEqual(report['result']['groups'][0]['gap_mil'], [16, 16])
        self.assertEqual(report['result']['groups'][0]['skew_mil'], 0)
        self.assertIn('差分阻抗', str(report['gaps']))

    def test_reroute_clears_old_contact_and_rechecks_pair(self):
        data = pair_fixture(wired=True)
        # Only the old ADC copper touches LINK_N. LINK_P enters via the pair dependency.
        adc = next(t for t in data['board']['traces'] if t['net'] == 'ADC')
        adc['points'][1:1] = [[130, 90], [130, 58], [230, 58], [230, 90]]
        data['options']['reroute'] = ['ADC']
        report = self.review(data)
        self.assertIn('ADC / LINK_N 铜箔相交', report['baseline']['failures'])
        self.assertEqual(report['steps'][0]['op'], 'remove_routes')
        self.assertEqual(report['recheck']['changed'], ['ADC'])
        self.assertEqual(report['recheck']['affected'], ['ADC', 'LINK_N', 'LINK_P'])
        self.assertEqual(report['result']['failures'], [])

    def test_delete_and_restore_pair_leg_linked_to_length_group(self):
        from reda.pcb.audit import audit
        data = pair_fixture(wired=True)
        data['options']['groups'] = [['LINK_P', 'ADC']]
        wired, rules = strategy._board(data['board'], data['options'])
        traces = data['board']['traces']
        traces[:] = [t for t in traces if t['net'] != 'LINK_N']
        broken, _ = strategy._board(data['board'], data['options'])
        for before, after in ((wired, broken), (broken, wired)):
            with self.subTest(deleted=after is broken):
                full = audit(after, rules)
                check = strategy.recheck_local(before, after, rules, full)
                self.assertEqual(check['changed'], ['LINK_N'])
                self.assertEqual(check['affected'], ['ADC', 'LINK_N', 'LINK_P'])
                self.assertEqual(check['reused'], ['HOLD'])
                self.assertTrue(check['consistent'], check)
                self.assertEqual(full['open'], ['LINK_N'] if after is broken else [])
                self.assertEqual(full['groups'][0]['skew_mil'], None if after is broken else 0)

    def test_split_reference_rejects_pair_and_invalidates_partitions(self):
        from reda.pcb.audit import audit
        data = pair_fixture()
        data['options']['planes']['1'] = [[0, 0, 145, 240], [155, 0, 400, 240]]
        rejected = self.review(data, selected=False)
        self.assertIn('跨参考平面缺口', str(rejected['gaps']))
        wired = pair_fixture(wired=True)
        before, old = strategy._board(wired['board'], wired['options'])
        self.assertFalse(audit(before, old)['failures'])
        wired['options']['planes'] = data['options']['planes']
        after, new = strategy._board(wired['board'], wired['options'])
        full = audit(after, new)
        check = strategy.recheck_local(before, after, new, full, previous_rules=old)
        self.assertEqual(check['mode'], 'full')
        self.assertEqual(check['reused'], [])
        self.assertTrue(check['consistent'])
        self.assertIn('LINK_P 跨参考平面缺口', full['failures'])
