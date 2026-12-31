"""Independent adversarial checks of uncertainty, provenance and authority."""
import json
import unittest
from importlib.util import find_spec
from unittest.mock import patch

from tests.agent import test_agent_runtime
from tests.workflow import test_q_progress
from tests.analysis import test_references
from tests.pcb import test_pcb
from reda.caba import evaluate, decision, study, wish
from reda.core import security
from reda.engine.dashboard import dashboard
from reda.references.catalog import Index
from scripts.acceptance.t_replay import replay


class Graph(unittest.TestCase):
    def setUp(self):
        self.data = decision.example()
        self.data['claims'][2]['requires'] = ['fit']
        self.data['evidence'] = [
            dict(id=c['id'],claim=c['id'],direction='support',source='vendor',locator='p.3',
                 scope='manual',snapshot='demo-1', condition=c['condition'])
            for c in self.data['claims']]

    def run_graph(self):
        return evaluate(dict(mode='decision',**self.data))

    def test_withdrawal_replay_and_version(self):
        v = self.run_graph()
        self.assertEqual(v['coverage']['lower'],['pitch','fit','ref'])
        self.assertFalse(v['authorized'])
        self.data['withdrawn'] = ['pitch']
        changed = self.run_graph()
        self.assertEqual(changed['coverage']['lower'],[])
        self.assertEqual(changed['root_causes'],['pitch'])
        self.assertEqual(changed['coverage']['unresolved'],9)
        self.assertEqual(changed['coverage']['criteria'],v['coverage']['criteria'])
        self.data.pop('withdrawn')
        self.assertEqual(self.run_graph(),v)
        self.data['snapshot']='next'
        self.assertEqual(self.run_graph()['coverage']['lower'],[])

    def test_mirrors_conflict_expiry_and_conditional_counterexample(self):
        e = self.data['evidence'][0]
        for n in range(3):
            self.data['evidence'].append(dict(e,id=str(n),source='mirror'+str(n),upstream='vendor'))
        self.assertEqual(self.run_graph()['cards']['pitch']['sources'],1)
        self.data['withdrawn']=['pitch']
        self.assertEqual(self.run_graph()['cards']['pitch']['sources'],0)
        self.data.pop('withdrawn')
        copy = dict(e,id='new',source='revB',direction='refute')
        self.data['evidence'].append(copy)
        self.assertEqual(self.run_graph()['cards']['pitch']['verdict'],'conflict')
        copy['condition']='封装 A'
        self.assertEqual(self.run_graph()['status'],'SUPPORTED')
        copy['condition']=e['condition']
        copy['expires']='2000-01-01'
        self.assertEqual(self.run_graph()['evidence_log'][-1]['reason'],'expired')
        self.data['evidence']=[dict(e,direction='refute')]
        result=self.run_graph()
        self.assertNotIn('pitch',result['coverage']['upper'])
        self.assertEqual(result['status'],'CONFLICT')
        self.assertEqual(result['cards']['fit']['verdict'],'unknown')

    def test_missing_cycle_and_weight_inflation(self):
        for bad in ['ref','missing']:
            self.data['claims'][0]['requires']=[bad]
            with self.assertRaises(ValueError):
                self.run_graph()
        self.data['claims'][0].pop('requires')
        self.data['claims'].append(dict(self.data['claims'][0],id='duplicate'))
        with self.assertRaises(ValueError):
            self.run_graph()

    def test_actions_budget_cost_overlap_and_approval(self):
        p=decision.example()
        p['actions'].append(dict(p['actions'][0],id='second',cost=dict(minutes=2)))
        result=decision.evaluate(p)
        self.assertEqual([a['id'] for a in result['actions']],['核对缓存封装图','扩搜参考'])
        self.assertIsNone(result['actions'][0]['value'])
        self.assertEqual(result['gated'][0]['reason'],'approval_required')
        p['state']=dict(spent=dict(minutes=9))
        self.assertEqual(decision.evaluate(p)['stop'],'budget_exhausted')
        p['state']={}
        p['actions'][0]['probability']=.5
        with self.assertRaises(ValueError):
            decision.evaluate(p)

    def test_changed_root_and_attempt_cap(self):
        self.data['claims'][2].pop('requires')
        self.data['baseline']=self.run_graph()['revisions']
        self.data['withdrawn']=['pitch']
        self.assertEqual(self.run_graph()['changed'],['fit','pitch'])
        self.data['evidence'][2]['scope']='approval'
        self.assertEqual(self.run_graph()['cards']['ref']['verdict'],'unknown')
        self.data['budget']['attempts']=1
        self.assertEqual(len(self.run_graph()['actions']),1)
        self.data['context']=dict(model='m2',tool='t2')
        self.assertEqual(self.run_graph()['evidence_log'][1]['reason'],'stale')

    def test_removed_claim_is_not_progress(self):
        self.data['baseline']=self.run_graph()['revisions']
        self.data['claims'].pop()
        self.data['evidence'].pop()
        self.data['actions'].pop(1)
        self.assertEqual(self.run_graph()['status'],'BASELINE_CHANGED')
        self.assertEqual(self.run_graph()['removed'],['ref'])

    def test_101_step_resumption(self):
        state=dict(attempts=0)
        for limit, expected in [(100,'attempt_limit'),(101,'found')]:
            while not (reason:=decision.stop(state,dict(attempts=limit))):
                state['attempts']+=1
                if state['attempts']==101:
                    reason='found'
                    break
            self.assertEqual(reason,expected)
        for state,expected in [
                (dict(elapsed_s=2),'timeout'),(dict(stagnant=2),'no_gain'),
                (dict(cancelled=True),'cancelled'),(dict(tool_failed=True),'tool_failed'),
                (dict(signature='a',visited=['a']),'repeated_state')]:
            self.assertEqual(decision.stop(state,dict(elapsed_s=2,stagnant=2)),expected)


