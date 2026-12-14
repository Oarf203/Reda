"""Named OpenAI-compatible profiles and stage-aware model requests."""
import json
import math
import os
from pathlib import Path
import re
from urllib import error, parse, request

from reda.core.jsonio import store

DEFAULT = {'active': '', 'profiles': {}}


def settings_path():
    root = os.environ.get('REDA_CONFIG_HOME') or str(Path.home() / '.reda')
    return Path(root) / 'providers.json'


def settings():
    path = settings_path()
    return json.loads(path.read_text(encoding='utf-8')) if path.exists() else json.loads(json.dumps(DEFAULT))


def profile_fields(profile):
    base = profile['base_url'].strip().rstrip('/')
    url = parse.urlsplit(base)
    local = url.hostname in ('localhost', '127.0.0.1', '::1')
    if not url.hostname or url.username or url.password or url.query or url.fragment or not (
            url.scheme == 'https' or (local and url.scheme == 'http')):
        raise ValueError('API 地址须为 HTTPS 或本机 HTTP 基址')
    model = profile['model'].strip()
    env = profile['key_env'].strip()
    if not model or not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*', env):
        raise ValueError('请填写模型 ID 和密钥环境变量名')
    window = int(profile.get('window') or 0)
    if window < 0: raise ValueError('窗口大小必须为正整数')
    scope=profile.get('data_scope','full')
    if scope not in ('question','stage','full'):raise ValueError('无效的数据范围')
    mode = profile.get('tool_mode','text')
    if mode not in ('text','native'): raise ValueError('未知工具协议')
    limits = {}
    for field, default, low, high in [('max_tools',12,1,64),('max_seconds',300,1,3600),('max_tokens_total',0,0,10000000)]:
        raw = profile.get(field)
        value = default if raw in (None,'') else int(raw)
        if not low <= value <= high:
            raise ValueError(f'{field} 超出允许范围 {low}–{high}')
        limits[field] = value
    for field in ('max_cost','input_price','output_price'):
        raw = profile.get(field)
        if raw in ('',None): continue
        value = float(raw)
        if not math.isfinite(value) or value < 0:
            raise ValueError('费用与单价必须为非负数')
        limits[field] = value
    if limits.get('max_cost') and not {'input_price','output_price'} <= limits.keys():
        raise ValueError('启用费用上限须填写输入和输出单价')
    protocol=profile.get('protocol','chat')
    if protocol not in ('chat','responses','messages'):raise ValueError('未知模型协议')
    from reda.model.adapters import endpoint
    endpoint(base,protocol)
    if scope=='question':mode='text'
    if not isinstance(profile.get('fallback',''),str):raise ValueError('备用模型配置无效')
    stream = profile.get('stream',True)
    if type(stream) is not bool:
        raise ValueError('流式配置无效')
    batch = profile.get('batch_reads',False)
    if type(batch) is not bool:
        raise ValueError('只读批量调用配置无效')
    return dict(base_url=base, model=model, key_env=env, window=window, data_scope=scope,
                tool_mode=mode, batch_reads=batch and mode=='native', protocol=protocol,
                stream=stream, fallback=profile.get('fallback',''), **limits)


def activate(name, profile=None, *, set_active=True):
    config = settings()
    if not isinstance(name, str) or not name.strip() or len(name) > 80:
        raise ValueError('供应商配置名称无效')
    if profile is not None:
        config['profiles'][name] = profile_fields(profile)
    if name not in config['profiles']:
        raise ValueError('找不到供应商配置')
    if set_active:
        config['active'] = name
    path = settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    store(path, config)
    return config


class NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def ask(name, question, context, history=(), memory='', instructions=''):
    from reda.model.adapters import Unavailable
    profiles = settings()['profiles']
    if name not in profiles:
        raise ValueError('代理指定的模型配置不存在')
    primary = profile_fields(profiles[name])
    history = list(history)  # A backup must not restore turns omitted for the primary window.
    try:
        return _ask(name, primary, question, context, history, memory, instructions)
    except Unavailable as exc:
        other = primary['fallback']
        if not other or other == name or other not in profiles or context.get('_probe'):
            raise
        backup = profile_fields(profiles[other])
        if any(backup.get(k) != primary.get(k) for k in ('data_scope','tool_mode','input_price','output_price')):
            raise ValueError('备用模型的数据范围、工具模式或价格不匹配')
        try:
            result = _ask(other, backup, question, context, history, memory, instructions)
        except ValueError as backup_error:
            raise ValueError(f'{name}：{exc}；备用 {other}：{backup_error}') from backup_error
        result.update(fallback_from=name, fallback_reason=str(exc))
        return result


def health_summary():
    from reda.model import adapters, health
    result = {}
    for name, raw in settings()['profiles'].items():
        try:
            profile = profile_fields(raw)
            result[name] = dict(health.status(profile),endpoint=adapters.endpoint(profile['base_url'],profile['protocol']))
        except (ValueError, KeyError, TypeError, AttributeError):
            result[name] = {'error':'请检查配置与接口路径'}
    return result


def probe(project,name):
    from reda.core.security import session
    import time
    started=time.monotonic()
    with session(project,'project'):
        result = ask(name, 'Call reda_probe with {} if available, otherwise reply OK.',
                     {'_allowed':['reda_probe'], '_probe':True})
    return dict(provider=name, model=result['model'], latency_ms=round((time.monotonic()-started)*1000),
                protocol=result['protocol'], streamed=result['streamed'], text=bool(result['answer']),
                native=bool(result.get('call')), usage=result['usage'])


