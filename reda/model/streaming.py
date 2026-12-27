"""Model event decoders and provider-reported input metrics."""
import json
import os
import time

from reda.core.jsonio import _unique_object
from .request_errors import RequestFailure


def _frames(response):
    from reda.core.security import checkpoint
    total = next_check = 0
    event = ''
    for line in response:
        if time.monotonic() >= next_check:
            checkpoint()
            next_check = time.monotonic() + 0.2
        total += len(line)
        if total > 8_000_000:
            raise ValueError('流式响应超过限制')
        if line.startswith(b'event:'):
            event = line[6:].strip().decode()
            continue
        if not line.startswith(b'data:'):
            continue
        frame = line[5:].strip()
        if not frame:
            continue
        if frame == b'[DONE]':
            yield None
            return
        try:
            packet = json.loads(frame,object_pairs_hook=_unique_object)
        except (json.JSONDecodeError,UnicodeDecodeError) as exc:
            if not line.endswith((b'\n',b'\r')) and frame.startswith(b'{'):
                raise RequestFailure('stream_interrupted','流式回复在事件中途断开') from exc
            raise
        if not isinstance(packet, dict) or packet.get('error') or event == 'error' or packet.get('type') == 'error':
            raise RequestFailure('provider_error','模型流返回错误')
        if event:
            packet.setdefault('type', event)
            event = ''
        yield packet


def _emitter(scope):
    visible = None

    def emit(piece):
        nonlocal visible
        if not isinstance(piece, str):
            raise ValueError('流式文本格式无效')
        if visible is None and piece.strip():
            visible = not piece.lstrip().startswith(('{','`','<','｜','|'))
        # A marker may be split across frames or follow ordinary prose. Keep
        # the suffix for final protocol/receipt checks, not the live preview.
        if visible and any(mark in piece for mark in ('<','｜','|','{')):
            visible = False
        if piece and visible and scope and os.environ.get('REDA_STREAM_SCOPE') == scope:
            print(json.dumps({'delta':piece}), flush=True)
    return emit


def decode(response, scope):
    if 'text/event-stream' not in response.headers.get('Content-Type', ''):
        raw = response.read(2_000_001)
        if len(raw)>2_000_000: raise ValueError('模型响应超过限制')
        data = json.loads(raw,object_pairs_hook=_unique_object)
        choice = data['choices'][0]
        if choice.get('finish_reason') in ('length','content_filter'):
            raise RequestFailure('incomplete','模型回复被截断，未执行工具')
        message = choice['message']
        return message.get('content') or '', data.get('usage') or {}, message.get('tool_calls', [])
    calls = {}
    chunks, usage = [], {}
    emit = _emitter(scope)
    finished = False
    for packet in _frames(response):
        if packet is None:
            finished = True
            break
        usage=packet.get('usage') or usage
        for choice in packet.get('choices',[]):
            if choice.get('index',0)!=0: continue
            if choice.get('finish_reason') in ('length','content_filter'):
                raise RequestFailure('incomplete','模型回复被截断，未执行工具')
            delta = choice.get('delta') or {}
            for part in delta.get('tool_calls') or []:
                index = part['index']
                from reda.model.tool_registry import MAX_BATCH
                if type(index) is not int or not 0 <= index < MAX_BATCH:
                    raise ValueError('工具分片序号无效')
                call = calls.setdefault(index,dict(id='',type='function',function=dict(name='',arguments='')))
                if part.get('type') not in (None,'function'):raise ValueError('不支持的调用类型')
                call['id'] += part.get('id') or ''
                for field in ('name','arguments'):
                    call['function'][field] += (part.get('function') or {}).get(field) or ''
            piece=delta.get('content') or ''
            if not piece: continue
            chunks.append(piece)
            emit(piece)
    if not finished: raise RequestFailure('stream_interrupted','流式回复中断，请重试')
    if set(calls) != set(range(len(calls))):
        raise ValueError('工具分片序号不连续')
    return ''.join(chunks),usage,[calls[i] for i in sorted(calls)]


def decode_events(response, protocol, scope):
    readers = {'responses': _responses, 'messages': _messages}
    if protocol not in readers:
        raise ValueError('未知流式协议')
    packets = _frames(response)
    try:
        return readers[protocol]((p for p in packets if p is not None), _emitter(scope))
    except (KeyError, IndexError, TypeError, AttributeError, json.JSONDecodeError) as exc:
        raise ValueError(f'{protocol} 流式回复格式错误') from exc


