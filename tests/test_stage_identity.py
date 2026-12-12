import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from reda.engine.files import files
from reda.model import orchestrator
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

    def test_stale_number_is_not_dispatched(self):
        wake, answer = self.dispatch('P9', mutate=True)
        wake.assert_not_called()
        self.assertIn('工序顺序已变化',answer)
