"""Validated model profiles and their existing local JSON format."""
import json
import math
import re
from urllib import parse

from reda.core.config import settings_path
from reda.core.jsonio import store


DEFAULT = {'active': '', 'profiles': {}}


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
    return dict(base_url=base, model=model, key_env=env, window=window, data_scope=scope,
                tool_mode=mode, batch_reads=batch and mode=='native', protocol=protocol,
                stream=stream, fallback=profile.get('fallback',''), route_policy=strategy, **limits)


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
