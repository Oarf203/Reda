"""AA: the public entry points must run the same governed solver as the desktop."""
from copy import deepcopy
from importlib.util import find_spec
from unittest import TestCase, skipUnless
from unittest.mock import patch

from tests.pcb import test_pcb
from reda import caba
from reda.pcb import strategy


def fixture(**cfg):
    req=strategy.example()
    opts=req['options']
    opts.update(solver=dict(mode='standard',**cfg),iterations=2)
    opts['strategy']['processes']=[]
    return req


@skipUnless(find_spec('shapely'),'requires requirements-pcb.txt')
class PublicSolver(TestCase):
    def test_tiers_and_budget(self):
        for mode,limit in [('light',3),('standard',8),('full',16),('auto',3)]:
            data=fixture()
            data['options']['solver']={'mode':mode,'experiments':0}
            orig=deepcopy(data)
            result=caba.evaluate(dict(data,mode='strategy'))
            self.assertIn('solver',result,result.get('gaps'))
            s=result['solver']
            self.assertEqual(s['status'],'FEASIBLE',result.get('gaps'))
            self.assertLessEqual(s['candidates'],limit)
            self.assertTrue(result['selected'])
            self.assertFalse(s['release'])
            self.assertFalse(s['authorized'])
            self.assertEqual(s['external_calls'],0)
            self.assertTrue(s['assurance']['replay_matches'])
            self.assertIsNone(s['next']['selected'])
            self.assertFalse(s['bounds']['global_optimal'])
            for name,b in s['bounds']['metrics'].items():
                self.assertLessEqual(b['lower'],b['upper'])
                self.assertEqual(b['upper'],result['result'][name])
            self.assertEqual(orig,data)
            self.assertEqual(s['spent'],result['spent'])
            self.assertLessEqual(s['spent'],1200)

    def test_proposals_and_case_transfer(self):
        case=dict(id='abc',parts={'U3':dict(role='connector',pins={'1':'L'}),
                                  'C7':dict(role='bypass',pins={'1':'L'})},
                  constraints={'layers':2,'input_v':[3,6]},near=[['U3','C7']])
        data=fixture(constraints={'layers':2,'input_v':5},cases=[case],
                     proposals=[dict(kind='suggest_routing_strategy',nets=['ADC']),
                                dict(kind='propose_functional_grouping',refs=['J1','C1'])])
        result=strategy.evaluate(data)
        s=result['solver']
        self.assertEqual(len(s['references']['matches']),1,s['references'])
        self.assertEqual(len(s['advice']),2)
        self.assertTrue(all(not a['authorized'] for a in s['advice']))
        self.assertTrue(any(v.get('solver',{}).get('placement',{}).get('near') for v in result['versions']))
        case['constraints']['input_v']=[2,4]
        self.assertFalse(strategy.evaluate(data)['solver']['references']['matches'])

    def test_reject_unrecognized_capabilities(self):
        action=dict(kind='suggest_relative_placement_constraint',refs=['J1','C1'])
        for config in [dict(proposals=[dict(action,x=5)]),dict(proposals=[dict(action,refs=['C1','BAD'])]),
                       dict(release=True),dict(candidates=True),dict(mode='fast'),dict(backend='script.py'),
                       dict(exchangeable=[['J1','C1'],['J1','J3']])]:
            data=fixture()
            data['options']['solver']=config
            self.assertEqual(strategy.evaluate(data)['status'],'BLOCKED')

    def test_failed_independent_audit_retracts_selection(self):
        from reda.pcb.assurance import verify
        def corrupt(*a):
            receipt=verify(*a)
            receipt['audit']['score']=-1
            return receipt
        with patch('reda.pcb.assurance.verify',side_effect=corrupt):
            out=strategy.evaluate(fixture())
        self.assertEqual(out['status'],'BLOCKED')
        self.assertFalse(out['selected'])
        self.assertEqual(out['steps'],[])
        self.assertEqual(out['solver']['status'],'CHECK_FAILED')
        self.assertIsNone(out['solver']['bounds']['metrics']['length_mil']['upper'])

    def test_adaptive_and_restore(self):
        data=fixture(candidates=2,objective='changes')
        for policy in ['adaptive','shadow','full']:
            out=caba.evaluate(dict(data,mode='strategy',adaptive=dict(goal='compare',policy=policy,budget={'steps':100})))
            self.assertIn('solver',out,out.get('gaps'))
            self.assertLessEqual(out['solver']['spent'],100)
            self.assertLessEqual(out['solver']['candidates'],2)
        data['options']['strategy']['restore']=True
        out=strategy.evaluate(data)
        self.assertFalse(out['selected'])
        self.assertEqual(out['solver']['stop'],'restored')
        self.assertEqual(out['spent'],0)

    def test_timeout_does_not_prove_infeasible(self):
        with patch('reda.pcb.solver.monotonic',side_effect=[0]+[1]*25):
            result=strategy.evaluate(fixture(time_ms=5))
        self.assertFalse(result['selected'])
        self.assertEqual(result['solver']['status'],'TIMEOUT')
        self.assertIsNone(result['solver']['bounds']['metrics']['vias']['upper'])

    def test_process_capacity_reserved(self):
        data=strategy.example()
        data['options']['solver']={'mode':'full','candidates':1}
        out=strategy.evaluate(data)
        self.assertTrue(out['selected'],out['gaps'])
        self.assertIsNone(out['preferred_process'])
        self.assertEqual(out['solver']['candidates'],1)

    def test_no_structural_infeasibility_inferred_from_search(self):
        data=fixture()
        data['options'].update(movable=[],budget=4)
        result=strategy.evaluate(data)
        self.assertFalse(result['selected'])
        self.assertEqual(result['solver']['status'],'UNKNOWN')

    def test_bound_solver_cannot_promote_claims_or_modify_the_input(self):
        from reda.pcb.solver_registry import bind
        from scripts.acceptance.aa_acceptance import sample
        req=sample({'N':[[40,50],[150,50]]})
        req['options']['solver']=dict(mode='standard',adapter='memory',candidates=1)
        step=dict(op='route_pcb',net='N',layer=1,points=[[40,50],[150,50]],width=6)
        def proposer(task):
            task['copper'].clear()
            return dict(snapshot=task['snapshot'],spent=1,steps=[step],status='OPTIMAL')
        with bind('memory',proposer):
            out=strategy.evaluate(req)
            self.assertTrue(out['selected'],out)
            self.assertEqual(out['solver']['status'],'FEASIBLE')
            self.assertFalse(out['solver']['bounds']['global_optimal'])
            self.assertEqual(out['versions'][0]['solver']['routing']['reported_status'],'OPTIMAL')
            step.update(width=1)
            out=strategy.evaluate(req)
            self.assertFalse(out['selected'])
        self.assertEqual(strategy.evaluate(req)['status'],'BLOCKED')
        def stale(task):
            return dict(proposer(task),snapshot='old')
        with bind('memory',stale):
            self.assertFalse(strategy.evaluate(req)['selected'])

    def test_shadow_with_one_candidate(self):
        out=caba.evaluate(dict(fixture(candidates=1),mode='strategy',
                               adaptive=dict(goal='feasible',policy='shadow')))
        self.assertTrue(out['selected'])
        self.assertLessEqual(out['solver']['candidates'],1)


@skipUnless(find_spec('shapely'),'requires requirements-pcb.txt')
class ProjectSolver(TestCase):
    setUp,setup_board,call=(getattr(test_pcb.PCB,k) for k in ('setUp','setup_board','call'))

    def test_real_copy_readback_and_stale_plan(self):
        raw=self.pcb.read_bytes()
        opts=dict(movable=['R1'],iterations=1,budget=400,
                  strategy=dict(roles={'J1':'connector'}),solver=dict(mode='full',near=[['R1','J1']]),
                  electrical=[dict(kind='bypass',refs=['J1','R1'],source='synthetic',max_mil=65)])
        preview=self.call(options=opts)
        self.assertTrue(preview['steps'],preview['solver'])
        self.assertEqual(preview['solver']['snapshot'],preview['snapshot'])
        with self.assertRaises(ValueError):
            self.call('pcb_apply',options=dict(opts,solver={'mode':'light'}),plan_id=preview['id'])
        saved=self.call('pcb_apply',options=opts,plan_id=preview['id'])
        self.assertEqual(saved['quality'],preview['result'])
        self.assertFalse(saved['authorized'])
        self.assertEqual(self.pcb.read_bytes(),raw)
