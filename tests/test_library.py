import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from reda.engine.dashboard import dashboard
from reda.model import stage_tools


class LibraryTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, REDA_PROJECTS=str(root), REDA_CONFIG_HOME=str(root/'config')))
        self.project = root / 'example'
        dashboard('create', 'example')

    def test_restore(self):
        key = dashboard('add_stage','example','','custom')['id']
        dashboard('add_stage','example',json.dumps(dict(anchor=key,side='after')),'second')
        dashboard('memory','example',key,json.dumps(dict(text='keep',version=0)))
        dashboard('archive_item','example',key)
        self.assertEqual(dashboard('view','example')['stages'][-1]['name'],'second')
        self.assertEqual(dashboard('recycle_list')[0]['stage'],key)
        dashboard('restore_item','example',key)
        self.assertEqual(dashboard('view','example')['stages'][-2]['id'],key)
        with self.assertRaises(ValueError): dashboard('archive_item','example','P0')
        dashboard('archive_item','example')
        self.assertEqual(dashboard('list'),[])
        dashboard('restore_item','example')
        self.assertEqual(dashboard('thread','example',key)['memory'],'keep')
        self.assertEqual(dashboard('files','example')['items'],[])

    def test_library(self):
        def save(**args):
            return dashboard('library_save','example','P8',json.dumps(args))
        view=save(action='add',name='test',body='check twice')
        key,=set(view['skills'])-set(view['builtin'])
        save(action='set',skills=[key],disabled=['check_drc'])
        with self.assertRaises(ValueError): stage_tools.execute(self.project,'P8','check_drc',{})
        with patch('reda.model.providers.ask',return_value=dict(answer='ok',provider='mock',model='mock')) as model:
            dashboard('ask','example','P8',json.dumps(dict(question='test')))
            self.assertIn('check twice',model.call_args.args[5])
            dashboard('ask','example','project',json.dumps(dict(question='test')))
            self.assertNotIn('check twice',model.call_args.args[5])
        save(action='remove',id=key)
        self.assertNotIn(key,dashboard('library','example','P8')['skills'])
