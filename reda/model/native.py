"""Translate the registered contracts to function schemas and validate returned calls."""
from reda.core.jsonio import parse_json
from reda.model import tool_registry as registry


class BatchOverflow(ValueError):
    """A complete response exceeded the advertised width. No call was accepted."""


class InvalidCall(ValueError):
    def __init__(self,code,message):
        super().__init__(message)
        self.category = code


class MalformedArguments(ValueError):
    """A declared function with an ID but no unambiguous JSON object."""


class DraftArguments(registry.InvalidArguments):
    """A declared draft was rejected before execution. Contains no submitted text."""


def definitions(names, descriptions, *, inputs=None):
    result = []
    for name in sorted(set(names)):
        params = registry.parameters(name,inputs)
        result.append({'type':'function','function':dict(name=name,parameters=params,
                       description=descriptions.get(name,registry.TOOLS[name].description))})
    return result


def parse_batch(calls, tools, limit, *, allow_read_correction=False):
    if not isinstance(calls,list) or not calls:
        raise ValueError('工具数量超过本次允许上限，整批未执行')
    if len(calls)>min(limit,registry.MAX_BATCH):
        raise BatchOverflow('工具数量超过本次允许上限，整批未执行')
    defer = allow_read_correction and len(calls)==1
    parsed = [parse([call],tools,defer_read_validation=defer) for call in calls]
    if len({call['id'] for call in calls}) != len(calls):
        raise InvalidCall('duplicate_id','工具调用 ID 重复，整批未执行')
    if len(parsed)>1 and any(name not in registry.BATCH_READS for name,_ in parsed):
        raise InvalidCall('batch_scope','仅可批量调用只读查询，整批未执行')
    return parsed


def parse(calls, tools, *, defer_read_validation=False):
    if not isinstance(calls,list) or len(calls)!=1:
        raise ValueError('需要单个工具调用')
    call = calls[0]
    if not isinstance(call,dict) or call.get('type')!='function' or not isinstance(call.get('id'),str) or not call['id'].strip():
        raise InvalidCall('identity','工具调用缺少 ID 或类型无效')
    fn = call.get('function')
    if not isinstance(fn,dict) or not isinstance(fn.get('arguments'),str):
        raise InvalidCall('arguments','工具参数格式无效')
    name = fn.get('name')
    schema = next((t['function']['parameters'] for t in tools if t['function']['name']==name),None)
    if schema is None: raise InvalidCall('undeclared','模型请求了未授权工具')
    try:
        args = parse_json(fn['arguments'])
    except ValueError as exc:
        raise MalformedArguments('工具参数必须是无重复键的 JSON 对象') from exc
    if not isinstance(args,dict):
        raise MalformedArguments('工具参数必须为对象')
    try:
        args = registry.validate(name,args,schema)
    except registry.InvalidArguments:
        if defer_read_validation and name in ('publish_record','request_change','record_intent','prepare_design'):
            # Report only static contract names and bounds. Do not replay a
            # rejected draft, even as part of an assistant/tool message pair.
            for field, spec in schema['properties'].items():
                value = args.get(field)
                if field not in args and field not in schema['required']:
                    continue
                if spec['type']=='string':
                    if not isinstance(value,str) or len(value.strip())<spec.get('minLength',0):
                        raise DraftArguments(f'{name} 的 {field} 需要字符串，请核对必填项。') from None
                    if 'maxLength' in spec and len(value)>spec['maxLength']:
                        raise DraftArguments(f"{name} 的 {field} 最多 {spec['maxLength']} 字，请精简后重新提交。") from None
            raise DraftArguments(f'{name} 仅接受 {registry.TOOLS[name].fields}，请核对类型和必填项。') from None
        # A single decision may also receive a correction from dispatch. It
        # remains ineligible for read batches, including mixed batches.
        correctable = name in registry.BATCH_READS or name in ('engineering_decide','ask_user_question')
        if not defer_read_validation or not correctable or not isinstance(args,dict):
            raise
    return name,args
