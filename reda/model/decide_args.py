"""Model input boundary for engineering_decide. The executor takes one params string."""
import json

from reda.core.arguments import InvalidArguments
from reda.core.jsonio import parse_json


MAX_PARAMS = 64000

# Only the mode's own top-level inputs may cross the tool boundary. The domain
# evaluators still own the nested engineering data and evidence checks.
FIELDS = {
    'wish': {'text','answers','parts','local','limit'},
    'project': {'revision','board'},
    'knowledge': {'design','power','production','experience','board','snapshot','graph','changed',
                  'checks','facts','review','comparison','max_cost','adaptive'},
    'decision': {'claims','snapshot','state','budget','actions','evidence','withdrawn','context','baseline'},
    'parts': {'cards','bom','quotes','suppliers','scenarios','as_of','currency','budget','source','snapshot'},
    'strategy': {'board','options','adaptive'},
    'copper': {'source','snapshot','units','before','layers','outline','rules','domains','object_domains',
               'pads','holes','vias','traces','fills','slots','keepouts','isolation','electrical','mounts',
               'mounts_mm','process','connections','capabilities','references','ties','budget',
               'coordinate_profile','spacing_profile','copper_changed','adaptive'},
    'assembly': {'schema','snapshot','expected_snapshot','unit','outline','thickness','margin','mounts',
                 'height_limits','board_drawing','parts','obstacles','pair_budget','solid_budget','adaptive'},
    'study': {'x','y','formula','limit','adaptive','budget','tolerance','fit','archive','resume'},
    'propose': {'decision','goals','inputs','llm','limits','task'},
}


def parameters():
    # Keep a simple object schema with the original string field for providers
    # without union support. The parser also accepts an unencoded params object.
    properties = dict(mode=dict(type='string',enum=list(FIELDS)),
                      text=dict(type='string',minLength=1,maxLength=8000),
                      answers=dict(type='object'),
                      parts=dict(type='array',items=dict(type='string'),maxItems=8),
                      local=dict(type='boolean'), limit=dict(type='integer',minimum=1,maximum=8),
                      example=dict(type='boolean'),
                      params=dict(type='string',minLength=1,maxLength=MAX_PARAMS))
    return dict(type='object',properties=properties,required=[],additionalProperties=False)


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


def _unpack(args):
    if not isinstance(args,dict):
        raise InvalidArguments('engineering_decide 参数应为对象')
    if 'params' in args:
        if len(args)!=1:
            raise InvalidArguments('params 不能与 mode 或其他扁平参数混用')
        body = args['params']
        if isinstance(body,str):
            if len(body)>MAX_PARAMS:
                raise InvalidArguments('params 超过 64000 字符')
            try:
                body = parse_json(body)
            except ValueError as exc:
                raise InvalidArguments('params 需要无重复键、数值有限的 JSON 对象') from exc
        if not isinstance(body,dict):
            raise InvalidArguments('params 需要 JSON 对象或其字符串')
        return body
    if 'mode' not in args:
        raise InvalidArguments('请显式传入 mode，如 {"mode":"wish","text":"用户原话"}')
    return args


def normalize(args):
    body = _unpack(args)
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
    try:
        raw = json.dumps(body,ensure_ascii=False,allow_nan=False,sort_keys=True,separators=(',',':'))
        raw.encode('utf-8')
    except (TypeError,ValueError,RecursionError) as exc:
        raise InvalidArguments('engineering_decide 需要有效的 UTF-8 JSON 对象') from exc
    if len(raw)>MAX_PARAMS:
        raise InvalidArguments('params 超过 64000 字符')
    return {'params':raw}
