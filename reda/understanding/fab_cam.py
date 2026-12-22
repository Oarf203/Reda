"""Z07 双面板制造证据。只解释绝对坐标绘图、闪绘锚点和 Excellon 孔位，不推断铜皮连通性。"""
import re
from pathlib import PurePosixPath

from .fab_tables import number

LAYERS = {'.gtl': 'top', '.gbl': 'bottom', '.gko': 'outline', '.gm1': 'outline'}
DRILL = {'.drl', '.xln', '.exc', '.ncd'}
GERBER = set(LAYERS) | {'.gbr', '.ger', '.pho'}
MAX_POINTS = 100000


class Unsupported(ValueError):
    """资料存在，但不能以支持的语法核实其内容。"""


def layer_name(name, data):
    path = PurePosixPath(name.lower())
    suffix = path.suffix
    if suffix in DRILL:
        return 'drill'
    if suffix not in GERBER:
        return ''
    hints = {LAYERS[suffix]} if suffix in LAYERS else set()
    for kind, pattern in (('top', r'(?:^|[-_.])(f[._-]cu|top(?:layer|copper)?|gtl)$'),
                          ('bottom', r'(?:^|[-_.])(b[._-]cu|bottom(?:layer|copper)?|gbl)$'),
                          ('outline', r'(?:^|[-_.])((board)?outline(layer)?|edge[._-]cuts|profile)$')):
        if re.search(pattern, path.stem):
            hints.add(kind)
    header = data[:8192].decode('ascii', 'ignore').lower()
    for kind, pattern in (('top', r'copper,l\d+,top|^toplayer'),
                          ('bottom', r'copper,l\d+,bot|^bottomlayer'),
                          ('outline', r'profile|^boardoutlinelayer')):
        for label in re.findall(r'(?:tf\.filefunction,|g04\s+layer:\s*)([^*\n]+)', header):
            if re.match(pattern, label):
                hints.add(kind)
    if len(hints) > 1:
        raise ValueError('Gerber 文件名与声明层冲突')
    return next(iter(hints), 'other')


def _fixed(raw, fmt, leading):
    sign = -1 if raw.startswith('-') else 1
    digits = raw.lstrip('+-')
    before, after = fmt
    if not digits or len(digits) > before + after:
        raise ValueError('坐标超过格式位数')
    if not leading:
        digits = digits.ljust(before + after, '0')
    return sign * int(digits) / 10 ** after


def _outline_macro(cmd):
    """只接收暗色、零旋转、无表达式的闭合轮廓宏。不把边界当作网络证明。"""
    if len(cmd) > 262144 or cmd.count(',') > 8200:
        raise ValueError('Gerber 多边形宏超限')
    values = cmd.split(',')
    if (values[:2] != ['4', '1'] or len(values) < 4
            or not re.fullmatch(r'[0-9]{1,4}', values[2])):
        raise Unsupported('未支持的 Gerber 宏图元')
    n = int(values[2])
    if not 3 <= n <= 4096 or len(values) != 2 * (n + 1) + 4:
        raise ValueError('Gerber 多边形宏顶点数无效')
    if any(c in cmd for c in '$xX/()'):
        raise Unsupported('未支持含表达式的 Gerber 宏')
    coords = [number(v.strip()) for v in values[3:]]
    if coords[-1] != 0:
        raise Unsupported('未支持旋转多边形宏')
    if coords[:2] != coords[-3:-1] or len(set(zip(coords[:-1:2], coords[1:-1:2]))) < 3:
        raise ValueError('Gerber 多边形宏未闭合或退化')


