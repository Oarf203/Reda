"""Analysis commands, controlled measure statements and result parsing."""
import math
import re

from reda.integrations.ngspice import SimulationError

KINDS = ('op', 'dc', 'ac', 'tran', 'noise', 'four')
PROBE = re.compile(r'^[A-Za-z0-9_().+#*\-]+$')
SOURCE = re.compile(r'^[VI][A-Za-z0-9_]*$')
NAME = re.compile(r'^[A-Za-z_][A-Za-z0-9_]*$')
MEASURE_KINDS = ('avg', 'rms', 'max', 'min', 'pp')


def _num(value, name, *, positive=False, nonzero=False):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise SimulationError(f'{name} 必须是有限数')
    if positive and value <= 0:
        raise SimulationError(f'{name} 必须大于 0')
    if nonzero and value == 0:
        raise SimulationError(f'{name} 不能为 0')
    return float(value)


def _probe(value, name='probe'):
    if not isinstance(value, str) or not 1 <= len(value) <= 80 or not PROBE.fullmatch(value):
        raise SimulationError(f'{name} 表达式无效')
    return value


def normalize(spec):
    if not isinstance(spec, dict):
        raise SimulationError('需要仿真工况对象')
    kind = spec.get('kind')
    if kind not in KINDS:
        raise SimulationError('仿真分析类型仅支持 op、dc、ac、tran、noise、four')
    out = dict(kind=kind)
    if kind == 'dc':
        source = spec.get('source')
        if not isinstance(source, str) or not SOURCE.fullmatch(source):
            raise SimulationError('dc 扫描需要电压或电流源名称')
        start = _num(spec.get('start'), 'start')
        stop = _num(spec.get('stop'), 'stop')
        step = _num(spec.get('step'), 'step', nonzero=True)
        if start == stop:
            raise SimulationError('dc 扫描起止值不能相同')
        if abs((stop - start) / step) > 10000:
            raise SimulationError('dc 扫描点数过多')
        out.update(source=source, start=start, stop=stop, step=step)
    elif kind == 'ac':
        points = int(_num(spec.get('points', 20), 'points', positive=True))
        if points > 1000:
            raise SimulationError('ac 扫描点数过多')
        start = _num(spec.get('start'), 'start', positive=True)
        stop = _num(spec.get('stop'), 'stop', positive=True)
        if stop <= start:
            raise SimulationError('ac 终止频率必须大于起始频率')
        mode = spec.get('mode', 'dec')
        if mode not in ('dec', 'oct', 'lin'):
            raise SimulationError('ac 扫描方式无效')
        out.update(points=points, start=start, stop=stop, mode=mode)
    elif kind in ('tran', 'four'):
        step = _num(spec.get('step'), 'step', positive=True)
        stop = _num(spec.get('stop'), 'stop', positive=True)
        if stop / step > 1_000_000:
            raise SimulationError('瞬态步数过多')
        out.update(step=step, stop=stop)
        if kind == 'four':
            freq = _num(spec.get('freq'), 'freq', positive=True)
            probes = spec.get('probes')
            if not isinstance(probes, list) or not 1 <= len(probes) <= 4:
                raise SimulationError('four 需要 1–4 个探针')
            out.update(freq=freq, probes=[_probe(v, 'probe') for v in probes])
    elif kind == 'noise':
        out_expr = _probe(spec.get('out'), 'out')
        source = spec.get('source')
        if not isinstance(source, str) or not SOURCE.fullmatch(source):
            raise SimulationError('noise 需要输入源名称')
        points = int(_num(spec.get('points', 20), 'points', positive=True))
        start = _num(spec.get('start'), 'start', positive=True)
        stop = _num(spec.get('stop'), 'stop', positive=True)
        if stop <= start or points > 1000:
            raise SimulationError('noise 频率范围或点数无效')
        out.update(out=out_expr, source=source, points=points, start=start, stop=stop)
    probes = spec.get('probes', [])
    if probes is None:
        probes = []
    if not isinstance(probes, list) or len(probes) > 8:
        raise SimulationError('probes 最多 8 个表达式')
    out['probes'] = [_probe(v, 'probe') for v in probes]
    measures = spec.get('measures', [])
    if measures is None:
        measures = []
    if not isinstance(measures, list) or len(measures) > 16:
        raise SimulationError('measures 最多 16 条')
    clean = []
    for item in measures:
        if not isinstance(item, dict):
            raise SimulationError('measure 格式无效')
        name = item.get('name')
        if not isinstance(name, str) or not NAME.fullmatch(name):
            raise SimulationError('measure 名称无效')
        kind_ = item.get('kind')
        if kind_ not in MEASURE_KINDS:
            raise SimulationError('measure 类型无效')
        probe = _probe(item.get('probe'), 'measure probe')
        entry = dict(name=name, kind=kind_, probe=probe)
        for key in ('from', 'to'):
            if key in item:
                entry[key] = _num(item[key], key)
        clean.append(entry)
    out['measures'] = clean
    timeout = spec.get('timeout', 120)
    out['timeout'] = int(_num(timeout, 'timeout', positive=True))
    if out['timeout'] > 600:
        raise SimulationError('仿真超时最多 600 秒')
    return out


