"""Profile changes, legacy bindings and secret handling under isolated roots."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from reda.core.jsonio import store
from reda.engine.dashboard import dashboard
from reda.model import profiles, schemes


class ProfileManagement(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, REDA_PROJECTS=str(self.home/'projects'),
                                    REDA_CONFIG_HOME=str(self.home), TEST_REDA_KEY='fixture-env'))
        self.fields = dict(model='test', base_url='http://localhost:12345/v1/', key_env='TEST_REDA_KEY')

    def save(self, name, original='', **options):
        return dashboard('save_profile', name, original, json.dumps({**self.fields, **options}))

    def remove(self, name):
        return dashboard('delete_profile', name, '', '{"confirm":true}')

    def test_legacy_rename_and_reuse_preserve_bindings(self):
        store(profiles.settings_path(), dict(active='old', profiles={'old':self.fields}))
        routes = dict.fromkeys(schemes.SCOPES, '')
        routes.update(project='old', P1='old')
        store(schemes.path(), dict(mode='custom', routes=routes))
        dashboard('create', 'A', '', 'custom')
        self.save('review', fallback='old', route_policy='review')
        result = self.save('新名称', 'old')
        self.assertEqual(result['active'], '新名称')
        self.assertEqual(result['profiles']['review']['fallback'], '新名称')
        self.assertNotIn('old', result['profiles'])
        self.save('old', model='different')
        self.assertEqual(dashboard('model_scheme')['routes']['P1'], '新名称')
        self.assertEqual(dashboard('thread','A','P1')['agent']['profile'], '新名称')
        self.assertEqual(dashboard('thread','A','P2')['agent']['effective'], '新名称')
        self.assertEqual(dashboard('workbench_status','A')['agents']['project'], '新名称')
        self.assertEqual(profiles.credential('新名称', result['profiles']['新名称']), 'fixture-env')

    def test_collision_and_unconfirmed_delete_leave_config_intact(self):
        self.save('first')
        old = self.save('second')
        for name, original in [('second', 'first'), ('second', ''), ('new', 'missing')]:
            with self.assertRaises(ValueError):
                self.save(name, original)
        for arg in ('{}', '{"confirm":1}', '{"confirm":false}'):
            with self.assertRaises(ValueError):
                dashboard('delete_profile', 'second', '', arg)
        self.assertEqual(dashboard('providers'), old)

    def test_deleted_assignments_do_not_silently_fall_back(self):
        self.save('chosen')
        self.save('other', fallback='chosen', route_policy='background')
        dashboard('activate', 'chosen')
        routes = dict.fromkeys(schemes.SCOPES, '')
        routes['project'] = 'chosen'
        dashboard('save_model_scheme', '', '', json.dumps(dict(mode='custom',routes=routes)))
        dashboard('create', 'A', '', 'custom')
        dashboard('agent', 'A', 'P1', json.dumps(dict(profile='chosen', role='kept')))
        self.save('renamed', 'chosen')
        self.assertEqual(dashboard('model_scheme')['routes']['project'], 'renamed')
        self.assertEqual(dashboard('thread','A','P1')['agent']['effective'], 'renamed')
        config = self.remove('renamed')
        self.assertEqual(config['active'], '')
        other = config['profiles']['other']
        self.assertEqual((other['fallback'], other['route_policy']), ('', 'fallback'))
        dashboard('activate', 'other')
        self.save('renamed')
        self.assertTrue(dashboard('model_scheme')['needs_review'])
        with self.assertRaisesRegex(ValueError, '重新保存'):
            dashboard('create', 'B', '', 'custom')
        for stage in ['project','P1','P2']:
            agent = dashboard('thread','A',stage)['agent']
            self.assertEqual(agent['effective'], '')
            self.assertTrue(agent['missing_profile'])
        self.assertEqual(dashboard('thread','A','P1')['agent']['role'], 'kept')
        with self.assertRaisesRegex(ValueError, '重新选择'):
            dashboard('ask','A','P1','{"question":"offline"}')
        selected = dashboard('agent','A','project','{"profile":"","role":""}')
        self.assertEqual(selected['agent']['effective'], 'other')
        self.assertEqual(dashboard('agent','A','P1','{"inherit_only":true}')['agent']['effective'], 'other')

    def test_stop_blocks_config_changes_until_explicit_resume(self):
        self.save('a')
        dashboard('security_stop')
        for action in [lambda: self.save('b', 'a'), lambda: self.remove('a')]:
            with self.assertRaisesRegex(ValueError, '停止'):
                action()
        dashboard('security_resume')
        self.assertIn('b', self.save('b', 'a')['profiles'])
        self.assertFalse(self.remove('b')['profiles'])

    def test_no_plaintext_fallback_or_error_leak(self):
        sample = 'fake-test-only'
        with patch('reda.model.local_key.protect', side_effect=RuntimeError(sample)):
            with self.assertRaisesRegex(ValueError, 'Windows') as err:
                self.save('x', key_source='local', api_key=sample)
        self.assertNotIn(sample, str(err.exception))
        for params in [dict(api_key=sample),dict(key_env=sample),dict(key_source='local'),
                       dict(key_source='local', api_key=sample+'\n')]:
            with self.assertRaises(ValueError):
                self.save('x', **params)
        self.assertFalse(profiles.settings_path().exists())

    @unittest.skipUnless(sys.platform == 'win32', 'requires Windows DPAPI')
    def test_stdin_dpapi_rename_replace_switch_and_delete(self):
        sample = 'temporary-test-credential'
        fields = dict(self.fields, api_key=sample, key_source='local')
        cmd = [sys.executable, '-B', '-m', 'reda.engine.dashboard', 'save_profile', 'x', '', '--stdin']
        proc = subprocess.run(cmd, input=json.dumps(fields).encode(), capture_output=True, check=True)
        self.assertNotIn(sample.encode(), proc.stdout+proc.stderr)
        self.assertNotIn('key_cipher', json.loads(proc.stdout)['profiles']['x'])
        path = profiles.settings_path()
        cipher = json.loads(path.read_text('utf8'))['profiles']['x']['key_cipher']
        self.assertTrue(cipher)
        for file in self.home.rglob('*'):
            if file.is_file():
                self.assertNotIn(sample.encode(), file.read_bytes())
        with self.assertRaisesRegex(ValueError, '重新输入'):
            self.save('x', 'x', key_source='local', base_url='https://other.invalid')
        saved = self.save('y', 'x', key_source='local', api_key='')
        self.assertEqual(profiles.credential('y',saved['profiles']['y']), sample)
        self.assertFalse(saved['profiles']['y']['key_env'])
        self.assertNotIn(cipher, json.dumps(dashboard('providers')))
        self.assertNotIn(cipher, json.dumps(dashboard('model_health')))
        saved = self.save('y', 'y', key_source='local', api_key=sample+'2')
        self.assertEqual(profiles.credential('y',saved['profiles']['y']), sample+'2')
        saved = self.save('y', 'y', key_source='env')
        self.assertNotIn('key_cipher', path.read_text('utf8'))
        self.assertEqual(profiles.credential('y',saved['profiles']['y']), 'fixture-env')
        self.save('y', 'y', key_source='local', api_key=sample)
        self.remove('y')
        self.assertNotIn('key_cipher', path.read_text('utf8'))
