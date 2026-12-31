"""Y-12. Synthetic, mil-based search and independent copper reconstruction."""
from copy import deepcopy
from importlib.util import find_spec
import unittest

from reda.pcb import strategy


def fixture(pitch=70):
    parts={'U1':[40,100],'C1':[260,100]}
    pads=[dict(ref=k,pin=pin,net=net,center=[xy[0],y],size=[10,10],layers=[1])
          for k,xy in parts.items() for pin,net,y in [('1','SUP',70),('2','RTN',70+pitch)]]
    return dict(outline=[0,0,300,220],parts=parts,pads=pads)


def loop(maximum=440):
    return dict(kind='pin_loop',supply=['U1.1','C1.1'],return_pins=['C1.2','U1.2'],
                max_mil=maximum,source='synthetic power loop')


@unittest.skipUnless(find_spec('shapely'),'requires requirements-pcb.txt')
class Routing(unittest.TestCase):
    def board(self,data=None,**opts):
        return strategy._board(data or fixture(),dict(signal_layers=[1],**opts))

    def test_default_and_wide_clearance_on_both_engines(self):
        from reda.pcb.router import route
        from reda.pcb.audit import audit
        for engine in ('channel','astar'):
            with self.subTest(engine=engine):
                base,r=self.board(keepouts=[[120,80,170,100]])
                original=base.clone()
                steps,misses=route(base,dict(r,engine=engine),0,[2000])
                self.assertFalse(misses)
                self.assertTrue(all(s['width']==6 and len(s['points'])==2 for s in steps))
                rules=dict(r,engine=engine,net_widths={'SUP':16})
                steps,misses=route(original,rules,0,[2000])
                self.assertFalse(misses)
                by_net={s['net']:s for s in steps}
                self.assertEqual(by_net['SUP']['width'],16)
                self.assertGreater(len(by_net['SUP']['points']),2)
                self.assertEqual(by_net['RTN']['width'],6)
                self.assertEqual(audit(original,rules)['failures'],[])
                self.assertIn('逐网线宽',str(audit(base,rules)['failures']))
                # Applying a larger stroke to the original centerline hits the obstacle.
                self.assertIn('禁布区',str(audit(strategy._replay(self.board(keepouts=r['keepouts'])[0],
                    [dict(by_net['SUP'],points=[[40,70],[260,70]])]),rules)['failures']))

    def test_fanout_and_length_tuning_preserve_width(self):
        from reda.pcb.router import route,tune
        from reda.pcb.audit import audit
        board,r=self.board(net_widths={'SUP':12},fanout={'U1':[20,0]})
        steps,misses=route(board,r,0,[200])
        self.assertFalse(misses)
        self.assertEqual([s['width'] for s in steps if s['net']=='SUP'],[12,12])
        data=fixture()
        data['pads'][2]['center'][0]-=10
        board,r=self.board(data,net_widths={'SUP':12},groups=[['SUP','RTN']],tolerance=.01)
        original=board.clone()
        steps,misses=route(board,r,0,[200])
        self.assertFalse(misses)
        before=deepcopy(steps)
        untuned=board.clone()
        tune(board,steps,dict(r,net_widths={'SUP':16}))
        self.assertEqual((steps,board.copper),(before,untuned.copper))
        tune(board,steps,r)
        self.assertGreater(len(next(s for s in steps if s['net']=='SUP')['points']),2)
        result=audit(board,r)
        self.assertEqual(result['failures'],[])
        self.assertEqual(result['nets']['SUP']['actual_widths_mil'],[12])
        self.assertEqual(result,audit(strategy._replay(original,steps),r))

    def test_pair_uses_both_strokes_and_is_atomic(self):
        from reda.pcb.router import route
        from reda.pcb.audit import audit
        board,r=self.board(fixture(24),pairs=[['SUP','RTN']],net_widths={'SUP':12,'RTN':8},
                           gap=14,planes={'1':[[0,0,300,220]]})
        original=board.clone()
        steps,misses=route(board,r,0,[100])
        self.assertFalse(misses)
        self.assertEqual([s['width'] for s in steps],[12,8])
        result=audit(board,r)
        self.assertFalse(result['failures'])
        self.assertEqual(result['groups'][0]['gap_mil'],[14,14])
        budget=[50]
        steps,misses=route(original,dict(r,fab_limits={'min_width_mil':9}),0,budget)
        self.assertEqual((steps,budget),([],[50]))
        self.assertIn('RTN',str(misses))
        self.assertEqual(original.copper,original.pads())

    def test_reference_envelope_forces_detour_and_rejects_missing_evidence(self):
        from reda.pcb.router import route
        from reda.pcb.audit import audit
        board,r=self.board(reference_nets=['SUP'],net_widths={'SUP':12},
            planes={'1':[[0,0,300,74],[0,90,300,220],[0,0,100,220],[190,0,300,220]]})
        for engine in ('channel','astar'):
            work=board.clone()
            steps,misses=route(work,dict(r,engine=engine),0,[1500])
            self.assertFalse(misses)
            self.assertGreater(len(next(s for s in steps if s['net']=='SUP')['points']),2)
            self.assertEqual(audit(work,r)['failures'],[])
            self.assertIn('强制参考平面',str(audit(work,dict(r,planes={}))['failures']))
        direct=board.clone()
        route(direct,dict(r,reference_nets=[]),0,[10])
        self.assertIn('参考平面缺口',str(audit(direct,r)['failures']))
        budget=[20]
        steps,misses=route(board,dict(r,planes={},route=['SUP']),0,budget)
        self.assertEqual((steps,budget),([],[20]))
        self.assertIn('无参考平面证据',str(misses))

    def test_manufacturing_and_project_limits_before_search_and_on_replay(self):
        from reda.pcb.router import route
        from reda.pcb.audit import audit
        board,r=self.board(net_widths={'SUP':12},route=['SUP'])
        routed=board.clone()
        route(routed,r,0,[10])
        for limits in (dict(min_width_mil=13),dict(max_width_mil=11),dict(min_ring_mil=7),
                       dict(min_gap_mil=7),dict(min_drill_mil=13),dict(max_aspect=5)):
            with self.subTest(limits=limits):
                rules=dict(r,fab_limits=limits)
                budget=[100]
                steps,misses=route(board,rules,0,budget)
                self.assertEqual((steps,budget),([],[100]))
                self.assertIn('工艺',str(misses))
                self.assertIn('工艺',str(audit(routed,rules)['failures']))
        board.rules['max_width']=10
        self.assertIn('工程规则',str(route(board,r,0,[10])[1]))
        self.assertIn('工程规则',str(audit(routed,r)['failures']))

    def test_fixed_roles_locked_nets_and_targets(self):
        from reda.pcb.router import placement
        from reda.pcb.audit import audit
        for options in (dict(fixed=['C1']),dict(strategy=dict(roles={'C1':'connector'})),{}):
            board,r=self.board(**options)
            if not options:board.locked_nets.add('SUP')
            before=board.parts.copy()
            with self.assertRaisesRegex(ValueError,'固定'):
                placement(board,r,0,{'U1':[55,100],'C1':[200,100]})
            self.assertEqual(board.parts,before)
            if options:
                board.move('C1',200,100)
                self.assertIn('固定件',str(audit(board,r)['failures']))

    def test_pin_loop_uses_both_paths_and_excludes_unrelated_branch(self):
        from reda.pcb.audit import audit
        from reda.pcb.geometry import track,via
        from reda.pcb.router import route
        from reda.pcb.electrical import preference
        row=loop()
        board,r=self.board(electrical=[row],net_widths={'SUP':12,'RTN':8})
        self.assertEqual(row,loop())
        self.assertGreater(preference(board,'C1',r['electrical'])(280,100),0)
        self.assertEqual(audit(board,r)['electrical'][0]['status'],'UNVERIFIED')
        self.assertFalse(route(board,r,0,[100])[1])
        board.copper.append(track('SUP',1,(40,70),(40,30),12))
        result=audit(board,r)
        detail=result['electrical'][0]
        self.assertEqual((detail['status'],detail['length_mil']),('PASS',440))
        self.assertEqual(result['nets']['SUP']['length_mil'],260)
        self.assertEqual(detail['paths']['return_pins']['length_mil'],220)
        board.copper=[c for c in board.copper if c.kind=='pad' or c.net!='RTN']
        points=[(40,140),(40,170),(260,170),(260,140)]
        board.copper.extend(track('RTN',1,a,b,8) for a,b in zip(points,points[1:]))
        detail=audit(board,r)['electrical'][0]
        self.assertEqual((detail['status'],detail['length_mil']),('FAIL',500))
        self.assertEqual(detail['paths']['return_pins']['pin_distance_mil'],220)
        board.copper.append(via('RTN',(40,170),24,board.layers))
        report=audit(board,dict(r,fab_limits=dict(min_drill_mil=10,min_ring_mil=5)))
        self.assertEqual(report['electrical'][0]['status'],'UNVERIFIED')
        self.assertIn('过孔实际孔径',str(report['unknown']))

    def test_strategy_replay_and_isolation(self):
        data=dict(board=fixture(),options=dict(strategy={},electrical=[loop()],
                  net_widths={'SUP':12,'RTN':8},iterations=1,budget=500))
        before=deepcopy(data)
        result=strategy.evaluate(data)
        self.assertEqual(data,before)
        self.assertTrue(result['selected'],result['gaps'])
        self.assertTrue(result['recheck']['consistent'])
        self.assertFalse(result['authorized'])
        self.assertEqual(result['result']['electrical'][0]['length_mil'],440)
        data['options']['electrical'].append(dict(kind='isolation',source='fixture',area=[100,0,120,220]))
        self.assertFalse(strategy.evaluate(data)['steps'])

    def test_pin_lower_bound_and_reference_before_routing(self):
        from reda.pcb.router import placement,route
        board,r=self.board(electrical=[loop(439)])
        budget=[100]
        steps,misses=route(board,r,0,budget)
        self.assertEqual((steps,budget),([],[100]))
        self.assertIn('距离下界超限',str(misses))
        board,r=self.board(reference_nets=['SUP'],planes={'1':[[0,0,180,220]]})
        with self.assertRaisesRegex(ValueError,'没有满足'):
            placement(board,r,0,{'C1':[179,100]})
        self.assertEqual(board.parts['C1'],(260,100))
        placement(board,r,0,{'C1':[170,100]})
        self.assertTrue(route(board,r,0,[100])[0])

    def test_multilayer_width_and_reference_coverage(self):
        from reda.pcb.router import route
        from reda.pcb.audit import audit
        data=fixture()
        data['pads'][2]['layers']=[2]
        board,r=strategy._board(data,dict(net_widths={'SUP':14},reference_nets=['SUP'],
            planes={k:[[0,0,300,220]] for k in ('1','2')}))
        original=board.clone()
        steps,misses=route(board,r,0,[2000])
        self.assertFalse(misses)
        strokes=[s for s in steps if s['net']=='SUP' and s['op']=='route_pcb']
        self.assertEqual([(s['layer'],s['width']) for s in strokes],[(1,14),(2,14)])
        self.assertEqual(audit(board,r),audit(strategy._replay(original,steps),r))
        self.assertIn('地过孔',str(audit(board,r)['unknown']))
        budget=[200]
        steps,misses=route(original,dict(r,route=['SUP'],planes={'1':r['planes']['1']}),0,budget)
        self.assertEqual((steps,budget),([],[200]))
        self.assertIn('参考平面',str(misses))

    def test_strict_inputs_and_project_netlist_binding(self):
        from reda.pcb.rules import validate
        ir=dict(components=fixture()['parts'],nets={'SUP':['C1.1','U1.1'],'RTN':['U1.2','C1.2']})
        rules=validate(dict(electrical=[loop()]),ir)
        self.assertEqual(rules['electrical'][0]['supply_net'],'SUP')
        for options in (dict(net_widths={'bad':5}),dict(net_widths={'SUP':True}),
                        dict(net_widths={'SUP':float('nan')}),dict(net_widths={'SUP':1001}),
                        dict(reference_nets=['SUP','SUP']),dict(fab_limits=dict(min_gap_mil=0)),
                        dict(fab_limits={'min_width_mil':10,'max_width_mil':9}),dict(fab_limits={'bogus':2}),
                        dict(electrical=[dict(loop(),supply=['U1.3','C1.1'])]),
                        dict(electrical=[dict(loop(),supply=['U1.1','C1.2'],return_pins=['U1.2','C1.1'])])):
            with self.subTest(options=options),self.assertRaises(ValueError):
                validate(options,ir)


@unittest.skipUnless(find_spec('shapely'),'requires requirements-pcb.txt')
class ProjectRouting(unittest.TestCase):
    def test_project_plan_and_independent_candidate_readback(self):
        # Reuse only the existing temporary LCEDA fixture, never a user's board.
        from tests.pcb import test_pcb
        self.setup_board=test_pcb.PCB.setup_board.__get__(self)
        test_pcb.PCB.setUp(self)
        call=test_pcb.PCB.call.__get__(self)
        original=self.pcb.read_bytes()
        opts=dict(net_widths={'SIG':14},reference_nets=['SIG'],planes={'1':[[0,0,400,220]]},
                  fixed=['J1'],fab_limits=dict(min_width_mil=10,min_gap_mil=5),iterations=1)
        plan=call(options=opts)
        self.assertTrue(plan['selected'],plan['versions'])
        self.assertEqual(plan['result']['nets']['SIG']['actual_widths_mil'],[14])
        saved=call('pcb_apply',plan_id=plan['id'],options=opts)
        self.assertEqual(saved['quality'],plan['result'])
        self.assertFalse(saved['authorized'])
        self.assertEqual(self.pcb.read_bytes(),original)
