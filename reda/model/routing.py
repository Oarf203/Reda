"""A single fallback, only before any response body is consumed."""
from .profiles import effective_mode, profile_fields


def _runtime_profile(raw):
    return dict(profile_fields(raw),tool_mode=effective_mode(raw))


def route(profiles, send, name, question, context, history, memory, instructions):
    from reda.model.adapters import Unavailable
    if name not in profiles:
        raise ValueError('代理指定的模型配置不存在')
    primary = _runtime_profile(profiles[name])
    history = list(history)  # A backup must not restore turns omitted for the primary window.
    strategy = primary['route_policy']
    if strategy!='fallback' and not context.get('_probe') and context.get('_task_class')==strategy:
        from .health import status
        other = primary['fallback']
        if other not in profiles or other==name:
            raise ValueError('任务路由的备用配置无效')
        backup = _runtime_profile(profiles[other])
        if any(backup.get(k)!=primary.get(k) for k in
               ('protocol','data_scope','tool_mode','batch_reads','input_price','output_price','window',
                'max_tools','max_seconds','max_tokens_total','max_cost')):
            raise ValueError('按任务路由需匹配接口协议、数据范围、窗口、工具模式、单价与预算')
        if not status(backup)['retry_in']:
            try:
                result = send(other,backup,question,context,history,memory,instructions)
            except Unavailable:
                pass  # Only a pre-response outage may return to the original model.
            else:
                result.update(route_policy=strategy,routed_from=name)
                return result
        result = send(name,primary,question,context,history,memory,instructions)
        result.update(route_policy=strategy,fallback_from=other,fallback_reason='任务模型不可用或冷却中')
        return result
    try:
        return send(name, primary, question, context, history, memory, instructions)
    except Unavailable as exc:
        other = primary['fallback']
        if not other or other == name or other not in profiles or context.get('_probe'):
            raise
        backup = _runtime_profile(profiles[other])
        if any(backup.get(k) != primary.get(k) for k in ('data_scope','tool_mode','input_price','output_price')):
            raise ValueError('备用模型的数据范围、工具模式或价格不匹配')
        try:
            result = send(other, backup, question, context, history, memory, instructions)
        except ValueError as backup_error:
            from reda.core import security
            if isinstance(backup_error,(security.ApprovalRequired,security.AccessDenied)):
                raise
            raise ValueError(f'{name}：{exc}；备用 {other}：{backup_error}') from backup_error
        result.update(fallback_from=name, fallback_reason=str(exc))
        return result
