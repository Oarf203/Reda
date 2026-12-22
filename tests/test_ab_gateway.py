"""Gateway transport contracts, with HTTP bytes over in-memory sockets only."""
from io import BytesIO
import json
import os
from unittest import TestCase
from unittest.mock import Mock, patch

from reda.integrations import gateway
from reda.integrations.gateway import Gateway, GatewayError
from reda.integrations.gateway_data import library_args
from reda.integrations.gateway_view import view_args


_DUMMY = 'offline-placeholder'
_CONTEXT = dict(runtime='desktop', eda={'version': '4'}, selection=[], note='', capturedAt=1)
_TASK = 'k0123456789abcdef'


def _result(data, error=False):
    block = dict(type='text', text=json.dumps(data))
    return dict(content=[block], **({'isError': True} if error else {}))


def _http(body=b'', status=200, headers=None):
    if headers is None:
        headers = f'Content-Type: application/json\r\nContent-Length: {len(body)}'
    return f'HTTP/1.1 {status} Test\r\n{headers}\r\n\r\n'.encode() + body


class _Socket:
    """Keep real http.client request framing and HTTPResponse parsing."""
    def __init__(self, reply):
        self.reply = reply
        self.out = BytesIO()

    def setsockopt(self, *args):
        pass

    def settimeout(self, timeout):
        self.timeout = timeout

    def sendall(self, data):
        self.out.write(data)

    def makefile(self, mode):
        head, body = self.out.getvalue().split(b'\r\n\r\n', 1)
        reply = self.reply(head.decode(), json.loads(body), self.timeout)
        if isinstance(reply, Exception):
            # Fail on the first status-line read, not inside HTTPResponse.__init__.
            stream = BytesIO()
            stream.readline = Mock(side_effect=reply)
            return stream
        return BytesIO(reply)

    def close(self):
        pass

    def shutdown(self, how):
        self.close()


