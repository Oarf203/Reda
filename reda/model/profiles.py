"""Validated model profiles and their existing local JSON format."""
import json
import math
import os
import re
from urllib import parse
from uuid import uuid4

from reda.core.config import settings_path
from reda.core.jsonio import store
from reda.core.locks import exclusive


DEFAULT = {'active': '', 'profiles': {}}


def _read():
    path = settings_path()
    return json.loads(path.read_text(encoding='utf-8')) if path.exists() else json.loads(json.dumps(DEFAULT))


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


def effective_mode(profile):
    mode = profile.get('tool_mode','text')
    if profile.get('data_scope')=='question':
        return 'text'
    if official_deepseek(profile) and (mode=='auto' or (
            mode=='text' and profile.get('protocol')=='responses' and not profile.get('tool_mode_explicit'))):
        # Earlier versions stored the legacy default as if it had been chosen by the user.
        # Upgrade in memory only. A deliberate text choice on a new save takes precedence.
        return 'native'
    return mode


def _public(config):
    # The desktop, model context and diagnostics never need the protected bytes.
    for profile in config['profiles'].values():
        if isinstance(profile, dict):
            profile.pop('key_cipher', None)
            profile.pop('api_key', None)
            if profile.get('tool_mode','text')=='text' and effective_mode(profile)=='native':
                profile['tool_mode'] = 'native'
    return config


def settings():
    return _public(_read())


def binding(config, name):
    """Pre-0.2.1 projects store names. Preserve those references on rename."""
    return config['profiles'][name].get('binding', name) if name else ''


def binding_names(config):
    return {binding(config, name): name for name in config.get('profiles', {})}


def credential(name, profile):
    if profile.get('key_source') != 'local':
        return os.environ.get(profile['key_env'], '')
    from .local_key import unprotect
    saved = _read()['profiles'].get(name, {})
    if not saved.get('key_cipher') or saved.get('key_source') != 'local' or saved.get('base_url') != profile['base_url']:
        raise ValueError('本机密钥配置已变化，请重新打开模型设置并检查 API Key')
    try:
        return unprotect(saved['key_cipher'], profile['base_url'])
    except (RuntimeError, ValueError, OSError):
        raise ValueError('无法解密本机 API Key，请在原 Windows 用户下重新输入，或改用环境变量') from None


def has_credential(name, profile):
    try:
        return bool(profile and credential(name, profile))
    except (OSError, ValueError, KeyError):
        return False


def profile_fields(profile):
    base = profile['base_url'].strip().rstrip('/')
    url = parse.urlsplit(base)
    local = url.hostname in ('localhost', '127.0.0.1', '::1')
    if not url.hostname or url.username or url.password or url.query or url.fragment or not (
            url.scheme == 'https' or (local and url.scheme == 'http')):
        raise ValueError('API 地址须为 HTTPS 或本机 HTTP 基址')
    model = profile['model'].strip()
    source = profile.get('key_source', 'env')
    if source not in ('env', 'local') or not model:
        raise ValueError('请填写模型 ID 并选择密钥来源')
    env = profile.get('key_env', '').strip() if source == 'env' else ''
    if source == 'env' and not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*', env):
        raise ValueError('请填写环境变量名；直接输入 API Key 请先切换密钥来源')
    window = int(profile.get('window') or 0)
    if window < 0: raise ValueError('窗口大小必须为正整数')
    scope=profile.get('data_scope','full')
    if scope not in ('question','stage','full'):raise ValueError('无效的数据范围')
    mode = profile.get('tool_mode','text')
    if mode not in ('text','native','auto'): raise ValueError('未知工具协议')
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
    strategy = profile.get('route_policy','fallback')
    if strategy not in ('fallback','background','review'):
        raise ValueError('未知的模型路由策略')
    if strategy!='fallback' and not profile.get('fallback'):
        raise ValueError('按任务路由需先选择备用模型')
    stream = profile.get('stream',True)
    if type(stream) is not bool:
        raise ValueError('流式配置无效')
    batch = profile.get('batch_reads',False)
    if type(batch) is not bool:
        raise ValueError('只读批量调用配置无效')
    return dict(base_url=base, model=model, key_source=source, key_env=env, window=window, data_scope=scope,
                tool_mode=mode, batch_reads=batch and mode=='native', protocol=protocol,
                stream=stream, fallback=profile.get('fallback',''), route_policy=strategy, **limits)


def _prepare(fields, previous):
    result = profile_fields(fields)
    if official_deepseek(result) and fields.get('tool_mode')=='text' and result['data_scope']!='question':
        result['tool_mode_explicit'] = True
    key = fields.get('api_key', '')
    if not isinstance(key, str):
        raise ValueError('请输入有效的 API Key')
    if result['key_source'] == 'env':
        if key:
            raise ValueError('请先切换到直接输入 API Key')
    elif key:
        from .local_key import protect
        if len(key) > 8192 or not key.isascii() or not key.isprintable() or any(c.isspace() for c in key):
            raise ValueError('API Key 不能含空格、换行或非 ASCII 字符，最长 8192 字符')
        try:
            result['key_cipher'] = protect(key, result['base_url'])
        except (RuntimeError, ValueError, OSError):
            raise ValueError('无法使用 Windows 当前用户加密保存，请检查本机环境或改用环境变量') from None
    elif previous.get('key_source') == 'local' and previous.get('key_cipher'):
        if result['base_url'] != previous['base_url']:
            raise ValueError('更换 API 基址须重新输入 API Key')
        result['key_cipher'] = previous['key_cipher']
    else:
        raise ValueError('请先输入 API Key')
    return result


def _retarget(config, old, new):
    if config['active'] == old:
        config['active'] = new
    for item in config['profiles'].values():
        if item.get('fallback') == old:
            item['fallback'] = new
            if not new:
                item['route_policy'] = 'fallback'


def activate(name, profile=None, *, set_active=True, original=None):
    """original='' creates, a name edits, None retains the configure API's upsert."""
    if not isinstance(name, str) or not name.strip() or len(name) > 80 or not name.isprintable():
        raise ValueError('供应商配置名称无效')
    path = settings_path()
    with exclusive(path.with_suffix('.lock')):
        config = _read()
        profiles = config['profiles']
        if profile is not None:
            old = original if original is not None else (name if name in profiles else '')
            if old and old not in profiles:
                raise ValueError('原配置不存在，请重新打开模型设置')
            if old != name and name in profiles:
                raise ValueError('已有同名配置，请换一个名称')
            saved = _prepare(profile, profiles.get(old, {}))
            if saved['fallback'] and (saved['fallback'] in (old, name) or saved['fallback'] not in profiles):
                raise ValueError('请选择其他有效的备用配置')
            # New IDs must never rebind a deleted profile's existing projects.
            saved['binding'] = binding(config, old) if old else 'profile:' + uuid4().hex
            if old and old != name:
                del profiles[old]
                _retarget(config, old, name)
            profiles[name] = saved
        if name not in profiles:
            raise ValueError('找不到供应商配置')
        if set_active:
            config['active'] = name
        store(path, config)
        return _public(config)


def delete(name, confirm):
    if confirm is not True:
        raise ValueError('请确认删除模型配置')
    path = settings_path()
    with exclusive(path.with_suffix('.lock')):
        config = _read()
        if name not in config['profiles']:
            raise ValueError('找不到供应商配置')
        del config['profiles'][name]
        _retarget(config, name, '')
        store(path, config)
        return _public(config)
