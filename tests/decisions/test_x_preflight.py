"""Engineering preflight through the same public bridge as desktop users."""
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from tests.pcb import test_pcb
from reda import caba, knowledge
from reda.core.jsonio import store
from reda.engine.dashboard import dashboard
from reda.hardware_ir import read
from reda.model.receipts import summarize
from reda.pipeline import stages


def preview(**params):
    return caba.evaluate(dict(mode='knowledge',**params))


def bound(**kw):
    row = dict(id='height',subject='U1',rule=11,unit='mm',allowed=[0,10],
               source='drawing 2',when={'enclosure':True},
               measurement=dict(snapshot='R1',interval=[9,12],unit='mm',source='part table'))
    return dict(row,**kw)


class Preflight(unittest.TestCase):
    def test_archived_designs_are_not_released(self):
        from scripts.acceptance.x_acceptance import replay
        report=replay(1)
        self.assertTrue(report['ok'])
        self.assertEqual(report['cases']['r3']['selected'],'check.supply')
        self.assertEqual(report['cases']['route06']['selected'],'check.duty')

    def test_preview_cold_path_does_not_import_edit_or_network_stack(self):
        import subprocess
        import sys
        subprocess.run([sys.executable,'-B','-c',"""
import sys
from reda import caba
before = set(sys.modules)
caba.evaluate(dict(mode='propose', example=True))
loaded = set(sys.modules)-before
heavy = {'reda.hardware_ir.service','reda.skills','reda.references.service','reda.ops.edit_journal'}
assert not loaded & heavy, loaded & heavy
"""],cwd=Path(__file__).resolve().parents[2],check=True)

    def test_example_and_bridge_only_obligations(self):
        req=preview(example=True)['example']
        before=json.dumps(req,sort_keys=True)
        x=preview(**req)
        self.assertEqual(before,json.dumps(req,sort_keys=True))
        self.assertFalse(x['authorized'])
        self.assertEqual(x['production'],'BLOCKED')
        self.assertEqual(x['status'],'BLOCKED')
        self.assertGreater(x['summary']['refuted'],0)
        self.assertIn(x['selected'],x['blockers'])
        self.assertLessEqual(len(x['questions']),3)
        self.assertEqual(x['comparison']['frontier'],['A','B'])
        self.assertEqual(x['comparison']['options']['C']['state'],'pending')
        self.assertTrue(all(r['rules'] for r in x['findings']))
        compact=summarize('engineering_decide',x)
        self.assertEqual(compact['priority']['title'],x['findings'][0]['title'])
        draft=x['proposal_request']
        self.assertNotIn('evidence',draft['decision'])
        self.assertFalse({'board','approval','llm'}.intersection(draft))
        self.assertFalse({'place_near','plan_route'}.intersection(g['kind'] for g in draft['goals']))
        v=caba.evaluate(draft)
        self.assertFalse(v['authorized'])
        self.assertTrue(v['proposals'])
        self.assertEqual(v['review']['evidence_log'],[])
        self.assertFalse(v['rejected'])
        self.assertTrue(all(c['verdict']=='unknown' for c in v['review']['cards'].values()))

    def test_wish_question_order_preserved(self):
        data=dict(text='设计48W逆变器')
        x=preview(design=data)
        from reda.knowledge import design
        self.assertEqual(x['questions'],[r['question'] for r in design.evaluate(data) if 'question' in r])
        draft=x['proposal_request']
        self.assertEqual(draft['inputs']['wish'],dict(text=data['text'],local=False))
        self.assertTrue(caba.evaluate(draft)['plan']['selected'])
        self.assertEqual(len(draft['goals']),1)

    def test_conditions_snapshots_and_enclosure(self):
        def run(row,**kw):
            return preview(snapshot='R1', checks=[row],facts=kw)
        self.assertEqual(run(bound(),enclosure=False)['skipped'][0]['reason'],'condition_false')
        self.assertTrue(run(bound())['questions'])
        self.assertEqual(run(bound(),enclosure=True)['summary']['unknown'],1)
        for key, value in [('snapshot','R0'),('unit','mil'),('source','')]:
            m=bound()['measurement']
            m[key]=value
            row=bound(kind='operating_range',measurement=m)
            self.assertEqual(run(row,enclosure=True)['summary']['unknown'],1)
        self.assertEqual(run(bound(kind='operating_range'),enclosure=True)['summary']['refuted'],1)
        self.assertEqual(run(bound(allowed=[0,12]),enclosure=True)['summary']['conditional'],1)
        self.assertEqual(run(bound(allowed=[0,7]),enclosure=True)['summary']['refuted'],1)

    def test_no_work_does_not_mean_pass(self):
        for x in (preview(review=[]),preview(checks=[bound()],facts={'enclosure':False}),
                  preview(review=[14,55,66],max_cost=0)):
            self.assertFalse(x['authorized'])
            self.assertEqual(x['production'],'BLOCKED')
            self.assertIsNone(x['selected'])
            self.assertIsNone(x['proposal_request'])
        data=preview(review=list(range(1,67)))
        self.assertEqual(data['stats']['topics'],66)
        self.assertEqual(data['summary']['refuted'],0)
        self.assertEqual(len({r['level'] for r in data['findings']}),6)
        self.assertEqual(preview(review=[55,59],max_cost=0)['stop'],'budget_exhausted')

    def test_invalid_requests(self):
        for params in [dict(),dict(review=[True]),dict(review=[67]),dict(review=[1],authorized=True),
                       dict(approval={},power={}),dict(graph={'edges':[{}]*1025}),
                       dict(facts={'known':1},checks=[bound()]),dict(review=[1],max_cost=True),
                       dict(checks=[bound(),bound()]),dict(checks=[bound(allowed=[1,0])]),
                       dict(checks=[bound(allowed=[1,True])]),dict(checks=[bound(kind='guaranteed')]),
                       dict(snapshot='R2',experience={'snapshot':'R1'}),
                       dict(checks=[bound(measurement=dict(status='PASS'))])]:
            with self.subTest(params=str(params)[:60]), self.assertRaises(ValueError):
                preview(**params)

    def test_lower_price_cannot_rescue_failed_or_unknown_options(self):
        comparison=dict(objectives={'cost':'CNY','days':'day'},options=[
            dict(id='A',source='a',values={'cost':5,'days':2}),
            dict(id='B',source='b',values={'cost':6,'days':2}),
            dict(id='C',source='c',values={'cost':2,'days':1},requires=['check.height']),
            dict(id='D',source='d',values={'cost':4}),
            dict(id='E',source='e',values={'cost':1,'days':1},requires=['not-declared'])])
        x=preview(comparison=comparison,snapshot='R1',facts={'enclosure':True},
                  checks=[bound(kind='operating_range')])
        self.assertEqual(x['comparison']['frontier'],['A'])
        states={k:v['state'] for k,v in x['comparison']['options'].items()}
        self.assertEqual(states,dict(A='frontier',B='dominated',C='blocked',D='pending',E='pending'))
        self.assertIn('check.height',x['blockers'])
        self.assertEqual(x['status'],'BLOCKED')
        self.assertEqual(x['selected'],'check.height')

    def test_graph_impacts_priority_but_does_not_skip_checks(self):
        rows=[bound(id=k,subject=k,allowed=[1,5]) for k in ['U1','U2']]
        graph=dict(edges=[{'from':'Q1','to':'U2','kind':'thermal'}])
        x=preview(checks=rows,graph=graph,changed=['Q1'],snapshot='R1',facts={'enclosure':True})
        self.assertEqual(x['selected'],'check.U2')
        self.assertEqual(x['summary']['refuted'],2)
        self.assertFalse(x['graph']['full'])
        y=preview(checks=rows,graph=graph,changed=['Z'],snapshot='R1',facts={'enclosure':True})
        self.assertTrue(y['graph']['full'])
        self.assertEqual(x['summary'],y['summary'])

    def test_cache_invalidation(self):
        req=knowledge.example()
        args=dict(snapshot='cache-A',production={'thermal':req['production']['thermal']})
        x=preview(**args)
        x['findings'][0]['status']='bad'
        y=preview(**args)
        self.assertEqual(y['stats']['cache_hits'],1)
        self.assertNotEqual(y['findings'][0]['status'],'bad')
        args['production']['thermal'][0]['loss_w']=[0,0.5]
        self.assertFalse(preview(**args)['stats']['cache_hits'])
        self.assertFalse(preview(**dict(args,snapshot='cache-B'))['stats']['cache_hits'])


