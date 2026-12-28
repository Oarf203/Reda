"""Translate tool turns to and from provider wire formats."""
import json

from reda.core.jsonio import _unique_object
from .request_errors import RequestFailure


ENDPOINTS = {'chat':'/chat/completions', 'responses':'/responses', 'messages':'/messages'}


class Unavailable(RequestFailure):
    def __init__(self, message, retry_after=None, *, status=None):
        super().__init__('unavailable', message, status=status)
        self.retry_after = retry_after


def endpoint(base, protocol):
    from urllib.parse import urlsplit
    base = base.rstrip('/')
    path = urlsplit(base).path
    suffix = ENDPOINTS[protocol]
    for known in ENDPOINTS.values():
        if path.endswith(known):
            if known != suffix:
                raise ValueError(f'接口路径 {known} 与所选协议 {suffix} 不匹配')
            return base
    return base + suffix


def official_deepseek(profile):
    """Only apply the supplier's wire rules to its documented first-party endpoints."""
    if not isinstance(profile,dict) or profile.get('model') not in ('deepseek-flash','deepseek-v4-pro'):
        return False
    base = profile.get('base_url')
    if not isinstance(base,str):
        return False
    paths = {'responses':('','/responses','/v1','/v1/responses'),
             'chat':('','/chat/completions','/v1','/v1/chat/completions')}
    return any(base.rstrip('/')=='https://api.deepseek.com'+path
               for path in paths.get(profile.get('protocol','chat'),()))


def convert_history(messages, protocol):
    items = []
    results = None
    for msg in messages:
        if msg['role'] == 'tool':
            if protocol == 'responses':
                items.append(dict(type='function_call_output',call_id=msg['tool_call_id'],output=msg['content']))
            else:
                if results is None:
                    results = []
                    items.append(dict(role='user',content=results))
                block = dict(type='tool_result',tool_use_id=msg['tool_call_id'],content=msg['content'])
                if msg.get('_error'):
                    block['is_error'] = True
                results.append(block)
            continue
        results = None
        if not msg.get('tool_calls'):
            items.append(msg)
            continue
        blocks = []
        if msg.get('content'):
            if protocol == 'responses':
                items.append(dict(role='assistant',content=msg['content']))
            else:
                blocks.append(dict(type='text',text=msg['content']))
        for call in msg['tool_calls']:
            fn = call['function']
            if protocol == 'responses':
                items.append(dict(type='function_call',call_id=call['id'],name=fn['name'],arguments=fn['arguments']))
            else:
                blocks.append(dict(type='tool_use',id=call['id'],name=fn['name'],input=json.loads(fn['arguments'])))
        if protocol == 'messages':
            items.append(dict(role='assistant',content=blocks))
    return items


