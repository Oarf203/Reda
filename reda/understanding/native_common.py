"""原生只读提取的共同边界。所有限额都按一次 read 调用累计。"""
import json
import math
import re


class Invalid(ValueError):
    """可安全返回给调用者的中文诊断，不能包含输入原文或路径。"""


def require(condition, message):
    if not condition:
        raise Invalid(message)


def _unique(pairs):
    obj = {}
    for key, value in pairs:
        require(key not in obj, 'JSON 键重复')
        obj[key] = value
    return obj


def _float(raw):
    value = float(raw)
    require(math.isfinite(value), '数值非有限')
    return value


def parse(raw):
    require(len(raw) <= 2 * 1024**2, '单条 JSON 超出上限')
    try:
        return json.loads(raw, object_pairs_hook=_unique, parse_float=_float,
                          parse_constant=_float)
    except (json.JSONDecodeError, RecursionError) as exc:
        raise Invalid('JSON 无效或嵌套过深') from exc


def field(value, *, required=False):
    if value is None:
        value = ''
    if type(value) is int:
        value = str(value)
    require(isinstance(value, str) and len(value) <= 512
            and not re.search(r'[\x00-\x1f\ud800-\udfff]', value), '标识或属性无效、过长')
    require(not required or value.strip(), '缺少必要标识')
    return value


def number(value):
    require(type(value) in (float, int) and -1e7 <= value <= 1e7, '坐标、角度或尺寸无效')
    return value


def rotate(x, y, degrees):
    angle = math.radians(degrees % 360)
    c, s = math.cos(angle), math.sin(angle)
    return x*c-y*s, x*s+y*c


def issue(out, message):
    if message not in out['issues']:
        out['issues'].append(message)


def add(out, key, **row):
    # 同一个长网络名可被数万图元引用，不能只限制源文件字节数。
    out['_budget'] -= 128 + sum(len(v.encode('utf-8')) for v in row.values() if isinstance(v, str))
    require(out['_budget'] >= 0 and len(out[key]) < 50000, '提取结果超出上限')
    if key in ('segments', 'tracks'):
        if row['a'] == row['b']:
            issue(out, '保留零长度线段及网络标注，不能据此确认连通')
        if not row['net']:
            issue(out, '部分线段没有明确网络，未推断连接')
    elif key == 'pins' and not row['net']:
        issue(out, '部分引脚无网络名，未判定是否应当连接')
    out[key].append(row)
