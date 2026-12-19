"""M-07. Re-play an internally generated bridge voltage in an independent LC solver."""
from pathlib import Path
import math
import re
import subprocess
import tempfile

from reda.core import security
from reda.core.digest import sha
from .control import run_point


def deck(s,point):
    period = 1/s['output_hz']
    edge = min(1e-9,0.1/(s['ticks']*s['switch_hz']))
    r = s['output_v']**2/s['output_w']
    lines = ['Reda inverter output filter', 'Vbridge sw 0 PWL(0 0']
    prev = 0
    for cycle in range(2):
        for t,u in point['drive']:
            if prev!=u:
                time = t+period*cycle
                lines.append(f'+ {time-edge:.15g} {prev:.15g} {time:.15g} {u:.15g}')
                prev = u
    lines.extend(['+ )', f"Rpath sw before {s['series_ohm']:.15g}",
                  f"Lfilter before out {s['l_uh']*1e-6:.15g}", f"Cfilter out 0 {s['c_uf']*1e-6:.15g}",
                  f'Rload out 0 {r:.15g}', '.options method=gear reltol=0.0001',
                  f".tran {1/s['switch_hz']/30:.15g} {2*period:.15g}",
                  f'.meas tran reda_rms RMS v(out) FROM={period:.15g} TO={2*period:.15g}', '.end',''])
    return '\n'.join(lines).encode('ascii')


def crosscheck(s):
    try:
        from reda.integrations.ngspice import locate, run
        exe = locate()
    except (ImportError,ValueError,OSError):
        return dict(status='UNVERIFIED',reason='未安装 ngspice 或 Reda 仿真适配器')
    point = run_point(s,max(s['bus_v']),1,capture=True)
    data = deck(s,point)
    security.checkpoint()
    with tempfile.TemporaryDirectory(prefix='reda-inverter-') as temp:
        path = Path(temp)
        (path/'filter.cir').write_bytes(data)
        try:
            job = run(exe, path)
            log = (path/'run.log').read_text('ascii','replace')
        except (OSError,subprocess.TimeoutExpired):
            return dict(status='UNVERIFIED',reason='ngspice 运行失败或超时')
    security.checkpoint()
    match = re.search(r'(?im)^reda_rms\s*=\s*([0-9.eE+-]+)',log)
    if job.returncode or not match or re.search('aborted|timestep too small',log,re.I):
        return dict(status='UNVERIFIED',reason='ngspice 未返回完整有效值')
    rms = float(match[1])
    if not math.isfinite(rms) or rms<=0 or not point['settled']:
        return dict(status='UNVERIFIED',reason='无有效稳态结果')
    delta = 100*abs(rms-point['rms_v'])/s['output_v']
    return dict(status='PASS' if delta<=0.05 else 'FAIL',sha256=sha(data),rms_v=rms,
                delta_pct=delta,python_rms_v=point['rms_v'],tolerance_pct=0.05,
                scope='最高母线额定负载，重放末周期桥压，仅交叉检查 LC 输出有效值')
