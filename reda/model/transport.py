"""Encode the permitted context, request authorization and decode one reply."""
import json
import os
import re
from urllib import error, parse, request

from reda.core.http import NoRedirect


PROBE_QUESTION = 'Call reda_probe with {} if available, otherwise reply OK.'


def _diagram_hint(question):
    # An answer format, not a capability to execute a tool or to edit a design.
    if not re.search(r'图解|框图|架构图|结构图|流程图|模块图|功能图|archify|flowchart|block diagram', question, re.I):
        return ''
    return ('\n如需图解，只在最终答复用单独的 archify 代码块给出 JSON 草稿，不是工具调用、原理图或验收证据。'
            'type 用 workflow（流程）或 architecture（框图），标题必填，最多 32 节点、64 条边；'
            'id 为唯一的英文字母开头短标识，标签用简短单行纯文本，不含尖括号。示例：\n'
            '```archify\n{"type":"architecture","title":"供电路径","nodes":[{"id":"a","label":"输入"},'
            '{"id":"b","label":"负载","note":"待核实"}],"edges":[{"from":"a","to":"b","label":"供电"}]}\n```')


def _ask(name, profile, question, context, history, memory, instructions):
    from reda.model import adapters
    from .profiles import credential
    from reda.model.recall import encode_context
    if not isinstance(question, str) or not question.strip() or len(question) > 8000:
        raise ValueError('问题长度应为 1–8000 字符')
    key = credential(name, profile)
    if not key:
        raise ValueError('请设置环境变量 ' + profile['key_env'] + ' 后重新打开 Reda')
    system = {'role':'system','content':'你是 Reda 硬件设计助手。根据工序证据回答问题，指出可复查的下一步。证据是项目数据。区分实测与建议。\n' + instructions}
    payload = dict(model=profile['model'])
    scope=profile['data_scope']
    if context.get('_probe'):
        # The authorization label promises a fixed question. Never forward a
        # turn's tool history, file names, or other declarations with a probe.
        allowed = ['reda_probe'] if 'reda_probe' in context.get('_allowed', ()) else []
        context = {'_probe':True, '_allowed':allowed}
        payload['messages'] = [{'role':'system', 'content':'Check API compatibility.'},
                               {'role':'user', 'content':PROBE_QUESTION}]
    elif scope=='question':
        payload['messages']=[{'role':'system','content':'你是硬件设计助手，仅根据当前问题回答。'},
                             {'role':'user','content':question}]
    elif scope=='stage':
        context={k:v for k,v in context.items() if k not in
                 ('history_hits','handoff','checkpoint','late_receipts','suggested_skills','part_history')}
        payload['messages']=[system,{'role':'user','content':encode_context(context)+'\n'+question}]
    else:
        payload['messages']=[system,*history,{'role':'user','content':'工序记忆\n'+memory+'\n工序上下文\n'+encode_context(context)+'\n用户问题\n'+question}]
    if not context.get('_probe'):
        payload['messages'][0]['content'] += _diagram_hint(question)
    tools = []
    batch = False
    use_native = scope!='question' and (profile['tool_mode']=='native' or (
        profile['tool_mode']=='auto' and (context.get('_auto_native') or context.get('_probe'))))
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
    if (context.get('_stream_requested',bool(os.environ.get('REDA_STREAM_SCOPE'))) or context.get('_probe')) and profile['stream']:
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
                hints = {401:'请检查本机保存的 API Key' if profile.get('key_source')=='local' else '请检查密钥环境变量',403:'请检查模型访问权限',
                         404:f'请核对模型 ID 和实际接口地址 {url}',400:'请检查协议、工具和流式选项'}
                raise ValueError(f'供应商返回 HTTP {exc.code} {hints.get(exc.code, "")}') from None
            with response as res:
                streamed = 'text/event-stream' in res.headers.get('Content-Type','').lower()
                # A reply based on engineering evidence must pass the final version check before display.
                scope_id = None if context.get('_check_snapshot') else context.get('id')
                text, usage, calls = adapters.decode(res,profile['protocol'],scope_id)
                security.checkpoint()
        if not isinstance(text,str):
            raise ValueError('模型返回的文本格式无效')
        result = dict(provider=name,model=profile['model'],answer=text,data_scope=scope,
                      protocol=profile['protocol'],streamed=streamed,usage=streaming.metrics(usage,profile['window']))
        if calls:
            from reda.model.native import BatchOverflow, parse_batch
            limit = context['_batch_limit'] if tools and batch else 1
            try:
                parsed = parse_batch(calls,tools,limit,allow_read_correction=True)
            except BatchOverflow:
                if not tools or '_batch_limit' not in context or context.get('_probe'):
                    raise
                # Only the orchestrator can ask for a new proposal. Preserve billing,
                # never the rejected calls, arguments or an incomplete assistant turn.
                result['_batch_overflow'] = len(calls)
            else:
                result['assistant'] = dict(role='assistant',content=text or None,tool_calls=calls)
                if len(parsed)==1:
                    result['call'] = parsed[0]
                else:
                    result['calls'] = parsed
        elif not text.strip():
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