class ImportedProject(unittest.TestCase):
    def setUp(self):
        root=Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(patch.dict(os.environ,REDA_CONFIG_HOME=str(root/'cfg'),REDA_PROJECTS=str(root)))
        self.project=root/'test'
        stages.init(self.project)
        self.source='engineering/x/test.eprj3'
        self.pcb=self.project/'engineering/x/pcb/main.epcb2'
        self.pcb.parent.mkdir(parents=True)
        store(self.project/self.source,dict(format='folder'))
        self.pcb.write_text(test_pcb.fixture([('J1',40,100,'SIG'),('R1',350,100,'SIG')]),encoding='utf8')
        self.target=dict(source=self.source,snapshot=read(self.project,self.source)['snapshot'])

    def test_desktop_readonly_and_stale(self):
        def files():
            return {p:p.read_bytes() for p in self.project.rglob('*') if p.is_file()}
        def run():
            return dashboard('engineering_decide','test','',json.dumps(dict(mode='knowledge',board=self.target)))
        before=files()
        view=run()
        self.assertEqual(files(),before)
        self.assertEqual(view['board']['components'],2)
        self.assertEqual(view['board']['nets'],1)
        self.assertTrue(view['graph']['full'])
        self.assertEqual(view['status'],'BLOCKED')
        pin=Mock()
        caba.evaluate(dict(mode='knowledge',board=self.target),project=self.project,snapshot=pin)
        self.assertTrue(pin.pin_input.called)
        self.pcb.write_text(test_pcb.fixture([('J1',40,100,'SIG')]),encoding='utf8')
        with self.assertRaisesRegex(ValueError,'快照'):
            run()

    def test_no_arbitrary_path_or_cross_snapshot(self):
        for source in ['../x.eprj3','engineering/../x.eprj3','candidates/a.txt','engineering/C:/x.eprj3']:
            with self.subTest(source=source), self.assertRaises(ValueError):
                knowledge.evaluate(dict(board=dict(self.target,source=source)),project=self.project)
        with self.assertRaises(ValueError):
            knowledge.evaluate(dict(board=self.target,snapshot='stale'),project=self.project)
