"""Chat Completions function contracts. The executor still checks live permissions."""
import json
import sys

FIELDS = {
    'board_query':'query?', 'move_candidate':'manifest ref x y',
    'delegate':'stage task', 'delegate_background':'stage task', 'read_input':'file',
    'publish_record':'key value evidence', 'cite_record':'key version evidence',
    'request_change':'key version value reason evidence', 'review_output':'id key evidence',
    'lookup_record':'key version?', 'resume_change':'id evidence',
    'save_lesson':'id topic condition method exception evidence', 'find_lessons':'query',
    'memory_search':'kind query? offset? id?',
}


def definitions(names, descriptions):
    result = []
    for name in sorted(set(names)):
        props, required = {}, []
        for token in FIELDS.get(name,'').split():
            key = token.rstrip('?')
            numeric = key in ('version','offset') or (key=='id' and name=='memory_search')
            props[key] = {'type':'integer' if numeric else 'string'}
            if key in ('x','y'):props[key]={'type':'number'}
            if not token.endswith('?'):
                required.append(key)
        params = dict(type='object',properties=props,required=required,additionalProperties=False)
        result.append({'type':'function','function':dict(name=name, parameters=params,
                       description=descriptions.get(name,name))})
    return result


def parse(calls, tools):
    if not isinstance(calls,list) or len(calls)!=1:
        raise ValueError('当前仅支持单步工具调用')
    call = calls[0]
    if not isinstance(call,dict) or call.get('type')!='function' or not isinstance(call.get('id'),str) or not call['id']:
        raise ValueError('工具调用缺少 ID 或类型无效')
    fn = call.get('function')
    if not isinstance(fn,dict) or not isinstance(fn.get('arguments'),str):
        raise ValueError('工具参数格式无效')
    name = fn.get('name')
    schema = next((t['function']['parameters'] for t in tools if t['function']['name']==name),None)
    if schema is None: raise ValueError('模型请求了未授权工具')
    from reda.core.jsonio import _unique_object
    args = json.loads(fn['arguments'], object_pairs_hook=_unique_object)
    if not isinstance(args,dict) or set(schema['required'])-args.keys() or args.keys()-schema['properties'].keys():
        raise ValueError('工具参数与声明不一致')
    for key,value in args.items():
        if schema['properties'][key]['type']=='number':
            if type(value) not in (int,float) or not -sys.float_info.max <= value <= sys.float_info.max:
                raise ValueError('坐标必须为有限数字：'+key)
            continue
        expected = int if schema['properties'][key]['type']=='integer' else str
        if type(value) is not expected: raise ValueError('工具参数类型错误：'+key)
    return name,args
