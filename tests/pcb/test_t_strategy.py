"""T-10..12. Synthetic data and a temporary project only. No native EDA."""
import copy
from importlib.util import find_spec
import json
import unittest
from unittest.mock import patch

from tests.pcb import test_pcb
from reda.pcb import strategy


@unittest.skipUnless(find_spec('shapely'),'requires requirements-pcb.txt')
class Strategy(unittest.TestCase):
    def setUp(self):
        self.data=strategy.example()
        self.board=self.data['board']
        self.opts=self.data['options']
        self.cfg=self.opts['strategy']
        self.rows=self.cfg['processes']

    def evaluate(self):
        original=copy.deepcopy(self.data)
        result=strategy.evaluate(self.data)
        self.assertEqual(original,self.data)
        self.assertFalse(result['authorized'])
        self.assertNotEqual(result['status'],'PASS')
        json.dumps(result,allow_nan=False)
        return result

    def test_low_cost_and_reference(self):
        report=self.evaluate()
        self.assertEqual(report['preferred_process'],'A')
        a,b,c=report['processes']
        self.assertEqual(a['budget'],b['budget'])
        self.assertEqual(c['status'],'CONFLICT')
        self.assertEqual(c['spent'],0)
        self.assertIn('reference',str(c['conflicts']))
        self.assertLess(a['price'],b['price'])
        self.assertEqual(report,strategy.evaluate(json.loads(json.dumps(self.data))))

    def test_no_capability_no_assumption(self):
        self.rows[:]=[dict(id='unknown',layers=2)]
        report=self.evaluate()
        self.assertIsNone(report['preferred_process'])
        row=report['processes'][0]
        self.assertIsNone(row['price'])
        self.assertEqual(row['margins'],{})
        self.assertIn('min_ring_mil',row['gaps'])
        self.assertEqual(row['spent'],0)
        self.rows.clear()
        self.assertIn('缺少板厂',str(self.evaluate()['gaps']))

    def test_dates_and_fab_limits(self):
        self.rows[0]['quote_until']='2025-12-31'
        self.rows[1]['min_ring_mil']=7
        report=self.evaluate()
        self.assertIsNone(report['preferred_process'])
        self.assertIn('quote_until',str(report['gaps']))
        self.assertIn('min_ring_mil',str(report['gaps']))
        self.assertEqual(report['processes'][1]['margins']['min_ring_mil'],-1)

    def test_actual_reference_gap(self):
        self.opts['classes']={'ADC':'fast'}
        self.rows[0]['planes']={'1':[[0,0,42,240],[46,0,400,240]]}
        self.rows[1]['planes']={'1':[[0,0,400,240]]}
        report=self.evaluate()
        self.assertEqual(report['preferred_process'],'B',report['processes'])
        self.assertIn('参考平面缺口',str(report['processes'][0]))
        self.assertIn('无参考平面证据',str(report['gaps']))

    def test_bad_placement_locations_and_restore(self):
        report=self.evaluate()
        bypass,sense=report['placement']['violations']
        self.assertEqual(bypass['distance_mil'],300)
        self.assertEqual(bypass['locations']['C1'],[340,90])
        self.assertEqual(sense['locations'][0]['ref'],'C1')
        self.assertEqual(sense['locations'][0]['at'],[340,90])
        self.assertEqual(report['result']['electrical'][2]['hits'],[])
        self.assertEqual(report['placement']['after']['J1'],[40,90])
        self.assertLess(report['placement']['after']['C1'][0],90)
        self.cfg.update(report['rollback'])
        reset=self.evaluate()
        self.assertEqual(reset['steps'],[])
        self.assertEqual(reset['spent'],0)
        self.assertEqual(reset['baseline_id'],report['baseline_id'])
        self.assertEqual(reset['placement']['after'],self.board['parts'])
        self.assertEqual(reset['result'],report['baseline'])

    def test_locks_and_regional_ripup(self):
        for change in (dict(movable=['J1']),dict(movable=['J2']),dict(reroute=['HOLD'])):
            with self.subTest(change=change):
                self.data['options']=dict(self.opts,**change)
                report=self.evaluate()
                self.assertEqual(report['status'],'BLOCKED')
                self.assertFalse(report['steps'])
                self.assertTrue(report['blockers'])
        self.board['locked_nets']=[]
        self.assertIn('局部区域',str(self.evaluate()['blockers']))
        self.board['locked']=[]
        self.data['options']=dict(self.opts,movable=['J1'])
        self.assertIn('固定',str(self.evaluate()['blockers']))

    def test_equal_budget_and_incremental(self):
        result=self.evaluate()
        self.assertEqual(set(result['engines']),{'legacy_astar','legacy_channel','local_astar','local_channel'})
        self.assertEqual({run['budget'] for run in result['engines'].values()},{200})
        self.assertLessEqual(result['spent'],self.opts['budget'])
        self.assertEqual(result['recheck']['affected'],['ADC'])
        self.assertEqual(result['recheck']['reused'],['HOLD'])
        self.assertTrue(result['recheck']['consistent'])
        self.assertEqual(result['baseline']['nets']['HOLD'],result['result']['nets']['HOLD'])
        self.assertFalse(any(step.get('net')=='HOLD' for step in result['steps']))

    def test_exhausted_search_is_not_an_impossible_stack(self):
        self.opts.update(budget=6,movable=[],mounts_mm=[])
        report=self.evaluate()
        self.assertEqual(report['status'],'BUDGET_EXHAUSTED',report)
        self.assertEqual(report['processes'][0]['status'],'BUDGET_EXHAUSTED')
        self.assertLessEqual(report['spent'],6)
        self.assertIn('ADC 搜索预算',str(report['gaps']))
        self.assertFalse(report['steps'])
        self.assertIsNone(report['preferred_process'])
        self.opts['budget']=2
        self.assertEqual(self.evaluate()['spent'],0)

    def test_isolation_is_a_hard_constraint(self):
        self.opts.update(movable=[],mounts_mm=[],budget=1200)
        self.rows.clear()
        self.opts['electrical']=[dict(kind='isolation',area=[150,0,180,240],source='barrier')]
        report=self.evaluate()
        self.assertFalse(report['steps'])
        self.assertIn('ADC',str(report['gaps']))
        self.assertFalse(any(v['eligible'] for v in report['versions']))

    def test_timing_limit_and_missing_evidence(self):
        self.opts['electrical'].append(dict(kind='timing',net='ADC',max_mil=15,source='length spec'))
        report=self.evaluate()
        self.assertFalse(report['steps'])
        self.assertIn('时序约束',str(report['gaps']))
        self.assertIn('传播延迟',str(report['gaps']))

    def test_invalid_or_incomplete_input(self):
        for params in ({},{'board':{}},{'project':'./'},{'board':dict(self.board,pads=[])},
                       dict(self.data,options=dict(self.opts,width=True)),
                       dict(self.data,options=dict(self.opts,strategy=dict(self.cfg,restore='yes')))):
            with self.subTest(params=list(params)):
                result=strategy.evaluate(params)
                self.assertFalse(result['authorized'])
                self.assertTrue(result['gaps'])
                self.assertEqual(result['status'],'BLOCKED')

    def test_neighbor_closure_rechecks_new_and_removed_short(self):
        from reda.pcb.audit import audit
        from reda.pcb.geometry import track
        board,r=strategy._board(self.board,self.opts)
        work=board.clone()
        work.copper.append(track('ADC',1,[40,90],[60,190],6))
        for before,after in ((board,work),(work,board)):
            full=audit(after,r)
            incremental=strategy.recheck_local(before,after,r,full)
            self.assertEqual(incremental['affected'],['ADC','HOLD'])
            self.assertEqual(incremental['status'],full['status'])
            self.assertTrue(incremental['consistent'])
        self.assertIn('铜箔相交',str(audit(work,r)['failures']))

    def test_pair_dependencies_and_unverified_impedance(self):
        self.opts.update(pairs=[['ADC','HOLD']],planes={'1':[[0,0,400,240]]})
        report=self.evaluate()
        self.assertIsNone(report['preferred_process'])
        self.assertIn('差分阻抗',str(report['gaps']))
        self.assertFalse(report['steps'])
        from reda.pcb.audit import audit
        board,r=strategy._board(self.board,self.opts)
        work=board.clone()
        work.move('C1',65,90)
        result=strategy.recheck_local(board,work,r,audit(work,r))
        self.assertEqual(result['affected'],['ADC','HOLD'])
        self.assertTrue(result['consistent'])

    def test_actual_local_priority_and_margin(self):
        self.rows.clear()
        self.board['locked_nets']=[]
        self.board['traces']=[]
        self.opts.update(route=['ADC','HOLD'],classes={'HOLD':'clock'},planes={'1':[[0,0,400,240]]})
        self.cfg.pop('region')
        from reda.pcb.router import route
        board,r=strategy._board(self.board,self.opts)
        board.move('C1',60,90)
        for local,expected in ((False,'HOLD'),(True,'ADC')):
            steps,issues=route(board.clone(),dict(r,_local=local),0,[100])
            self.assertFalse(issues)
            self.assertEqual(steps[0]['net'],expected)
        report=self.evaluate()
        self.assertGreaterEqual(report['engines']['local_astar']['margin_mil'],0)

    def test_mismatch_blocks_candidate(self):
        with patch.object(strategy,'recheck_local',return_value={'consistent':False}):
            result=self.evaluate()
        self.assertFalse(result['steps'])
        self.assertFalse(any(row['eligible'] for row in result['versions']))


