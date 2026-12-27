"""Retries are scoped to one pending inference, never to a tool or a whole turn."""
import json
import os
import random
import time

from reda.core import security
from . import health, request_errors


def _delay(error, context, profile, count):
    if count>=2 or context.get('_probe') or '_deadline' not in context:
        return None
    if error.uncertain_usage and (profile.get('max_cost') or profile.get('max_tokens_total')):
        return None
    if error.code=='stream_interrupted':
        if not context.get('_stream_requested') or not profile.get('stream',True):
            return None
        return 0
    if error.status in (408,429,500,502,503,504):
        # A configured alternate route has already had its chance.
        if profile.get('fallback'):
            return None
        minimum = health._retry_delay(getattr(error,'retry_after',None),time.time())
        if minimum>5:
            return None
    elif error.before_response:
        minimum = 0
    else:
        return None
    return max(minimum,0.4 * 2**count + random.uniform(0,0.15))


def _wait(seconds):
    while seconds>0:
        security.checkpoint()
        interval = min(seconds,0.2)
        time.sleep(interval)
        seconds -= interval


def infer(send, context, profile, check, record):
    """Reenter provider routing and authorization on every bounded attempt."""
    while True:
        count = context.get('_retry_count',0)
        try:
            result = send()
        except request_errors.RequestFailure as exc:
            delay = _delay(exc,context,profile,count)
            if delay is None or time.monotonic()+delay+0.25>=context['_deadline']:
                raise
            _wait(delay)
            security.checkpoint()
            check()
            if time.monotonic()>=context['_deadline']:
                raise
            fallback = exc.code=='stream_interrupted'
            if fallback:
                context['_stream_requested'] = False
                if context.get('id') and os.environ.get('REDA_STREAM_SCOPE')==context['id']:
                    try:
                        print(json.dumps(dict(delta='',reset=True)),flush=True)
                    except OSError:
                        pass
            context['_retry_count'] = count+1
            if exc.uncertain_usage:
                context['_usage_gap'] = True
            record(dict(**request_errors.diagnostic(exc),attempt=count+2,
                        wait_ms=round(delay*1000),non_stream=fallback))
        else:
            context.pop('_retry_count',None)
            if context.pop('_usage_gap',False):
                result['usage_gap'] = True
            return result