def commands(spec):
    spec = normalize(spec)
    kind = spec['kind']
    if kind == 'op':
        return ['.op']
    if kind == 'dc':
        return [f".dc {spec['source']} {spec['start']:.12g} {spec['stop']:.12g} {spec['step']:.12g}"]
    if kind == 'ac':
        return [f".ac {spec['mode']} {spec['points']} {spec['start']:.12g} {spec['stop']:.12g}"]
    if kind == 'tran':
        return [f".tran {spec['step']:.12g} {spec['stop']:.12g}"]
    if kind == 'four':
        return [f".tran {spec['step']:.12g} {spec['stop']:.12g}",
                f".four {spec['freq']:.12g} {' '.join(spec['probes'])}"]
    return [f".noise {spec['out']} {spec['source']} dec {spec['points']} "
            f"{spec['start']:.12g} {spec['stop']:.12g}"]


def measure_lines(spec):
    lines = []
    for item in normalize(spec)['measures']:
        line = f".meas tran {item['name']} {item['kind']} {item['probe']}"
        if 'from' in item:
            line += f" FROM={item['from']:.12g}"
        if 'to' in item:
            line += f" TO={item['to']:.12g}"
        lines.append(line)
    return lines


def apply(body, spec):
    """Append analysis, measure and controlled wrdata commands to a validated netlist."""
    spec = normalize(spec)
    lines = [line for line in body.splitlines() if line.strip()]
    while lines and lines[-1].strip().lower() == '.end':
        lines.pop()
    lines.extend(commands(spec))
    lines.extend(measure_lines(spec))
    if spec['probes']:
        lines.extend(['.control', 'run', 'wrdata wave.txt ' + ' '.join(spec['probes']), 'quit', '.endc'])
    lines.append('.end')
    return '\n'.join(lines) + '\n'


MEASURE = re.compile(r'(?m)^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*([-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)')
ERROR = re.compile(r'(?i)(\berror\b|\bfatal\b|aborted|timestep too small|singular matrix|no such file)')


def parse_log(log):
    text = log if isinstance(log, str) else ''
    measures = {}
    for name, value in MEASURE.findall(text):
        try:
            number = float(value)
        except ValueError:
            continue
        if math.isfinite(number):
            measures[name] = number
    errors = [line.strip() for line in text.splitlines() if ERROR.search(line)]
    return dict(measures=measures, errors=errors[:20])


def parse_wave(text, *, limit_rows=5000):
    rows = []
    for line in (text or '').splitlines():
        tokens = line.split()
        if not tokens:
            continue
        try:
            values = [float(x) for x in tokens]
        except ValueError:
            continue
        if all(math.isfinite(v) for v in values):
            rows.append(values)
        if len(rows) >= limit_rows:
            break
    if not rows:
        return dict(columns=0, rows=0, summary=[], sample=[])
    width = min(len(row) for row in rows)
    rows = [row[:width] for row in rows]
    summary = []
    for column in range(width):
        values = [row[column] for row in rows]
        summary.append(_summary(values))
    return dict(columns=width, rows=len(rows), summary=summary, sample=rows[:200])


def _summary(values):
    if not values:
        return {}
    mean = sum(values) / len(values)
    rms = math.sqrt(sum(v * v for v in values) / len(values))
    low, high = min(values), max(values)
    return dict(min=low, max=high, mean=mean, rms=rms, pp=high - low, last=values[-1])
