"""Offline model detection, native evidence and selection boundaries."""
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

from reda.core import security
from reda.engine.dashboard import dashboard
from reda.model import health, providers, stage_tools


def call(name='reda_probe', arguments='{}', identifier='private-response-id'):
    return dict(type='function', id=identifier, function=dict(name=name, arguments=arguments))


def reply(text='', *calls):
    message = dict(content=text, tool_calls=calls)
    stream = io.BytesIO(json.dumps(dict(choices=[dict(message=message)],
        usage=dict(prompt_tokens=11, completion_tokens=3))).encode())
    stream.headers = {}
    return stream


class AutoProbeTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.project = root/'projects'/'private-trial'
        self.db = root/'config'/'model-health.sqlite3'
        self.enterContext(patch.dict(os.environ, REDA_PROJECTS=str(self.project.parent),
            REDA_CONFIG_HOME=str(self.db.parent), REDA_AF_FIXTURE='private-fixture-only',
            REDA_STREAM_SCOPE='', REDA_REFERENCE_ROOTS=''))
        self.enterContext(patch('socket.socket.connect', side_effect=AssertionError('offline')))
        self.profile = dict(model='private-fixture-model', base_url='http://localhost:32101/v1/',
                            key_env='REDA_AF_FIXTURE', tool_mode='auto')
        self.profiles = {'fixture':self.profile}
        self.settings = self.enterContext(patch.object(providers, 'settings',
            return_value=dict(active='fixture', profiles=self.profiles)))
        self.http = self.enterContext(patch.object(providers.request, 'build_opener')).return_value.open

    def probe(self, response):
        self.http.return_value = response
        return providers.probe(self.project, 'fixture')

    def positive(self):
        self.assertTrue(self.probe(reply('', call()))['native'])
        self.assertIs(health.prefers_native(self.profile), True)

    def ask(self):
        return dashboard('ask', self.project.name, 'P0', '{"question":"核对项目需求"}')

    def test_auto_starts_with_text_then_uses_verified_native_until_next_probe(self):
        dashboard('create', self.project.name)
        self.http.side_effect = [reply('初始'), reply('', call()),
            reply('{"tool":"shared_status","args":{}}'), reply('', call('shared_status', identifier='read')),
            reply('核对完成'), reply('OK'), reply('新一轮')]
        self.ask()
        dashboard('model_probe', self.project.name, 'project', 'fixture')
        result = self.ask()
        self.assertEqual(result['protocol_recovery'], dict(reason='native_format', after_step=0))
        self.assertEqual(result['usage']['run_tokens'], 42)
        self.assertEqual([step['tool'] for step in result['steps']], ['shared_status'])
        dashboard('model_probe', self.project.name, 'project', 'fixture')
        self.ask()
        first, probe, native, retry, follow, check, last = [json.loads(c.args[0].data) for c in self.http.call_args_list]
        self.assertNotIn('tools', first)
        self.assertNotIn('tools', last)
        for request in (native, retry, follow):
            self.assertFalse(request['parallel_tool_calls'])
            self.assertNotIn('reda_probe', str(request['tools']))
        self.assertEqual(follow['messages'][-1]['tool_call_id'], 'read')
        self.assertEqual(probe, check)

    def test_reprobe_during_approval_does_not_change_the_pending_turn(self):
        dashboard('create', self.project.name)
        self.positive()
        write = call('publish_record', json.dumps(dict(key='REQ', value='风扇', evidence='输入')), 'write')
        self.http.side_effect = [reply('', write), reply('OK'), reply('完成'), reply('下一轮')]
        self.assertEqual(self.ask()['reason'], 'approval_required')
        self.assertFalse((self.project/'spec.md').exists())
        dashboard('model_probe', self.project.name, 'project', 'fixture')
        self.assertFalse(health.prefers_native(self.profile))
        pending, = [a for a in dashboard('security_view', self.project.name, 'P0')['approvals'] if a.get('resumable')]
        dashboard('security_decide', self.project.name, 'P0', json.dumps(dict(id=pending['id'], choice='once')))
        result = dashboard('continue_run', self.project.name, 'P0', pending['id'])
        self.assertEqual(result['usage']['run_tokens'], 28)
        self.ask()
        follow, last = [json.loads(c.args[0].data) for c in self.http.call_args_list[-2:]]
        self.assertEqual(follow['messages'][-1]['tool_call_id'], 'write')
        self.assertNotIn('tools', last)
        self.assertEqual(self.http.call_count, 5)

    def test_new_process_reads_only_local_probe_result(self):
        self.positive()
        code = ('import sys, json; from reda.model import health; '
                'print(health.prefers_native(json.loads(sys.argv[1])))')
        env = dict(os.environ)
        del env['REDA_AF_FIXTURE']
        actual = subprocess.check_output([sys.executable, '-B', '-X', 'utf8', '-c', code, json.dumps(self.profile)],
            cwd=Path(__file__).resolve().parents[2], text=True, env=env, timeout=20)
        self.assertEqual(actual.strip(), 'True')
        self.http.assert_called_once()

    def test_fixed_single_request_with_security_and_usage(self):
        dashboard('create', self.project.name)
        self.profile.update(input_price=1, output_price=2, data_scope='stage')
        self.http.return_value = reply('', call())
        with patch.object(stage_tools, 'execute') as execute:
            result = dashboard('model_probe', self.project.name, 'project', 'fixture')
        execute.assert_not_called()
        self.assertTrue(result['native'])
        self.assertTrue(health.prefers_native(self.profile))
        self.http.assert_called_once()
        payload = json.loads(self.http.call_args.args[0].data)
        self.assertEqual([tool['function']['name'] for tool in payload['tools']], ['reda_probe'])
        self.assertFalse(payload['parallel_tool_calls'])
        self.assertNotIn(self.project.name, str(payload))
        self.assertEqual(result['usage']['total'], 14)
        total, = dashboard('timeline', self.project.name)['totals']
        self.assertEqual((total['requests'], total['priced']), (1, 1))
        self.assertAlmostEqual(total['cost'], 0.000017)
        self.profile['base_url'] = 'https://example.invalid/v1'
        with self.assertRaises(security.ApprovalRequired):
            self.probe(reply('', call()))
        self.assertFalse(health.prefers_native(self.profile))
        self.http.assert_called_once()

    def test_raw_defaults_isolation_expiry_and_privacy(self):
        self.profile['binding'] = 'private-binding'
        before = dict(self.profile)
        with patch.object(health, 'time', return_value=1800000000) as clock:
            self.positive()
            self.settings.assert_called_once_with()
            self.assertEqual(before, self.profile)
            self.assertTrue(health.prefers_native(dict(before, base_url=before['base_url'].rstrip('/'),
                                                       protocol='chat', input_price=2, stream=True)))
            for key, value in dict(model='other', protocol='responses', key_source='local', key_env='OTHER',
                                   base_url='http://localhost:32101/v2', stream=False, binding='other').items():
                with self.subTest(field=key):
                    self.assertIs(health.prefers_native({**before, key:value}), False)
            with patch.dict(os.environ, REDA_CONFIG_HOME=str(self.db.parent/'other')):
                self.assertFalse(health.prefers_native(before))
            for offset, expected in [(-1,False), (health.NATIVE_TTL-1,True), (health.NATIVE_TTL,False)]:
                clock.return_value = 1800000000 + offset
                self.assertIs(health.prefers_native(before), expected)
        raw = self.db.read_bytes()
        for private in ('private-fixture-only', 'private-response-id', self.project.name,
                        before['model'], before['key_env'], before['base_url'].rstrip('/'), before['binding']):
            self.assertNotIn(private.encode(), raw)
        self.http.assert_called_once()

    def test_legacy_manual_and_question_only_do_not_opt_in(self):
        self.positive()
        legacy = dict(self.profile)
        del legacy['tool_mode']
        self.assertEqual(providers.profile_fields(legacy)['tool_mode'], 'text')
        for profile in (legacy, dict(self.profile, tool_mode='text'), dict(self.profile, tool_mode='native'),
                        dict(self.profile, data_scope='question')):
            self.assertIs(health.prefers_native(profile), False)
        self.profile['data_scope'] = 'question'
        self.assertFalse(self.probe(reply('OK'))['native'])
        self.assertNotIn('tools', json.loads(self.http.call_args.args[0].data))
        del self.profile['data_scope']
        self.assertFalse(health.prefers_native(self.profile))

    def test_unobserved_mixed_and_invalid_calls_revoke_the_last_success(self):
        self.assertTrue(self.probe(reply('OK', call()))['native'])
        for response in (reply('OK'), reply('{"tool":"reda_probe","args":{}}'), reply('<tool/>', call())):
            self.positive()
            result = self.probe(response)
            self.assertFalse(result['native'])
            self.assertEqual(result['usage']['total'], 14)
            self.assertFalse(health.prefers_native(self.profile))
        for response in (reply('', call('shared_status')), reply('', call(arguments='{"extra":1}')),
                         reply('', call(identifier='')), reply('', call(), call(identifier='other'))):
            self.positive()
            with self.assertRaises(ValueError):
                self.probe(response)
            self.assertFalse(health.prefers_native(self.profile))

    def test_stream_requires_completion_even_if_the_call_looks_complete(self):
        delta = dict(tool_calls=[dict(call(), index=0)])
        frame = b'data: ' + json.dumps(dict(choices=[dict(delta=delta)])).encode() + b'\n\n'
        for done in (True, False):
            response = io.BytesIO(frame + (b'data: [DONE]\n\n' if done else b''))
            response.headers = {'Content-Type':'text/event-stream'}
            if done:
                self.assertTrue(self.probe(response)['native'])
            else:
                with self.assertRaisesRegex(ValueError, '中断'):
                    self.probe(response)
            self.assertIs(health.prefers_native(self.profile), done)
        self.assertEqual(self.http.call_count, 2)

    def test_failed_detection_never_retries_or_uses_backup(self):
        self.profiles['backup'] = dict(self.profile, model='other')
        self.profile['fallback'] = 'backup'
        self.positive()
        self.http.side_effect = HTTPError('http://localhost', 503, 'failed', {}, io.BytesIO())
        with self.assertRaisesRegex(ValueError, '503'):
            providers.probe(self.project, 'fixture')
        self.assertEqual(self.http.call_count, 2)
        self.assertFalse(health.prefers_native(self.profile))
        self.assertEqual(health.status(providers.profile_fields(self.profile))['failures'], 1)

    def test_turns_cannot_supply_evidence_or_attach_project_data_to_probe(self):
        with security.session(self.project, 'P0'):
            self.http.return_value = reply('', call('shared_status'))
            providers.ask('fixture', 'private question', dict(_allowed=['shared_status'], _auto_native=True))
            self.assertFalse(health.prefers_native(self.profile))
            self.http.return_value = reply('', call())
            context = dict(_probe=True, _allowed=['reda_probe','read_input'], _batch_limit=3,
                           _wire=[dict(role='assistant', content='private wire')],
                           capabilities=dict(inputs=['private filename']))
            providers.ask('fixture', 'private question', context, [dict(role='user', content='private history')],
                          'private memory', 'private instructions')
            payload = json.loads(self.http.call_args.args[0].data)
            self.assertEqual([tool['function']['name'] for tool in payload['tools']], ['reda_probe'])
            self.assertNotIn('private', str(payload['messages']))
            self.assertNotIn('private filename', str(payload))
            self.assertFalse(health.prefers_native(self.profile))

    def test_incomplete_profiles_and_unavailable_storage_fail_closed(self):
        for raw in (None, {}, [], dict(tool_mode='auto'), dict(self.profile, model=None),
                    dict(self.profile, base_url=''), dict(self.profile, key_env=None)):
            self.assertIs(health.prefers_native(raw), False)
        self.assertFalse(health.prefers_native(self.profile))
        self.assertFalse(self.db.exists())
        self.db.mkdir(parents=True)
        result = self.probe(reply('', call()))
        self.assertTrue(result['native'])
        self.assertEqual(result['usage']['total'], 14)
        self.http.assert_called_once()
        self.assertFalse(health.prefers_native(self.profile))
