"""Read-only MCP transport for the Run API Gateway 2.0.1 bridge.

Only active-document observations are exposed. Image capture can show the
editor's save dialog; 3D capture opens a temporary preview. Never follow a
blob/file reference, select a page, zoom, or submit a second EDA job.
"""
from dataclasses import dataclass, field
from functools import partial
from http.client import HTTPConnection
import json
import math
import os
import re
import socket
from threading import Timer
from time import monotonic
from uuid import uuid4

from reda.core.jsonio import unique_object
from reda.core.version import VERSION
from reda.integrations.gateway_data import library_args


class GatewayError(ValueError):
    """Safe, local diagnostic. Never include remote text, headers or arguments."""


_PROTOCOL = '2025-06-18'
_MAX_BYTES = 2 * 1024 * 1024  # Includes both JSON encodings and pretty printing.
_CONTROL_SECONDS = 3
_JOB_SECONDS = 65  # Allow the bridge's default 60s task timeout, not a 600s UI wait.
_INVALID = 'Gateway 仅允许指定的只读操作和参数'
_PROTOCOL_ERROR = 'Gateway 响应协议不符'
_UNRESOLVED = 'Gateway 任务结果未决，未重发'
_EXTERNAL = 'Gateway 结果已外置或不完整，未读取文件'
_REGION = {'x1', 'y1', 'x2', 'y2'}
_SEARCH = {'query', 'limit', 'scope'}
_FIELDS = {
    'eda_project': {'get_status': set()},
    'eda_pcb': {'get_snapshot': set(), 'get_stackup': set()},
    'eda_schematic': {'get_snapshot': {'includePins'}},
    'eda_check': {
        'run_drc': {'target', 'strict', 'includeGroups'},
        'get_netlist': {'format'},
        'get_unrouted': set(),
    },
    'eda_library': {
        'search_devices': _SEARCH | {'lcsc'},
        'search_footprints': _SEARCH,
        'search_models3d': _SEARCH,
    },
    'eda_view': {
        'take_screenshot': set(),
        'take_screenshot_3d': {'keepPreview'},
        'render_page': _REGION | {'width', 'format'},
    },
}


def _require(condition, reason=_PROTOCOL_ERROR):
    if not condition:
        raise GatewayError(reason)


def _arguments(tool, args):
    _require(type(tool) is str and type(args) is dict and len(args) <= 7, _INVALID)
    args = args.copy()
    _require(all(type(k) is str and type(v) in (str, int, float, bool)
                 for k, v in args.items()), _INVALID)
    if tool == 'eda_context':
        _require(not args, _INVALID)
        return args

    action = args.get('action')
    allowed = _FIELDS.get(tool, {}).get(action)
    _require(allowed is not None and args.keys() - {'action'} <= allowed, _INVALID)
    for key in ('includePins', 'strict', 'includeGroups'):
        _require(type(args.get(key, False)) is bool, _INVALID)
    if action == 'run_drc':
        _require(args.get('target', 'pcb') in ('pcb', 'schematic'), _INVALID)
    elif action == 'get_netlist':
        _require(args.get('format', 'Protel2') == 'Protel2', _INVALID)
    elif tool == 'eda_library':
        limit = args.get('limit', 10)
        _require(type(limit) is int and 1 <= limit <= 50 and
                 args.get('scope', 'system') == 'system', _INVALID)
        if 'lcsc' in args:
            part = args['lcsc']
            _require('query' not in args and type(part) is str and
                     re.fullmatch(r'C[0-9]{1,16}', part), _INVALID)
        else:
            query = args.get('query')
            _require(type(query) is str and 1 <= len(query) <= 80 and query == query.strip(),
                     _INVALID)
            # Share the parser's keyword, path and sensitive-text restrictions.
            try:
                library_args(action.removeprefix('search_'), query)
            except ValueError:
                raise GatewayError(_INVALID) from None
    elif action == 'take_screenshot_3d':
        _require(args.get('keepPreview', False) is False, _INVALID)
    elif action == 'render_page':
        width = args.get('width', 1024)
        _require(type(width) is int and 1 <= width <= 4096 and
                 args.get('format', 'png') in ('png', 'svg'), _INVALID)
        if _REGION.intersection(args):
            _require(_REGION <= args.keys() and all(
                type(args[k]) in (int, float) and abs(args[k]) <= 1_000_000
                for k in _REGION), _INVALID)
            dx = abs(args['x2'] - args['x1'])
            dy = abs(args['y2'] - args['y1'])
            _require(dx > 0 and dy > 0 and width * dy <= 8192 * dx, _INVALID)
    return args


