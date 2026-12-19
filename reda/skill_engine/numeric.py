"""Bounded numeric expressions for skill scripts. First line is the input contract."""
import re

from reda.core.expression import calculate
from reda.core.jsonio import parse_json


def numeric(text,params):
    """First line is the exact input contract. Only finite numeric literals enter the AST."""
    header,_,code = text.partition('\n')
    bounds,values = parse_json(header),parse_json(params)
    if (not isinstance(bounds,dict) or not isinstance(values,dict)
            or bounds.keys()!=values.keys() or len(values)>16):
        raise ValueError('计算参数与技能声明不符')
    lines = []
    for key,value in values.items():
        limits = bounds[key]
        if (not re.fullmatch('[a-z][a-z0-9_]{0,31}',key)
                or not isinstance(limits,list) or len(limits)!=2
                or any(type(n) not in (int,float) for n in [value,*limits])
                or not limits[0]<=value<=limits[1]):
            raise ValueError('计算参数类型或范围无效')
        lines.append(f'{key}={value!r}')
    return calculate('\n'.join([*lines,code]))
