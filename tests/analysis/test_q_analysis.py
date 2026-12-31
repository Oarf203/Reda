"""Agent-facing engineering tools, routing opt-in and golden project replay."""
import json
import unittest
from unittest.mock import Mock, patch

from tests.agent import test_agent_runtime
from reda.checks import study
from reda.model.routing import route
from reda.model.adapters import Unavailable
from scripts.acceptance.q_replay import replay


class Analysis(unittest.TestCase):
    setUp,run_calls,call = (getattr(test_agent_runtime.RuntimeTests,k) for k in ('setUp','run_calls','call'))

    def test_model_progress_and_evidence(self):
        data = self.call('engineering_progress',mode='manufacturing')
        self.assertEqual(data['next_check'],'P1')
        self.assertEqual(data['production'],'BLOCKED')
        self.assertFalse(data['authorized'])
        page = self.call('evidence_read',id=data['evidence_id'])
        self.assertIn('verification',page['excerpt'])

    def test_sweep(self):
        spec = dict(formula='p/eta-p',bounds=dict(p=[1,48],eta=[0.5,1]),
                    cases={'nominal':dict(p=48,eta=0.88),'ideal':dict(p=48,eta=1)})
        result = self.call('engineering_sweep',params=json.dumps(spec))
        self.assertAlmostEqual(result['values']['nominal'],48/0.88-48)
        self.assertEqual(result['values']['ideal'],0)
        page = self.call('evidence_read',id=result['evidence_id'])
        self.assertIn('p/eta-p',page['excerpt'])
        self.assertFalse(result['authorized'])
        for formula in ('p=100\np','open("file")','1/0','p.__class__'):
            with self.assertRaises(ValueError):
                study.sweep(dict(spec,formula=formula))
        for values in (dict(p=49,eta=1),dict(p=True,eta=1),dict(p=1),dict(p=1,eta=float('nan'))):
            with self.assertRaises(ValueError):
                study.sweep(dict(spec,cases={'invalid':values}))

    def test_hard_limits_and_ties(self):
        spec = dict(criteria=dict(cost=dict(min=0,max=100,prefer='min',weight=1),
                                  margin=dict(min=1,max=50,prefer='max',weight=0)),
                    options=dict(cheap=dict(cost=1,margin=0),unknown=dict(cost=3),
                                 good=dict(cost=9,margin=2),second=dict(cost=30,margin=5)))
        result = self.call('engineering_compare',params=json.dumps(spec))
        self.assertEqual(result['ranking'],['good','second'])
        self.assertEqual(result['options']['unknown']['status'],'UNVERIFIED')
        self.assertEqual(result['options']['cheap']['violations'],['margin'])
        self.assertFalse(result['authorized'])
        spec['options']=dict(incomplete=dict(margin=1))
        self.assertEqual(study.compare(spec)['status'],'BLOCKED')
        plan = [dict(id='options',tool='engineering_compare',args=dict(params=json.dumps(spec)))]
        self.assertEqual(self.call('task_plan',steps=json.dumps(plan))['state'],'blocked')

    def test_fixtures(self):
        result = replay()
        self.assertEqual(result['failed'],[])
        self.assertEqual(len(result['duty_failures']),15)
        self.assertEqual(result['r10']['layers']['stress'],'FAIL')
        self.assertEqual(result['r10']['layers']['bench'],'UNVERIFIED')
        self.assertEqual(result['r10']['cases'],180)
        self.assertTrue(all(r['duty_leg']>0.45 for r in result['duty_failures']))
        self.assertEqual(result['metrics']['recorded_r10_dispatches'],5)
        self.assertEqual(result['release'],'BLOCKED')
        self.assertIsNone(result['metrics']['model_cost'])


class Routing(unittest.TestCase):
    def setUp(self):
        self.primary = dict(base_url='https://example.invalid',model='a',key_env='MOCK',fallback='secondary')
        self.secondary = dict(self.primary,model='b',fallback='')
        self.profiles = dict(primary=self.primary,secondary=self.secondary)
        self.send = Mock(side_effect=lambda name,*a: dict(provider=name))
        self.health = self.enterContext(patch('reda.model.health.status',return_value=dict(retry_in=0)))

    def ask(self,**context):
        return route(self.profiles,self.send,'primary','test',context,[], '', '')

    def test_default_and_explicit(self):
        self.assertEqual(self.ask(_task_class='review')['provider'],'primary')
        self.primary['route_policy']='review'
        self.assertEqual(self.ask(_task_class='background')['provider'],'primary')
        self.assertEqual(self.ask(_task_class='review',_probe=True)['provider'],'primary')
        result = self.ask(_task_class='review')
        self.assertEqual(result['provider'],'secondary')
        self.assertEqual(result['routed_from'],'primary')
        self.health.return_value=dict(retry_in=30)
        self.assertEqual(self.ask(_task_class='review')['provider'],'primary')

    def test_never_switch_after_partial_response_or_mismatched_scope(self):
        self.primary['route_policy']='background'
        self.secondary.update(data_scope='question')
        with self.assertRaises(ValueError):
            self.ask(_task_class='background')
        self.send.assert_not_called()
        self.secondary.update(data_scope='full',protocol='responses')
        with self.assertRaisesRegex(ValueError,'协议'):
            self.ask(_task_class='background')
        self.send.assert_not_called()
        self.secondary.update(protocol='chat')
        self.send.side_effect=ValueError('interrupted')
        with self.assertRaises(ValueError):
            self.ask(_task_class='background')
        self.assertEqual(self.send.call_count,1)
        self.send.side_effect=[Unavailable('503'),dict(provider='primary')]
        self.assertEqual(self.ask(_task_class='background')['fallback_from'],'secondary')
        self.assertEqual(self.send.call_count,3)