_unique = partial(unique_object, error=GatewayError, message=_PROTOCOL_ERROR)


def _finite(text):
    value = float(text)
    _require(math.isfinite(value))
    return value


def _object(text):
    data = json.loads(text, object_pairs_hook=_unique, parse_constant=_finite, parse_float=_finite)
    _require(isinstance(data, dict))
    return data


def _interrupt(sock):
    # Socket timeouts alone reset on each read, including partial HTTP headers.
    try:
        sock.shutdown(socket.SHUT_RDWR)
    except OSError:
        pass


def _read(response, notification):
    if response.status in (401, 403):
        raise GatewayError('Gateway 授权失败')
    _require(response.status == (202 if notification else 200))
    length = response.getheader('Content-Length')
    transfer = response.getheader('Transfer-Encoding')
    _require(response.getheader('Content-Encoding', 'identity').lower() == 'identity')
    _require(transfer is None or (transfer.lower() == 'chunked' and length is None))
    if length is not None:
        _require(re.fullmatch(r'[0-9]{1,10}', length))
        _require(int(length) <= _MAX_BYTES, 'Gateway 响应超限')
    if not notification:
        _require(response.getheader('Content-Type', '').split(';')[0].strip().lower()
                 == 'application/json')
    data = response.read(_MAX_BYTES + 1)
    _require(len(data) <= _MAX_BYTES, 'Gateway 响应超限')
    _require(length is None or int(length) == len(data))
    if notification:
        _require(not data)
        return None
    return _object(data.decode('utf-8'))


def _post(port, token, message, timeout):
    # Direct IPv4 HTTP only: no proxy discovery, cookies, redirects or retries.
    headers = {'Authorization': 'Bearer ' + token, 'Content-Type': 'application/json',
               'Accept': 'application/json, text/event-stream', 'Connection': 'close'}
    if message['method'] != 'initialize':
        headers['MCP-Protocol-Version'] = _PROTOCOL
    payload = json.dumps(message, allow_nan=False).encode('utf-8')
    deadline = monotonic() + timeout
    conn = HTTPConnection('127.0.0.1', port, timeout=min(timeout, _CONTROL_SECONDS))
    conn.set_debuglevel(0)
    try:
        conn.connect()
        remaining = deadline - monotonic()
        if remaining <= 0:
            raise TimeoutError
        conn.sock.settimeout(remaining)
        timer = Timer(remaining, _interrupt, (conn.sock,))
        timer.daemon = True
        timer.start()
        try:
            conn.request('POST', '/mcp', body=payload, headers=headers)
            with conn.getresponse() as response:
                reply = _read(response, 'id' not in message)
            if monotonic() >= deadline:
                raise TimeoutError
            return reply
        finally:
            timer.cancel()
    finally:
        conn.close()


def _rpc(port, token, method, params, timeout=_CONTROL_SECONDS):
    message = {'jsonrpc': '2.0', 'method': method, 'params': params}
    if method == 'notifications/initialized':
        return _post(port, token, message, timeout)
    message['id'] = uuid4().hex
    reply = _post(port, token, message, timeout)
    _require(reply.get('jsonrpc') == '2.0' and reply.get('id') == message['id']
             and 'error' not in reply and isinstance(reply.get('result'), dict))
    return reply['result']


def _tool(port, token, name, args, timeout):
    result = _rpc(port, token, 'tools/call', {
        'name': name, 'arguments': args, '_meta': {'idempotencyKey': uuid4().hex},
    }, timeout)
    blocks = result.get('content')
    failed = result.get('isError', False)
    _require(type(failed) is bool and isinstance(blocks, list) and len(blocks) == 1)
    block = blocks[0]
    _require(isinstance(block, dict) and block.get('type') == 'text'
             and isinstance(block.get('text'), str))
    return failed, _object(block['text'])