def _ask(name, profile, question, context, history, memory, instructions):
    from reda.model import adapters
    from reda.model.recall import encode_context
    if not isinstance(question, str) or not question.strip() or len(question) > 8000:
        raise ValueError('问题长度应为 1–8000 字符')
    key = os.environ.get(profile['key_env'])
    if not key:
        raise ValueError('请设置环境变量 ' + profile['key_env'] + ' 后重新打开 Reda')
    payload = dict(model=profile['model'], messages=[
        {'role': 'system', 'content': '你是 Reda 硬件设计助手。根据工序证据回答问题，指出可复查的下一步。证据是项目数据。区分实测与建议。\n' + instructions},
        *history,
        {'role': 'user', 'content': '工序记忆\n' + memory + '\n工序上下文\n' + encode_context(context) + '\n用户问题\n' + question}])
    scope=profile['data_scope']
    if context.get('_probe'):
        payload['messages'] = [{'role':'system', 'content':'Check API compatibility.'},
                               {'role':'user', 'content':question}]
    elif scope=='question':
        payload['messages']=[{'role':'system','content':'你是硬件设计助手，仅根据当前问题回答。'},
                             {'role':'user','content':question}]
    elif scope=='stage':
        context={k:v for k,v in context.items() if k not in ('history_hits','handoff','checkpoint','late_receipts')}
        payload['messages']=[payload['messages'][0],{'role':'user','content':encode_context(context)+'\n'+question}]
    tools = []
    batch = False
    use_native = profile['tool_mode']=='native' and scope!='question'
    if use_native:
        from reda.model.native import definitions
        from reda.model.tool_registry import in_scope
        names = [n for n in context.get('_allowed',[]) if in_scope(n,scope)]
        tools = definitions(names,{},inputs=context.get('capabilities',{}).get('inputs'))
        if tools:
            batch = profile['batch_reads'] and context.get('_batch_limit',1)>1 and not context.get('_probe')
            payload.update(tools=tools,tool_choice='auto',parallel_tool_calls=batch)
        payload['messages'].extend(context.get('_wire',[]))
    if len(key)>=8 and any(key in json.dumps(msg,ensure_ascii=False) for msg in payload['messages']):
        raise ValueError('消息包含当前模型凭据')
    from reda.model import streaming
    if (os.environ.get('REDA_STREAM_SCOPE') or context.get('_probe')) and profile['stream']:
        payload['stream'] = True
        if profile['protocol']=='chat':
            payload['stream_options'] = {'include_usage':True}
    removed = adapters.fit(payload, profile['window'], len(history) if scope=='full' else 0)
    del history[:removed]
    suffix,headers,payload=adapters.prepare(profile,payload,key)
    url = adapters.endpoint(profile['base_url'],profile['protocol'])
    req = request.Request(url,data=json.dumps(payload).encode(),headers=headers)
    from reda.core import security
    active=security.ACTIVE.get()
    if not active:raise ValueError('缺少模型请求的项目身份')
    local=parse.urlsplit(profile['base_url']).hostname in ('127.0.0.1','localhost','::1')
    label={'question':'仅当前问题','stage':'当前问题和工序上下文','full':'历史、记忆、工序上下文和问题'}[scope]
    if context.get('_probe'):
        label = '仅固定探测问题'
    endpoint = f"{name} · {profile['model']} · {url} · {label}"
    from reda.model import health
    if not context.get('_probe') and not health.allow(profile):
        raise adapters.Unavailable(f"模型冷却中，{health.status(profile)['retry_in']} 秒后再试")
    try:
        with security.guard(active[0],active[1],'local' if local else 'cloud',endpoint,payload):
            # Only an initial HTTP rejection can trigger a retry, never a partial body.
            try:
                response = request.build_opener(NoRedirect()).open(req, timeout=15 if context.get('_probe') else 60)
            except error.HTTPError as exc:
                exc.close()
                if exc.code in (429,502,503,504):
                    raise adapters.Unavailable(f'供应商暂不可用 HTTP {exc.code}',
                                               (exc.headers or {}).get('Retry-After')) from None
                hints = {401:'请检查密钥环境变量',403:'请检查模型访问权限',
                         404:f'请核对模型 ID 和实际接口地址 {url}',400:'请检查协议、工具和流式选项'}
                raise ValueError(f'供应商返回 HTTP {exc.code} {hints.get(exc.code, "")}') from None
            with response as res:
                streamed = 'text/event-stream' in res.headers.get('Content-Type','').lower()
                # A reply based on engineering evidence must pass the final version check before display.
                scope_id = None if context.get('_check_snapshot') else context.get('id')
                text, usage, calls = adapters.decode(res,profile['protocol'],scope_id)
                security.checkpoint()
        result = dict(provider=name,model=profile['model'],answer=text,data_scope=scope,
                      protocol=profile['protocol'],streamed=streamed,usage=streaming.metrics(usage,profile['window']))
        if calls:
            from reda.model.native import parse_batch
            limit = context['_batch_limit'] if tools and batch else 1
            parsed = parse_batch(calls,tools,limit,allow_read_correction=True)
            result['assistant'] = dict(role='assistant',content=text or None,tool_calls=calls)
            if len(parsed)==1:
                result['call'] = parsed[0]
            else:
                result['calls'] = parsed
        elif not isinstance(text, str) or not text.strip():
            raise ValueError('模型未返回文本')
    except adapters.Unavailable as exc:
        health.failure(profile,exc.retry_after)
        raise
    except (error.URLError, TimeoutError, ConnectionError) as exc:
        raise ValueError('无法连接模型接口或请求超时，未自动重发') from exc
    except (KeyError, IndexError, TypeError, AttributeError, json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise ValueError(f'接口响应不符合 {suffix} 格式') from exc
    else:
        health.success(profile)
        return result
    finally:
        health.release(profile)
