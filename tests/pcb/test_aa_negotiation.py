"""Synthetic PCB fixtures. No projects, files or native EDA tools required."""
from importlib.util import find_spec
import json
import unittest

from reda.pcb import strategy


def fixture(nets, **extra):
    parts = {}
    pads = []
    for net,points in nets.items():
        for i,xy in enumerate(points):
            ref = net+str(i)
            parts[ref] = list(xy[:2])
            pads.append(dict(ref=ref,pin='1',net=net,center=parts[ref],
                             size=[8,8],layers=list(xy[2:] or [1])))
    return dict(outline=[0,0,300,220],parts=parts,pads=pads,**extra)


def crossing(edge=50):
    return fixture({'A':[(14,110),(286,110)],'B':[(150,edge),(150,220-edge)]})


@unittest.skipUnless(find_spec('shapely'),'requires requirements-pcb.txt')
class Negotiation(unittest.TestCase):
    def run_case(self,data,*,mode='standard',rounds=2,engine='astar',budget=2000,
                 variant=0,index=False,**opts):
        from reda.pcb import negotiation
        from reda.pcb.audit import audit
        from reda.pcb.geometry import CopperIndex
        opts.setdefault('signal_layers',[1])
        base,r = strategy._board(data,opts)
        if index:
            base._index = CopperIndex(base)
        work = base.clone()
        log = {}
        money = [budget]
        r.update(_aa=dict(mode=mode,rounds=rounds),_aa_log=log,engine=engine)
        steps,misses = negotiation.route(work,r,variant,money)
        self.assertGreaterEqual(money[0],0)
        self.assertEqual(log['spent'],budget-money[0])
        self.assertLessEqual(len(steps)+len(r['reroute']),64)
        self.assertTrue(all(s['op'] in ('route_pcb','add_via') for s in steps))
        self.assertTrue(all(a is b for a,b in zip(base.copper,work.copper)))
        replay = strategy._replay(base,steps)
        self.assertEqual(work.copper,replay.copper)
        report = audit(replay,r)
        if not misses:
            self.assertFalse(report['failures'])
        json.dumps(log,allow_nan=False)
        return steps,misses,log,report

    def test_tree_taps_real_trunk(self):
        data = fixture({'N':[(30,90),(150,170),(270,90),(90,40)]})
        for engine in ('astar','channel'):
            for mode in ('light','standard','full'):
                with self.subTest(engine=engine,mode=mode):
                    result = self.run_case(data,engine=engine,mode=mode,net_widths={'N':10})
                    steps,misses,log,report = result
                    self.assertFalse(misses)
                    self.assertEqual((log['trees'],log['tree_taps']),(1,2))
                    self.assertEqual(report['length_mil'],370)
                    self.assertTrue(all(s['width']==10 for s in steps))
                    self.assertGreater(log['capacity_checks'],0)
                    self.assertEqual(result,self.run_case(data,engine=engine,mode=mode,
                                                         net_widths={'N':10},index=True))

    def test_local_repair_and_history(self):
        data = crossing()
        first,misses,_,_ = self.run_case(data,engine='channel',rounds=0)
        self.assertTrue(misses)
        self.assertEqual([s['net'] for s in first],['A'])
        result = self.run_case(data,engine='channel')
        steps,misses,log,report = result
        self.assertFalse(misses)
        self.assertEqual([s['net'] for s in steps],['B','A'])
        self.assertEqual((log['ripups'],log['repairs']),(1,1))
        self.assertGreater(log['history_cells'],0)
        self.assertFalse(report['open'])
        self.assertEqual(result,self.run_case(data,engine='channel'))

    def test_unsatisfiable_swap_rolls_back(self):
        data = crossing(14)
        first = self.run_case(data,engine='channel',rounds=0)[0]
        steps,misses,log,report = self.run_case(data,engine='channel',budget=4000)
        self.assertTrue(misses)
        self.assertEqual(steps,first)
        self.assertGreater(log['rollbacks'],0)
        self.assertGreater(log['history_hits'],0)
        self.assertEqual(log['repairs'],0)
        self.assertEqual(report['open'],['B'])

    def test_critical_first_and_protected(self):
        for variant in (0,1,2):
            steps,misses,log,_ = self.run_case(crossing(14),classes={'B':'clock'},
                                               engine='channel',variant=variant)
            self.assertTrue(misses)
            self.assertEqual([s['net'] for s in steps],['B'])
            self.assertEqual(log['critical'],['B'])
            self.assertEqual(log['ripups'],0)

    def test_fixed_copper_locks_and_caller_reroute(self):
        data = fixture({'A':[(20,40),(280,40)],'B':[(20,90),(280,90)],
                        'C':[(20,150),(280,150)]},locked_nets=['B'],
                       traces=[dict(net='A',points=[[20,40],[280,40]],width=6,layer=1)])
        steps,misses,log,_ = self.run_case(data,route=['A','B'],reroute=['C'],index=True)
        self.assertEqual(len(misses),2)
        self.assertEqual([s['net'] for s in steps],['C'])
        self.assertEqual(log['attempts'],1)

    def test_pair_atomic_even_if_only_one_rail_requested(self):
        data = fixture({'P':[(30,90),(270,90)],'N':[(30,114),(270,114)]})
        opts = dict(route=['P'],pairs=[['P','N']],net_widths={'P':12,'N':8},gap=14)
        steps,misses,_,_ = self.run_case(data,**opts)
        self.assertFalse(misses)
        self.assertEqual([s['width'] for s in steps],[12,8])
        for params in (dict(budget=1),dict(keepouts=[[110,108,150,123]]),
                       dict(fab_limits={'min_width_mil':9})):
            steps,misses,_,_ = self.run_case(data,**params,**opts)
            self.assertTrue(misses)
            self.assertFalse(steps)
        data['locked_nets'] = ['N']
        self.assertFalse(self.run_case(data,**opts)[0])

    def test_wide_reference_and_via(self):
        data = fixture({'S':[(30,90),(270,90,2)]})
        opts = dict(signal_layers=[1,2],reference_nets=['S'],net_widths={'S':12})
        steps,misses,log,_ = self.run_case(data,**opts)
        self.assertFalse(steps)
        self.assertIn('参考平面',str(misses))
        self.assertEqual(log['spent'],0)
        planes = {k:[[0,0,300,220]] for k in ('1','2')}
        steps,misses,_,report = self.run_case(data,planes=planes,**opts)
        self.assertFalse(misses)
        self.assertEqual(report['vias'],1)
        self.assertEqual([s['width'] for s in steps if 'width' in s],[12,12])

    def test_capacity_favors_free_layer_before_a_hard_collision(self):
        # The top route is legal but has only one lane between fixed rails.
        data = fixture({'S':[(25,104,1,2),(275,104,1,2)],
                        'X':[(30,35)], 'Y':[(30,175)]},
                       traces=[dict(net=n,points=[[55,y],[245,y]],layer=1,width=6)
                               for n,y in [('X',91),('Y',117)]])
        for engine in ('astar','channel'):
            steps,misses,_,_ = self.run_case(data,signal_layers=[1,2],engine=engine)
            self.assertFalse(misses)
            self.assertEqual([s['layer'] for s in steps],[2])
            top,misses,_,_ = self.run_case(data,engine=engine)
            self.assertFalse(misses)
            self.assertEqual(top[0]['layer'],1)

    def test_reference_gap_and_fanout_use_real_width(self):
        data = fixture({'S':[(25,90),(275,90)]})
        opts = dict(reference_nets=['S'],net_widths={'S':14},fanout={'S0':[20,0]},
                    planes={'1':[[0,0,300,95],[0,95,90,220],[200,95,300,220]]})
        steps,misses,_,_ = self.run_case(data,**opts)
        self.assertFalse(misses)
        self.assertEqual(steps[0]['points'],[[25,90],[45,90]])
        self.assertGreater(len(steps[1]['points']),2)
        self.assertTrue(all(s['width']==14 for s in steps))

    def test_astar_repair_leaves_unrelated_new_copper_alone(self):
        data = fixture({'A':[(14,110),(286,110)],'B':[(150,50),(150,170)],
                        'AA':[(25,18),(80,18)]})
        first = self.run_case(data,rounds=0)[0]
        steps,misses,log,_ = self.run_case(data)
        self.assertFalse(misses)
        self.assertEqual(log['ripups'],1)
        self.assertEqual([s for s in steps if s['net']=='AA'],
                         [s for s in first if s['net']=='AA'])

    def test_insufficient_budget_and_failed_branch_leave_no_stubs(self):
        data = fixture({'M':[(30,90),(270,90),(150,170)]})
        for limits in (dict(budget=0),dict(budget=1),dict(keepouts=[[0,125,300,140]])):
            steps,misses,_,_ = self.run_case(data,**limits)
            self.assertTrue(misses)
            self.assertFalse(steps)
        steps,misses,_,_ = self.run_case(data,fanout={'M0':[20,0]},budget=1)
        self.assertTrue(misses)
        self.assertFalse(steps)

    def test_operation_limit_reserves_caller_removal(self):
        # 65 pins need 64 branches. The pre-recorded removal occupies a slot.
        pins = [(20+25*(i%11),30+30*(i//11)) for i in range(65)]
        data = fixture({'N':pins})
        steps,misses,log,_ = self.run_case(data,reroute=['N'])
        self.assertTrue(misses)
        self.assertFalse(steps)
        self.assertEqual(log['spent'],0)

    def test_cancellation_never_publishes_a_partial_job(self):
        from unittest.mock import patch
        from reda.pcb import negotiation,router
        board,r = strategy._board(crossing(),dict(signal_layers=[1]))
        before = board.copper.copy()
        r.update(_aa=dict(mode='full',rounds=2),_aa_log={})
        emit = router.emit
        def cancel(*args):
            emit(*args)
            raise InterruptedError
        budget = [100]
        with patch.object(router,'emit',cancel),self.assertRaises(InterruptedError):
            negotiation.route(board,r,0,budget)
        self.assertEqual(board.copper,before)
        self.assertLess(budget[0],100)