@unittest.skipUnless(find_spec('shapely'),'requires requirements-pcb.txt')
class ProjectStrategy(unittest.TestCase):
    setUp,setup_board,call=(getattr(test_pcb.PCB,k) for k in ('setUp','setup_board','call'))

    def test_opt_in_and_snapshot_bound_copy(self):
        raw=self.pcb.read_bytes()
        opts=dict(strategy=dict(roles={'J1':'connector'}),movable=['R1'],iterations=1,budget=400,
                  electrical=[dict(kind='bypass',refs=['J1','R1'],source='synthetic',max_mil=65)])
        self.assertNotIn('strategy',self.call())
        preview=self.call(options=opts)
        self.assertEqual(preview['strategy']['baseline_snapshot'],self.base['snapshot'])
        self.assertTrue(preview['strategy']['recheck']['consistent'])
        self.assertFalse(preview['authorized'])
        reset=self.call(options=dict(opts,strategy=dict(opts['strategy'],restore=True)))
        self.assertFalse(reset['steps'])
        self.assertEqual(reset['baseline'],preview['baseline'])
        with self.assertRaises(ValueError):
            self.call('pcb_apply',options=opts,plan_id=reset['id'])
        saved=self.call('pcb_apply',options=opts,plan_id=preview['id'])
        self.assertFalse(saved['authorized'])
        self.assertEqual(saved['quality'],preview['result'])
        self.assertEqual(self.pcb.read_bytes(),raw)
        self.assertIn('recovery',saved)