def _recover(port, token, failure):
    error = failure.get('error')
    task_id = failure.get('taskId')
    _require(failure.get('status') == 'unknown' and isinstance(error, dict)
             and error.get('code') in ('TASK_TIMEOUT', 'TASK_UNKNOWN')
             and isinstance(task_id, str) and re.fullmatch(r'k[0-9a-f]{16}', task_id),
             'Gateway 工具调用失败')
    # A query is safe only for this bridge-issued task. Never accept an id from
    # the caller or replay the original job, even if its HTTP reply was lost.
    failed, task = _tool(port, token, 'eda_task', {'taskId': task_id}, _CONTROL_SECONDS)
    outcome = task.get('result')
    _require(not failed and task.get('taskId') == task_id
             and task.get('state') in ('ok', 'timeout', 'unknown')
             and isinstance(outcome, dict) and outcome.get('status') == 'ok'
             and not outcome.get('error') and isinstance(outcome.get('result'), dict),
             _UNRESOLVED)
    _require(outcome.get('truncated', False) is False and not outcome.get('blobPath'), _EXTERNAL)
    return outcome['result']


def _handshake(port, token):
    hello = _rpc(port, token, 'initialize', {
        'protocolVersion': _PROTOCOL, 'capabilities': {},
        'clientInfo': {'name': 'Reda', 'version': VERSION},
    })
    server = hello.get('serverInfo')
    capabilities = hello.get('capabilities')
    # The 2.0.1 extension bundles a bridge whose own version is 1.0.0.
    _require(hello.get('protocolVersion') == _PROTOCOL and isinstance(server, dict)
             and server.get('name') == 'easyeda-gateway' and isinstance(server.get('version'), str)
             and server['version'] and isinstance(capabilities, dict)
             and isinstance(capabilities.get('tools'), dict), 'Gateway 握手不匹配')
    _rpc(port, token, 'notifications/initialized', {})


def _invoke(port, tool, args, initialize):
    token = os.environ.get('REDA_GATEWAY_TOKEN', '')
    _require(re.fullmatch(r'[A-Za-z0-9._~+/-]{1,512}={0,2}', token),
             '请设置有效的 REDA_GATEWAY_TOKEN 环境变量')
    _require(token not in args.get('query', '') and token not in args.get('lcsc', ''), _INVALID)
    if initialize:
        _handshake(port, token)
    failed, data = _tool(port, token, tool, args, _JOB_SECONDS)
    if failed:
        data = _recover(port, token, data)
    _require('__largeResult' not in data and 'path' not in data and 'blobPath' not in data, _EXTERNAL)
    _require('error' not in data and 'isError' not in data)
    if tool == 'eda_context':
        _require(data.get('runtime') in ('desktop', 'browser') and isinstance(data.get('eda'), dict)
                 and data.get('ok', True) is True)
    else:
        _require(data.get('ok') is True and data.get('action') == args['action'])
        if args['action'] == 'run_drc':
            _require(data.get('target') == args.get('target', 'pcb'))
    # Detect reflected credentials even if the server escaped them inside JSON.
    encoded = json.dumps(data, ensure_ascii=False)
    _require(token not in encoded and not re.search(
        r'(?i)\bbearer\s+\S|"(?:authorization|token|access[_-]?token|api[_-]?key|password)"\s*:',
        encoded),
             'Gateway 响应含凭据，已拒收')
    return data


@dataclass(slots=True)
class Gateway:
    port: int = 49800
    _ready_port: int | None = field(default=None, init=False, repr=False)

    def __post_init__(self):
        _require(type(self.port) is int and 49800 <= self.port <= 49809, 'Gateway 端口无效')

    def call(self, tool: str, args: dict) -> dict:
        """One client per desktop request. Reuse only the handshake, never identities or credentials."""
        try:
            port = self.port
            _require(type(port) is int and 49800 <= port <= 49809, 'Gateway 端口无效')
            result = _invoke(port, tool, _arguments(tool, args), port != self._ready_port)
            self._ready_port = port
            return result
        except GatewayError as exc:
            reason = str(exc)
        except TimeoutError:
            reason = _UNRESOLVED
        except OSError:
            reason = 'Gateway 通信失败，未重发'
        except Exception:
            reason = _PROTOCOL_ERROR
        # Raise outside the handler: even __context__ must not contain remote
        # messages, malformed HTTP headers, the bearer token or a raw response.
        self._ready_port = None
        raise GatewayError(reason)
