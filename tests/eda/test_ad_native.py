"""P4 handoff, using temporary projects and the AC synthetic editor only."""
import json
import unittest
from unittest.mock import patch

from tests.eda import test_ac15_16_schematic as fixtures
from reda.core import security
from reda.core.jsonio import store, load_json
from reda.model import stage_tools
from reda.model.receipts import _compact
from reda.ops import driver
from reda.pipeline import stages
from reda.schematic import tools, workflow


class Handoff(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.Native()
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.setUp()  # Isolated config, no sockets, no CLI, simulated library + editor.
        self.root = self.fixture.root
        self.design = self.root/'design.json'
        self.intent = self.root/'engineering-intent.json'
        self.pointer = self.root/workflow.POINTER

    def call(self, name, **args):
        return stage_tools.execute(self.root, 'P4', name, args)

    def assertNoNative(self):
        self.assertEqual(self.fixture.events, [])
        self.assertFalse(self.pointer.exists())
        self.assertFalse((self.root/'engineering').exists())
        self.assertFalse((self.root/'schematic.net').exists())
        self.assertFalse((self.root/'reviews').exists())

    def test_first_draw_rejects_input_hash_and_large_plan_keeps_exact_args(self):
        args = self.call('prepare_design',data=self.design.read_text(encoding='utf8'))
        args['choices'] = {'R'+str(i):'C123456789' for i in range(180)}
        brief = _compact(args,'prepare_design')
        self.assertTrue(brief['truncated'])
        self.assertEqual(brief['actions'][0]['args'],dict(mode='source'))
        self.assertEqual(brief['page_count'],len(args['pages']))
        self.assertEqual(brief['preflight']['status'],'READY')
        self.assertLessEqual(len(json.dumps(brief,ensure_ascii=False)),2200)
        with self.assertRaisesRegex(ValueError,'省略 previous'):
            self.call('draw_native',mode='source',previous=brief['revision'])
        self.assertNoNative()

    def test_l1_is_not_an_input_or_an_acceptance(self):
        pins = load_json(self.intent)
        self.design.unlink()
        self.intent.unlink()
        store(self.root/'.pipeline/P0.json', dict(id='P0', status='pending'))
        draft = self.call('draw_draft', level='L1', data=json.dumps(dict(pins=pins)))
        self.assertEqual((draft['level'], draft['status']), ('L1', 'UNVERIFIED'))
        for row in (draft, self.call('audit_native'), self.call('generate_schematic', wiring='R1 VIN GND'),
                    self.call('draw_native'), self.call('check_netlist')):
            with self.subTest(status=row['status']):
                self.assertFalse(row['can_draw'])
                self.assertEqual(row['preflight']['inputs'], {})
                actions = {a['tool']:a for a in _compact(row)['actions']}
                self.assertEqual(actions['prepare_design']['stage'], 'P4')
                self.assertEqual(actions['record_intent']['stage'], 'P2')
                self.assertEqual(actions['record_intent']['number'], 'P3')
                self.assertTrue(actions['check_review']['manual_review'])
                self.assertIn('reviews/P0.json', actions['check_review']['files'])
                self.assertNotIn('draw_native', actions)
        self.assertNotIn('record_intent', stage_tools.catalog('P4', self.root)['tools'])
        self.assertFalse(self.design.exists() or self.intent.exists())
        self.assertNoNative()

    def test_ready_legacy_redirect_explicit_authorized_execution_and_readback(self):
        # No legacy intent.json or schematic-parts.json. Wiring is not a design input.
        redirect = self.call('generate_schematic', wiring='R1 WRONG NET')
        self.assertEqual(redirect['status'], 'BLOCKED')
        self.assertTrue(redirect['can_draw'])
        self.assertIn('schematic-parts.json', str(redirect['missing']))
        plan = self.call('audit_native')
        self.assertEqual(plan['actions'], redirect['actions'])
        self.assertEqual(plan['preflight']['inputs'], {p.name:driver.sha(p) for p in (self.design, self.intent)})
        self.assertEqual(plan['preflight']['status'], 'READY')
        self.assertEqual((plan['preflight']['parts'], plan['preflight']['pins']), (2,4))
        self.assertNotEqual(plan['status'], 'pass')
        action, = plan['actions']
        self.assertEqual(action['tool'], 'draw_native')
        with patch.object(security, 'authorize', side_effect=security.ApprovalRequired('copy')), \
                self.assertRaises(security.ApprovalRequired):
            self.call(action['tool'], **action['args'])
        self.assertNoNative()
        result = self.call(action['tool'], **action['args'])
        self.assertEqual((result['level'], result['status'], result['release']), ('L3','pass','BLOCKED'))
        self.assertIn('export', self.fixture.events)
        self.assertEqual(result['revision'], driver.sha(self.pointer))
        self.assertEqual(stages.read_stage(self.root, 'P4')['status'], 'pending')
        self.assertEqual(self.call(result['next'])['status'], 'passed')
        self.assertEqual(stages.run(self.root, 'P5')['status'], 'failed')
        self.assertFalse((self.root/'reviews').exists())
        self.assertFalse((self.root/'schematic.net').exists())

    def test_diagnose_design_and_intent_independently(self):
        store(self.design, dict(parts=dict(R1=dict(nets={'1':'VIN'}))))
        self.intent.rename(self.root/'intent.json')
        self.intent.write_text('{', encoding='utf8')
        view = self.call('audit_native')
        self.assertEqual([a['tool'] for a in view['actions']], ['prepare_design','record_intent'])
        self.assertIn('R1', view['missing'][0])
        self.assertNotIn('intent.json', view['preflight']['inputs'])
        self.assertNoNative()

    def test_desktop_reviews_native_bom_then_placement(self):
        from reda.pipeline import human_review, progress
        from reda.engine.files import deliverable_index
        result = self.call('draw_native',mode='source')
        self.assertEqual(self.call('check_netlist')['status'],'passed')
        audit = self.call('audit_native')
        self.assertEqual(audit['quantities'],{'C123':2})
        (self.root/'parts.csv').write_bytes(b'draft')
        p = human_review.preview(self.root,'P5')
        self.assertEqual(p['file'],audit['bom'])
        self.assertEqual(p['artifact_sha256'],audit['bom_sha256'])
        self.assertEqual(p['native_revision'],result['revision'])
        self.assertIn(p['file'],[entry['path'] for entry in deliverable_index(self.root)])
        self.assertEqual(progress.report(self.root)['next_action']['file'],p['file'])
        credential = dict(approved=True,revision=p['revision'],reviewer='demo')
        with security.session(self.root,'P5'), self.assertRaises(security.AccessDenied):
            human_review.submit(self.root,'P5',credential)
        self.assertEqual(human_review.submit(self.root,'P5',credential)['status'],'passed')
        self.assertEqual(load_json(self.root/'reviews/P5.json')['native_revision'],result['revision'])
        file = self.root/'placement.json'
        store(file,dict(max_decoupling_mm=2.6))
        old = human_review.preview(self.root,'P6')
        store(file,dict(max_decoupling_mm=3.1))
        with self.assertRaisesRegex(ValueError,'重新评审'):
            human_review.submit(self.root,'P6',dict(credential,revision=old['revision']))
        new = human_review.preview(self.root,'P6')
        self.assertEqual(human_review.submit(self.root,'P6',dict(credential,revision=new['revision']))['status'],'failed')
        store(file,dict(max_decoupling_mm=2.7))
        new = human_review.preview(self.root,'P6')
        self.assertEqual(human_review.submit(self.root,'P6',dict(credential,revision=new['revision']))['status'],'passed')
        (self.root/p['file']).write_bytes(b'changed')
        self.assertNotEqual(stages.read_stage(self.root,'P6')['status'],'passed')

    def test_malformed_input_repair_needs_digest_and_preserves_original(self):
        original = self.design.read_text(encoding='utf8')
        self.design.write_bytes(b'{')
        action, = self.call('audit_native')['actions']
        old = action['previous']
        self.assertEqual(old, driver.sha(self.design))
        with self.assertRaisesRegex(ValueError, 'previous'):
            self.call('prepare_design', data=original)
        result = self.call('prepare_design', data=original, previous=old)
        self.assertTrue(result['can_draw'])
        self.assertEqual((self.root/'.pipeline/inputs'/old).read_bytes(), b'{')
        self.assertNoNative()

    def test_input_change_after_preflight_stops_execution(self):
        self.intent.rename(self.root/'intent.json')
        design = self.design.read_text(encoding='utf8')
        self.design.unlink()
        receipt = self.call('prepare_design', data=design)
        self.assertTrue(receipt['can_draw'])
        self.assertIn('intent.json', receipt['preflight']['inputs'])
        store(self.intent, {'R1.1':'WRONG'})
        result = self.call(receipt['next'], **receipt['actions'][0]['args'])
        self.assertFalse(result['can_draw'])
        self.assertEqual(result['next'], 'record_intent')
        self.assertIn('R1.1', result['reason'])
        self.assertNoNative()

    def test_upstream_blocks_even_with_matching_inputs(self):
        store(self.root/'.pipeline/P3.json', dict(id='P3', status='pending'))
        blocked = self.call('draw_native')
        self.assertEqual(blocked['actions'][0]['stage'], 'P3')
        self.assertIn('reviews/P3.json', blocked['reason'])
        self.assertNoNative()

    def test_redraw_requires_current_pointer_even_when_stale(self):
        first = self.call('draw_native')
        self.design.write_bytes(self.design.read_bytes()+b' ')
        view = self.call('audit_native')
        self.assertEqual(view['status'], 'BLOCKED')
        self.assertEqual(view['actions'][0]['args']['previous'], first['revision'])
        with self.assertRaisesRegex(ValueError,'previous'):
            self.call('draw_native')
        self.assertEqual(driver.sha(self.pointer), first['revision'])

    def test_edit_during_render_never_publishes(self):
        def change(*args):
            self.intent.write_bytes(self.intent.read_bytes()+b' ')
            return dict(status='pass')
        with patch.object(workflow, 'render', side_effect=change):
            result = tools.execute(self.root, 'draw_native', {})
        self.assertEqual(result['status'], 'BLOCKED')
        self.assertNoNative()
