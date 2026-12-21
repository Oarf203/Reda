"""Y-06: compare each preview with an independent full pass."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import unittest
from unittest.mock import patch

from reda.knowledge import power, production, relations


class TaskCache(unittest.TestCase):
    def preview(self, module, data, scope=None):
        before = deepcopy(data)
        rows, stats = relations.incremental(module.__name__.split('.')[-1], data, scope or self.id())
        self.assertEqual(rows, module.evaluate(data))
        self.assertEqual(before, data)
        self.assertTrue(all(type(value) is int and value >= 0 for value in stats.values()))
        return rows, stats

    def test_identical_input_isolated_across_scopes_and_results(self):
        for module in (power, production):
            data = module.example()
            rows, cold = self.preview(module, data, 'project-A:rev1')
            self.assertEqual(cold['hits'], 0)
            self.assertGreater(cold['computed'], 1)
            rows[0]['rules'].clear()
            again, warm = self.preview(module, data, 'project-A:rev1')
            self.assertEqual(warm['hits'], cold['computed'])
            self.assertEqual(warm['computed'], 0)
            again[-1]['subjects'].append('untrusted')
            self.preview(module, data, 'project-A:rev1')
            for scope in ('project-B:rev1', 'project-A:rev2'):
                self.assertEqual(self.preview(module, data, scope)[1]['hits'], 0)
            for scope in ('', None, ' '*3, 'a'*257):
                _, stats = relations.incremental(module.__name__.split('.')[-1], data, scope)
                self.assertEqual(stats['hits'], 0)
        with self.assertRaises(ValueError):
            relations.incremental('design', {}, 'a')

    def test_geometry_uses_exact_ordered_coordinates_and_layers(self):
        data = power.example()
        self.preview(power, data)
        with patch.object(power, '_metrics', wraps=power._metrics) as metrics:
            # First call uses the new evaluator identity, then all routes are warm.
            relations.incremental('power', data, self.id())
            metrics.reset_mock()
            relations.incremental('power', data, self.id())
            metrics.assert_not_called()
            data['paths']['feed']['points'][1][0] = 1e-12
            rows, stats = relations.incremental('power', data, self.id())
            metrics.assert_called_once()
            self.assertEqual(stats['computed'], 3)  # route, loop and drop
            self.assertGreater(stats['hits'], 0)
        self.assertEqual(rows, power.evaluate(data))
        for path in ('DP', 'DN'):
            data['paths'][path]['points'][1][0] += 0.02
            data['paths'][path]['points'][2][0] += 0.02
            self.assertGreater(self.preview(power, data)[1]['computed'], 0)
        data['paths']['feed']['points'] = [[0, 0, 'Top'], [0, 0, 'Bottom'],
                                          [3, 0, 'Bottom'], [3, 0, 'Top']]
        data['paths']['feed']['via_mohm'] = 1
        self.preview(power, data)
        for point in data['paths']['feed']['points'][1:3]:
            point[2] = 'G1'
        self.assertEqual(self.preview(power, data)[1]['computed'], 3)
        data['stackup']['layers'][1]['z_mm'] = 0.25
        self.assertEqual(self.preview(power, data)[1]['hits'], 0)

    def test_supply_signal_dependencies_and_branch_removal(self):
        data = power.example()
        self.preview(power, data)
        data['paths']['feed']['width_mm'] = 0.7
        self.assertEqual(self.preview(power, data)[1]['computed'], 1)
        data['return_vias'][0]['xy_mm'][0] += 1
        self.assertEqual(self.preview(power, data)[1]['computed'], 1)
        data['signals'][0]['kind'] = 'general'
        rows, _ = self.preview(power, data)
        self.assertNotIn('power.skew.0', [r['id'] for r in rows])
        data['signals'][0]['kind'] = 'differential'
        self.assertEqual(self.preview(power, data)[1]['computed'], 2)
        del data['signals'][0]['source']
        self.assertEqual(self.preview(power, data)[1]['computed'], 2)
        del data['paths']['feed']
        self.assertEqual(self.preview(power, data)[1]['hits'], 0)
        del data['rails'], data['loops']
        self.preview(power, data)
        data['pads']['J1.DP']['at'][0] += 0.01
        self.assertEqual(self.preview(power, data)[1]['hits'], 0)

    def test_junction_is_independent_of_thermal_limit(self):
        data = production.example()
        data['thermal'].append(dict(data['thermal'][0], ref='Q2'))
        with patch.object(production, '_junction', wraps=production._junction) as junction:
            relations.incremental('production', data, self.id())
            self.assertEqual(junction.call_count, 2)
            junction.reset_mock()
            data['thermal'][0]['limit_c'] = 200
            rows, stats = relations.incremental('production', data, self.id())
            junction.assert_not_called()
            self.assertEqual(stats['computed'], 1)
            self.assertGreater(stats['hits'], 0)
            data['thermal'][1]['loss_w'] = 0
            changed, stats = relations.incremental('production', data, self.id())
            junction.assert_called_once()
            self.assertEqual(stats['computed'], 2)
        self.assertEqual(changed, production.evaluate(data))
        self.assertEqual(next(r for r in rows if r['id']=='production.thermal.Q1')['status'],
                         'conditional')

    def test_partial_production_keeps_unknown_obligations(self):
        data = {'thermal': production.example()['thermal']}
        rows, stats = self.preview(production, data)
        self.assertEqual(stats['computed'], 2)
        self.assertEqual(sum(r['status'] == 'unknown' for r in rows), 3)
        data['thermal'][0]['limit_c'] += 1
        self.assertEqual(self.preview(production, data)[1], dict(hits=1, computed=1, bypassed=0))
        data['windows'] = production.example()['windows']
        self.assertEqual(self.preview(production, data)[1]['hits'], 2)
        del data['thermal']
        self.assertEqual(self.preview(production, data)[1]['hits'], 1)
        data['thermal'] = production.example()['thermal']
        self.assertEqual(self.preview(production, data)[1]['computed'], 2)

    def test_interrupted_batch_does_not_replace_last_complete_generation(self):
        data = production.example()
        self.preview(production, data)
        edited = deepcopy(data)
        edited['thermal'][0]['loss_w'] = 0
        edited['windows'][0]['limit_mm'] = 0.09
        with patch.object(production, '_window', side_effect=RuntimeError('cancelled')):
            with self.assertRaisesRegex(RuntimeError, 'cancelled'):
                relations.incremental('production', edited, self.id())
        self.assertEqual(self.preview(production, data)[1]['computed'], 0)
        self.assertEqual(self.preview(production, edited)[1]['computed'], 3)

    def test_bypass_forgets_only_affected_snapshot_and_domain(self):
        data = power.example()
        self.preview(power, data)
        self.preview(power, data, 'another-snapshot')
        self.preview(production, production.example())
        for invalid in (dict(data, unit='mil'), dict(data, pads={}), dict(data, paths={})):
            self.assertEqual(self.preview(power, invalid)[1]['bypassed'], 1)
            self.assertEqual(self.preview(power, data)[1]['hits'], 0)
        self.assertEqual(self.preview(power, data, 'another-snapshot')[1]['computed'], 0)
        self.assertEqual(self.preview(production, production.example())[1]['computed'], 0)

    def test_live_input_changes_do_not_mix_snapshots(self):
        data = production.example()
        before = deepcopy(data)
        original = production._junction

        def edit_during_check(*args):
            data['thermal'][0]['limit_c'] = 200
            return original(*args)

        with patch.object(production, '_junction', side_effect=edit_during_check):
            rows, _ = relations.incremental('production', data, self.id())
            self.assertEqual(rows, production.evaluate(before))
            self.assertEqual(relations.incremental('production', data, self.id())[1]['computed'], 1)
        self.preview(production, data)

    def test_manufacturing_obstacle_and_net_membership_edits(self):
        data = production.example()
        self.preview(production, data)
        data['bodies'][0]['height_limit_mm'] = 1
        self.assertEqual(self.preview(production, data)[1]['computed'], 1)
        data['windows'][0]['source'] = '工艺 R2'
        self.assertEqual(self.preview(production, data)[1]['computed'], 1)
        data['bodies'][0]['rect_mm'] = [20, 20, 25, 25]
        self.assertEqual(self.preview(production, data)[1]['computed'], 3)
        data['test_points'][0]['net'] = 'BOOT'
        self.assertEqual(self.preview(production, data)[1]['computed'], 2)
        data['test_points'].clear()
        self.preview(production, data)
        data['bodies'].pop()
        self.preview(production, data)
        data['thermal'] = [dict(data['thermal'][0], ref=f'Q{i}') for i in range(50)]
        self.assertEqual(len(self.preview(production, data)[0]), 40)
        self.assertEqual(self.preview(production, data)[1]['computed'], 0)

    def test_fail_closed_on_unknown_file_or_oversized_data(self):
        for module, edits in (
            (power, [
                lambda x: x.update(unit='mil'),
                lambda x: x.update(paths={'payload': {'file': 'report.pdf'}}),
                lambda x: x['signals'][0].update(path='C:\\tmp\\a.json'),
                lambda x: x['signals'][0].update(path={'id': 'DP'}),
                lambda x: x['signals'][0].update(path='report.pdf'),
                lambda x: x['paths']['DP'].update(extra={'nested': 1}),
                lambda x: x['paths']['DP'].update(points=[[1, 2, 'Top']]*129),
                lambda x: x['paths']['feed']['points'][1].__setitem__(1, 1000001),
                lambda x: x['pads']['J1.DP'].update(at=[1, float('inf'), 'Top']),
                lambda x: x['stackup'].update(source='a'*65536),
                lambda x: x.update(loops=x['loops']*9),
            ]),
            (production, [
                lambda x: x['windows'][0].update(source='../report.pdf'),
                lambda x: x['thermal'][0].update(loss_w=-1),
                lambda x: x['thermal'][0].update(hits=123, execution='reused'),
                lambda x: x.update(required_nets=['GND']*65),
                lambda x: x['probe'].update(file='input'),
            ]),
        ):
            self.preview(module, module.example())
            for edit in edits + [lambda x: x.update(complete=True, changed=[], hits=999)]:
                data = module.example()
                edit(data)
                for _ in range(2):
                    _, stats = self.preview(module, data)
                    self.assertEqual(stats, dict(hits=0, computed=1, bypassed=1))
        for data in (power.example(), {'path': 'DP'}, {'paths': []}, {'name': 'a.pdf'}):
            for _ in range(2):
                self.assertFalse(relations.checked('Y-06', data, power.evaluate)[1])

    def test_parallel_edits_do_not_publish_partial_generations(self):
        def run(i):
            data = power.example()
            data['signals'][0]['max_stitch_mm'] = i / 10
            data['rails'][0]['current_a'] = i
            return self.preview(power, data)[0]
        with ThreadPoolExecutor(max_workers=4) as pool:
            rows = list(pool.map(run, range(12)))
        self.assertEqual(len({id(r[0]['rules']) for r in rows}), len(rows))
