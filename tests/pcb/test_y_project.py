"""Identical per-project snapshot and options required across preview and apply."""
from importlib.util import find_spec
import unittest

from tests.pcb import test_pcb


@unittest.skipUnless(find_spec('shapely'), 'requires requirements-pcb.txt')
class ProjectSchedule(unittest.TestCase):
    setUp,setup_board,call=(getattr(test_pcb.PCB,k) for k in ('setUp','setup_board','call'))

    def test_preview_apply_and_rebind(self):
        raw=self.pcb.read_bytes()
        opts=dict(movable=['R1'],iterations=1,budget=400,
                  strategy=dict(roles={'J1':'connector'}),
                  electrical=[dict(kind='bypass',refs=['J1','R1'],source='synthetic',max_mil=65)],
                  adaptive=dict(goal='compare', policy='adaptive',budget={'steps':400}))
        preview=self.call(options=opts)
        self.assertTrue(preview['steps'])
        self.assertEqual(preview['scheduling']['stats']['independent_audits'],1)
        self.assertFalse(preview['authorized'])
        self.assertLessEqual(preview['spent'],400)
        changed=dict(opts,adaptive={'goal':'compare','policy':'full'})
        with self.assertRaises(ValueError):
            self.call('pcb_apply',options=changed,plan_id=preview['id'])
        saved=self.call('pcb_apply',options=opts,plan_id=preview['id'])
        self.assertFalse(saved['authorized'])
        self.assertEqual(saved['quality'],preview['result'])
        self.assertEqual(self.pcb.read_bytes(),raw)

    def test_no_implicit_write_or_forged_policy(self):
        opts={'adaptive':dict(goal='blocker',policy='adaptive')}
        view=self.call(options=opts)
        self.assertEqual(view['spent'],0)
        self.assertFalse(view['steps'])
        with self.assertRaises(ValueError):
            self.call('pcb_apply',options=opts,plan_id=view['id'])
        with self.assertRaises(ValueError):
            self.call(options={'adaptive':dict(authorized=True)})

    def test_per_net_width_and_intersection_of_fab_limits(self):
        from reda import caba
        from reda.pcb import strategy
        params=strategy.example()
        opts=params['options']
        opts.update(net_widths={'ADC':4})
        request=dict(params,mode='strategy',adaptive=dict(goal='compare',policy='adaptive'))
        plan=caba.evaluate(request)
        self.assertEqual(plan['processes'][0]['status'],'CONFLICT')
        self.assertEqual(plan['processes'][0]['spent'],0)
        self.assertEqual(plan['processes'][0]['margins']['min_width_mil'],-1)
        opts.update(width=4,net_widths={'ADC':6})
        self.assertEqual(caba.evaluate(request)['preferred_process'],'A')
        opts.update(fab_limits={'min_width_mil':8,'max_aspect':6})
        self.assertIsNone(caba.evaluate(request)['preferred_process'])
        src=opts['strategy']['processes'][0]
        self.assertEqual(strategy._limits(opts,src)['max_aspect'],6)
        self.assertEqual(strategy._limits(opts,src)['min_width_mil'],8)
