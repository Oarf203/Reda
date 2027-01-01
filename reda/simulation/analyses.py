"""Analysis commands, controlled measure statements and result parsing."""
import math
import re

from reda.integrations.ngspice import SimulationError, number as _num, require, reject_if

KINDS = ('op', 'dc', 'ac', 'tran', 'noise', 'four')
PROBE = re.compile(r'^[A-Za-z0-9_().+#*\-]+$')
SOURCE = re.compile(r'^[VI][A-Za-z0-9_]*$')
NAME = re.compile(r'^[A-Za-z_][A-Za-z0-9_]*$')
MEASURE_KINDS = ('avg', 'rms', 'max', 'min', 'pp')


def _probe(value, name='probe'):
    if not isinstance(value, str) or not 1 <= len(value) <= 80 or not PROBE.fullmatch(value):
        raise SimulationError(f'{name} 表达式无效')
    return value


def normalize(spec):
    require(isinstance(spec, dict), '需要仿真工况对象')
    kind = spec.get('kind')
    reject_if(kind not in KINDS, '仿真分析类型仅支持 op、dc、ac、tran、noise、four')
    out = dict(kind=kind)
    if kind == 'noise':
        out['out'] = _probe(spec.get('out'),'out')
    if kind in ('noise','dc'):
        source = spec.get('source')
        require(isinstance(source,str) and SOURCE.fullmatch(source),
                'dc 扫描需要电压或电流源名称' if kind=='dc' else 'noise 需要输入源名称')
        out['source'] = source
    if kind in ('ac','noise'):
        points = int(_num(spec.get('points',20),'points',positive=True))
        require(kind!='ac' or points<=1000, 'ac 扫描点数过多')
        out['points'] = points
    if kind in ('dc','ac','noise'):
        start, stop = (_num(spec.get(k),k,positive=kind!='dc') for k in ('start','stop'))
        out.update(start=start,stop=stop)
        if kind=='dc':
            step = _num(spec.get('step'),'step',nonzero=True)
            require(start!=stop, 'dc 扫描起止值不能相同')
            require(abs((stop-start)/step)<=10000, 'dc 扫描点数过多')
            out['step'] = step
        elif kind=='ac':
            require(stop>start, 'ac 终止频率必须大于起始频率')
            out['mode'] = spec.get('mode','dec')
            require(out['mode'] in ('dec','oct','lin'), 'ac 扫描方式无效')
        else:
            require(stop>start and points<=1000, 'noise 频率范围或点数无效')
    elif kind in ('tran','four'):
        step, stop = (_num(spec.get(k),k,positive=True) for k in ('step','stop'))
        require(stop/step<=1_000_000, '瞬态步数过多')
        out.update(step=step,stop=stop)
        if kind=='four':
            out['freq'] = _num(spec.get('freq'),'freq',positive=True)
    probes = spec.get('probes')
    if probes is None:
        probes = []
    if kind=='four':
        require(isinstance(probes,list) and 1<=len(probes)<=4, 'four 需要 1–4 个探针')
    require(isinstance(probes,list) and len(probes)<=8, 'probes 最多 8 个表达式')
    out['probes'] = [_probe(v) for v in probes]
    measures = spec.get('measures')
    if measures is None:
        measures = []
    require(isinstance(measures,list) and len(measures)<=16, 'measures 最多 16 条')
    out['measures'] = [_measure(item) for item in measures]
    out['timeout'] = int(_num(spec.get('timeout',120),'timeout',positive=True))
    require(out['timeout']<=600, '仿真超时最多 600 秒')
    return out


def _measure(item):
    require(isinstance(item,dict),'measure 格式无效')
    name,kind = item.get('name'),item.get('kind')
    require(isinstance(name,str) and NAME.fullmatch(name),'measure 名称无效')
    require(kind in MEASURE_KINDS,'measure 类型无效')
    return dict(name=name,kind=kind,probe=_probe(item.get('probe'),'measure probe'),
                **{k:_num(item[k],k) for k in ('from','to') if k in item})


def commands(spec):
    spec = normalize(spec)
    kind = spec['kind']
    if kind == 'op':
        return ['.op']
    if kind == 'dc':
        return [f".dc {spec['source']} {spec['start']:.12g} {spec['stop']:.12g} {spec['step']:.12g}"]
    if kind == 'ac':
        return [f".ac {spec['mode']} {spec['points']} {spec['start']:.12g} {spec['stop']:.12g}"]
    if kind in ('tran','four'):
        lines = [f".tran {spec['step']:.12g} {spec['stop']:.12g}"]
        if kind=='four':
            lines.append(f".four {spec['freq']:.12g} {' '.join(spec['probes'])}")
        return lines
    return [f".noise {spec['out']} {spec['source']} dec {spec['points']} "
            f"{spec['start']:.12g} {spec['stop']:.12g}"]


def _measure_line(item):
    suffix = ''.join(f' {k.upper()}={item[k]:.12g}' for k in ('from','to') if k in item)
    return f".meas tran {item['name']} {item['kind']} {item['probe']}{suffix}"


def measure_lines(spec):
    return [_measure_line(item) for item in normalize(spec)['measures']]


def apply(body, spec):
    """Append analysis, measure and controlled wrdata commands to a validated netlist."""
    spec = normalize(spec)
    lines = [line for line in body.splitlines() if line.strip()]
    while lines and lines[-1].strip().lower() == '.end':
        lines.pop()
    lines.extend(commands(spec))
    lines.extend(map(_measure_line,spec['measures']))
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
    width = min(map(len,rows),default=0)
    return dict(columns=width,rows=len(rows),summary=[_summary(column) for column in zip(*rows)],
                sample=[row[:width] for row in rows[:200]])


def _summary(values):
    if not values:
        return {}
    mean = sum(values) / len(values)
    rms = math.sqrt(sum(v * v for v in values) / len(values))
    low, high = min(values), max(values)
    return dict(min=low, max=high, mean=mean, rms=rms, pp=high - low, last=values[-1])
