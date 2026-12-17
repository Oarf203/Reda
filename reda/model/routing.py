"""A single fallback, only before any response body is consumed."""
from .profiles import profile_fields


def route(profiles, send, name, question, context, history, memory, instructions):
    from reda.model.adapters import Unavailable
    if name not in profiles:
        raise ValueError('代理指定的模型配置不存在')
    primary = profile_fields(profiles[name])
    history = list(history)  # A backup must not restore turns omitted for the primary window.
    try:
        return send(name, primary, question, context, history, memory, instructions)
    except Unavailable as exc:
        other = primary['fallback']
        if not other or other == name or other not in profiles or context.get('_probe'):
            raise
        backup = profile_fields(profiles[other])
        if any(backup.get(k) != primary.get(k) for k in ('data_scope','tool_mode','input_price','output_price')):
            raise ValueError('备用模型的数据范围、工具模式或价格不匹配')
        try:
            result = send(other, backup, question, context, history, memory, instructions)
        except ValueError as backup_error:
            raise ValueError(f'{name}：{exc}；备用 {other}：{backup_error}') from backup_error
        result.update(fallback_from=name, fallback_reason=str(exc))
        return result
