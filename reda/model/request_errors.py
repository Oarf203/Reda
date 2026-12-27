"""Public diagnostics for model requests. Never copy exception text into a turn or event."""


_SUMMARY = {
    'timeout': '等待模型接口响应超时',
    'connection': '连接模型接口失败或连接断开',
    'http': '模型接口拒绝请求',
    'unavailable': '模型暂不可用或处于冷却期',
    'stream_interrupted': '流式回复在结束标记前中断',
    'incomplete': '模型未完整生成回复',
    'provider_error': '模型接口返回错误事件',
    'response_format': '模型响应格式与所选协议不符',
    'empty': '模型未返回正文或工具调用',
    'tool_call': '模型返回的工具调用未通过校验',
    'context_limit': '请求超过模型上下文窗口',
    'unknown': '模型请求失败，原因未确定',
}


class RequestFailure(ValueError):
    def __init__(self, code, message, *, status=None, before_response=False):
        super().__init__(message)
        self.code = code
        self.status = status
        self.before_response = before_response
        self.uncertain_usage = code not in ('http','unavailable','context_limit')


def diagnostic(exc):
    if isinstance(exc, RequestFailure):
        code = exc.code if exc.code in _SUMMARY else 'unknown'
        status = exc.status
        if type(status) is int and 400 <= status <= 599:
            return dict(code='http', http_status=status, summary=f'模型接口返回 HTTP {status}')
        if code=='tool_call':
            categories = dict(identity='调用 ID 或类型无效',duplicate_id='调用 ID 重复',
                              batch_scope='批量请求包含非只读工具',undeclared='请求了未声明的工具',
                              arguments='参数不符合工具声明')
            category = getattr(exc.__cause__,'category','arguments')
            if category in categories:
                return dict(code=code,tool_reason=category,summary='模型工具调用未通过校验，'+categories[category])
    elif isinstance(exc, TimeoutError):
        code = 'timeout'
    elif isinstance(exc, ConnectionError):
        code = 'connection'
    else:
        code = 'unknown'
    return dict(code=code, summary=_SUMMARY[code])