class GatewayTests(TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, REDA_GATEWAY_TOKEN=_DUMMY,
                                     HTTP_PROXY='http://proxy.invalid', NO_PROXY=''))
        self.connect = self.enterContext(patch('socket.create_connection',
                                              side_effect=lambda *a, **kw: _Socket(self.reply)))
        self.client = Gateway()
        self.requests = []
        self.hello = dict(protocolVersion='2025-06-18', capabilities={'tools': {}},
                          serverInfo={'name': 'easyeda-gateway', 'version': '1.0.0'})
        self.notify = _http(status=202)
        self.responses = []

    def reply(self, head, message, timeout):
        self.requests.append((head, message, timeout))
        method = message['method']
        if method == 'notifications/initialized':
            return self.notify
        item = self.hello if method == 'initialize' else self.responses.pop(0)
        if isinstance(item, (bytes, Exception)):
            return item
        data = dict(jsonrpc='2.0', id=message['id'], result=item)
        return _http(json.dumps(data).encode())

    def calls(self):
        return [msg['params'] for _, msg, _ in self.requests if msg['method'] == 'tools/call']

    def rejected(self, tool='eda_context', args=None):
        with self.assertRaises(GatewayError) as error:
            self.client.call(tool, {} if args is None else args)
        self.assertNotIn(_DUMMY, repr(error.exception))
        self.assertIsNone(error.exception.__context__)
        self.assertIsNone(error.exception.__cause__)

    def observe(self, tool, args, **fields):
        data = dict(action=args['action'], ok=True, warnings=[], **fields)
        self.responses.append(_result(data))
        self.assertEqual(self.client.call(tool, args), data)
        self.assertEqual(self.calls()[-1]['arguments'], args)

    def test_local_direct_handshake_and_body(self):
        self.responses.append(_result(_CONTEXT))
        self.assertEqual(Gateway(49809).call('eda_context', {}), _CONTEXT)
        self.assertEqual([c.args[0] for c in self.connect.call_args_list],
                         [('127.0.0.1', 49809)] * 3)
        self.assertEqual([m['method'] for _, m, _ in self.requests],
                         ['initialize', 'notifications/initialized', 'tools/call'])
        for head, msg, timeout in self.requests:
            self.assertTrue(head.startswith('POST /mcp HTTP/1.1\r\n'))
            self.assertIn('Host: 127.0.0.1:49809', head)
            self.assertIn('Authorization: Bearer ' + _DUMMY, head)
            self.assertNotIn('Proxy-', head)
            self.assertNotIn(_DUMMY, str(msg))
            self.assertEqual(msg['jsonrpc'], '2.0')
            self.assertTrue(0 < timeout <= 65)
        self.assertEqual(self.requests[0][1]['params']['protocolVersion'], '2025-06-18')
        self.assertNotIn('id', self.requests[1][1])
        self.assertEqual(self.calls()[0]['name'], 'eda_context')
        self.assertEqual(self.calls()[0]['arguments'], {})

    def test_invalid_port_or_unset_or_malformed_auth_is_offline(self):
        for port in (49799, 49810, '49800', 49800.0, True, None):
            with self.subTest(port=port), self.assertRaises(GatewayError):
                Gateway(port)
        os.environ.pop('REDA_GATEWAY_TOKEN')
        self.rejected()
        for value in ('', ' ', 'bad\r\nHeader: bad', 'bad value', 'x' * 1024):
            os.environ['REDA_GATEWAY_TOKEN'] = value
            self.rejected()
        self.connect.assert_not_called()

    def test_client_does_not_retain_credentials(self):
        self.responses.append(_result(_CONTEXT))
        self.client.call('eda_context', {})
        os.environ.pop('REDA_GATEWAY_TOKEN')
        self.rejected()
        self.assertNotIn(_DUMMY, repr(self.client))
        self.assertEqual(len(self.calls()), 1)

    def test_one_handshake_for_identity_before_and_after_observation(self):
        self.responses.extend([_result(_CONTEXT)] * 5)
        for _ in range(5):
            self.client.call('eda_context', {})
        self.assertEqual(len(self.requests), 7)
        self.assertEqual(len(self.calls()), 5)
        self.client.port=1
        self.rejected()
        self.assertEqual(len(self.requests), 7)

    def test_action_contracts_preserve_negative_or_partial_findings(self):
        self.observe('eda_project', dict(action='get_status'), project=None, documents=[])
        self.observe('eda_pcb', dict(action='get_snapshot'), componentTotal=201, components=[])
        self.observe('eda_pcb', dict(action='get_stackup'), stackup=[])
        self.observe('eda_schematic', dict(action='get_snapshot', includePins=True), wireCount=3)
        for target in ('pcb', 'schematic'):
            self.observe('eda_check', dict(action='run_drc', target=target, strict=True,
                                           includeGroups=False), target=target, passed=False,
                         total=201, incomplete=True, violations=[])
        self.observe('eda_check', dict(action='get_netlist', format='Protel2'), empty=True, netlist='')
        self.observe('eda_check', dict(action='get_unrouted'), truncated=True, unroutedCount=120)

    def test_system_library_builder_contract(self):
        for action, query in [('devices', 'C1234567890123456'), ('devices', '电阻 10K 0603'),
                              ('footprints', 'QFN-16 3x3'), ('models3d', 'SOT-23')]:
            args = library_args(action, query)
            self.assertEqual(args['scope'], 'system')
            self.assertEqual(args['limit'], 10)
            self.observe('eda_library', args, scope='system')

    def test_all_three_view_builders_without_paths_and_optional_region(self):
        for action in ('screenshot', 'preview3d', 'render'):
            args = view_args(action)
            self.assertNotIn('path', args)
            self.observe('eda_view', args, saved=True, dialog=True)
            for key in ('path', 'fileName', 'overwrite', 'page', 'tabId'):
                self.rejected('eda_view', {**args, key: 'ignored'})
        region = dict(view_args('render'), x1=-10, y1=30, x2=40, y2=0, width=512)
        self.observe('eda_view', region, saved=False, base64='AA==')
        self.assertEqual(len(self.calls()), 4)

    def test_deny_unknown_tools_writes_paths_and_malformed_fields_before_connect(self):
        for name in ('eda_script', 'eda_call', 'eda_export', 'eda_order', 'eda_task',
                     'eda_api', 'tools/call', [], None):
            self.rejected(name, {'taskId': _TASK})
        for name, args in [
            ('eda_context', {'action': ''}), ('eda_project', {'action': 'open_page'}),
            ('eda_pcb', {'action': 'set_layers'}), ('eda_pcb', {'action': {}}),
            ('eda_pcb', {'action': 'get_snapshot', 'script': ''}),
            ('eda_pcb', {'action': 'get_status'}), ('eda_schematic', {'action': 'get_stackup'}),
            ('eda_schematic', dict(action='get_snapshot', includePins=1)),
            ('eda_check', dict(action='run_drc', target='other')),
            ('eda_check', dict(action='run_drc', strict='false')),
            ('eda_check', dict(action='get_unrouted', _meta={})),
            ('eda_check', dict(action='get_netlist', format='../file')),
            ('eda_library', dict(action='search_models3d', lcsc='C123')),
            ('eda_view', dict(action='take_screenshot_3d', keepPreview=True)),
            ('eda_view', dict(action='zoom_to_region', x1=1, x2=2, y1=3, y2=4)),
        ]:
            with self.subTest(tool=name, args=args):
                self.rejected(name, args)
        for change in [dict(query=q) for q in ('', '../file', 'a\\b', 'file:foo', 'a\nb',
                                                _DUMMY, 'Bearer other', 'a.epro2')] + [
            dict(limit=51), dict(limit=True), dict(scope='personal'), dict(lcsc='C1'),
            dict(query=['x']), dict(libraryUuid='other'), dict(path='ignored')]:
            self.rejected('eda_library', {**library_args('devices', 'abc'), **change})
        for change in (dict(x1=1), dict(width=True), dict(width=4097), dict(format='html'),
                       dict(x1=0, y1=1, x2=0, y2=2), dict(x1=0, y1=1, x2=float('nan'), y2=2)):
            self.rejected('eda_view', dict(view_args('render'), **change))
        self.connect.assert_not_called()

    def test_refuse_untrusted_handshake_and_wrong_notification_ack(self):
        original = self.hello
        for change in (dict(protocolVersion='bad'), dict(capabilities={}),
                       dict(serverInfo={'name': 'other', 'version': '1'})):
            self.hello = dict(original, **change)
            self.rejected()
        self.hello = original
        self.notify = _http(status=200)
        self.rejected()
        self.assertEqual(self.calls(), [])

    def test_http_errors_redirects_and_malformed_rpc_do_not_leak_or_retry(self):
        body = _DUMMY.encode()
        for bad in (_http(body, 401), _http(body, 403), _http(status=307, headers='Location: /other'),
                    _http(body), _http(b'[]'), _http(b'{"jsonrpc":"2.0","id":"other","result":{}}'),
                    _http(body, headers='Content-Type: text/plain'),
                    _http(body, headers='Content-Type: application/json\r\nContent-Length: 800'),
                    _http(body, headers='Content-Type: application/json\r\nContent-Encoding: gzip'),
                    TimeoutError(_DUMMY), OSError(_DUMMY)):
            self.responses.append(bad)
            before = len(self.requests)
            self.rejected()
            self.assertEqual(len(self.requests) - before, 3)

    def test_response_limit_with_and_without_length(self):
        with patch.object(gateway, '_MAX_BYTES', 1024):
            for extra in ('', '\r\nContent-Length: 1025'):
                self.responses.append(_http(b'x' * 1025, headers='Content-Type: application/json' + extra))
                with self.assertRaisesRegex(GatewayError, '超限'):
                    self.client.call('eda_context', {})

    def test_wall_clock_deadline_even_when_reply_is_valid(self):
        self.responses.append(_result(_CONTEXT))
        # init, initialized, tools/call: start, connected, read finished
        with patch.object(gateway, 'monotonic', side_effect=[0, 0, 1, 1, 1, 2, 2, 2, 68]):
            self.rejected()
        self.assertEqual(len(self.calls()), 1)

    def test_bad_blocks_json_and_credentials(self):
        block = _result(_CONTEXT)['content'][0]
        for bad in (dict(content=[]), dict(content=[block, block]), dict(content=[dict(type='image')]),
                    dict(content=[block], isError=1), _result({'error': _DUMMY}, True),
                    _result(dict(_CONTEXT, note=_DUMMY)), _result(dict(_CONTEXT, note='Bearer abc')),
                    _result({'__largeResult': True, 'path': _DUMMY, 'preview': _DUMMY}),
                    _result([]), _result(dict(_CONTEXT, eda=None))):
            self.responses.append(bad)
            self.rejected()
        for invalid in ('{"runtime":"browser","runtime":"desktop","eda":{}}',
                        '{"runtime":"desktop","eda":{"a":NaN}}',
                        '{"runtime":"desktop","eda":{"a":1e999}}', _DUMMY):
            self.responses.append(dict(content=[dict(type='text', text=invalid)]))
            self.rejected()
        self.responses.append(_result(dict(ok=True, action='get_status')))
        self.rejected('eda_pcb', {'action': 'get_snapshot'})

    def late(self, code='TASK_TIMEOUT', task_id=_TASK):
        return _result(dict(status='unknown', taskId=task_id,
                            error=dict(code=code, message=_DUMMY)), True)

    def test_late_result_is_a_single_bound_lookup_not_a_replay(self):
        for code, state in (('TASK_TIMEOUT', 'timeout'), ('TASK_UNKNOWN', 'unknown')):
            outcome = dict(status='ok', result=_CONTEXT, truncated=False, blobPath=None)
            self.responses.extend([self.late(code), _result(dict(taskId=_TASK, state=state,
                                                                   result=outcome))])
            self.assertEqual(self.client.call('eda_context', {}), _CONTEXT)
            original, lookup = self.calls()[-2:]
            self.assertEqual((original['name'], lookup['name']), ('eda_context', 'eda_task'))
            self.assertEqual(lookup['arguments'], {'taskId': _TASK})
        self.assertEqual(len({c['_meta']['idempotencyKey'] for c in self.calls()}), 4)

    def test_no_recovery_on_unrelated_tool_error_or_invalid_task(self):
        for bad in (self.late('EDA_NOT_CONNECTED'), self.late(task_id='../other')):
            self.responses.append(bad)
            self.rejected()
        self.assertEqual([c['name'] for c in self.calls()], ['eda_context'] * 2)

    def test_pending_mismatched_or_external_task_never_succeeds(self):
        outcome = dict(status='ok', result=_CONTEXT)
        task = dict(taskId=_TASK, state='timeout', result=outcome)
        for bad in (dict(task, taskId='k0000000000000000'), dict(task, state='running'),
                    dict(task, result=None), dict(task, result=dict(status='unknown')),
                    dict(task, result=dict(outcome, truncated=True)),
                    dict(task, result=dict(outcome, blobPath=_DUMMY))):
            self.responses.extend([self.late(), _result(bad)])
            before = len(self.calls())
            self.rejected()
            self.assertEqual([c['name'] for c in self.calls()[before:]], ['eda_context', 'eda_task'])