def _responses(packets, emit):
    items, arguments, texts = {}, {}, {}
    for packet in packets:
        kind = packet['type']
        index = packet.get('output_index', 0)
        if kind in ('response.failed', 'response.incomplete', 'response.cancelled'):
            raise RequestFailure('incomplete','Responses 流式请求未完成')
        if kind in ('response.output_item.added', 'response.output_item.done'):
            item = packet['item']
            previous = items.get(index, {})
            if any(previous[k] != item[k] for k in ('type','id','name','call_id') if k in previous and k in item):
                raise ValueError('Responses 流式工具标识不一致')
            items[index] = {**previous, **item}
        elif kind == 'response.function_call_arguments.delta':
            arguments.setdefault(index, []).append(packet['delta'])
        elif kind == 'response.function_call_arguments.done':
            arguments[index] = [packet['arguments']]
        elif kind == 'response.output_text.delta':
            piece = packet['delta']
            emit(piece)
            texts.setdefault(index, []).append(piece)
        elif kind == 'response.output_text.done':
            texts[index] = [packet['text']]
        elif kind == 'response.completed':
            result = packet['response']
            if result.get('status', 'completed') != 'completed' or result.get('error'):
                raise RequestFailure('incomplete','Responses 流式请求未完成')
            # Some gateways only include usage in the terminal frame.
            output = result.get('output') or []
            if not isinstance(output, list):
                raise ValueError('Responses 输出格式错误')
            if output:
                items = dict(enumerate(output))
            for i, pieces in texts.items():
                item = items.setdefault(i, dict(type='message',role='assistant'))
                if not item.get('content'):
                    item['content'] = [dict(type='output_text',text=''.join(pieces))]
            for i, pieces in arguments.items():
                item = items[i]
                if item['type'] != 'function_call':
                    raise ValueError('Responses 工具分片不匹配')
                if not item.get('arguments'):
                    item['arguments'] = ''.join(pieces)
            for item in items.values():
                if item.get('status') in ('incomplete','failed','cancelled'):
                    raise RequestFailure('incomplete','Responses 输出项未完成')
                # Parse the arguments once, at the common native boundary. A
                # missing identity is never eligible for argument correction.
                if item['type']=='function_call' and not all(k in item for k in ('call_id','name','arguments')):
                    raise ValueError('Responses 工具调用不完整')
            return dict(result, status='completed', output=[items[i] for i in sorted(items)])
    raise RequestFailure('stream_interrupted','Responses 流式回复中断')


def _messages(packets, emit):
    message = block = None
    content, usage = [], {}
    for packet in packets:
        kind = packet['type']
        if kind == 'ping':
            continue
        if kind == 'message_start' and message is None:
            message = packet['message']
            usage.update(message.get('usage') or {})
        elif message is None:
            raise ValueError('Messages 缺少消息起始事件')
        elif kind.startswith('content_block_'):
            if packet['index'] != len(content):
                raise ValueError('Messages 内容块顺序错误')
            if kind=='content_block_start' and block is None:
                block = packet['content_block']
                pieces = []
            elif kind=='content_block_delta' and block is not None:
                delta = packet['delta']
                if block['type']=='text' and delta['type']=='text_delta':
                    emit(delta['text'])
                    pieces.append(delta['text'])
                elif block['type']=='tool_use' and delta['type']=='input_json_delta':
                    pieces.append(delta['partial_json'])
                elif block['type'] in ('text','tool_use'):
                    raise ValueError('Messages 内容分片不匹配')
            elif kind=='content_block_stop' and block is not None:
                if block['type']=='text':
                    block['text'] = block.get('text','') + ''.join(pieces)
                if block['type']=='tool_use':
                    if pieces:
                        block['input'] = json.loads(''.join(pieces),object_pairs_hook=_unique_object)
                    if not isinstance(block.get('input'),dict):
                        raise ValueError('Messages 工具参数无效')
                content.append(block)
                block = None
            else:
                raise ValueError('Messages 内容块缺失或重复')
        elif kind=='message_delta':
            message.update(packet['delta'])
            usage.update(packet.get('usage') or {})
        elif kind=='message_stop':
            reason = message.get('stop_reason')
            if block is not None or reason not in ('end_turn','stop_sequence','tool_use'):
                raise RequestFailure('incomplete','Messages 回复被截断或未正常结束')
            if (reason=='tool_use') != any(b['type']=='tool_use' for b in content):
                raise ValueError('Messages 工具调用不完整')
            return dict(message, content=content, usage=usage)
        elif kind=='message_start':
            raise ValueError('Messages 消息重复')
    raise RequestFailure('stream_interrupted','Messages 流式回复中断')


def count(value):
    return value if type(value) is int and value >= 0 else None


def metrics(usage, window):
    usage = usage if isinstance(usage, dict) else {}
    prompt = count(usage.get('prompt_tokens'))
    cached = count(usage.get('prompt_cache_hit_tokens'))
    details = usage.get('prompt_tokens_details')
    if cached is None and isinstance(details, dict):
        cached = count(details.get('cached_tokens'))
    if cached is not None and prompt is not None and cached > prompt:
        cached = None
    completion = count(usage.get('completion_tokens'))
    total = count(usage.get('total_tokens'))
    if prompt is not None and completion is not None:
        total = max(total or 0, prompt + completion)
    return dict(prompt=prompt,cached=cached,window=window,completion=completion,total=total)
