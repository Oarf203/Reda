"""One flat model contract. Keep the JSON envelope private to the existing search executor."""
import json

from reda.core.arguments import InvalidArguments, validate_fields, invalid_if
from reda.core.jsonio import parse_json


def parameters():
    return dict(type='object',additionalProperties=False,required=['query'],properties={
        'query':dict(type='string',minLength=1,maxLength=160),
        'kind':dict(type='string',enum=['all','reference','manual','part','module','lesson']),
        'module_query':dict(type='string',minLength=3,maxLength=480),
        'voltage':dict(type='string',maxLength=32),
        'limit':dict(type='integer',minimum=1,maximum=20),
        'external':dict(type='string',enum=['auto','crossref','brave','github']),
        'public_query':dict(type='string',minLength=1,maxLength=80),
    })


def normalize(args):
    body = args
    if isinstance(args,dict) and set(args)=={'params'}:
        body = args['params']
        if isinstance(body,str):
            try:
                if len(body)>64000:
                    raise ValueError()
                body = parse_json(body)
            except (ValueError,RecursionError) as exc:
                raise InvalidArguments('工程检索需要无重复键的参数对象') from exc
    validate_fields('engineering_search',body,parameters(),'query kind? voltage? limit? external? public_query? module_query?')
    invalid_if('module_query' in body and body.get('kind')!='module', '模块组合检索须指定 kind=module')
    invalid_if(('external' in body)!=('public_query' in body), '联网检索必须同时指定 external 和独立公开词 public_query')
    try:
        raw = json.dumps(body,ensure_ascii=False,sort_keys=True,separators=(',',':'))
        raw.encode('utf8')
    except UnicodeError as exc:
        raise InvalidArguments('工程检索需要有效的 UTF-8 字符') from exc
    return {'params':raw}
