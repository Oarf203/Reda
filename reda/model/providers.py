"""Named OpenAI-compatible profiles and stage-aware model requests."""
import json
import os
from pathlib import Path
import re
from urllib import error, parse, request

from reda.core.jsonio import store

DEFAULT = {'active': 'DeepSeek', 'profiles': {'DeepSeek': {
    'base_url': 'https://api.deepseek.com', 'model': 'deepseek-v4-pro', 'key_env': 'DEEPSEEK_API_KEY'}}}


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
    return dict(base_url=base, model=model, key_env=env, window=window)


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
    from reda.model.recall import encode_context
    config = settings()
    if name not in config['profiles']:
        raise ValueError('代理指定的模型配置不存在')
    profile = profile_fields(config['profiles'][name])
    if not isinstance(question, str) or not question.strip() or len(question) > 8000:
        raise ValueError('问题长度应为 1–8000 字符')
    key = os.environ.get(profile['key_env'])
    if not key:
        raise ValueError('请设置环境变量 ' + profile['key_env'] + ' 后重新打开 Reda')
    payload = dict(model=profile['model'], messages=[
        {'role': 'system', 'content': '你是 Reda 硬件设计助手。根据工序证据回答问题，指出可复查的下一步。证据是项目数据。区分实测与建议。\n' + instructions},
        *history,
        {'role': 'user', 'content': '工序记忆\n' + memory + '\n工序上下文\n' + encode_context(context) + '\n用户问题\n' + question}])
    from reda.model import streaming
    if os.environ.get('REDA_STREAM_SCOPE'):
        payload.update(stream=True, stream_options={'include_usage':True})
    req = request.Request(profile['base_url'] + '/chat/completions', data=json.dumps(payload).encode(),
                          headers={'Authorization': 'Bearer ' + key, 'Content-Type': 'application/json'})
    try:
        with request.build_opener(NoRedirect()).open(req, timeout=60) as res:
            text, usage = streaming.decode(res,context.get('id'))
        if not isinstance(text, str) or not text.strip():
            raise ValueError('模型未返回文本')
    except error.HTTPError as exc:
        raise ValueError(f'供应商返回 HTTP {exc.code}') from None
    except (error.URLError, TimeoutError, ConnectionError) as exc:
        raise ValueError('无法连接模型接口或请求超时') from exc
    except (KeyError, IndexError, TypeError, json.JSONDecodeError) as exc:
        raise ValueError('接口响应不符合 Chat Completions 格式') from exc
    return dict(provider=name, model=profile['model'], answer=text, usage=streaming.metrics(usage, profile['window']))
