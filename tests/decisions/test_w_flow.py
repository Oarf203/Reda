"""Offline V/W integration: public dashboard, real local tools, temporary LCEDA project."""
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from importlib.util import find_spec

from tests.pcb import test_pcb
from reda.caba import ledger, proposals, study
from reda.core import security
from reda.engine.dashboard import dashboard
from reda.pipeline import stages


class Sessions(unittest.TestCase):
    def setUp(self):
        tmp=self.enterContext(TemporaryDirectory())
        root=Path(tmp).resolve()
        self.enterContext(patch.dict(os.environ,REDA_CONFIG_HOME=str(root/'cfg'),REDA_PROJECTS=str(root)))
        self.project=root/'demo'
        stages.init(self.project)

    def send(self, op, **params):
        return dashboard('engineering_session','demo','',json.dumps(dict(op=op,**params)))

    def start(self, body):
        return self.send('start',request=dict(mode='propose',**body))['run_id']

    def test_no_ledger_or_design_changes_in_preview(self):
        before = [p.relative_to(self.project) for p in self.project.rglob('*')]
        self.assertFalse(self.send('recent')['runs'])
        example = dashboard('engineering_decide','demo','','{"mode":"propose","example":true}')
        request = json.dumps(dict(mode='propose',**example['example']))
        a = dashboard('engineering_decide','demo','',request)
        self.assertEqual(a,dashboard('engineering_decide','demo','',request))
        self.assertFalse(a['authorized'])
        self.assertTrue(a['plan']['selected'])
        self.assertEqual(before,[p.relative_to(self.project) for p in self.project.rglob('*')])

    def test_study_pause_and_verified_counterexample(self):
        ident = self.start(proposals.example())
        self.send('pause',run_id=ident)
        with self.assertRaises(ValueError):
            self.send('step',run_id=ident)
        self.send('resume',run_id=ident)
        v = self.send('step',run_id=ident)
        self.assertEqual(v['receipts'][0]['outcome'],'refuted',v['receipts'][0])
        self.assertEqual(v['preview']['plan']['repair'],['grid'])
        self.assertEqual(v['preview']['review']['blockers'],['grid'])
        self.assertLessEqual(v['spent']['compute'],49)
        self.assertTrue(v['spent']['compute'])
        self.assertEqual(self.send('get',run_id=ident)['spent'],v['spent'])
        with self.assertRaises(ValueError):
            self.send('step',run_id=ident)
        self.assertEqual(len(ledger.history(self.project)),1)

    def test_unrelated_claim_cannot_borrow_grid(self):
        body=proposals.example()
        body['decision']['claims'][0]['criterion']='实物已通过'
        v=self.send('step',run_id=self.start(body))
        self.assertFalse(v['receipts'][0]['evidence'])
        self.assertEqual(v['preview']['review']['cards']['grid']['verdict'],'unknown')
        self.assertFalse(v['authorized'])

    def test_auto_study_stops_only_on_a_real_counterexample(self):
        base=study.example()
        session=self.start(dict(task=dict(mode='study',**base)))
        view=self.send('step',run_id=session)
        row,=view['receipts']
        full=study.evaluate(base)
        self.assertEqual(row['raw']['status'],full['status'])
        self.assertEqual(row['raw']['stop'],'counterexample')
        self.assertIn(row['raw']['failures'][0],full['failures'])
        self.assertLess(view['spent']['compute'],full['cost']['exact'])
        self.assertEqual(len(row['raw']['unknown']),49-view['spent']['compute'])
        self.assertEqual(view['preview']['plan']['repair'],['grid'])

    def test_intermediate_violation_and_no_false_shortcut(self):
        p=dict(x=[0,1,2,3],y=[0,1,2,3],formula='1-(x-1)*(x-1)-(y-1)*(y-1)',limit=0.5)
        for args,status in ((p,'COUNTEREXAMPLE'),(dict(p,budget=5),'UNVERIFIED'),
                            (dict(p,limit=1),'GRID_SUPPORTED')):
            raw=study.evaluate(args,find_violation=True)
            self.assertEqual(raw['status'],status)
            if status=='GRID_SUPPORTED':
                self.assertEqual(raw['cost']['exact'],16)

    def test_next_batch_skips_completed_ids_before_top_cut(self):
        req=dict(decision=dict(snapshot='s',claims=[dict(id='goal',target='板',criterion='输入',condition='初稿')]),
                 inputs=dict(wish=dict(text='电池供电的呼吸灯')),limits=dict(top=1))
        run=self.start(req)
        one=self.send('step',run_id=run)
        self.assertNotEqual(one['preview']['plan']['selected'],one['receipts'][0]['proposal_id'])
        two=self.send('step',run_id=run)
        self.assertEqual(len({r['tool'] for r in two['receipts']}),2)

    def test_reject_injected_state_and_secrets(self):
        for field,value in [('state',dict(attempts=9)),('evidence',[dict(id='user')]),
                            ('context',{'api_key':'example'})]:
            body=proposals.example()
            body['decision'][field]=value
            with self.assertRaises(ValueError):
                self.start(body)
        self.assertEqual(self.send('recent')['runs'],[])
        with self.assertRaises(ValueError):
            self.send('apply',run_id='a',plan_id='b')

    def test_compose_under_constraints(self):
        group={'id':'A','cost':{'compute':1}}
        body=dict(decision=dict(snapshot='offline',claims=[
            dict(id='pick',target='board',condition='A',criterion='可组合')]),
            goals=[dict(kind='combine_candidates',params={},claim_ids=['pick'])],
            inputs=dict(combination=dict(groups={'topology':[group],'part':[group]})))
        v=self.send('step',run_id=self.start(body))
        self.assertNotEqual(v['receipts'][0]['status'],'TOOL_ERROR')
        self.assertEqual(v['preview']['review']['blockers'],['pick'])

    def test_opt_in_reference_history_is_not_evidence(self):
        request=dict(mode='propose',**proposals.example())
        source=self.project.parent/'examples'
        stages.init(source)
        def call(name,**args):
            return dashboard('engineering_session',name,'',json.dumps(args))
        source_id=call('examples',op='start',request=request)['run_id']
        old=call('examples',op='step',run_id=source_id)
        self.assertEqual(old['preview']['plan']['repair'],['grid'])
        for name in ('../examples','demo','D:/other'):
            with self.assertRaises(ValueError):
                call('demo',op='start',request=request,calibrate_from=name)
        args=dict(op='start',request=request,calibrate_from='examples')
        with self.assertRaises(security.ApprovalRequired):
            call('demo',**args)
        grant,=dashboard('security_view','examples')['approvals']
        self.assertEqual(grant['action'],'share')
        security.manage(source,'project','security_decide',dict(id=grant['id'],choice='once'))
        view=call('demo',**args)
        self.assertEqual(view['preview']['reference_trials'],1)
        self.assertTrue(view['preview']['plan']['selected'])
        self.assertEqual(view['preview']['plan']['verify'],['grid'])
        self.assertEqual(view['preview']['review']['evidence_log'],[])
        self.assertFalse(view['receipts'])
        with self.assertRaises(security.ApprovalRequired):
            call('demo',**args)


