import json
import os
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

from reda.engine.dashboard import dashboard
from reda.model import stage_tools
from reda.pipeline import stages


class ProjectDispatchTests(unittest.TestCase):
    def test_master_wakes_worker_and_receives_real_drc_result(self):
        def model(name, question, context, history, memory, instructions):
            if 'receipts' in context:
                answer = '发现间距违规'
            elif context['id'] == 'project':
                answer = json.dumps({'tool':'delegate','args':{'stage':'P9','task':'复查间距'}})
            else:
                self.assertIn('check_drc', context['capabilities']['tools'])
                answer = json.dumps({'tool':'check_drc','args':{}})
            return dict(provider=name, model='mock', answer=answer)
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, REDA_PROJECTS=tmp), patch('reda.model.providers.ask', side_effect=model):
            project = Path(tmp) / 'demo'
            stages.init(project, stages.IDS[:8])
            shutil.copyfile(stages.CARDS.parent/'projects/BREATH-555-R3/checks/offline/pcb-drc-fail.json', project/'pcb-drc.json')
            result = dashboard('ask','demo','project',json.dumps({'question':'复查 PCB'}))
            self.assertIn('Safe Spacing', result['answer'])
            self.assertEqual(stages.read_stage(project,'P8')['status'], 'failed')
            self.assertEqual(dashboard('thread','demo','P8')['turns'][0]['question'], '复查间距')
            with self.assertRaises(ValueError):
                stage_tools.execute(project, 'P4', 'check_drc', {})
            with self.assertRaises(ValueError):
                stage_tools.execute(project, 'P8', 'read_input', {'file':'../other'})
