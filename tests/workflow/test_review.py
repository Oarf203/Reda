import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from reda import acceptance, planning, requirements, review
from reda.core.jsonio import load_json, store
from reda.pipeline import stages
from reda.references import catalog, service, sources
from reda.requirements.spec import render


SPEC = 'OLED，输入5V，板尺寸30×20mm，成本不超过20元'


def inputs(text):
    req = requirements.parse(text)
    criteria = acceptance.build(req)
    return req,criteria,planning.build(req,criteria)


def codes(report):
    return {f['code'] for f in report['findings']}


class Review(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.project = self.root/'demo'
        self.refs = self.project/'refs'
        for ctx in (patch.dict(os.environ,REDA_CONFIG_HOME=str(self.root/'home'),REDA_PROJECTS=str(self.root),
                               REDA_REFERENCE_ROOTS=''),
                    patch.object(catalog,'roots',return_value=[('project',self.project)]),
                    patch.object(sources,'request',side_effect=AssertionError('unexpected network'))):
            ctx.start()
            self.addCleanup(ctx.stop)
        stages.init(self.project)
        self.data = inputs(SPEC)

    def publish(self,license_id='MIT',breath=False):
        design = self.project/'design'
        design.mkdir()
        req = self.data[0]
        (self.project/'spec.md').write_bytes(render(req).encode())
        store(design/'reference.json',dict(title=req['reference_search']['query'],input_v=[4,6],license=license_id))
        if breath:
            examples = Path(__file__).resolve().parents[2]/'projects/BREATH-555-R3/checks/offline'
            for name,suffix in [('pins.enet.json','enet'),('r3.topology.json','topology')]:
                (design/f'model.{suffix}.json').write_bytes((examples/name).read_bytes())
        else:
            chip = dict(props={'Designator':'U1','Manufacturer Part':'TLC555QDRG4'},
                        pinInfoMap={'8':dict(net='BAT'),'1':dict(net='GND')})
            store(design/'model.enet.json',dict(components={'1':chip}))
            store(design/'model.topology.json',dict(source='lab',rails_v={'BAT':[5,6]}))

        def call(name,**params):
            return service.run(self.project,'P1','reference_'+name,params)
        found = call('search',**req['reference_search'])
        self.cid = next(c['id'] for c in found['candidates'] if c['source']=='local')
        call('analyze',id=self.cid)
        comp = call('compare',search=found['search'])
        call('select',id=self.cid,comparison=comp['comparison'],reason='本地离线审查')

    def check(self,changes=None):
        report = review.build(*self.data,refs=self.refs,changes=changes)
        self.assertIs(report['authorized'],False)
        return report

    def changes(self):
        report = self.check()
        ids = [row['id'] for row in report['coverage']]
        items = [dict(action='add',basis=i,object=obj,before='无记录',after='补充记录',
                      impact='验收资料',rollback='还原上一版记录',verify=ids[i::2])
                 for i,obj in enumerate(['首件测试记录','采购核对记录'])]
        return dict(schema='reda.changes.v1',scope='candidate_copy',binding=report['binding'],items=items)

    def rewrite(self,name,change):
        path = self.refs/name
        old = catalog.sha(path.read_bytes())
        data = load_json(path)
        change(data)
        store(path,data)
        manifest = self.refs/'refs.md'
        manifest.write_bytes(manifest.read_bytes().replace(old.encode(),catalog.sha(path.read_bytes()).encode()))

    def test_no_reference_or_approval(self):
        report = review.build(*self.data)
        self.assertEqual(report['status'],'blocked')
        self.assertIs(report['authorized'],False)
        self.assertEqual(codes(report),{'reference_missing','changes_missing','missing_verification'})
        with self.assertRaises(ValueError): review.build(*self.data,changes={})

    def test_real_handoff_pending_only_and_read_only(self):
        self.publish()
        def snapshot():
            return {p:p.read_bytes() for p in self.project.rglob('*') if p.is_file()}
        before = snapshot()
        self.assertIn('changes_missing',codes(self.check()))
        result = self.check(self.changes())
        self.assertEqual(result['status'],'pending_review',result['findings'])
        self.assertTrue(all(row['linked'] for row in result['coverage']))
        self.assertEqual(before,snapshot())

    def test_pins_only_cannot_supply_missing_chip_models(self):
        self.data = inputs('呼吸灯，周期约8秒')
        self.publish('unknown',breath=True)
        result = self.check()
        self.assertTrue({'questions_open','research_only','period_unknown','rail_unknown'}<=codes(result))
        self.assertEqual(result['estimates'],[])

    def test_nominal_is_not_measurement(self):
        self.data = inputs('呼吸灯，周期约8秒')
        self.publish()
        ref = review.handoff.read(self.refs,self.data[0])
        ref['evidence']['boards'][0].update(branch_count=1,branches=[
            dict(kind='timer_rc',refs=['U1'],nominal=dict(period_s=4.23))])
        with patch.object(review.handoff,'read',return_value=ref):
            result = self.check()
        self.assertIn('period_tolerance',codes(result))
        self.assertAlmostEqual(result['estimates'][0]['nominal_s'],4.23,delta=0.02)
        self.assertEqual(result['estimates'][0]['comparison'],'blocked')

    def test_unselected_analysis_diagnostic_only(self):
        self.publish()
        raw = dict(load_json(self.refs/f'evidence/{self.cid}.json'),id=self.cid)
        result = review.build(*self.data,analysis=raw)
        self.assertEqual(result['status'],'blocked')
        self.assertIs(result['authorized'],False)
        self.assertIsNone(result['reference'])
        self.assertIn('reference_missing',codes(result))
        with self.assertRaises(ValueError): review.build(*self.data,analysis=raw,refs=self.refs)
        with self.assertRaises(ValueError): review.build(*self.data,analysis=raw,changes=self.changes())
        with self.assertRaises(ValueError): review.build(*self.data,analysis={})
        raw['boards'][0]['constraints'][0]['actual_v'] = [3,4.2]
        self.assertIn('rail_conflict',codes(review.build(*self.data,analysis=raw)))

    def test_plan_and_spec_drift(self):
        self.publish()
        self.data[2]['ready'].append('review')
        with self.assertRaises(ValueError): self.check()
        self.data = inputs(SPEC.replace('20元','22元'))
        with self.assertRaisesRegex(ValueError,'规格版本'): self.check()

    def test_modified_attachment_and_duplicate_manifest(self):
        self.publish()
        manifest = self.refs/'refs.md'
        original = manifest.read_bytes()
        manifest.write_bytes(original+original.splitlines(keepends=True)[-1])
        with self.assertRaisesRegex(ValueError,'重复'): self.check()
        manifest.write_bytes(original)
        (self.refs/'borrows.json').write_bytes(b'[] ')
        with self.assertRaisesRegex(ValueError,'附件摘要'): self.check()

    def test_inconsistent_decision_and_evidence_with_updated_hashes(self):
        self.publish()
        self.rewrite('selected.json',lambda obj: obj.update(status='approved'))
        with self.assertRaisesRegex(ValueError,'拟选状态'): self.check()
        self.rewrite('selected.json',lambda obj: obj.update(status='pending_review'))
        self.rewrite(f'evidence/{self.cid}.json',lambda obj: obj.update(boards=[]))
        with self.assertRaisesRegex(ValueError,'证据版本'): self.check()

    def test_inconsistent_license_and_revision(self):
        self.publish()
        self.rewrite('sources.json',lambda obj: obj[self.cid].update(license='unknown'))
        with self.assertRaisesRegex(ValueError,'许可'): self.check()
        self.rewrite('sources.json',lambda obj: obj[self.cid].update(license='MIT',revision='other'))
        with self.assertRaisesRegex(ValueError,'候选版本'): self.check()

    def test_deleted_difference_with_updated_hash(self):
        self.publish()
        self.rewrite('differences.json',lambda obj: obj[self.cid]['add'].pop())
        with self.assertRaisesRegex(ValueError,'差异'): self.check()

    def test_incomplete_or_inconsistent_item_not_covered(self):
        self.publish()
        for key,value,code in [('basis',True,'missing_basis'),('basis',99,'missing_basis'),
                               ('rollback',' ','missing_safeguards'),('impact',None,'missing_safeguards'),
                               ('after','无记录','inconsistent_action'),('verify',['H2.none'],'unknown_criterion'),
                               ('object','采购核对记录','duplicate_object'),('action','write','invalid_action')]:
            with self.subTest(field=key,value=value):
                changes = self.changes()
                changes['items'][0][key] = value
                report = self.check(changes)
                self.assertTrue({code,'unplanned_difference','missing_verification'}<=codes(report),codes(report))
                self.assertEqual(report['status'],'blocked')

    def test_stale_or_unsafe_changes(self):
        self.publish()
        changes = self.changes()
        changes.update(scope='original')
        changes['binding']['comparison'] = 'old'
        result = self.check(changes)
        self.assertTrue({'unsafe_scope','stale_changes'}<=codes(result))
        self.assertFalse(any(row['linked'] for row in result['coverage']))
        self.assertIn('changes_missing',codes(self.check(dict(self.changes(),items=[]))))

    def test_electrical_rechecks_passed_numbers(self):
        self.publish()
        ref = review.handoff.read(self.refs,self.data[0])
        self.assertEqual(ref['row']['status'],'pass')
        board = ref['evidence']['boards'][0]
        board['constraints'][0]['actual_v'] = [0,30]
        ref['evidence']['facts']['input_v'] = [3,4]
        with patch.object(review.handoff,'read',return_value=ref):
            self.assertTrue({'supply_conflict','rail_conflict'}<=codes(self.check()))
            board['constraints'][0]['actual_v'] = [True,6]
            ref['evidence']['facts'].clear()
            self.assertTrue({'supply_unknown','rail_unknown'}<=codes(self.check()))
            ref['evidence']['boards'].append(board)
            self.assertIn('board_scope',codes(self.check()))

    def test_switched_led_and_partial_topology(self):
        self.data = inputs('呼吸灯，周期8秒')
        self.publish()
        ref = review.handoff.read(self.refs,self.data[0])
        ref['evidence']['boards'][0].update(branch_count=2,branches=[dict(kind='switched_led')])
        with patch.object(review.handoff,'read',return_value=ref):
            self.assertTrue({'ramp_missing','period_unknown','partial_topology'}<=codes(self.check()))
            ref['evidence']['boards'][0]['branches'].append(dict(kind='timer_rc',refs=['U1'],nominal=dict(period_s=4)))
            self.assertIn('period_gap',codes(self.check()))

    def test_cli_export_check_staleness_and_no_overwrite(self):
        self.publish()
        paths = [self.root/f'{i}.json' for i in range(4)]
        changes = self.changes()
        for path,data in zip(paths,(*self.data,changes)): store(path,data)
        def run(expected,*args):
            p = subprocess.run([sys.executable,'-B','-m','reda.review',*paths[:3],'--refs',self.refs,*args],
                               capture_output=True,timeout=30)
            self.assertEqual(p.returncode,expected,p.stderr)
            return p.stdout
        out = self.root/'report'
        run(1,'--out',out)
        report = out/'review.json'
        self.assertEqual(load_json(report),self.check())
        self.assertIn('受阻',(out/'review.md').read_text(encoding='utf8'))
        run(1,'--check',report)
        args = ['--changes',paths[-1]]
        self.assertIs(json.loads(run(0,*args))['authorized'],False)
        run(2,*args,'--out',out)
        self.assertEqual(load_json(report),self.check())
        run(2,*args,'--check',report)
        paths[-1].write_bytes(b'{"scope":1,"scope":2}')
        run(2,*args)