@unittest.skipUnless(find_spec('shapely'),'requires requirements-pcb.txt')
class Board(unittest.TestCase):
    setUp = test_pcb.PCB.setUp
    setup_board = test_pcb.PCB.setup_board
    send,start=Sessions.send,Sessions.start

    def request(self, *, route=False):
        rule=dict(kind='bypass',refs=['J1','R1'],source='synthetic',max_mil=65)
        options=dict(iterations=1,budget=400)
        if not route:
            options['electrical']=[rule]
        return dict(decision=dict(snapshot=self.base['snapshot'],claims=[
                        dict(id='test',target='R1',criterion='候选改进',condition='测试板')]),
                    goals=[dict(kind='plan_route' if route else 'place_near',claim_ids=['test'],
                                params=dict(net='SIG') if route else
                                dict(target='R1',reference='J1',constraint_ref='spacing'))],
                    inputs=dict(board=dict(self.base,options=options)))

    def plan(self, route=False):
        run_id=self.start(self.request(route=route))
        v=self.send('step',run_id=run_id)
        self.assertIn('board_plan',v['receipts'][0],v['receipts'][0])
        plan=v['receipts'][0]['board_plan']
        self.assertTrue(plan['can_apply'],plan)
        return dict(run_id=run_id,plan_id=plan['id'])

    def apply(self, args):
        return dashboard('engineering_apply_candidate','demo','',json.dumps(args))

    def grant(self, args):
        with self.assertRaises(security.ApprovalRequired):
            self.apply(args)
        row,=dashboard('security_view','demo')['approvals']
        with self.assertRaises(ValueError):
            security.manage(self.project,'project','security_decide',dict(id=row['id'],choice='project'))
        security.manage(self.project,'project','security_decide',dict(id=row['id'],choice='once'))

    def test_one_shot_copy_and_recovery(self):
        baseline=self.pcb.read_bytes()
        params=self.plan()
        with self.assertRaises(ValueError):
            self.apply(dict(params,plan_id='stale'))
        self.grant(params)
        self.assertFalse((self.project/'candidates').exists())
        v=self.apply(params)
        receipt=v['receipts'][-1]
        self.assertTrue(receipt['source'].startswith('candidates/'))
        self.assertEqual(receipt['native_drc'],'UNVERIFIED')
        self.assertIn('DRC',receipt['invalidated'])
        self.assertIn('native_drc',receipt['missing'])
        self.assertTrue(receipt['recovery'])
        self.assertEqual(self.pcb.read_bytes(),baseline)
        self.assertFalse(v['authorized'])
        with self.assertRaises(ValueError):
            self.apply(params)

    def test_changed_source_invalidates_approval(self):
        params=self.plan(route=True)
        self.grant(params)
        self.pcb.write_bytes(self.pcb.read_bytes()+b'\n')
        with self.assertRaises(ValueError):
            self.apply(params)
        self.assertFalse((self.project/'candidates').exists())

    def test_crash_after_copy_never_rewrites(self):
        params=self.plan(route=True)
        self.grant(params)
        with patch.object(ledger,'finish',side_effect=OSError('simulated interruption')):
            with self.assertRaises(OSError):
                self.apply(params)
        run_id=params['run_id']
        self.assertIsNotNone(self.send('get',run_id=run_id)['pending'])
        before=list((self.project/'candidates').iterdir())
        with self.assertRaises(ValueError):
            self.apply(params)
        resumed=self.send('resume',run_id=run_id)
        self.assertEqual(resumed['status'],'applied')
        self.assertEqual(before,list((self.project/'candidates').iterdir()))
        self.assertEqual(len(resumed['receipts']),2)