class Wish(unittest.TestCase):
    def test_thirty_phrasings(self):
        for product in ('呼吸灯','渐变调光','breathing LED','蓝色呼吸灯','白色 LED 呼吸灯'):
            for port in ('Type-C','USB-C','USB type c'):
                for budget in ('预算 10 元','成本不超过 10 元'):
                    spec = dict(text='，'.join([product,port,budget]))
                    with self.subTest(spec=spec):
                        v=wish.evaluate(spec)
                        self.assertEqual([q['field'] for q in v['questions']],['runtime','pricing','board_mm'])
                        self.assertFalse(v['outbound'])
                        self.assertNotIn('input_v',v['fields'])

    def test_first_round_and_deferred(self):
        spec=wish.example()
        result=wish.evaluate(spec)
        self.assertEqual([x['field'] for x in result['questions']],['runtime','pricing','board_mm'])
        p=wish.evaluate(dict(spec,answers=dict(runtime='只接线',pricing='元件，10块',board_mm='以后决定')))
        self.assertNotIn('runtime',p['unknown'])
        self.assertIn('board_mm',p['unknown'])
        self.assertFalse({'runtime','pricing','board_mm'} & {q['field'] for q in p['questions']})
        changed=wish.evaluate(dict(text=spec['text'].replace('10','30'),answers=p['replies']))
        self.assertIn('pricing',changed['unknown'])
        self.assertNotIn('runtime',changed['unknown'])

    def test_answer_changes_only_local_voltage(self):
        result=wish.evaluate(dict(text='LED',answers={'input_v':'5000mV'}))
        self.assertEqual(result['queries'][0]['voltage'],'5')
        self.assertNotIn('input_v',result['fields'])
        self.assertEqual(result['draft_fields']['input_v']['status'],'user_draft')
        result=wish.evaluate(dict(text='LED，输入5V，输入12V',answers={'input_v':'3V'}))
        self.assertEqual(result['queries'][0]['voltage'],'')
        self.assertEqual(result['status'],'CONFLICT')

    def test_partial_search_and_private_clauses(self):
        result=wish.evaluate(dict(text='内部代号飞鹰，呼吸灯，输入5V，输入12V，全桥',parts=['TPS1234DGKR']))
        self.assertEqual(result['questions'][0]['quotes'],['输入5V','输入12V'])
        self.assertEqual({q['kind'] for q in result['queries']},{'system','topology','module','part'})
        self.assertNotIn('飞鹰',str(result['queries']))
        self.assertNotIn('5V',str(result['queries']))
        self.assertIn('TPS1234DGKR',str(result['queries']))
        with self.assertRaises(ValueError):
            wish.evaluate(dict(text='LED',github='private'))

    def test_disjoint_mirrored_topologies(self):
        def row(name,origin,digest,branch):
            return dict(id=name,scope='module_review',measured=False,cached=False,matched=['LED'],
                        conflicts=[],upstream=origin,digest=digest,branches=[branch])
        pool=[row('a','orig','1','x'),row('b','mirror','1','x'),row('c','orig','2','x'),
              row('d','other','3','x'),row('e','another','4','y')]
        self.assertEqual([r['id'] for r in wish.rank(pool)],['a','e','d'])


