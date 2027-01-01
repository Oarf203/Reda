"""Shared primitive input contracts for local tools and reference adapters."""
import sys
from functools import partial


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


def reject_if(invalid, message, *, error=ValueError):
    """Reject an explicit failure condition without inverting the domain rule."""
    if invalid:
        raise error(message)


invalid_if = partial(reject_if, error=InvalidArguments)


def require(value, message):
    if not value:
        raise ValueError(message)


def identifier(value, limit, *, message):
    """Nonempty printable JSON text. Reject whitespace instead of changing identity."""
    require(type(value) is str and 0 < len(value) <= limit and value == value.strip()
            and value.isprintable(), message)
    return value


def bounded(value, minimum, maximum, *, message):
    """Inclusive finite bounds. JSON booleans are not engineering measurements."""
    require(type(value) in (int, float) and minimum <= value <= maximum, message)
    return value


def interval(value, check, *, message):
    """A scalar denotes a closed point interval. Never reorder inverted limits."""
    if type(value) is not list:
        point = check(value)
        return point, point
    require(len(value) == 2, message)
    low, high = map(check, value)
    require(low <= high, message)
    return low, high


def field_schema(signature, describe):
    """Expand the same optional-field notation for declarations and validation."""
    properties, required = {}, []
    for token in signature.split():
        name = token.rstrip('?')
        optional = token.endswith('?')
        if not optional:
            required.append(name)
        properties[name] = describe(name, optional)
    return dict(type='object', properties=properties, required=required, additionalProperties=False)


def reference_schema(name):
    invalid_if(name not in REFERENCE_FIELDS, '未知参考操作')
    return field_schema(REFERENCE_FIELDS[name], lambda key, optional:
                        dict(type='string', minLength=1, maxLength=600 if key=='reason' else 200))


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
