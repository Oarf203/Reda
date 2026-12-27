"""Model input boundary for engineering_decide. The executor takes one params string."""
import json

from reda.core.arguments import InvalidArguments
from reda.core.contracts.operations import DECISION_FIELDS as FIELDS, DECISION_KEYS
from reda.core.jsonio import parse_json


MAX_PARAMS = 64000


def parameters():
    """Advertise only flat calls. Mode-specific constraints are checked after decoding."""
    properties = {key:dict(type='object') for key in DECISION_KEYS}
    for key in ('actions bom changed checks claims evidence fills goals holes layers mounts obstacles '
                'outline pads quotes scenarios traces x y review withdrawn vias slots keepouts isolation '
                'electrical mounts_mm ties llm parts').split():
        properties[key] = dict(type='array',items={})
    for key in 'as_of currency formula revision schema unit snapshot expected_snapshot source units'.split():
        properties[key] = dict(type='string')
    for key in 'limit thickness tolerance margin max_cost pair_budget solid_budget'.split():
        properties[key] = dict(type='number')
    for key in 'example local fit copper_changed'.split():
        properties[key] = dict(type='boolean')
    properties.update(mode=dict(type='string',enum=list(FIELDS)),
                      text=dict(type='string',minLength=1,maxLength=8000),
                      budget=dict(type=['integer','object']),adaptive=dict(type=['boolean','object']))
    return dict(type='object',properties=properties,required=['mode'],additionalProperties=False)


def _wish(body):
    text = body.get('text')
    if not isinstance(text,str) or not text.strip() or len(text)>8000 or '\x00' in text:
        raise InvalidArguments('wish 需要 1 至 8000 字的非空 text')
    limit = body.get('limit',4)
    if type(body.get('local',False)) is not bool or type(limit) is not int or not 1 <= limit <= 8:
        raise InvalidArguments('wish 的 local 必须为布尔值，limit 为 1–8 的整数')
    parts = body.get('parts',[])
    if not isinstance(parts,list) or len(parts)>8 or any(not isinstance(p,str) or not p.strip() for p in parts):
        raise InvalidArguments('wish 的 parts 应为最多 8 个料号的数组')
    answers = body.get('answers',{})
    if not isinstance(answers,dict) or any(not isinstance(k,str) or not k.strip() for k in answers):
        raise InvalidArguments('wish 的 answers 应为问题编号到答复的对象')
    for answer in answers.values():
        # A previous wish receipt may be replayed with its question token.
        if isinstance(answer,dict):
            if (answer.keys()-{'token','text','status'} or not isinstance(answer.get('token'),str)
                    or not answer['token'].strip() or answer.get('status','user_draft') not in ('unknown','user_draft')):
                raise InvalidArguments('wish 的历史答复需要问题 token 和 text')
            answer = answer.get('text')
        if not isinstance(answer,str) or len(answer)>500:
            raise InvalidArguments('wish 的每项答复限 500 字')


def _encode(value):
    # Exact JSON equality also distinguishes true from 1 inside lists and objects.
    try:
        raw = json.dumps(value,ensure_ascii=False,allow_nan=False,sort_keys=True,separators=(',',':'))
        raw.encode('utf-8')
    except (TypeError,ValueError,RecursionError) as exc:
        raise InvalidArguments('engineering_decide 需要有效的 UTF-8 JSON 对象') from exc
    if len(raw)>MAX_PARAMS:
        raise InvalidArguments('工程决策参数超过 64000 字符')
    return raw


def _unpack(args):
    if not isinstance(args,dict):
        raise InvalidArguments('engineering_decide 参数应为对象')
    if 'params' not in args:
        return args
    body = args['params']
    if isinstance(body,str):
        if len(body)>MAX_PARAMS:
            raise InvalidArguments('工程决策参数超过 64000 字符')
        try:
            body = parse_json(body)
        except ValueError as exc:
            raise InvalidArguments('工程决策需要无重复键、数值有限的 JSON 对象') from exc
    if not isinstance(body,dict) or 'params' in body:
        raise InvalidArguments('工程决策只接受一个参数对象，请把输入与 mode 放在同一级')
    if len(args)==1:
        return body  # Legacy standalone envelopes may omit mode for a project review.
    # Merge only whole fields. Never splice two different designs or answer maps.
    flat = {k:v for k,v in args.items() if k!='params'}
    for key in flat.keys() & body.keys():
        if _encode(flat[key])!=_encode(body[key]):
            raise InvalidArguments('工程决策同名字段值冲突，请在 mode 同级为每个字段只提供一个值')
    return {**body,**flat}


def normalize(args):
    body = _unpack(args)
    if 'mode' not in body and set(args)!={'params'}:
        raise InvalidArguments('请显式传入 mode，如 {"mode":"wish","text":"用户原话"}')
    mode = body.get('mode','project')  # Legacy params={} asks for the project review.
    if not isinstance(mode,str) or mode not in FIELDS:
        raise InvalidArguments('engineering_decide 的 mode 无效')
    if 'example' in body:
        if mode=='project' or body['example'] is not True or set(body)!={'mode','example'}:
            raise InvalidArguments('示例只接受非 project 的 mode 和 example:true')
    elif body.keys()-{'mode'}-FIELDS[mode]:
        raise InvalidArguments(f'{mode} 模式含未知参数，请核对该模式的输入')
    elif mode=='wish':
        _wish(body)
    elif mode=='project':
        if 'revision' in body and not isinstance(body['revision'],str):
            raise InvalidArguments('project 的 revision 应为上次复核的版本字符串')
        if 'board' in body:
            board = body['board']
            if (not isinstance(board,dict) or not {'source','snapshot'} <= board.keys()
                    or board.keys()-{'source','snapshot','drc'} or not all(isinstance(v,str) for v in board.values())):
                raise InvalidArguments('project 的 board 只接受 source、snapshot 和可选 drc 字符串')
    return {'params':_encode(body)}


def model_arguments(normalized):
    """Render an accepted call for native history, keeping the approved bytes intact."""
    raw = normalized['params']
    body = json.loads(raw)
    if 'mode' in body:
        return raw
    # Old project reviews did not have an explicit mode in their signed input.
    return json.dumps(dict(mode='project',**body),ensure_ascii=False,separators=(',',':'))