class Local(unittest.TestCase):
    setUp = test_references.References.setUp

    def test_exact_suffix(self):
        def search(part):
            return evaluate(dict(mode='wish',text='专用测试板',local=True,parts=[part]),project=self.project)
        self.assertTrue(any(r['title'].startswith('XSAMPLE') for r in search('TLC555QDRG4')['candidates']))
        self.assertFalse(any(r['title'].startswith('XSAMPLE') for r in search('TLC555QDR')['candidates']))

    def test_gate_and_offline(self):
        self.meta.write_text(json.dumps(dict(title='LED 呼吸灯 Type-C',input_v=[3,6],license='MIT')),encoding='utf8')
        def call():
            return dashboard('engineering_decide','demo','',json.dumps(dict(
                mode='wish',local=True,text='Type-C 呼吸灯，输入12V')))
        from reda.references.service import local
        with patch('reda.references.sources.github',side_effect=AssertionError('不得联网')), \
             patch('reda.references.service.local',wraps=local) as scans:
            result=call()
            self.assertEqual(scans.call_count,1)
            item=next(x for x in result['candidates'] if x['title'].startswith('LED'))
            dashboard('reference_analyze','demo','project',json.dumps(dict(id=item['id'])))
            report=call()
        self.assertEqual(report['outbound'],0)
        self.assertFalse(report['authorized'])
        self.assertEqual(report['stop'],'no_new_evidence')
        self.assertTrue(all(r['scope']!='system_review' for r in report['candidates']))
        self.assertTrue(any(r['conflicts'] for r in report['candidates'] if r['id']==item['id']))
        self.assertTrue(Index(self.project).get('candidate',item['id']))


class Gate(unittest.TestCase):
    setUp,sign = test_q_progress.Progress.setUp,test_q_progress.Progress.sign

    def test_desktop_snapshot(self):
        file=self.sign('P0')
        v=dashboard('engineering_decide','board','','{}')
        self.assertFalse(v['authorized'])
        self.assertNotEqual(v['native_drc'],'PASS')
        self.assertNotEqual(v['first_article'],'PASS')
        file.write_bytes(b'changed')
        stale=dashboard('engineering_decide','board','',json.dumps(dict(revision=v['revision'])))
        self.assertEqual(stale['status'],'STALE')
        self.assertEqual(stale['production'],'BLOCKED')
        self.assertEqual(stale['cards'][0]['approval'],'pending')
        file.write_bytes(b'v1')
        self.assertEqual(dashboard('engineering_decide','board','','{}'),v)
        with self.assertRaises(ValueError):
            dashboard('engineering_decide','board','','{"mode":"project","mode":"wish"}')
        with self.assertRaises(ValueError):
            dashboard('engineering_decide','board','P2','{}')

    def test_examples(self):
        for mode in ['decision','wish','parts','strategy','copper','assembly','study']:
            if mode in ('strategy','copper') and not find_spec('shapely'):
                continue
            with self.subTest(mode=mode):
                data=dashboard('engineering_decide','board','',json.dumps(dict(mode=mode,example=True)))
                spec=json.dumps(dict(mode=mode,**data['example']))
                v=dashboard('engineering_decide','board','',spec)
                self.assertFalse(v['authorized'])
                self.assertNotIn(v['status'],('INVALID','TOOL_ERROR'))
                self.assertTrue(json.dumps(v,allow_nan=False))


