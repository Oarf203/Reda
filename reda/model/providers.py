"""Named OpenAI-compatible profiles and stage-aware model requests."""
from urllib import request

from reda.core.config import settings_path
from reda.core.http import NoRedirect
from .profiles import DEFAULT, activate, settings, profile_fields
from .routing import route
from .transport import _ask


def ask(name, question, context, history=(), memory='', instructions=''):
    return route(settings()['profiles'], _ask, name, question, context, history, memory, instructions)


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
