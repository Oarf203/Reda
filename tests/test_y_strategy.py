"""Y-09..11. Single-round audit isolation, geometry deltas and scheduling."""
from copy import deepcopy
from importlib.util import find_spec
import unittest
from unittest.mock import patch

from reda.pcb import strategy


@unittest.skipUnless(find_spec('shapely'),'requires requirements-pcb.txt')
class StrategySchedule(unittest.TestCase):
    def setUp(self):
        self.data=strategy.example()
        self.opts=self.data['options']
        self.opts['strategy']['processes']=[]

    def evaluate(self,goal='compare',policy='adaptive',**budget):
        original=deepcopy(self.data)
        report=strategy.evaluate(self.data,adaptive=dict(goal=goal,policy=policy,budget=budget))
        self.assertEqual(original,self.data)
        self.assertIn('scheduling',report,report.get('gaps'))
        self.assertFalse(report['authorized'])
        self.assertEqual(report['native_drc'],'UNVERIFIED')
        self.assertLessEqual(report['spent'],min(self.opts['budget'],budget.get('steps',10**6)))
        return report

    def test_same_round_only(self):
        from reda.pcb import strategy_trials
        with patch.object(strategy_trials,'audit',wraps=strategy_trials.audit) as audit:
            for count in (1,2):
                report=self.evaluate()
                self.assertEqual(audit.call_count,count)
                stats=report['scheduling']['stats']
                self.assertEqual((stats['candidate_audits'],stats['reused'],stats['index_builds']),(1,3,1))
                self.assertEqual(stats['independent_audits'],1)
                self.assertEqual(len(report['scheduling']['frontier'][0]['trials']),4)
                self.assertEqual(len(report['versions']),4)
                self.assertEqual(sum(e['spent'] for e in report['engines'].values()),report['spent'])
                self.assertEqual(report['recheck']['reused'],['HOLD'])

    def test_process_scope_and_effective_rules(self):
        from reda.pcb.strategy_schedule import rule_key
        self.data=strategy.example()
        rows=self.data['options']['strategy']['processes']
        rows.extend([dict(rows[0],id='D',copper_um=70),
                     dict(rows[0],id='E',planes={'1':[[0,0,400,240]]})])
        report=self.evaluate('acceptance')
        stats=report['scheduling']['stats']
        self.assertEqual((stats['candidate_audits'],stats['reused'],stats['independent_audits']),(5,3,5))
        _,r=strategy._board(self.data['board'],self.data['options'])
        self.assertEqual(rule_key(r),rule_key(dict(r,engine='channel',budget=4,_local=True)))
        for change in (dict(width=6.000000001),dict(net_widths={'ADC':12}),dict(planes={'1':[]}),
                       dict(copper=2),dict(signal_layers=[2])):
            self.assertNotEqual(rule_key(r),rule_key(dict(r,**change)))

    def test_shadow_and_default(self):
        default=strategy.evaluate(self.data)
        self.assertNotIn('scheduling',default)
        for policy in ('full','shadow'):
            report=self.evaluate('feasible',policy)
            for key in ('result','steps','selected_engine','spent','engines','status'):
                self.assertEqual(default[key],report[key])
            stats=report['scheduling']['stats']
            self.assertEqual((stats['candidate_audits'],stats['reused'],stats['duplicates']),(4,0,3))
            if policy=='shadow':
                self.assertEqual(len(report['scheduling']['shadow']['skipped']),3)

    def test_goal_budget_and_protection(self):
        report=self.evaluate('blocker')
        self.assertEqual(report['spent'],0)
        self.assertIn(report['scheduling']['counterexample'],report['baseline']['failures'])
        self.assertEqual(report['status'],'BLOCKED')
        for policy in ('full','shadow','adaptive'):
            empty=self.evaluate(policy=policy,steps=0)
            self.assertEqual(empty['status'],'BUDGET_EXHAUSTED')
            self.assertEqual(empty['engines'],{})
        fast=self.evaluate('feasible',steps=1)
        self.assertEqual(len(fast['engines']),1)
        self.assertTrue(fast['selected'])
        self.assertEqual(fast['scheduling']['stats']['independent_audits'],1)
        self.opts['movable']=['J1']
        blocked=self.evaluate()
        self.assertEqual(blocked['status'],'BLOCKED')
        self.assertEqual(blocked['spent'],0)

    def test_layer_change_and_pairs(self):
        self.data['board']['pads'][1]['layers']=[2]
        with patch('reda.pcb.router.channel',side_effect=AssertionError('single layer')):
            report=self.evaluate()
        self.assertIn('必须换层',report['scheduling']['skipped'].values())
        self.assertEqual(set(report['engines']),{'legacy_astar','local_astar'})
        self.data['board']['pads'][1]['layers']=[1]
        self.opts['pairs']=[['ADC','HOLD']]
        pair=self.evaluate()
        self.assertIn('仅含差分对，共用成对搜索',pair['scheduling']['skipped'].values())
        self.assertFalse(pair['selected'])

    def test_mismatch_discards_partition_and_disables_hits(self):
        with patch.object(strategy,'recheck_local',return_value=dict(consistent=False,mismatch=['score'])):
            report=self.evaluate()
        scheduling=report['scheduling']
        self.assertEqual(scheduling['stats']['fallbacks'],1)
        self.assertEqual(scheduling['stats']['reused'],0)
        self.assertEqual(scheduling['differences'][0]['fields'],['score'])
        self.assertTrue(report['recheck']['fallback'])
        self.assertEqual(report['result'],strategy.evaluate(self.data)['result'])
        self.assertEqual(scheduling['stats']['independent_audits'],1)

    def test_independent_replay_mismatch_is_blocked(self):
        with patch.object(strategy,'_replay',side_effect=lambda board,steps:board.clone()):
            report=self.evaluate()
        self.assertFalse(report['selected'])
        self.assertEqual(report['result'],report['baseline'])
        self.assertFalse(any(v['eligible'] for v in report['versions']))
        self.assertEqual(report['scheduling']['differences'][0]['stage'],'replay')

    def test_delta_old_and_new_short_and_deletion(self):
        from reda.pcb.audit import audit
        from reda.pcb.geometry import CopperIndex,Obstacles,track
        before,r=strategy._board(self.data['board'],self.opts)
        before._index=CopperIndex(before)
        after=before.clone()
        added=track('ADC',1,[40,90],[60,190],6)
        after.copper.append(added)
        for old,new in ((before,after),(after,before)):
            audit_result=audit(new,r)
            report=strategy.recheck_local(old,new,r,audit_result)
            self.assertEqual(report['affected'],['ADC','HOLD'])
            self.assertTrue(report['consistent'])
            self.assertEqual('铜箔相交' in str(audit_result['failures']),new is after)
        removed=after.clone()
        removed._index=CopperIndex(after)
        removed.copper.remove(added)
        from shapely import Point
        point=Point(50,140)
        self.assertFalse(Obstacles(after,'HOLD',6).clear(point,(1,)))
        self.assertTrue(Obstacles(removed,'HOLD',6).clear(point,(1,)))
        self.assertTrue(Obstacles(after,'HOLD',6).clear(point,(2,)))

    def test_move_group_return_and_full_fallback(self):
        from reda.pcb.audit import audit
        for options in (dict(groups=[['ADC','HOLD']]),dict(pairs=[['ADC','HOLD']]),
                        dict(classes={'ADC':'fast','HOLD':'ground'},planes={'1':[[0,0,400,240]]})):
            board,r=strategy._board(self.data['board'],dict(self.opts,**options))
            work=board.clone()
            work.move('C1',65,90)
            report=strategy.recheck_local(board,work,r,audit(work,r))
            self.assertEqual(report['affected'],['ADC','HOLD'])
            self.assertTrue(report['consistent'])
        board,r=strategy._board(self.data['board'],self.opts)
        work=board.clone()
        work.move('C1',65,90)
        full=audit(work,r)
        changed=dict(r,planes={'1':[[0,0,400,240]]})
        check=strategy.recheck_local(board,work,changed,audit(work,changed),previous_rules=r)
        self.assertEqual(check['mode'],'full')
        self.assertEqual(check['reused'],[])
        broken=dict(full,hpwl=0,score=0,length_mil=0,vias=1)
        report=strategy.recheck_local(board,work,r,broken)
        self.assertEqual(set(report['mismatch']),{'hpwl','score','length_mil','vias','rank'})
        work.unknown={'未建模图元'}
        self.assertEqual(strategy.recheck_local(board,work,r,audit(work,r))['mode'],'full')

    def test_project_entry_and_updated_rules(self):
        from reda.pcb.audit import audit
        from reda.pcb.strategy_schedule import Schedule
        board,r=strategy._board(self.data['board'],self.opts)
        initial=audit(board,r)
        schedule=dict(goal='compare',policy='adaptive',budget={'steps':20})
        plan=strategy.plan(board,r,{},initial,[],adaptive=schedule)
        self.assertEqual(plan['scheduling']['stats']['steps'],plan['spent'])
        self.assertLessEqual(plan['spent'],20)
        self.assertTrue(plan['selected'])
        self.assertIsNone(board._index)
        self.assertEqual(initial,audit(board,r))
        # Same geometry and operations, changed per-net rule: recompute both partitions.
        round_=Schedule(schedule,20)
        scoped,opts=round_.bind(board,r)
        for width in (6,6,6.000001):
            strategy._trial(scoped,dict(opts,net_widths={'HOLD':width}),{},initial,'astar',5,False)
        self.assertEqual(round_.stats['candidate_audits'],2)
        self.assertEqual(round_.stats['reused'],1)
