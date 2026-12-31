import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError

from reda.core import security
from reda.model import providers, streaming


def reply(**data):
    stream = io.BytesIO(json.dumps(data).encode())
    stream.headers = {}
    return stream


def failure(code):
    return HTTPError('http://localhost/v1', code, 'failed', {}, io.BytesIO())


class AdapterTests(unittest.TestCase):
    def setUp(self):
        root = self.enterContext(tempfile.TemporaryDirectory())
        self.project = Path(root) / 'private-project'
        self.enterContext(patch.dict(os.environ, REDA_CONFIG_HOME=root, REDA_TEST='fixture-only', REDA_STREAM_SCOPE=''))
        self.enterContext(security.session(self.project, 'P0'))
        self.open = self.enterContext(patch.object(providers.request, 'build_opener')).return_value.open
        self.primary = dict(model='main', base_url='http://localhost/v1/', key_env='REDA_TEST', fallback='second')
        self.secondary = dict(self.primary, model='backup', fallback='first')
        self.config = self.enterContext(patch.object(providers, 'settings', return_value={
            'profiles': {'first': self.primary, 'second': self.secondary}}))

    def ask(self, **kwargs):
        return providers.ask('first', 'question', {'id':'P0'}, **kwargs)

    def test_responses(self):
        self.primary.update(protocol='responses')
        self.open.return_value = reply(status='completed', output=[{'type':'reasoning'},
            dict(type='message', content=[dict(type='output_text', text='done')])],
            usage=dict(input_tokens=13, input_tokens_details=dict(cached_tokens=8), output_tokens=5))
        result = self.ask()
        req = self.open.call_args.args[0]
        self.assertEqual(req.full_url, 'http://localhost/v1/responses')
        self.assertEqual(req.get_header('Authorization'), 'Bearer fixture-only')
        wire = json.loads(req.data)
        self.assertIs(wire['store'], False)
        self.assertEqual(wire['input'][0]['role'], 'system')
        self.assertEqual(result['answer'], 'done')
        self.assertEqual(result['usage'], dict(prompt=13, cached=8, completion=5, total=18, window=0))

    def test_messages_system_key_and_cache(self):
        self.primary.update(protocol='messages', window=2000)
        self.open.return_value = reply(stop_reason='end_turn', content=[dict(type='text', text='yes')],
            usage=dict(input_tokens=3, cache_read_input_tokens=7, cache_creation_input_tokens=10, output_tokens=1))
        result = self.ask()
        req = self.open.call_args.args[0]
        self.assertEqual(req.full_url, 'http://localhost/v1/messages')
        self.assertFalse(req.has_header('Authorization'))
        self.assertEqual(req.get_header('X-api-key'), 'fixture-only')
        wire = json.loads(req.data)
        self.assertTrue(wire['system'])
        self.assertEqual(wire['messages'][0]['role'], 'user')
        self.assertEqual(wire['max_tokens'], 400)
        self.assertEqual(result['usage'], dict(prompt=20, cached=7, completion=1, total=21, window=2000))

    def test_unknown_usage_is_not_zero(self):
        self.assertIsNone(streaming.metrics({}, 0)['total'])
        self.assertIsNone(streaming.metrics(dict(prompt_tokens=2, prompt_cache_hit_tokens=3), 0)['cached'])
        self.primary.update(protocol='messages')
        self.open.return_value = reply(content=[dict(type='text', text='ok')],
                                       usage=dict(input_tokens=10, cache_read_input_tokens=True))
        usage = self.ask()['usage']
        self.assertIsNone(usage['prompt'])
        self.assertIsNone(usage['cached'])
        self.assertIsNone(usage['total'])

    def test_invalid_or_truncated_replies_do_not_retry(self):
        for api, response in [('messages', reply(stop_reason='max_tokens')),
                              ('responses', reply(status='incomplete')),
                              ('responses', reply(status='completed', output=[None]))]:
            self.primary.update(protocol=api)
            self.open.return_value = response
            with self.subTest(api=api), self.assertRaises(ValueError):
                self.ask()
        self.assertEqual(self.open.call_count, 3)

    def test_single_snapshot_fallback_and_history_trimming(self):
        self.primary.update(window=500)
        self.secondary.update(protocol='messages')
        history = [dict(role='user', content='old '*600), dict(role='assistant', content='old reply')]
        self.open.side_effect = [failure(503), reply(content=[dict(type='text', text='ok')])]
        result = self.ask(history=history)
        self.assertEqual(result['fallback_from'], 'first')
        self.assertEqual(result['provider'], 'second')
        self.config.assert_called_once_with()
        self.assertEqual(len(history), 2)
        for call in self.open.call_args_list:
            self.assertNotIn(b'old', call.args[0].data)
            self.assertIn(b'question', call.args[0].data)

    def test_tiny_window_stops_before_transport(self):
        self.primary.update(window=10)
        with self.assertRaisesRegex(ValueError, '窗口'):
            self.ask()
        self.open.assert_not_called()

    def test_no_fallback_loop_or_retry_on_404(self):
        self.open.side_effect = [failure(429), failure(502), failure(404)]
        with self.assertRaisesRegex(ValueError, '502'):
            self.ask()
        self.assertEqual(self.open.call_count, 2)
        with self.assertRaisesRegex(ValueError, '404.*chat/completions'):
            self.ask()
        self.assertEqual(self.open.call_count, 3)

    def test_scope_mode_and_price_must_match(self):
        for change in [dict(data_scope='question'), dict(tool_mode='native'), dict(input_price=1)]:
            self.secondary.update(self.primary, model='backup')
            self.secondary.update(change)
            self.open.side_effect = failure(503)
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, '不匹配'):
                self.ask()
            self.secondary.pop(next(iter(change)))
        self.assertEqual(self.open.call_count, 3)

    def test_midstream_error_never_retries(self):
        stream = io.BytesIO(b'data: {"choices":[{"delta":{"content":"start"}}]}\n')
        stream.headers = {'Content-Type':'text/event-stream'}
        self.open.return_value = stream
        with self.assertRaisesRegex(ValueError, '中断'):
            self.ask()
        self.open.assert_called_once()

    def test_probe_is_fixed_and_cannot_fallback(self):
        self.primary.update(data_scope='stage', tool_mode='native')
        self.secondary.update(data_scope='stage', tool_mode='native')
        invocation = dict(type='function', id='test', function=dict(name='reda_probe', arguments='{}'))
        self.open.side_effect = [reply(choices=[dict(message=dict(tool_calls=[invocation]))]), failure(503)]
        result = providers.probe(self.project, 'first')
        self.assertTrue(result['native'])
        req = self.open.call_args.args[0]
        self.assertNotIn(b'private-project', req.data)
        self.assertEqual([t['function']['name'] for t in json.loads(req.data)['tools']], ['reda_probe'])
        with self.assertRaisesRegex(ValueError, '503'):
            providers.probe(self.project, 'first')
        self.assertEqual(self.open.call_count, 2)

    def test_profile_rejects_unsupported_combinations(self):
        for options in [dict(protocol='unknown'), dict(stream='true'),
                        dict(protocol='responses',base_url='http://localhost/v1/messages'), dict(fallback=99)]:
            with self.subTest(options=options), self.assertRaises(ValueError):
                providers.profile_fields(dict(self.primary, **options))
