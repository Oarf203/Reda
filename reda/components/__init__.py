"""Resolve dated local offers against physical pin functions and explicit SI bounds."""
import math
import re
from reda.core.jsonio import mapping


def matches(value, pattern):
    return isinstance(value, str) and bool(re.fullmatch(pattern, value))


def number(v):
    return type(v) in (int, float) and math.isfinite(v)


def select(spec):
    pins = mapping(spec.get('pins'), 'physical pin names')
    if any(not matches(k, r'[A-Za-z0-9_+-]{1,16}') or not isinstance(v,str) or not v.strip()
           for k,v in pins.items()):
        raise ValueError('引脚功能缺失')
    options = spec.get('candidates', [])
    if not isinstance(options,list) or not 1 <= len(options) <= 50:
        raise ValueError('需要 1–50 个物料候选')
    limits = spec.get('limits', {})
    if not isinstance(limits,dict):
        raise ValueError('参数范围无效')
    for k, pair in limits.items():
        if not isinstance(pair,list) or len(pair)!=2 or not all(map(number,pair)) or pair[0]>pair[1]:
            raise ValueError('参数范围无效 '+k)
    valid, reasons = [], []
    for item in options:
        mapping(item,'offer')
        code=item.get('code')
        if not matches(code,r'C[1-9][0-9]{0,13}') or not all(
                isinstance(item.get(k),str) and item[k].strip() and item[k].upper() not in ('TBD','UNKNOWN')
                for k in ('source','mpn','package')):
            reasons.append('缺少料号、型号、来源或封装')
            continue
        bad=[]
        if item.get('pins')!=pins:
            bad.append('引脚功能')
        if spec.get('package',item['package'])!=item['package']:
            bad.append('封装')
        ratings=item.get('ratings',{})
        for k,(a,b) in limits.items():
            v=ratings.get(k) if isinstance(ratings,dict) else None
            if not number(v) or not a<=v<=b:
                bad.append(k)
        for field, bound in [('stock','min_stock'),('fen','max_fen')]:
            v=item.get(field)
            if field in item and (type(v)!=int or v<0):
                bad.append(field)
            elif bound in spec and (not number(spec[bound]) or v is None or
                    (v<spec[bound] if field=='stock' else v>spec[bound])):
                bad.append(bound)
        if bad:
            reasons.append(code+' '+','.join(bad))
        else:
            valid.append(item)
    if not valid:
        raise ValueError('无兼容料号 '+' / '.join(reasons[:5]))
    valid.sort(key=lambda v:(v.get('stock',1)==0, v.get('fen',math.inf),v['code']))
    return dict(valid[0], alternatives=[v['code'] for v in valid[1:]],rejected=reasons)


def verify_device(expected, actual):
    for k in ('code','mpn','package','pins'):
        if expected[k]!=actual.get(k):
            raise ValueError(f"{expected['code']} 器件库 {k} 与预选不符")
    if not all(actual.get(k) for k in ('device','symbol','footprint','library','box')):
        raise ValueError('器件库缺少符号、封装或几何')
