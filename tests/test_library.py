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
        self.root = root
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

    def test_package_lifecycle_and_audit(self):
        source = self.root/'library'
        folder = source/'skills'/'fixture'
        folder.mkdir(parents=True)
        (folder/'SKILL.md').write_text('---\nname: fixture\ndescription: 测试技能\nversion: 1.0.0\nlicense: MIT\n---\n第一版',encoding='utf8')
        read = lambda **args: dashboard('library','example','project',json.dumps(args))
        save = lambda **args: dashboard('library_save','example','project',json.dumps(args))
        report = read(action='scan',root=str(source))
        self.assertEqual(report['items'][0]['status'],'new')
        self.assertEqual(save(action='import',root=str(source))['count'],1)
        versions = read(action='versions',name='fixture')
        digest = versions['versions'][0]['digest']
        preview = read(action='preview',digest=digest)
        self.assertIn('第一版',preview['text'])
        self.assertIn('risk',preview)
        save(action='activate',digest=digest)
        view = dashboard('library','example','project')
        key = [e['id'] for e in view['entries'] if e['kind']=='pack'][0]
        self.assertEqual(view['installed_packs'][0]['active'],digest)
        save(action='set',skills=[key],disabled=[])
        audit = read(action='audit')
        self.assertTrue(any(item['action']=='activate' for item in audit['project']))
        # 更新目录后检查更新
        (folder/'SKILL.md').write_text('---\nname: fixture\ndescription: 测试技能\nversion: 1.1.0\nlicense: MIT\n---\n第二版',encoding='utf8')
        update = read(action='updates',root=str(source))
        self.assertEqual(update['items'][0]['status'],'update')
        self.assertEqual(save(action='import',root=str(source))['count'],1)
        versions = read(action='versions',name='fixture')
        new_digest = versions['versions'][0]['digest']
        diff = read(action='diff',name='fixture',old=digest,new=new_digest)
        self.assertIn('SKILL.md',diff['files']['changed'])
        save(action='activate',digest=new_digest)
        save(action='rollback',name='fixture')
        self.assertEqual(read(action='versions',name='fixture')['active'],digest)
        save(action='deactivate',name='fixture')
        save(action='uninstall',name='fixture',digest=new_digest)
        self.assertEqual(len(read(action='versions',name='fixture')['versions']),1)

    def test_tool_metadata_defaults_presets_and_copy(self):
        source = self.root/'library'
        folder = source/'skills'/'fixture'
        folder.mkdir(parents=True)
        (folder/'SKILL.md').write_text('---\nname: fixture\ndescription: 测试技能\nlicense: MIT\n---\n正文',encoding='utf8')
        dashboard('library_save','example','project',json.dumps(dict(action='import',root=str(source))))
        digest = dashboard('library','example','project',json.dumps(dict(action='versions',name='fixture')))['versions'][0]['digest']
        dashboard('library_save','example','project',json.dumps(dict(action='activate',digest=digest)))
        view = dashboard('library','example','project')
        key = [e['id'] for e in view['entries'] if e['kind']=='pack' and e['slug']=='fixture'][0]
        info = view['tool_info']['delegate']
        self.assertEqual(info['label'],'同步派工')
        self.assertEqual(info['category'],'flow')
        self.assertIn('P8',[a['id'] for a in view['agents']])
        dashboard('library_save','example','P8',json.dumps(dict(action='defaults_set',skills=[key],disabled=['check_drc'])))
        dashboard('create','second')
        second = dashboard('library','second','P8')
        self.assertEqual(second['prefs']['skills'],[key])
        self.assertEqual(second['prefs']['disabled'],['check_drc'])
        dashboard('library_save','example','P8',json.dumps(dict(action='set',skills=[key],disabled=['check_drc'])))
        dashboard('library_save','example','P8',json.dumps(dict(action='preset_save',name='p8-default')))
        dashboard('library_save','example','P8',json.dumps(dict(action='set',skills=[],disabled=[])))
        dashboard('library_save','example','P8',json.dumps(dict(action='preset_apply',name='p8-default')))
        self.assertEqual(dashboard('library','example','P8')['prefs']['skills'],[key])
        dashboard('library_save','example','P8',json.dumps(dict(action='preset_delete',name='p8-default')))
        dashboard('library_save','example','project',json.dumps(dict(
            action='set',skills=[key],disabled=['delegate'],targets=['P8'])))
        self.assertEqual(dashboard('library','example','P8')['prefs']['skills'],[key])
        # 文件扩展技能可在界面删除
        skills_dir = self.root/'config'/'skills'
        skills_dir.mkdir(parents=True,exist_ok=True)
        (skills_dir/'ext.json').write_text(json.dumps(dict(name='扩展技能',body='做检查'),ensure_ascii=False),encoding='utf8')
        view = dashboard('library','example','project')
        ext = [e for e in view['entries'] if e['kind']=='extension'][0]
        self.assertEqual(ext['name'],'扩展技能')
        dashboard('library_save','example','project',json.dumps(dict(action='remove',id=ext['id'])))
        self.assertFalse(any(skills_dir.glob('*.json')))