@unittest.skipUnless(find_spec('shapely'),'requires requirements-pcb.txt')
class BoundDRC(unittest.TestCase):
    setUp,setup_board = (getattr(test_pcb.PCB,k) for k in ('setUp','setup_board'))

    def test_copy_and_snapshot_binding(self):
        from reda.hardware_ir import read
        from reda.core.digest import fingerprint
        from reda.core.jsonio import store
        ir = read(self.project,self.source)
        raw = dict(state='passed',totalCount=0,failedItems=0,violations=[],document=ir['pcb_id'],
                   snapshot=ir['snapshot'],pcb_sha256=ir['files'][ir['pcb']])
        path='pcb-reports/'+fingerprint(raw)+'.json'
        (self.project/'pcb-reports').mkdir(exist_ok=True)
        store(self.project/path,raw)
        board = dict(self.base)
        def review():
            return evaluate(dict(mode='project',board=board),project=self.project)
        self.assertEqual(review()['native_drc'],'UNVERIFIED')
        board['drc']=path
        result=review()
        self.assertEqual(result['native_drc'],'PASS')
        self.assertEqual(result['production'],'BLOCKED')
        self.assertFalse(result['authorized'])
        board['snapshot']='old'
        with self.assertRaises(ValueError):
            review()
        board.update(self.base)
        store(self.project/path,dict(raw,snapshot='old'))
        with self.assertRaises(ValueError):
            review()


class Agent(unittest.TestCase):
    setUp,run_calls,call = (getattr(test_agent_runtime.RuntimeTests,k) for k in ('setUp','run_calls','call'))

    def test_agent_evidence(self):
        v=self.call('engineering_decide',params=json.dumps(dict(mode='wish',**wish.example())))
        self.assertEqual(v['questions'][0]['field'],'runtime')
        self.assertFalse(v['authorized'])
        page=self.call('evidence_read',id=v['evidence_id'])
        self.assertIn('questions',page['excerpt'])
        self.assertEqual(security.classify('engineering_decide'),'analysis')


class Calculation(unittest.TestCase):
    def test_trial(self):
        spec=study.example()
        v=study.evaluate(spec)
        direct=study.evaluate(dict(spec,adaptive=False))
        self.assertEqual(sorted(v['failures']),sorted(direct['failures']))
        self.assertTrue(v['fallback'])
        short=study.evaluate(dict(spec,budget=20))
        self.assertEqual(len(short['unknown']),29)
        self.assertEqual(len(short['samples']),20)
        self.assertEqual(short['stop'],'budget_exhausted')
        self.assertNotIn([30,1],[s['point'] for s in short['samples'][:short['cost']['fit']]])
        with self.assertRaises(ValueError):
            study.evaluate(dict(spec,formula='open("foo")'))

    def test_r10(self):
        report=replay()
        self.assertEqual(report['failures'],15)
        self.assertTrue(report['grouped']['equivalent'])
        self.assertGreater(report['grouped']['reused'],0)
        self.assertAlmostEqual(report['conditional_ccm_boundary_v'],.616161616)
        self.assertEqual(report['modes'],['CCM','DCM'])
        self.assertFalse(report['adaptive_default'])
        self.assertTrue(all(r['equivalent'] for r in report['trials'].values()))
