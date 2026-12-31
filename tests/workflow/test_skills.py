import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from reda import acceptance,requirements,review,skills
from reda.core import security
from reda.core.jsonio import store,load_json
from reda.hardware_ir import read,service
from reda.ops.edit_journal import pending,PendingEdit
from reda.pipeline import stages
from reda.references import catalog,changes,service as references,sources
from reda.requirements.spec import render
from tests.eda.test_hardware_ir import document


class Skills(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.project = self.root/'demo'
        for ctx in (patch.dict(os.environ,REDA_CONFIG_HOME=str(self.root/'config'),REDA_PROJECTS=str(self.root),
                               REDA_REFERENCE_ROOTS=''),
                    patch.object(catalog,'roots',return_value=[('project',self.project)]),
                    patch.object(sources,'request',side_effect=AssertionError('unexpected network'))):
            ctx.start()
            self.addCleanup(ctx.stop)
        stages.init(self.project)
        self.folder = self.project/'proposal'
        self.folder.mkdir()
        self.source = 'engineering/board/board.eprj3'
        self.board = (self.project/self.source).parent
        (self.board/'pcb').mkdir(parents=True)
        (self.board/'sch').mkdir()
        store(self.project/self.source,dict(format='folder',name='board'))
        parts = {}
        for ref,mpn,value,nets in [('U1','TLC555QDRG4','timer',{'8':'VCC','1':'GND'}),
                                   ('R1','partR1','10k',{'1':'VCC','2':'OUT'}),
                                   ('R2','partR2','5k',{'1':'VCC','2':'OUT'})]:
            props = {'Designator':ref,'Value':value,'Device':'dev'+ref,'Unique ID':'id'+ref,
                     'Manufacturer Part':mpn,'Footprint':'0805','Supplier Footprint':'0805'}
            parts[ref]=dict(props=props,pinInfoMap={i:dict(net=n) for i,n in nets.items()})
        self.pcb = self.board/'pcb/board.epcb2'
        self.pcb.write_text(document('PCB',parts),encoding='utf8')
        (self.board/'sch/page.esch2').write_text(document('SCH_PAGE',parts),encoding='utf8')
        store(self.board/'pcb/board.topology.json',dict(source='fixture',rails_v={'VCC':[5,5]}))
        self.req = requirements.parse('Type-C，闪烁，输入5V，成本10元，板尺寸30x20mm')
        self.criteria = acceptance.build(self.req)
        (self.project/'spec.md').write_bytes(render(self.req).encode())
        self.steps = [dict(op='place_components',ref='R1',x=77,y=30)]

    def prepare(self,safe=True):
        meta = dict(title='Type-C LED',license='MIT',input_v=[4.5,5.5])
        if safe:
            meta.update(safety=dict(source='fixture',result='fixture',date='2026-01-01',status='pass'))
        store(self.board/'reference.json',meta)
        def invoke(op,**args):
            return references.run(self.project,'P1','reference_'+op,args)
        search = invoke('search',**self.req['reference_search'])
        cid = next(c['id'] for c in search['candidates'] if c['source']=='local')
        invoke('analyze',id=cid)
        comp = invoke('compare',search=search['search'])
        invoke('select',id=cid,comparison=comp['comparison'],reason='离线合成样例')
        self.plan,self.proposal,self.old = changes.prepare(self.project,self.req,self.criteria)
        self.initial = read(self.project,self.source)
        self.proposal.update(schema='reda.changes.v2',execution=dict(source=self.source,snapshot=self.initial['snapshot'],
            operations=[dict(step=s,impact='修改候选副本，复核板框和供电',rollback='弃用副本，回到原快照',
                             verify=['H2.input_v','H2.board_mm']) for s in self.steps]))
        return self.save()

    def save(self):
        report = review.build(self.req,self.criteria,self.plan,project=self.project,refs=self.project/'refs',changes=self.proposal)
        for key,obj in dict(requirements=self.req,acceptance=self.criteria,execution_plan=self.plan,
                            changes=self.proposal,review=report).items():
            store(self.folder/(key+'.json'),obj)
        return report

    def run_skills(self,request=None):
        return skills.run(self.project,'proposal',request=request)

    def decide(self,choice='once'):
        approvals = security.manage(self.project,'project','security_view',{})['approvals']
        row = next(r for r in approvals if r['state']=='pending' and r['resource'].startswith('H5 '))
        security.manage(self.project,'project','security_decide',dict(id=row['id'],choice=choice))

    def approve(self):
        request = self.run_skills()['request']
        with self.assertRaises(security.ApprovalRequired): self.run_skills(request)
        self.decide()
        return request

    def test_cli_copy_and_restore(self):
        self.assertEqual(self.prepare()['status'],'pending_review')
        def cli(cmd,code,*args):
            p = subprocess.run([sys.executable,'-B','-m','reda.skills',cmd,'--project',self.project,
                                '--folder','proposal',*args],capture_output=True,timeout=30)
            self.assertEqual(p.returncode,code,(p.stdout,p.stderr))
            return json.loads(p.stdout)
        preview = cli('preview',0)
        self.assertEqual(preview['status'],'pending_approval')
        args = ['--request',preview['request']]
        self.assertEqual(cli('apply',1,*args)['status'],'approval_required')
        self.assertFalse((self.project/'candidates').exists())
        self.decide()
        result = cli('apply',0,*args)
        self.assertEqual(result['status'],'pending_verification')
        self.assertIs(result['authorized'],False)
        receipt = result['receipt']
        self.assertEqual(read(self.project,receipt['source'])['components']['R1']['placement']['x'],77)
        self.assertEqual(read(self.project,self.source),self.initial)
        self.assertEqual(pending(self.project),[])
        self.assertEqual(cli('apply',1,*args)['status'],'approval_required')
        self.assertEqual(len(list((self.project/'candidates').rglob('*.eprj3'))),1)
        restored = service.execute(self.project,'restore',dict(recovery=receipt['recovery']))
        self.assertEqual(restored['snapshot'],self.initial['snapshot'])

    def test_derived_enet_is_not_independent(self):
        from reda import verification
        self.steps = [dict(op='set_value',ref='R2',value='6k')]
        self.prepare()
        exported = {ref:dict(props={'Designator':ref,'Value':part['value']},
                             pinInfoMap={pin:dict(net=net) for pin,net in part['pins'].items()})
                    for ref,part in self.initial['components'].items()}
        store(self.board/'board.enet.json',dict(components=exported))
        self.proposal['execution']['snapshot']=read(self.project,self.source)['snapshot']
        self.save()
        result = self.run_skills(self.approve())
        pins = verification.verify(self.project,'proposal',result)['checks']['pins']
        self.assertEqual(pins['status'],'UNVERIFIED')
        self.assertEqual(pins['provenance'],'derived')

    def test_batch(self):
        self.steps = [dict(op='edit_schematic',file='sch/page.esch2',net='VCC',points=[[10,0],[20,0]]),
                      dict(op='set_value',ref='R2',value='6k'),dict(op='replace_component',ref='R1',donor='R2'),
                      *self.steps,dict(op='route_pcb',net='VCC',layer=1,width=8,points=[[0,1],[10,1]])]
        self.prepare()
        result = self.run_skills(self.approve())
        ir = read(self.project,result['receipt']['source'])
        self.assertEqual(ir['components']['R2']['value'],'6k')
        self.assertEqual(ir['components']['R1']['mpn'],'partR2')
        self.assertEqual(len(ir['geometry']['pcb/board.epcb2']),1)
        self.assertEqual(ir['pages'][0]['audit']['counts']['segments'],2)
        self.assertEqual(read(self.project,self.source),self.initial)

    def test_sync_against_independent_export(self):
        self.steps = [dict(op='sync_pcb',pins=['R1.2'])]
        self.prepare()
        exported = {ref:dict(props={'Designator':ref},pinInfoMap={pin:dict(net=net) for pin,net in part['pins'].items()})
                    for ref,part in self.initial['components'].items()}
        exported['R1']['pinInfoMap']['2']['net']='GND'
        store(self.board/'board.enet.json',dict(components=exported))
        before = read(self.project,self.source)
        self.proposal['execution']['snapshot']=before['snapshot']
        self.save()
        receipt = self.run_skills(self.approve())['receipt']
        self.assertEqual(read(self.project,receipt['source'])['components']['R1']['pins']['2'],'GND')
        self.assertEqual(read(self.project,self.source),before)

    def test_schema_and_order(self):
        self.prepare()
        op = self.proposal['execution']['operations'][0]
        for bad in [dict(op='script'),dict(self.steps[0],x=True),dict(self.steps[0],extra='x'),
                    dict(op='sync_pcb',pins=[]),dict(op='route_pcb',net='VCC',width=-1,points=[],layer=1)]:
            with self.subTest(step=bad), self.assertRaises(ValueError):
                op['step']=bad
                self.save()
        op['step']=self.steps[0]
        self.proposal['execution']['operations'].append(dict(op,step=dict(op='set_value',ref='R1',value='4k')))
        with self.assertRaisesRegex(ValueError,'顺序'): self.save()
        self.proposal['execution']['operations']=[op]*17
        with self.assertRaisesRegex(ValueError,'16'): self.save()

    def test_v1_cannot_execute(self):
        self.prepare()
        self.assertEqual(self.old['status'],'pending_review')
        self.assertEqual(skills.gate(self.old)['status'],'blocked')
        self.proposal.pop('execution')
        self.proposal['schema']='reda.changes.v1'
        self.save()
        with self.assertRaisesRegex(ValueError,'文字建议'): self.run_skills()

    def test_reuse_requires_safety_evidence(self):
        result = self.prepare(safe=False)
        self.assertIn('reuse_blocked',[f['code'] for f in result['findings']])
        with self.assertRaisesRegex(ValueError,'复用'): self.run_skills()

    def test_stale_files_and_report(self):
        self.prepare()
        request = self.approve()
        report = load_json(self.folder/'review.json')
        report['authorized']=True
        store(self.folder/'review.json',report)
        with self.assertRaisesRegex(ValueError,'H4'): self.run_skills(request)
        self.save()
        self.pcb.write_bytes(self.pcb.read_bytes()+b'\n')
        with self.assertRaisesRegex(ValueError,'版本'): self.run_skills(request)
        self.proposal['execution']['snapshot']=read(self.project,self.source)['snapshot']
        self.save()
        with self.assertRaisesRegex(ValueError,'拟选板'): self.run_skills()
        self.assertFalse((self.project/'candidates').exists())

    def test_auto_needs_explicit_approval_bound_to_exact_steps(self):
        self.prepare()
        security.manage(self.project,'project','security_policy',dict(mode='auto'))
        request = self.approve()
        self.steps[0]['x']+=1
        self.save()
        with self.assertRaisesRegex(ValueError,'预览'): self.run_skills(request)
        with self.assertRaises(security.ApprovalRequired): self.run_skills(self.run_skills()['request'])
        self.assertFalse((self.project/'candidates').exists())

    def test_policy_scope_and_rejection(self):
        self.prepare()
        with security.session(self.project,'P4'):
            with self.assertRaisesRegex(ValueError,'跨工序'): self.run_skills(self.run_skills()['request'])
        with security.session(self.root,'project'):
            with self.assertRaises(security.AccessDenied): self.run_skills()
        request = self.run_skills()['request']
        with self.assertRaises(security.ApprovalRequired): self.run_skills(request)
        self.decide('rejected')
        with self.assertRaises(security.AccessDenied): self.run_skills(request)
        security.manage(self.project,'project','security_policy',dict(mode='read'))
        with self.assertRaises(security.AccessDenied): self.run_skills(request)
        self.assertFalse((self.project/'candidates').exists())

    def test_drift_during_approval_never_dispatches(self):
        self.prepare()
        request = self.approve()
        original = skills._approve
        def change(*args):
            approval = original(*args)
            (self.project/'spec.md').write_bytes(b'changed')
            return approval
        with patch.object(skills,'_approve',side_effect=change),self.assertRaisesRegex(ValueError,'规格'):
            self.run_skills(request)
        self.assertFalse((self.project/'candidates').exists())
        self.assertEqual(pending(self.project),[])

    def test_receipt_disagreement_requires_reconciliation(self):
        self.prepare()
        request = self.approve()
        apply = service.TOOLS['apply'][1]
        def mismatch(*args,**kwargs):
            receipt = apply(*args,**kwargs)
            receipt['snapshot']='0'*64
            return receipt
        with patch.dict(service.TOOLS,{'apply':('copy',mismatch)}),self.assertRaises(PendingEdit):
            self.run_skills(request)
        self.assertEqual(len(pending(self.project)),1)
        self.assertEqual(read(self.project,self.source),self.initial)
        self.assertEqual(len(list((self.project/'candidates').rglob('*.eprj3'))),1)

    def test_interrupted_write_blocks_retry(self):
        self.prepare()
        request = self.approve()
        with patch.dict(service.TOOLS,{'apply':('copy',unittest.mock.Mock(side_effect=TimeoutError('timeout'))) }):
            with self.assertRaises(PendingEdit): self.run_skills(request)
        self.assertEqual(len(pending(self.project)),1)
        with self.assertRaises(PendingEdit): self.run_skills(request)
        self.assertFalse((self.project/'candidates').exists())

    def test_scope_spec_and_missing_rollback(self):
        self.prepare()
        execution = self.proposal['execution']
        for source in ('../board.eprj3','engineering/../board.eprj3','candidates/board/board.eprj3'):
            execution['source']=source
            with self.assertRaises(ValueError): self.save()
        execution['source']=self.source
        execution['operations'][0]['rollback']=' '
        with self.assertRaisesRegex(ValueError,'回退'): self.save()
        (self.project/'spec.md').write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError,'规格'): self.run_skills()
