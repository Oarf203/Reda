"""ngspice backend for the 555 astable timer, run on fixed templates in a temporary directory.

A measured period is evidence about one model at one operating point. It is neither a
board acceptance result nor a replacement for first-article testing.
"""
import hashlib
import math
from reda.integrations.ngspice import DEFAULT, SimulationError, locate, run as run_spice
import re
import subprocess
import tempfile
from pathlib import Path

SUBCKT = 'THRES CONT TRIG RESET OUT DISC VCC GND'
FORBIDDEN = re.compile(r'^\s*(\.(control|endc|include|inc|lib|osdi|codemodel|csparam|sources|system)\b|'
                       r'(shell|system|source|write|wrdata|exec|set|rusage)\b)', re.I | re.M)
LIMIT = dict(resistance=(1e2, 1e8), capacitance=(1e-12, 1e-3), vcc=(1.0, 18.0), models=2_000_000)


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _number(name, value, bounds):
    if type(value) not in (int, float) or not math.isfinite(value) or not bounds[0] <= value <= bounds[1]:
        raise SimulationError(f'{name} 必须是 {bounds[0]:g} 到 {bounds[1]:g} 之间的有限数')
    return float(value)


def read_model(path, name='TLC555'):
    """Return model bytes only when it is a single plain SPICE library with the expected subcircuit."""
    path = Path(path).resolve(strict=True)
    data = path.read_bytes()
    if not 0 < len(data) <= LIMIT['models']:
        raise SimulationError('模型文件为空或过大')
    text = data.decode('utf-8', 'replace')
    if FORBIDDEN.search(text):
        raise SimulationError('模型含脚本、外部引用或系统指令，拒绝使用')
    head = re.search(rf'^\.subckt\s+{re.escape(name)}\s+([^\r\n]*)', text, re.I | re.M)
    if not head or head.group(1).split('PARAMS')[0].split() != SUBCKT.split():
        raise SimulationError(f'模型缺少 {name} 子电路，或引脚顺序与模板不一致')
    return path, data


def netlist(ra, rb, c, vcc, ideal):
    return '\n'.join((
        'reda 555 astable', '.param vt=0.025852', '.include model.lib',
        f'Vcc vcc 0 {vcc!r}', f'RA vcc dis {ra!r}', f'RB dis thr {rb!r}', f'C1 thr 0 {c!r}',
        'Cc cont 0 10n', 'XU thr cont thr vcc out dis vcc 0 TLC555', 'RL out 0 10k',
        '.ic v(thr)=0', '.options gmin=1e-9 rshunt=1e9 reltol=1e-3 itl4=200',
        f'.tran {ideal / 500!r} {ideal * 14!r}', '.control', 'run', 'wrdata wave.txt v(out)', '.endc', '.end', ''))


def _periods(rows, level):
    edges = [rows[i][0] for i in range(1, len(rows)) if rows[i - 1][1] < level <= rows[i][1]]
    return [b - a for a, b in zip(edges, edges[1:])]


def timer(model, ra, rb, c, vcc, *, ngspice=None, timeout=120, name='TLC555'):
    """Simulate a 555 astable and measure the period from steady-state rising edges."""
    ra = _number('RA', ra, LIMIT['resistance'])
    rb = _number('RB', rb, LIMIT['resistance'])
    c = _number('C', c, LIMIT['capacitance'])
    vcc = _number('VCC', vcc, LIMIT['vcc'])
    exe = locate(ngspice)
    path, data = read_model(model, name)
    ideal = math.log(2) * (ra + 2 * rb) * c
    text = netlist(ra, rb, c, vcc, ideal)
    with tempfile.TemporaryDirectory(prefix='reda-sim-') as work:
        work = Path(work)
        (work / 'model.lib').write_bytes(data)
        (work / 'circuit.cir').write_text(text, encoding='utf-8', newline='\n')
        (work / '.spiceinit').write_text('set ngbehavior=ps\n', encoding='ascii')
        try:
            run = run_spice(exe, work, timer=True, timeout=timeout)
        except subprocess.TimeoutExpired:
            return _result('UNVERIFIED', '仿真超时', path, data, text, ideal)
        wave = work / 'wave.txt'
        log = (work / 'run.log').read_text('utf-8', 'replace') if (work / 'run.log').exists() else ''
        if run.returncode or not wave.is_file():
            reason = next((x.strip() for x in log.splitlines() if re.search('error|too small|abort', x, re.I)), '仿真未产生波形')
            return _result('UNVERIFIED', reason[:200], path, data, text, ideal)
        rows = [tuple(map(float, x.split()[:2])) for x in wave.read_text().splitlines() if x.strip()]
    periods = _periods(rows, vcc / 2)[2:]
    if len(periods) < 4:
        return _result('UNVERIFIED', '稳态周期不足 4 个', path, data, text, ideal)
    mean = sum(periods) / len(periods)
    if max(abs(p - mean) for p in periods) > 0.02 * mean:
        return _result('UNVERIFIED', '各周期差异超过 2%，未达稳态', path, data, text, ideal)
    out = [v for t, v in rows if t > 3 * ideal]
    return _result('MEASURED', None, path, data, text, ideal, period_s=mean, periods=len(periods),
                   swing_v=[min(out), max(out)], deviation=(mean - ideal) / ideal)


def _result(status, reason, path, data, text, ideal, **measured):
    return dict(status=status, reason=reason, model=dict(name=path.name, sha256=_sha(data)),
                netlist_sha256=_sha(text.encode('utf-8')), ideal_s=ideal, **measured,
                note='单个模型在固定网络下的结果，不代表整板验收，也不替代实物首件测试')


def sweep(model, ra, rb, c, vcc, tolerance, *, ngspice=None, timeout=120, name='TLC555'):
    """Nominal run plus the two extreme tolerance corners.

    The period grows with RA, RB and C, so the shortest and longest periods sit at the all-low and
    all-high corners. That monotonic assumption is recorded in the result; other effects such as
    temperature, leakage and supply spread are not covered.
    """
    if not isinstance(tolerance, dict) or set(tolerance) - {'r', 'c'}:
        raise SimulationError('容差只接受 r 和 c')
    r, k = (tolerance.get(x, 0) for x in ('r', 'c'))
    for label, value, top in (('r', r, 0.5), ('c', k, 0.9)):
        if type(value) not in (int, float) or not math.isfinite(value) or not 0 <= value <= top:
            raise SimulationError(f'容差 {label} 必须在 0 到 {top} 之间')
    kw = dict(ngspice=ngspice, timeout=timeout, name=name)
    nominal = timer(model, ra, rb, c, vcc, **kw)
    out = dict(status=nominal['status'], reason=nominal['reason'], nominal=nominal, tolerance=dict(r=r, c=k),
               corners=None, range_s=None,
               assumption='周期随 RA、RB、C 单调增加；未覆盖温度、漏电和电源波动')
    if nominal['status'] != 'MEASURED' or not (r or k):
        return out
    try:
        low = timer(model, ra * (1 - r), rb * (1 - r), c * (1 - k), vcc, **kw)
        high = timer(model, ra * (1 + r), rb * (1 + r), c * (1 + k), vcc, **kw)
    except SimulationError as exc:
        return dict(out, status='UNVERIFIED', reason=str(exc))
    out['corners'] = dict(low=low, high=high)
    bad = [x for x in (low, high) if x['status'] != 'MEASURED']
    if bad:
        return dict(out, status='UNVERIFIED', reason='容差极端角未得到稳态周期：' + str(bad[0]['reason']))
    out['range_s'] = [low['period_s'], high['period_s']]
    return out
