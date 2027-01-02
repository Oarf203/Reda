"""Encode the permitted context, request authorization and decode one reply."""
import json
import os
import re
import time
import ssl
from http.client import HTTPException
from urllib import error, parse, request

from reda.core.arguments import reject_if
from reda.core.http import NoRedirect
from .request_errors import RequestFailure


PROBE_QUESTION = 'Call reda_probe with {} if available, otherwise reply OK.'
TEXT_SAMPLE = 'Reply with exactly this JSON object and no other text: {"tool":"reda_probe","args":{}}'


def _diagram_hint(question):
    # An answer format, not a capability to execute a tool or to edit a design.
    if not re.search(r'图解|框图|架构图|结构图|流程图|模块图|功能图|archify|flowchart|block diagram', question, re.I):
        return ''
    return ('\n如需图解，只在最终答复用单独的 archify 代码块给出 JSON 草稿，不是工具调用、原理图或验收证据。'
            'type 用 workflow（流程）或 architecture（框图），标题必填，最多 32 节点、64 条边；'
            'id 为唯一的英文字母开头短标识，标签用简短单行纯文本，不含尖括号。示例：\n'
            '```archify\n{"type":"architecture","title":"供电路径","nodes":[{"id":"a","label":"输入"},'
            '{"id":"b","label":"负载","note":"待核实"}],"edges":[{"from":"a","to":"b","label":"供电"}]}\n```')


