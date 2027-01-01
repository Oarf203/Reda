"""Structural work-count checks for Y previews. No clock or benchmark."""
from copy import deepcopy
import unittest
from unittest.mock import patch

from reda import caba, knowledge
from reda.knowledge import power, production, relations


class PreviewReuse(unittest.TestCase):
    def test_warm_skips_projection_and_domain_encoding(self):
        data = power.example()
        rows, cold = relations.incremental('power', data, self.id())
        rows[0]['rules'].clear()
        with patch.object(power, '_projection', wraps=power._projection) as project, \
                patch.object(relations, '_encode', wraps=relations._encode) as encode:
            warm, stats = relations.incremental('power', deepcopy(data), self.id())
        project.assert_not_called()
        self.assertFalse(any(type(c.args[0]) is dict for c in encode.call_args_list))
        self.assertEqual(warm, power.evaluate(data))
        self.assertEqual(stats, dict(hits=cold['computed'], computed=0, bypassed=0))

    def test_local_limit_edit_skips_unrelated_dependency_construction(self):
        data = production.example()
        _, cold = relations.incremental('production', data, self.id())
        data['thermal'][0]['limit_c'] = 200
        with patch.object(production, '_candidates', wraps=production._candidates) as nets, \
                patch.object(production, '_probe_model', wraps=production._probe_model) as probe, \
                patch.object(production, '_assembly_tasks', wraps=production._assembly_tasks) as bodies:
            rows, stats = relations.incremental('production', data, self.id())
        nets.assert_not_called()
        probe.assert_not_called()
        bodies.assert_not_called()
        self.assertEqual(stats, dict(hits=cold['computed'] - 1, computed=1, bypassed=0))
        self.assertEqual(rows, production.evaluate(data))
        rows[-1]['subjects'].clear()
        self.assertEqual(relations.incremental('production', data, self.id())[0],
                         production.evaluate(data))
        data['bodies'][0]['rect_mm'] = [20, 20, 25, 25]
        data['test_points'][0]['net'] = 'BOOT'
        rows, stats = relations.incremental('production', data, self.id())
        self.assertGreater(stats['computed'], 1)
        self.assertEqual(rows, production.evaluate(data))

    def test_route_geometry_is_encoded_once_and_invalidates_consumers(self):
        data = power.example()
        relations.incremental('power', data, self.id())
        data['paths']['feed']['points'][1][0] = 1e-12
        with patch.object(relations._Tasks, 'digest', wraps=relations._Tasks.digest) as digest:
            rows, stats = relations.incremental('power', data, self.id())
        self.assertEqual(stats['computed'], 3)
        self.assertEqual(rows, power.evaluate(data))
        points = data['paths']['feed']['points']
        def occurrences(value):
            if type(value) is list:
                return int(value == points) + sum(map(occurrences, value))
            return 0

        self.assertEqual(sum(occurrences(c.args[0]) for c in digest.call_args_list), 1)

    def test_one_fixture_check_per_populated_net(self):
        data = production.example()
        point = data['test_points'][0]
        data['test_points'] = [dict(point, ref=f'TP{i}') for i in range(64, 0, -1)]
        for fixture in (data['probe'], None):
            data['probe'] = fixture
            with patch.object(production, '_probe_model', wraps=production._probe_model) as probe:
                rows = production.evaluate(data)
            probe.assert_called_once_with(fixture)
            nets = {r['subjects'][0]: r for r in rows if r['id'].startswith('production.probe.')}
            self.assertEqual(nets['BOOT']['status'], 'refuted')
            self.assertEqual(nets['GND']['subjects'], ['GND', 'TP1'])
            self.assertEqual(nets['GND']['status'], 'refuted' if fixture else 'unknown')
            self.assertEqual(rows, relations.incremental('production', data, self.id())[0])

    def test_probe_removal_cannot_reuse_previous_contacts(self):
        data = production.example()
        relations.incremental('production', data, self.id())
        probe = data.pop('probe')
        rows, stats = relations.incremental('production', data, self.id())
        self.assertEqual(rows, production.evaluate(data))
        self.assertEqual(stats['bypassed'], 1)
        data['probe'] = probe
        self.assertEqual(relations.incremental('production', data, self.id())[1]['hits'], 0)

    def test_typed_edits_and_guard_reopen(self):
        data = production.example()
        item = data['thermal'][0]
        for value in (0, 0.0, -0.0, False, 0):
            item['limit_c'] = value
            rows, stats = relations.incremental('production', data, self.id())
            self.assertEqual(rows, production.evaluate(data))
            self.assertGreater(stats['computed'], 0)
            self.assertEqual(stats['bypassed'], int(value is False))
        data['windows'][0]['source'] = 'new.pdf'
        self.assertEqual(relations.incremental('production', data, self.id())[1]['bypassed'], 1)

    def test_preview_never_reuses_mandatory_or_acceptance_results(self):
        data = dict(knowledge.example(), snapshot=self.id(), mode='knowledge')
        data['checks'][0]['measurement']['snapshot'] = self.id()

        def run(goal):
            return caba.evaluate(dict(data, adaptive=dict(goal=goal, policy='adaptive')))

        run('compare')
        data['checks'][0]['measurement']['interval'] = [3, 4]
        warm = run('compare')
        self.assertGreater(warm['scheduling']['stats']['subtask_hits'], 0)
        self.assertIn('check.space', warm['blockers'])
        fresh = run('acceptance')
        self.assertEqual(fresh['scheduling']['stats']['subtask_hits'], 0)
        self.assertEqual(warm['findings'], fresh['findings'])
        self.assertFalse(warm['authorized'])
        self.assertEqual(warm['production'], 'BLOCKED')