def gerber(data, kind):
    text = data.decode('utf-8-sig').strip()
    if (text.count('*') > 300000 or not text.endswith('M02*') or text.count('%') % 2):
        raise ValueError('Gerber 截断、缺 M02 或指令超限')
    fmt = scale = point = start = None
    selected = region = ended = False
    dark = True
    macros = set()
    pending = None
    draws = closed = clears = regions = 0
    apertures, flashes = set(), []
    for index, token in enumerate(text.split('*'), 1):
        cmd = token.strip('% \r\n\t')
        if not cmd:
            continue
        if pending is not None:
            _outline_macro(cmd)
            macros.add(pending)
            pending = None
            continue
        if len(cmd) > 2048 or ended:
            raise ValueError('Gerber 指令过长或结束符重复')
        if cmd.startswith(('G04', 'TF.', 'TA.', 'TO.', 'TD')) or cmd in ('G75', 'G74', 'G01', 'G02', 'G03', 'G90'):
            continue
        if cmd in ('LPD', 'LPC'):
            if region:
                raise Unsupported('Gerber 区域内极性切换未支持')
            dark = cmd == 'LPD'
            continue
        macro = re.fullmatch(r'AM([a-zA-Z_][\w.]{0,63})', cmd)
        if macro:
            if macro[1] in macros or len(macros) >= 4096:
                raise ValueError('Gerber 宏重复或数量超限')
            pending = macro[1]
            continue
        custom = re.fullmatch(r'ADD([1-9]\d{1,4})([a-zA-Z_][\w.]{0,63})', cmd)
        if custom:
            if custom[2] not in macros:
                raise Unsupported('Gerber 光圈宏未定义或未支持')
            if custom[1] in apertures:
                raise ValueError('Gerber 光圈重复')
            apertures.add(custom[1])
            continue
        if cmd == 'M02':
            ended = True
            continue
        fs = re.fullmatch(r'FS([LT])AX([1-6])([1-7])Y([1-6])([1-7])', cmd)
        if fs and fmt is None:
            fmt = ((int(fs[2]), int(fs[3])), (int(fs[4]), int(fs[5])))
            leading = fs[1] == 'L'
            continue
        if cmd in ('MOMM', 'MOIN') and scale is None:
            scale = 1 if cmd == 'MOMM' else 25.4
            continue
        aperture = re.fullmatch(r'ADD([1-9]\d{1,4})([CROP]),([0-9.]+(?:X[0-9.]+){0,4})', cmd)
        if aperture:
            dimensions = [number(v) for v in aperture[3].split('X')]
            if (aperture[1] in apertures or dimensions[0] <= 0 or
                    (aperture[2] in 'ROP' and (len(dimensions) < 2 or dimensions[1] <= 0))):
                raise ValueError('Gerber 光圈定义无效')
            apertures.add(aperture[1])
            continue
        select = re.fullmatch(r'(?:G54)?D([1-9]\d{1,4})', cmd)
        if select:
            if select[1] not in apertures:
                raise ValueError('Gerber 引用未定义光圈')
            selected = True
            continue
        if cmd in ('G36', 'G37'):
            if region == (cmd == 'G36'):
                raise ValueError('Gerber 区域边界不配对')
            region = not region
            regions += int(region and dark)
            continue
        match = re.fullmatch(r'(?:G0?[123])?(?:X([+-]?\d+))?(?:Y([+-]?\d+))?'
                             r'(?:I[+-]?\d+)?(?:J[+-]?\d+)?D0?([123])', cmd)
        if not match or (not match[1] and not match[2]):
            opcode = re.match(r'(?:G\d{1,3}|[A-Z]{1,4})', cmd)
            raise Unsupported(f'Gerber 第{index}条指令暂不支持 ({opcode[0] if opcode else "其他"})')
        if not fmt or not scale:
            raise Unsupported('Gerber 未明确 FS/MO 绝对坐标格式或单位')
        if point is None and not (match[1] and match[2]):
            raise ValueError('Gerber 首坐标不完整')
        xy = tuple(_fixed(v, fmt[i], leading) * scale if v else point[i]
                   for i, v in enumerate(match.group(1, 2)))
        op = match[3]
        if op == '2':
            start = xy
        elif op == '3':
            if not selected or region or len(flashes) >= MAX_POINTS:
                raise ValueError('Gerber 闪绘无效或超限')
            if dark:
                flashes.append(xy)
            else:
                clears += 1
        else:
            if point is None or not (selected or region):
                raise ValueError('Gerber 缺起点或光圈')
            if dark and (xy != point or 'I' in cmd or 'J' in cmd):
                draws += 1
                closed += int(xy == start)
        point = xy
    if not ended or region or not (draws or flashes):
        raise ValueError('Gerber 无有效图形或区域未结束')
    if kind == 'outline' and not closed:
        raise ValueError('板框未见闭合路径')
    return dict(unit='mm' if scale == 1 else 'inch', draws=draws, flashes=len(flashes),
                closed=closed, macros=len(macros), dark_regions=regions, clear_flashes=clears), flashes


def drill(data):
    """读取绝对坐标钻孔和 G85 槽。整数孔位必须给出位数和零抑制规则。"""
    text = data.decode('utf-8-sig')
    if text.count('\n') > 200000:
        raise ValueError('钻孔指令数超限')
    tools, points = {}, []
    scale = fmt = leading = tool = None
    header = body = end = False
    slots = 0

    def coord(value):
        if '.' in value:
            return number(value) * scale
        if not fmt or leading is None:
            raise Unsupported('整数孔位缺格式或零抑制声明')
        return _fixed(value, fmt, leading) * scale

    for raw in text.splitlines():
        line = raw.partition(';')[0].strip().upper()
        if not line:
            continue
        if end or len(line) > 256:
            raise ValueError('钻孔指令超长或结束后有数据')
        if not header:
            if line != 'M48':
                raise ValueError('钻孔缺 M48 头')
            header = True
            continue
        if not body and line in ('%', 'M95'):
            body = True
            continue
        if line in ('G90', 'G05', 'FMAT,2'):
            continue
        units = re.fullmatch(r'(METRIC|INCH|M71|M72)(?:,(LZ|TZ))?(?:,(0{1,6})\.(0{1,7}))?', line)
        if units and scale is None and not points:
            scale = 1 if units[1] in ('METRIC', 'M71') else 25.4
            if units[2]:
                leading = units[2] == 'TZ'
            if units[3]:
                fmt = (len(units[3]), len(units[4]))
            continue
        define = re.fullmatch(r'T(\d{1,4})C([0-9.]+)', line)
        if define and not body:
            idx, diameter = int(define[1]), number(define[2])
            if not idx or idx in tools or diameter <= 0:
                raise ValueError('钻孔刀具重复或孔径无效')
            tools[idx] = diameter
            continue
        if not body or not scale:
            raise ValueError('钻孔缺单位或头部结束符')
        if line == 'M30':
            end = True
            continue
        if re.fullmatch(r'T\d{1,4}', line):
            tool = int(line[1:])
            if tool and tool not in tools:
                raise ValueError('钻孔刀具未定义')
            continue
        xy = r'X([+-]?[0-9.]+)Y([+-]?[0-9.]+)'
        hit = re.fullmatch(xy + '(?:G85' + xy + ')?', line)
        if not hit or not tool or len(points) >= MAX_POINTS:
            raise ValueError('钻孔指令或刀具无效、孔数超限')
        x, y = coord(hit[1]), coord(hit[2])
        if hit[3]:
            x, y = (x + coord(hit[3])) / 2, (y + coord(hit[4])) / 2
            slots += 1
        points.append((x, y, tools[tool] * scale))
    if not end or not points:
        raise ValueError('钻孔无有效孔位或缺 M30')
    return dict(unit='mm' if scale == 1 else 'inch', holes=len(points), slots=slots,
                tools=len(tools)), points