def prepare(profile, payload, key):
    protocol = profile.get('protocol', 'chat')
    headers = {'Content-Type':'application/json','Authorization':'Bearer '+key}
    messages = payload['messages']
    # This stateless client retains tool IDs and results, never private reasoning.
    # DeepSeek's thinking mode requires replaying that reasoning on tool turns.
    tool_round = bool(payload.get('tools') or any(m.get('tool_calls') for m in messages))
    deepseek_tools = tool_round and official_deepseek(profile)
    if protocol == 'chat':
        if deepseek_tools:
            payload = dict(payload,thinking=dict(type='disabled'))
            payload.pop('parallel_tool_calls',None)
        return '/chat/completions', headers, dict(payload,messages=[
            {k:v for k,v in m.items() if k!='_error'} for m in messages])
    functions = [tool['function'] for tool in payload.get('tools', [])]
    body = dict(model=payload['model'])
    if payload.get('stream'):
        body['stream'] = True
    if protocol == 'responses':
        body.update(input=convert_history(messages, protocol))
        if deepseek_tools:
            body['reasoning'] = dict(effort='none')
        else:
            body['store'] = False
        if functions:
            body.update(tools=[dict(type='function',strict=False,**fn) for fn in functions],tool_choice='auto')
            if not deepseek_tools:
                body['parallel_tool_calls'] = payload.get('parallel_tool_calls',False)
    elif protocol == 'messages':
        headers.pop('Authorization')
        headers.update({'x-api-key':key,'anthropic-version':'2023-06-01'})
        window = profile.get('window') or 0
        output = min(4096, max(1, window // 5)) if window else 4096
        body.update(system=messages[0]['content'],messages=convert_history(messages[1:],protocol),max_tokens=output)
        if functions:
            body.update(tools=[dict(name=fn['name'],description=fn['description'],input_schema=fn['parameters'])
                               for fn in functions],tool_choice=dict(type='auto',disable_parallel_tool_use=not payload.get('parallel_tool_calls',False)))
    else:
        raise ValueError('未知模型协议')
    return ENDPOINTS[protocol], headers, body


def decode(response, protocol, stage):
    if protocol == 'chat':
        from reda.model.streaming import decode as chat
        return chat(response,stage)
    from reda.model import streaming
    from reda.model.streaming import count
    if 'text/event-stream' in response.headers.get('Content-Type','').lower():
        data = streaming.decode_events(response,protocol,stage)
    else:
        raw = response.read(2_000_001)
        if len(raw)>2_000_000: raise ValueError('模型响应超过限制')
        data = json.loads(raw,object_pairs_hook=_unique_object)
    if data.get('error'):
        raise RequestFailure('provider_error','模型接口返回错误，未执行工具')
    calls = []
    usage = data.get('usage')
    usage = usage if isinstance(usage, dict) else {}
    incoming = count(usage.get('input_tokens'))
    if protocol == 'messages':
        if data.get('stop_reason') not in (None, 'end_turn', 'stop_sequence', 'tool_use'):
            raise RequestFailure('incomplete','Messages 回复被截断或未正常结束')
        blocks = data['content']
        for block in blocks:
            if block['type']=='tool_use':
                if not isinstance(block['input'],dict):
                    raise ValueError('Messages 工具输入必须为对象')
                calls.append(dict(type='function',id=block['id'],function=dict(
                    name=block['name'], arguments=json.dumps(block['input'],ensure_ascii=False))))
        if bool(calls) != (data.get('stop_reason')=='tool_use'):
            raise ValueError('Messages 工具调用与停止原因不一致')
        cached = count(usage.get('cache_read_input_tokens'))
        # Messages reports cache reads and creations separately from uncached input.
        parts = [incoming, count(usage.get('cache_read_input_tokens', 0)),
                 count(usage.get('cache_creation_input_tokens', 0))]
        incoming = sum(parts) if None not in parts else None
    elif protocol == 'responses':
        if data.get('status') != 'completed':
            raise RequestFailure('incomplete','Responses 请求未完成')
        blocks = []
        for item in data['output']:
            if item['type']=='message':
                blocks.extend(item['content'])
            elif item['type']=='function_call':
                if item.get('status','completed')!='completed':
                    raise RequestFailure('incomplete','Responses 工具参数未完成')
                calls.append(dict(type='function',id=item['call_id'],function=dict(
                    name=item['name'],arguments=item['arguments'])))
        details = usage.get('input_tokens_details')
        cached = details.get('cached_tokens') if isinstance(details, dict) else None
    else:
        raise ValueError('未知模型协议')
    text = ''.join(b['text'] for b in blocks if b.get('type') in ('text', 'output_text'))
    return text, dict(prompt_tokens=incoming, completion_tokens=usage.get('output_tokens'),
                      total_tokens=usage.get('total_tokens'), prompt_cache_hit_tokens=cached), calls


def fit(payload, window, history_count, *, indexed=False):
    if not window:
        return 0
    # Reserve output space and discard only complete historical pairs.
    limit = window * 4 // 5
    removed = 0
    shortened = False
    while True:
        text = json.dumps(payload,ensure_ascii=False,separators=(',',':'))
        ascii_count = sum(c.isascii() for c in text)
        estimate = len(text) - ascii_count + (ascii_count + 2) // 3
        if estimate <= limit:
            return removed
        messages = payload['messages']
        if (history_count - removed >= 2 and [m['role'] for m in messages[1:3]]==['user','assistant']
                and not messages[2].get('tool_calls')):
            del messages[1:3]
            removed += 2
            continue
        # When the current question contains an operation index, old native
        # blocks may be dropped atomically. Never remove the most recent batch.
        if indexed and removed==history_count and len(messages)>4 and messages[1]['role']=='user':
            calls = messages[2].get('tool_calls',[])
            end = 3+len(calls)
            if (calls and end<len(messages) and messages[end].get('tool_calls')
                    and all(r.get('role')=='tool' and r.get('tool_call_id')==c['id']
                            for c,r in zip(calls,messages[3:end]))):
                del messages[2:end]
                if not shortened:
                    messages[0] = dict(messages[0],content=messages[0]['content']+
                                       '\n较早的工具明细已省略，请核对 operation_index，避免重复执行。')
                    shortened = True
                continue
        raise RequestFailure('context_limit','当前请求预计超出模型窗口，请缩短问题或切换更大窗口')
