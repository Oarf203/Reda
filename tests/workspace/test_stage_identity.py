import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from reda.engine.files import files
from reda.model import coordination, orchestrator, review_status, stage_tools
from reda.pipeline import stages


class StageIdentityTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.project = Path(tmp.name).resolve()
        stages.init(self.project)

    def dispatch(self, number, mutate=False):
        wake = Mock(return_value={'provider': 'test', 'answer': 'done'})
        def infer(context, guide):
            if 'receipts' in context:
                return {'answer':'summary'}
            self.assertEqual(context['stage_directory'][number], '电气检查')
            self.assertEqual(context['stages'][number], 'drc')
            if mutate:
                stages.catalog.add(self.project, '复查', 'P8', 'before')
            return {'answer':json.dumps({'tool':'delegate','args':{'stage':number,'task':'check'}})}
        result = orchestrator.respond(self.project, 'project', {}, infer, wake)
        return wake, result['answer']

    def test_insertion_preserves_directory_and_worker(self):
        before = files(self.project,'stage_dir','P8','')['path']
        stages.catalog.add(self.project, '复查', 'P8', 'before')
        wake, answer = self.dispatch('P10')
        wake.assert_called_once_with('P8','check')
        self.assertIn('电气检查',answer)
        self.assertEqual(files(self.project,'stage_dir','P8','')['path'],before)

    def test_unsigned_review_does_not_offer_its_missing_output_as_input(self):
        for status in ('missing','unsigned','blocked','skipped','stale','signed'):
            doc = dict(key='P9',stage='P10',status=status,signoff='reviews/P9.json',
                       file='dfm.md',name='可制造性',ready=True)
            def infer(ctx,guide):
                inputs = ctx['capabilities']['inputs']
                self.assertIn(doc['file'],inputs)
                self.assertEqual(doc['signoff'] in inputs,status in ('stale','signed'))
                return dict(answer='只读复核')
            result = orchestrator.respond(self.project,'P9',dict(review_documents=[doc]),infer,None)
            self.assertEqual(result['answer'],'只读复核')
        self.assertIn(doc['signoff'],stage_tools.catalog('P9',self.project)['inputs'])

    def test_pending_retrospective_without_own_document(self):
        for documents in ([],[dict(key='P11',status='unsigned',signoff='reviews/P11.json')]):
            def infer(ctx,guide):
                self.assertIn('review.md',ctx['capabilities']['inputs'])
                self.assertNotIn('reviews/P12.json',ctx['capabilities']['inputs'])
                self.assertIn('上游阻断',guide)
                return dict(answer='复盘正文只读')
            result = orchestrator.respond(self.project,'P12',dict(review_documents=documents),infer,None)
            self.assertEqual(result['answer'],'复盘正文只读')
        self.assertIn('reviews/P12.json',stage_tools.catalog('P12',self.project)['inputs'])

    def test_signature_summary_uses_visible_signed_numbers_only(self):
        docs = [dict(stage='P1',status='handed_off',joint_signed=True),
                dict(stage='P2',status='signed',name='omit title'),
                dict(stage='P3',status='stale'),dict(stage='P6',status='signed'),
                dict(stage='P7 extra',status='signed'),dict(stage='P8',status='blocked')]
        guide = review_status.guidance(docs)
        self.assertIn('2 份（P2、P6）',guide)
        self.assertNotIn('omit title',guide)
        self.assertNotIn('extra',guide)
        self.assertIn('0 份',review_status.guidance(docs[:1]))
        text = coordination.progress_text(dict(passed=['P1','P2','P3'],signed=['P2'],
            next_action=dict(action='recheck',stage='P4',hint='补实测')))
        self.assertIn('P4 补实测',text)
        self.assertIn('P2 当前版本已签认',text)
        self.assertIn('P1、P3 同版工序检查结果为通过',text)

    def test_stale_number_is_not_dispatched(self):
        wake, answer = self.dispatch('P9', mutate=True)
        wake.assert_not_called()
        self.assertIn('工序顺序已变化',answer)

    def test_check_receipt_tracks_public_number_without_renumbering_storage(self):
        def check(number):
            receipt = stage_tools.execute(self.project,'P8','check_drc',{})
            self.assertEqual((receipt['number'],receipt['name'],receipt['id']),
                             (number,'电气检查','P8'))
            directory = stages.catalog.directory(self.project)
            self.assertEqual(receipt['status'],'blocked')
            self.assertTrue(receipt['required_stages'])
            for row in receipt['required_stages']:
                self.assertIn(row['id'],receipt['requires'])
                self.assertEqual(directory[row['number']], (row['id'],row['name']))
        check('P9')
        stages.catalog.add(self.project,'复查','P8','before')
        check('P10')
