"""Named OpenAI-compatible profiles and stage-aware model requests."""
from http.client import HTTPException
import time
from urllib import request

from reda.core.config import settings_path
from reda.core.http import NoRedirect
from .profiles import DEFAULT, activate, settings, profile_fields
from .routing import route
from .transport import PROBE_QUESTION, _ask


def ask(name, question, context, history=(), memory='', instructions=''):
    from . import cloud_tasks
    from reda.core.digest import policy_digest
    profiles = settings()['profiles']
    parent = cloud_tasks.PARENT.get()
    send = _ask
    if parent:
        # Bind consent to the same config snapshot used to route this request.
        # A fallback or a model selected for another task is independent.
        def send(target,profile,*args):
            delegation = (parent,policy_digest([target,profiles[target]])) if target==name else None
            return _ask(target,profile,*args,delegation=delegation)
    return route(profiles, send, name, question, context, history, memory, instructions)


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


def probe(project, name):
    from reda.core import security
    from . import health
    started = time.monotonic()
    with security.session(project, 'project'):
        # Route and remember the same snapshot, even if settings change in flight.
        profiles = settings()['profiles']
        context = {'_allowed':['reda_probe'], '_probe':True}
        try:
            result = route(profiles, _ask, name, PROBE_QUESTION, context, (), '', '')
        except (security.ApprovalRequired, security.AccessDenied):
            raise  # No request was authorized.
        except (ValueError, OSError, HTTPException):
            health.record_probe(profiles.get(name), False)
            raise
        from . import assertions
        native = result.get('call') == ('reda_probe', {}) and not assertions.PROTOCOL.search(result['answer'])
    latency_ms = round((time.monotonic()-started)*1000)
    health.record_probe(profiles[name], native)
    return dict(provider=name, model=result['model'], latency_ms=latency_ms,
                protocol=result['protocol'], streamed=result['streamed'], text=bool(result['answer']),
                native=native, usage=result['usage'])
