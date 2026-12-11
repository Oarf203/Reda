import json
import os
import tempfile
import unittest
from unittest.mock import patch

from reda.engine.dashboard import dashboard


class AgentRoutingTests(unittest.TestCase):
    def test_project_and_stage_routes_keep_thread_ownership(self):
        profiles = {'active': 'global', 'profiles': {p: {} for p in ('global', 'lead', 'specialist')}}
        def respond(provider, question, context, history, memory, instructions):
            return dict(provider=provider, model='mock', answer=provider)
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, REDA_PROJECTS=tmp), patch('reda.model.providers.settings', return_value=profiles), patch('reda.model.providers.ask', side_effect=respond) as model:
            for name in ('A','B'):
                dashboard('create', name)
            def action(op, scope, **payload):
                return dashboard(op, 'A', scope, json.dumps(payload))
            action('agent','project',profile='lead',role='整理验收目标')
            action('ask','project',question='project goal')
            self.assertEqual(len(model.call_args.args[2]['progress']), 13)
            self.assertIn('整理验收目标', model.call_args.args[5])
            action('ask','P8',question='first')
            self.assertEqual((model.call_args.args[0], model.call_args.args[3]), ('lead', []))
            action('memory','P8',text='rule A',version=0)
            action('agent','P8',profile='specialist',role='复核间距')
            action('ask','P8',question='again')
            self.assertEqual(model.call_args.args[0], 'specialist')
            self.assertEqual(model.call_args.args[3][0]['content'], 'first')
            self.assertEqual(model.call_args.args[4], 'rule A')
            self.assertIn('复核间距', model.call_args.args[5])
            self.assertEqual(action('thread','project')['memory'], '')
            self.assertEqual(dashboard('thread','B','P8')['agent']['effective'], 'global')
