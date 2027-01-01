import json
from copy import deepcopy
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

from tests.workflow import test_skills
from reda import skills,verification
from reda.core import security
from reda.core.jsonio import load_json,store
from reda.hardware_ir import read,service
from reda.ops.edit_journal import journal
from reda.verification.repair import propose_sync


class Verification(unittest.TestCase):
    def setUp(self):
        self.fixture = test_skills.Skills()
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.setUp()
        self.project = self.fixture.project

    def execute(self,partial=False,wrong_part=False):
        s = self.fixture
        if partial:
            s.steps = [dict(op='sync_pcb',pins=['R1.2'])]
        s.prepare()
        if partial:
            exported = {ref:dict(props={'Designator':ref},pinInfoMap={k:dict(net=n) for k,n in v['pins'].items()})
                        for ref,v in s.initial['components'].items()}
            exported['R1']['pinInfoMap']={'1':dict(net='OUT'),'2':dict(net='GND')}
            if wrong_part:
                exported['R1']['props']['Manufacturer Part']='other-part'
            store(s.board/'board.enet.json',dict(components=exported))
            s.proposal['execution']['snapshot']=read(self.project,s.source)['snapshot']
            s.save()
        self.result = s.run_skills(s.approve())
        self.ir = read(self.project,self.result['receipt']['source'])
        self.receipt = self.project/'receipt.json'
        store(self.receipt,self.result)

    def verify(self,**options):
        return verification.verify(self.project,'proposal',self.result,**options)

    def cli(self,code,*args,receipt=None,folder='proposal'):
        p = subprocess.run([sys.executable,'-B','-m','reda.verification',receipt or self.receipt,
                            '--project',self.project,'--folder',folder,*args],capture_output=True,timeout=60)
        self.assertEqual(p.returncode,code,(p.stdout,p.stderr))
        return json.loads(p.stdout)

    def drc(self,**fields):
        data = dict(snapshot=self.ir['snapshot'],pcb_sha256=self.ir['files'][self.ir['pcb']],
                    state='passed',totalCount=0,failedItems=0,violations=[])
        store(self.project/'drc.json',dict(data,**fields))

    def test_cli_repair_requires_new_approval_and_preserves_candidate(self):
        self.execute(partial=True)
        old = read(self.project,self.fixture.source)
        report = self.cli(1,'--propose','--out','initial')
        self.assertEqual(report['status'],'FAIL')
        self.assertEqual(report['checks']['pins']['differences'],[dict(pin='R1.1',pcb='VCC',enet='OUT')])
        self.assertEqual(report['repair']['added'],['R1.1'])
        self.assertIs(report['repair']['authorized'],False)
        self.assertEqual(report['repair']['review']['status'],'pending_review')
        self.assertEqual(report,load_json(self.project/'initial/verification.json'))
        self.assertIn('R1.1',(self.project/'initial/verification.md').read_text(encoding='utf8'))
        self.assertEqual(self.cli(2,'--out','initial')['status'],'BLOCKED')
        folder = 'initial/repair'
        request = skills.run(self.project,folder)['request']
        self.assertNotEqual(request,self.result['request'])
        with self.assertRaises(ValueError): skills.run(self.project,folder,request=self.result['request'])
        with self.assertRaises(security.ApprovalRequired): skills.run(self.project,folder,request=request)
        self.assertEqual(len(list((self.project/'candidates').rglob('*.eprj3'))),1)
        self.fixture.decide()
        repaired = skills.run(self.project,folder,request=request)
        path = self.project/'repaired.json'
        store(path,repaired)
        chain = self.cli(2,'--previous',self.receipt,'--previous-folder','proposal',
                         '--out','rechecked',receipt=path,folder=folder)
        self.assertEqual(chain['status'],'UNVERIFIED',chain)
        self.assertEqual(chain['repair']['status'],'rechecked')
        self.assertEqual(chain['repair']['remaining'],0)
        self.assertEqual(chain['repair']['selected'],chain['candidate'])
        self.assertEqual(chain['repair']['baseline']['recovery'],self.result['receipt']['recovery'])
        from reda.verification.repair import outcome
        changed = deepcopy(chain)
        changed['checks']['pins'] = report['checks']['pins']
        changed['failures'] = ['pins']
        stopped = outcome(report,changed,chain['repair']['baseline'])
        self.assertEqual(stopped['status'],'stopped')
        self.assertEqual(stopped['repeated'],['R1.1'])
        from reda.application import run
        current = read(self.project,repaired['receipt']['source'])
        self.drc(snapshot=current['snapshot'],pcb_sha256=current['files'][current['pcb']],
                 state='failed',totalCount=1,violations=[dict(errorType='clearance')])
        args = dict(folder=folder,receipt=path.name,previous=self.receipt.name,
                    previous_folder='proposal',drc_file='drc.json')
        rollback = run(self.project,'verify',args)['repair']
        self.assertEqual(rollback['new_failures'],['drc'])
        self.assertEqual(rollback['status'],'rollback')
        self.assertEqual(rollback['selected']['snapshot'],old['snapshot'])
        with self.assertRaises(ValueError):
            run(self.project,'verify',dict(args,propose=True))
        with self.assertRaises(ValueError):
            verification.recheck(self.project,'proposal',self.result,'proposal',self.result)
        final = verification.verify(self.project,folder,repaired,propose=True)
        self.assertEqual(final['checks']['pins']['status'],'PASS')
        self.assertEqual(final['checks']['pins']['differences'],[])
        self.assertEqual(final['repair']['status'],'not_needed')
        self.assertEqual(final['status'],'UNVERIFIED')
        self.assertIs(final['authorized'],False)
        self.assertNotEqual(final['candidate'],report['candidate'])
        self.assertEqual(read(self.project,self.fixture.source),old)
        self.assertEqual(read(self.project,self.ir['source']),self.ir)

    def test_missing_evidence_is_not_acceptance(self):
        self.execute()
        result = self.cli(2,'--out','report')
        self.assertEqual(result['status'],'UNVERIFIED')
        self.assertIs(result['authorized'],False)
        self.assertEqual(result['checks']['pins']['status'],'UNVERIFIED')
        self.assertCountEqual([r['id'] for r in result['criteria'] if r['affected']],self.result['verify'])
        self.assertTrue(all(r['status']=='UNVERIFIED' for r in result['criteria']))
        self.assertEqual(result['invalidated'],self.result['receipt']['invalidated'])

    def test_receipt_substitution(self):
        self.execute()
        original = deepcopy(self.result)
        for key,value in [('verify',[]),('authorized',True),('operation_id','0'*32),('request','other'),
                          ('status','pending_approval'),('review_sha256','old')]:
            with self.subTest(field=key),self.assertRaises(ValueError):
                self.result = dict(original,**{key:value})
                self.verify()
        for key,value in [('delta',{}),('source',self.fixture.source),('snapshot','other'),('invalidated',[])]:
            with self.subTest(field=key),self.assertRaises(ValueError):
                self.result = dict(original,receipt=dict(original['receipt'],**{key:value}))
                self.verify()

    def test_stale_candidate_and_source(self):
        self.execute()
        pcb = (self.project/self.ir['source']).parent/self.ir['pcb']
        before = pcb.read_bytes()
        pcb.write_bytes(before+b'\n')
        with self.assertRaisesRegex(ValueError,'失效'): self.verify()
        pcb.write_bytes(before)
        self.fixture.pcb.write_bytes(before+b'\n')
        with self.assertRaisesRegex(ValueError,'版本|工程'): self.verify()

    def test_journal_pending_or_revoked(self):
        self.execute()
        with journal(self.project) as db:
            db.execute("UPDATE edits SET status='pending'")
        with self.assertRaisesRegex(ValueError,'未找到'): self.verify()
        with journal(self.project) as db:
            db.execute("UPDATE edits SET status='applied'")
        with security.database() as db:
            db.execute("UPDATE approvals SET state='revoked' WHERE state='used'")
        with self.assertRaisesRegex(ValueError,'审批'): self.verify()

    def test_cross_project_and_stale_materials(self):
        self.execute()
        with security.session(self.fixture.root,'project'),self.assertRaises(security.AccessDenied): self.verify()
        (self.project/'spec.md').write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError,'规格'): self.verify()

    def test_drc_binding_and_incomplete_results(self):
        self.execute()
        for changes in [dict(snapshot='old'),dict(pcb_sha256='wrong'),dict(failedItems=1),dict(totalCount=2)]:
            self.drc(**changes)
            with self.subTest(fields=changes),self.assertRaises(ValueError): self.verify(drc_file='drc.json')
        self.drc()
        report = self.verify(drc_file='drc.json')
        self.assertEqual(report['checks']['drc']['status'],'PASS')
        self.assertEqual(report['status'],'UNVERIFIED')
        self.drc(state='failed',totalCount=1,violations=[dict(errorType='clearance')])
        report = self.verify(drc_file='drc.json',propose=True)
        self.assertEqual(report['failures'],['drc'])
        self.assertEqual(report['repair']['status'],'manual')

    def test_replaced_drc_is_rejected_after_reading_the_report(self):
        from reda.checks import drc
        self.execute()
        self.drc()
        inspect = drc.inspect_report

        def drift(data):
            self.drc(snapshot='changed')
            return inspect(data)

        with patch.object(drc,'inspect_report',side_effect=drift),self.assertRaisesRegex(ValueError,'DRC 报告已变化'):
            verification._drc(self.project, 'drc.json', self.ir)

    def test_format_is_not_erc_or_drc(self):
        self.execute()
        with patch.object(service.driver,'call',return_value=dict(ok=True)) as call:
            report = self.verify(check_format=True)
        self.assertEqual(call.call_count,1)
        self.assertEqual(report['checks']['format']['status'],'PASS')
        for key in ('drc','erc'):
            self.assertEqual(report['checks'][key]['status'],'UNVERIFIED')
        with patch.object(service.driver,'call',return_value=dict(ok=False)):
            self.assertEqual(self.verify(check_format=True)['failures'],['format'])

    def test_drift_during_verification(self):
        self.execute()
        compare = verification._pins
        def drift(project,model):
            pins = compare(project,model)
            pcb = (project/model['source']).parent/model['pcb']
            pcb.write_bytes(pcb.read_bytes()+b'\n')
            return pins
        with patch.object(verification,'_pins',side_effect=drift),self.assertRaisesRegex(ValueError,'失效'):
            self.verify()

    def test_pin_difference_cannot_hide_material_conflict(self):
        self.execute(partial=True,wrong_part=True)
        result = self.verify(propose=True)
        self.assertEqual(result['repair']['status'],'manual')
        self.assertEqual(result['checks']['pins']['differences'][0]['pin'],'R1.1')
        self.assertIn('R1 PCB 与 ENET 物料不一致',result['checks']['design']['failures'])
        self.assertEqual(len(list((self.project/'candidates').rglob('*.eprj3'))),1)

    def test_repair_refuses_ambiguous_targets_or_budget_overrun(self):
        self.execute(partial=True)
        report = self.verify()
        self.assertIsNone(report['repair'])
        docs = skills._read(self.project,'proposal')
        params = dict(source=self.fixture.source,snapshot=self.result['receipt']['before'],steps=self.fixture.steps)
        diff = report['checks']['pins']['differences'][0]
        for rows in [[dict(diff,pin='R2.1')],[dict(diff,pin='R1.2')],[dict(diff,enet=None)],
                     [dict(diff,enet='unlisted')],[diff]*5]:
            report['checks']['pins']['differences']=rows
            with self.subTest(rows=rows):
                self.assertEqual(propose_sync(self.project,docs,report,self.ir,params)['status'],'manual')
        report['checks']['pins']['differences']=[diff]
        with patch.object(service,'execute',side_effect=ValueError('已有铜箔')):
            self.assertEqual(propose_sync(self.project,docs,report,self.ir,params)['status'],'manual')

    def timer_model(self,cap=True):
        parts = dict(C1=dict(kind='capacitor'),R1=dict(kind='resistor'),U2=dict(kind='555'))
        branch = dict(kind='timer_rc',refs=['C1','R1','U2'],inputs_si=dict(C1=10e-6,R1=1e4),
                      nominal=dict(ra_ohm=1e4,rb_ohm=3e5,period_s=4.2))
        if not cap:
            parts.pop('C1')
        return dict(branches=[branch],components=parts)

    def sim_row(self,period=4.23,lo=4.0,hi=4.5,status='MEASURED',target=(3,5)):
        run = dict(status=status,reason=None if status=='MEASURED' else '不收敛',tolerance=dict(r=0.01,c=0.2),
                   assumption='a',range_s=[lo,hi] if status=='MEASURED' else None,
                   nominal=dict(status=status,reason=None,model=dict(name='m',sha256='0'*64),netlist_sha256='1'*64,
                                ideal_s=4.2,note='n',**(dict(period_s=period,swing_v=[0,3.7]) if status=='MEASURED' else {})))
        c = dict(id='H2.period_s',field='period_s',check='numeric',blocked_by=[],priority='required',
                 target=dict(unit='s',operator='range',value=list(target)))
        with patch('reda.simulation.sweep',return_value=run):
            return verification._simulate(self.timer_model(),c,dict(model='m.lib',vcc=3.7,tolerance=dict(r=0.01,c=0.2)))

    def test_simulation_needs_every_corner_inside_target(self):
        self.assertEqual(self.sim_row()['status'],'PASS')
        self.assertEqual(self.sim_row(lo=2.5)['status'],'UNVERIFIED')
        self.assertEqual(self.sim_row(period=9,lo=8,hi=10)['status'],'FAIL')
        self.assertEqual(self.sim_row(status='UNVERIFIED')['status'],'UNVERIFIED')

    def test_simulation_refuses_unclear_inputs(self):
        for request in (dict(model='m'),dict(model='m',vcc=3.7,extra=1),'x'):
            with self.subTest(request=request),self.assertRaises(ValueError):
                verification._simulate(self.timer_model(),None,request)
        row = verification._simulate(self.timer_model(cap=False),None,dict(model='m',vcc=3.7))
        self.assertEqual(row['status'],'UNVERIFIED')

    def test_simulation_is_not_a_measurement(self):
        c = dict(id='H2.period_s',field='period_s',label='周期',target=dict(unit='s',operator='eq',value=8),
                 check='numeric',blocked_by=[],priority='required',evidence_required='波形')
        row, = verification._criteria(dict(criteria=[c]),dict(branches=[]),[c['id']],
                                      dict(status='PASS',period_s=8,range_s=[7,9]))
        self.assertEqual((row['status'],row['simulated_s']),('UNVERIFIED',8))
        row, = verification._criteria(dict(criteria=[c]),dict(branches=[]),[c['id']],
                                      dict(status='FAIL',period_s=3,range_s=[2,4]))
        self.assertEqual(row['status'],'FAIL')

    def test_nominal_period_cannot_replace_measurement(self):
        c = dict(id='H2.period_s',field='period_s',label='周期',target=dict(unit='s',operator='eq',value=8),
                 check='numeric',blocked_by=[],priority='required',evidence_required='波形')
        for period,status in [(8,'UNVERIFIED'),(4,'FAIL')]:
            model = dict(branches=[dict(kind='timer_rc',nominal=dict(period_s=period))])
            row, = verification._criteria(dict(criteria=[c]),model,[c['id']])
            self.assertEqual(row['status'],status)
