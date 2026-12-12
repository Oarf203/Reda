"""Chat Completions streaming decoder and provider-reported input metrics."""
import json
import os


def decode(response, scope):
    if 'text/event-stream' not in response.headers.get('Content-Type', ''):
        raw = response.read(2_000_001)
        if len(raw)>2_000_000: raise ValueError('模型响应超过限制')
        data = json.loads(raw)
        choice = data['choices'][0]
        if choice.get('finish_reason') in ('length','content_filter'):
            raise ValueError('模型回复被截断，未执行工具')
        message = choice['message']
        return message.get('content') or '', data.get('usage') or {}, message.get('tool_calls', [])
    calls = {}
    chunks, usage, total = [], {}, 0
    visible = None
    finished = False
    from reda.core.security import checkpoint
    import time
    next_check = 0
    for line in response:
        if time.monotonic() >= next_check:
            checkpoint()
            next_check = time.monotonic() + 0.2
        total += len(line)
        if total>8_000_000: raise ValueError('流式响应超过限制')
        if not line.startswith(b'data:'): continue
        frame = line[5:].strip()
        if frame == b'[DONE]': finished=True; break
        if not frame: continue
        packet=json.loads(frame)
        if packet.get('error'): raise ValueError('模型流返回错误')
        usage=packet.get('usage') or usage
        for choice in packet.get('choices',[]):
            if choice.get('index',0)!=0: continue
            if choice.get('finish_reason') in ('length','content_filter'):
                raise ValueError('模型回复被截断，未执行工具')
            delta = choice.get('delta') or {}
            for part in delta.get('tool_calls') or []:
                index = part['index']
                if index != 0:
                    raise ValueError('当前仅支持单步工具调用')
                call = calls.setdefault(index,dict(id='',type='function',function=dict(name='',arguments='')))
                if part.get('type') not in (None,'function'):raise ValueError('不支持的调用类型')
                call['id'] += part.get('id') or ''
                for field in ('name','arguments'):
                    call['function'][field] += (part.get('function') or {}).get(field) or ''
            piece=delta.get('content') or ''
            if not piece: continue
            chunks.append(piece)
            if visible is None and piece.strip(): visible=not piece.lstrip().startswith(('{','`'))
            if visible and os.environ.get('REDA_STREAM_SCOPE')==scope:
                print(json.dumps({'delta':piece}),flush=True)
    if not finished: raise ValueError('流式回复中断，请重试')
    return ''.join(chunks),usage,list(calls.values())


def metrics(usage, window):
    def count(value): return value if type(value) is int and value>=0 else None
    prompt=count(usage.get('prompt_tokens'))
    cached=count(usage.get('prompt_cache_hit_tokens'))
    if cached is None: cached=count((usage.get('prompt_tokens_details') or {}).get('cached_tokens'))
    completion = count(usage.get('completion_tokens'))
    total = count(usage.get('total_tokens'))
    return dict(prompt=prompt,cached=cached,window=window,completion=completion,total=total)
