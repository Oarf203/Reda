"""Y-11. Reproduce the 6 x 4 controlled barrier experiment with equal total caps."""
from importlib.util import find_spec
import unittest

from reda.pcb import strategy


@unittest.skipUnless(find_spec('shapely'),'requires requirements-pcb.txt')
class StrategyMatrix(unittest.TestCase):
    def test_barrier_replay(self):
        feasible=shorter=0
        for height in (65,90,110,140,165,215):
            for steps in (40,400,4000,40000):
                with self.subTest(height=height,steps=steps):
                    params=strategy.example()
                    options=params['options']
                    options.update(movable=[],mounts_mm=[],budget=steps,
                                   electrical=[dict(kind='isolation',area=[150,0,180,height],source='barrier')])
                    options['strategy']['processes']=[]
                    original=strategy.evaluate(params)
                    runs=original['engines']
                    astar,channel=runs['legacy_astar'],runs['legacy_channel']
                    advantage=(astar['candidate'] and channel['candidate'] and
                               astar['quality']['length_mil']<channel['quality']['length_mil'])
                    feasible+=bool(original['selected'])
                    shorter+=bool(advantage)
                    for goal in ('feasible','compare'):
                        result=strategy.evaluate(params,adaptive=dict(goal=goal,policy='adaptive',budget={'steps':steps}))
                        self.assertIn('scheduling',result,result.get('gaps'))
                        self.assertLessEqual(result['spent'],steps)
                        self.assertEqual(result['spent'],result['scheduling']['stats']['spent'])
                        self.assertFalse(result['authorized'])
                        self.assertEqual(result['native_drc'],'UNVERIFIED')
                        self.assertFalse(result['scheduling']['differences'])
                        if original['selected']:
                            self.assertTrue(result['selected'],result['gaps'])
                            self.assertEqual(result['scheduling']['stats']['independent_audits'],1)
                            if goal=='compare':
                                self.assertLessEqual(result['result']['length_mil'],original['result']['length_mil'])
                                if advantage:
                                    self.assertLess(result['result']['length_mil'],channel['quality']['length_mil'])
                                    self.assertTrue(result['scheduling']['frontier'])
        self.assertEqual((feasible,shorter),(14,7))
