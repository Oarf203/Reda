"""Chat Completions streaming decoder and provider-reported input metrics."""
import json
import os


def decode(response, scope):
    if 'text/event-stream' not in response.headers.get('Content-Type', ''):
        raw = response.read(2_000_001)
        if len(raw)>2_000_000: raise ValueError('模型响应超过限制')
        data = json.loads(raw)
        return data['choices'][0]['message']['content'], data.get('usage') or {}
    chunks, usage, total = [], {}, 0
    visible = None
    finished = False
    for line in response:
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
            piece=choice.get('delta',{}).get('content') or ''
            if not piece: continue
            chunks.append(piece)
            if visible is None and piece.strip(): visible=not piece.lstrip().startswith(('{','`'))
            if visible and os.environ.get('REDA_STREAM_SCOPE')==scope:
                print(json.dumps({'delta':piece}),flush=True)
    if not finished: raise ValueError('流式回复中断，请重试')
    return ''.join(chunks),usage


def metrics(usage, window):
    def count(value): return value if type(value) is int and value>=0 else None
    prompt=count(usage.get('prompt_tokens'))
    cached=count(usage.get('prompt_cache_hit_tokens'))
    if cached is None: cached=count((usage.get('prompt_tokens_details') or {}).get('cached_tokens'))
    return dict(prompt=prompt,cached=cached,window=window)
