"""Z15 以物理引脚为键，比对两份独立给出的标量网表。"""
from collections import defaultdict
import re


MAX_ROWS = 12_000
MAX_ISSUES = 128
MAX_DIFFERENCES = 1024
INVALID_TEXT = re.compile(r'[\x00-\x1f\x7f\ud800-\udfff]')
_BIT = re.compile(r'[^\[\]<>]+(?:\[[0-9]{1,6}\]|<[0-9]{1,6}>)')


def bus_token(value):
    return any(c in value for c in '[]<>') and not _BIT.fullmatch(value)


def field(value, name):
    if (type(value) is not str or not 0 < len(value) <= 256
            or not value.strip() or value != value.strip() or INVALID_TEXT.search(value)):
        raise ValueError(f'{name} 必须是无首尾空白的有效短字符串')
    return value


def placeholder(value):
    return type(value) is str and len(value) <= 32 and value.casefold() in ('?', 'unknown', '未知')


def identity(row):
    ref = field(row.get('ref'), 'ref')
    pin = row.get('pin')
    if type(pin) is int and 0 <= pin <= 10**9:
        pin = str(pin)
    if placeholder(ref) or placeholder(pin):
        raise ValueError('引脚或位号为未知占位符')
    return ref, field(pin, 'pin')


class Diagnostics:
    def __init__(self):
        self.issues = []
        self.failed = False

    def flag(self, message, *, fail=False):
        self.failed |= fail
        if len(self.issues) < MAX_ISSUES:
            self.issues.append(message)
        elif len(self.issues) == MAX_ISSUES:
            self.issues.append('TRUNCATED 其余诊断已省略')

    def report(self):
        status = 'fail' if self.failed else ('unverified' if self.issues else 'pass')
        return dict(status=status, issues=self.issues)


def _index(rows, side, diag):
    if type(rows) is not list or len(rows) > MAX_ROWS:
        raise ValueError(f'LIMIT {side} 需要不超过 {MAX_ROWS} 行的引脚列表')
    if not rows:
        diag.flag(f'EMPTY {side} 没有引脚证据')
    result = {}
    for i, row in enumerate(rows):
        if type(row) is not dict:
            raise ValueError(f'{side}[{i}] 需要对象')
        key = identity(row)
        net = row.get('net')
        nc = row.get('nc', False)
        if type(nc) is not bool or (nc and net != ''):
            raise ValueError(f'{side}[{i}] 未连接标记与网络不符')
        if key in result:
            diag.flag(f'DUPLICATE_PIN {side}[{i}] 重复引脚，禁止覆盖', fail=True)
            net = None
        elif (net is None or (net == '' and not nc) or placeholder(net)
              or row.get('confirmed', True) is not True or row.get('evidence') == 'inferred'
              or (type(net) is str and len(net) <= 256 and bus_token(net))):
            diag.flag(f'UNKNOWN_NET {side}[{i}] 未提供确定网名或明确未连接标记')
            net = None
        elif not nc:
            net = field(net, 'net')
        result[key] = net
    return result


def compare(expected: list[dict], actual: list[dict]) -> dict:
    """按 (ref,pin) 精确比较，保留大小写和前导零。不用同名猜测缺失引脚。

    空名/null 表示未知。只有 net="" 且 nc=true 才视为明确未连接。
    splits/merges 只据两侧都已知的公共引脚判断，纯改名仍是网名差异。
    """
    diag = Diagnostics()
    out = dict(expected_pins=0, actual_pins=0, differences=[], difference_count=0,
               splits=[], merges=[])
    try:
        left = _index(expected, 'expected', diag)
        right = _index(actual, 'actual', diag)
    except ValueError as exc:
        diag.flag(f'INVALID_INPUT {exc}')
        return dict(**diag.report(), **out)

    out.update(expected_pins=len(left), actual_pins=len(right))
    forward, reverse = defaultdict(set), defaultdict(set)
    for ref, pin in sorted(left.keys() | right.keys()):
        key = ref, pin
        a, b = left.get(key), right.get(key)
        if a and b:
            forward[a].add(b)
            reverse[b].add(a)
        if key not in right:
            code = 'MISSING_PIN'
        elif key not in left:
            code = 'EXTRA_PIN'
        elif a is None or b is None:
            code = 'UNKNOWN_NET'
        elif a != b:
            code = 'NET_MISMATCH'
        else:
            continue
        if code != 'UNKNOWN_NET':
            diag.flag(f'{code} {ref}.{pin} 引脚或网络不一致', fail=True)
        out['difference_count'] += 1
        if len(out['differences']) < MAX_DIFFERENCES:
            out['differences'].append(dict(code=code, ref=ref, pin=pin, expected=a, actual=b))
    for groups, key, code in ((forward, 'splits', 'NET_SPLIT'), (reverse, 'merges', 'NET_MERGE')):
        for net, names in sorted(groups.items()):
            if len(names) > 1:
                diag.flag(f'{code} {net} 与多个网络对应', fail=True)
                out[key].append(dict(net=net, nets=sorted(names)))
    if out['difference_count'] > MAX_DIFFERENCES:
        diag.flag('TRUNCATED 差异明细已截断，差异计数完整')
    return dict(**diag.report(), **out)
