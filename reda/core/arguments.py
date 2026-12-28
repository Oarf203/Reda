"""Shared primitive input contracts for local tools and reference adapters."""
import sys


RECORD_VALUE_LIMIT = 8000
RECORD_NOTE_LIMIT = 3000


REFERENCE_FIELDS = {
    'reference_search':'query voltage? github? link? similar?',
    'reference_inspect':'id',
    'reference_fetch':'id',
    'reference_analyze':'id',
    'reference_compare':'search',
    'reference_select':'comparison id reason',
}


class InvalidArguments(ValueError):
    pass


def reference_schema(name):
    if name not in REFERENCE_FIELDS:
        raise InvalidArguments('未知参考操作')
    tokens = REFERENCE_FIELDS[name].split()
    props = {t.rstrip('?'):dict(type='string',minLength=1,maxLength=600 if t=='reason' else 200) for t in tokens}
    return dict(type='object',properties=props,required=[t for t in tokens if not t.endswith('?')],
                additionalProperties=False)


def validate_fields(name,args,spec,description):
    fields = spec['properties']
    if not isinstance(args,dict) or set(spec['required'])-args.keys() or args.keys()-fields.keys():
        raise InvalidArguments(f'{name} 参数与声明不一致，应为：{description or "无参数"}')
    for key,value in args.items():
        field = fields[key]
        if field['type']=='number':
            valid = type(value) in (int,float) and -sys.float_info.max <= value <= sys.float_info.max
        elif field['type']=='integer':
            valid = type(value) is int and field['minimum'] <= value <= field['maximum']
        else:
            valid = (isinstance(value,str) and len(value.strip())>=field.get('minLength',0)
                     and len(value)<=field.get('maxLength',sys.maxsize)
                     and ('enum' not in field or value in field['enum']))
        if not valid:
            raise InvalidArguments(f'{name} 参数无效：{key}，要求 {field}')