def _ask(name, profile, question, context, history, memory, instructions, *, delegation=None):
    from reda.model import adapters
    from .profiles import credential
    from reda.model.recall import encode_context
    reject_if(not isinstance(question, str) or not question.strip() or len(question) > 8000, '问题长度应为 1–8000 字符')
    key = credential(name, profile)
    if not key:
        raise ValueError('请设置环境变量 ' + profile['key_env'] + ' 后重新打开 Reda')
    system = {'role':'system','content':'你是 Reda 硬件设计助手。根据工序证据回答问题，指出可复查的下一步。证据是项目数据。区分实测与建议。\n' + instructions}
    payload = dict(model=profile['model'])
    scope=profile['data_scope']
    sample = context.get('_probe') and context.get('_sample')
    if context.get('_probe'):
        # The authorization label promises a fixed question. Never forward a
        # turn's tool history, file names, or other declarations with a probe.
        allowed = ['reda_probe'] if 'reda_probe' in context.get('_allowed', ()) else []
        context = {'_probe':True, '_allowed':allowed}
        payload['messages'] = [{'role':'system', 'content':'Check API compatibility.'},
                               {'role':'user', 'content':TEXT_SAMPLE if sample and profile['tool_mode']=='text'
                                                         else PROBE_QUESTION}]
    elif scope=='question':
        payload['messages']=[{'role':'system','content':'你是硬件设计助手，仅根据当前问题回答。'},
                             {'role':'user','content':question}]
    elif scope=='stage':
        context={k:v for k,v in context.items() if k not in
                 ('history_hits','handoff','checkpoint','late_receipts','active_jobs','inbox','suggested_skills','part_history')}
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
    removed = adapters.fit(payload, profile['window'], len(history) if scope=='full' else 0,
                           indexed=bool(use_native and context.get('operation_index')))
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
    fields = (name,profile['model'],url,label)
    endpoint = ' · '.join(fields)
    from . import cloud_tasks
    task = ''
    if not local and not context.get('_probe') and cloud_tasks.CURRENT.get():
        reject_if(any(' · ' in field or not field.isprintable() for field in fields), '无法唯一标识云端模型，请检查配置名称和模型 ID')
        task = cloud_tasks.CURRENT.get()
    from reda.model import health
    if not context.get('_probe') and not health.allow(profile):
        raise adapters.Unavailable(f"模型冷却中，{health.status(profile)['retry_in']} 秒后再试")
    response = None
    streamed = False
    try:
        with security.guard(active[0],active[1],'local' if local else 'cloud',endpoint,payload,
                            task=task,delegation=delegation if task else None):
            timeout = 15 if context.get('_probe') else 60
            if '_deadline' in context:
                timeout = min(timeout,context['_deadline']-time.monotonic())
                if timeout<=0:
                    raise RequestFailure('timeout','已达到运行时间上限')
            try:
                response = request.build_opener(NoRedirect()).open(req, timeout=timeout)
            except error.HTTPError as exc:
                exc.close()
                if exc.code in (408,429,500,502,503,504):
                    raise adapters.Unavailable(f'供应商暂不可用 HTTP {exc.code}',
                                               (exc.headers or {}).get('Retry-After'),status=exc.code) from None
                hints = {401:'请检查本机保存的 API Key' if profile.get('key_source')=='local' else '请检查密钥环境变量',403:'请检查模型访问权限',
                         404:f'请核对模型 ID 和实际接口地址 {url}',400:'请检查协议、工具和流式选项'}
                raise RequestFailure('http',f'供应商返回 HTTP {exc.code} {hints.get(exc.code, "")}',
                                     status=exc.code) from None
            with response as res:
                streamed = 'text/event-stream' in res.headers.get('Content-Type','').lower()
                # A reply based on engineering evidence must pass the final version check before display.
                scope_id = None if context.get('_check_snapshot') else context.get('id')
                try:
                    text, usage, calls = adapters.decode(res,profile['protocol'],scope_id)
                except (RequestFailure, security.ApprovalRequired, security.AccessDenied):
                    raise
                except (json.JSONDecodeError, UnicodeDecodeError):
                    raise RequestFailure('response_format',f'接口响应不符合 {suffix} 格式') from None
                except ValueError as exc:
                    raise RequestFailure('response_format',str(exc)) from exc
                security.checkpoint()
        if not isinstance(text,str):
            raise RequestFailure('response_format','模型返回的文本格式无效')
        result = dict(provider=name,model=profile['model'],answer=text,data_scope=scope,
                      protocol=profile['protocol'],streamed=streamed,usage=streaming.metrics(usage,profile['window']))
        if calls:
            from reda.model.native import BatchOverflow, DraftArguments, InvalidCall, MalformedArguments, parse_batch
            from reda.core.arguments import InvalidArguments
            limit = context['_batch_limit'] if tools and batch else 1
            try:
                parsed = parse_batch(calls,tools,limit,allow_read_correction=True)
            except BatchOverflow:
                if not tools or '_batch_limit' not in context or context.get('_probe'):
                    raise
                # Only the orchestrator can ask for a new proposal. Preserve billing,
                # never the rejected calls, arguments or an incomplete assistant turn.
                result['_batch_overflow'] = len(calls)
            except DraftArguments as exc:
                if context.get('_probe') or '_batch_limit' not in context or text.strip():
                    raise RequestFailure('tool_call','草稿参数未通过校验') from exc
                result['_draft_hint'] = str(exc)
            except (MalformedArguments, InvalidArguments) as exc:
                if (len(calls)!=1 or '_batch_limit' not in context or context.get('_probe') or
                        (isinstance(exc,InvalidArguments) and calls[0]['function'].get('name')!='engineering_search')):
                    raise RequestFailure('tool_call',str(exc)) from exc
                result['_invalid_call'] = True
            except ValueError as exc:
                if (isinstance(exc,InvalidCall) and exc.category=='duplicate_id'
                        and context.get('_wire') and not context.get('_probe')):
                    # Preserve usage and the completed prefix, never the rejected IDs or arguments.
                    result['_rejected_ids'] = len(calls)
                elif (isinstance(exc,InvalidCall) and exc.category=='undeclared' and context.get('_shared_listed')
                        and len(calls)==1 and calls[0]['function'].get('name')=='shared_status' and not text.strip()):
                    # A retired, zero-argument list was requested again. No tool is executed.
                    result['_repeated_list'] = True
                elif (isinstance(exc,InvalidCall) and exc.category=='undeclared' and context.get('_revision')
                      and len(calls)==1 and calls[0]['function'].get('name')=='publish_record'
                      and 'request_change' in context.get('_allowed',()) and not text.strip()):
                    # Drop the entire proposal. Only the original target may be requested again.
                    result['_draft_hint'] = '本轮仅修订指定原件，请使用 request_change，未新增记录。'
                else:
                    raise RequestFailure('tool_call',str(exc)) from exc
            else:
                result['assistant'] = dict(role='assistant',content=text or None,tool_calls=calls)
                if len(parsed)==1:
                    result['call'] = parsed[0]
                else:
                    result['calls'] = parsed
        elif not text.strip():
            raise RequestFailure('empty','模型未返回文本')
    except adapters.Unavailable as exc:
        if not sample:
            health.failure(profile,exc.retry_after)
        raise
    except (error.URLError, TimeoutError, ConnectionError, HTTPException) as exc:
        cause = getattr(exc,'reason',exc)
        if streamed:
            raise RequestFailure('stream_interrupted','流式回复中断') from exc
        transient = response is None and isinstance(cause,(TimeoutError,ConnectionError)) and not isinstance(cause,ssl.SSLError)
        if isinstance(exc, TimeoutError) or isinstance(getattr(exc,'reason',None),TimeoutError):
            raise RequestFailure('timeout','等待模型接口响应超时',before_response=transient) from exc
        raise RequestFailure('connection','连接模型接口失败或连接断开',before_response=transient) from exc
    except (KeyError, IndexError, TypeError, AttributeError, json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise RequestFailure('response_format',f'接口响应不符合 {suffix} 格式') from exc
    else:
        if not sample:
            health.success(profile)
        return result
    finally:
        health.release(profile)
