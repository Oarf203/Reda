import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from reda.pipeline.dashboard import dashboard


class ConversationTests(unittest.TestCase):
    def test_replay_scope_memory_and_reopen(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, REDA_PROJECTS=tmp):
            for project in ('A', 'B'):
                dashboard('create', project)
            args = json.dumps({'provider':'test','question':'initial'})
            reply = dict(provider='test', model='demo', answer='first reply')
            with patch('reda.model.providers.settings', return_value={'active':'test','profiles':{'test':{}}}), patch('reda.model.providers.ask', return_value=reply) as model:
                dashboard('ask', 'A', 'P4', args)
                dashboard('memory', 'A', 'P4', json.dumps(dict(text='Use 3.3 V', version=0)))
                dashboard('ask', 'A', 'P4', json.dumps(dict(provider='test', question='follow-up')))
                self.assertEqual(model.call_args.args[3], [{'role':'user','content':'initial'}, {'role':'assistant','content':'first reply'}])
                self.assertEqual(model.call_args.args[4], 'Use 3.3 V')
            for project,stage in [('A','P8'),('B','P4')]:
                state = dashboard('thread',project,stage)
                self.assertEqual((state['turns'],state['memory']),([],''))
            state = subprocess.check_output([sys.executable,'-B','-m','reda.pipeline.dashboard','thread','A','P4'], cwd=Path(__file__).resolve().parents[1])
            self.assertEqual(len(json.loads(state)['turns']),2)
            with self.assertRaises(ValueError):
                dashboard('memory','A','P4',json.dumps(dict(text='stale', version=0)))
