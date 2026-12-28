"""Re-run the two small-signal checks and compare with independent transfer functions."""
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parent


def sweep(program, name, destination):
    proc = subprocess.run([program, '-b', str(ROOT/(name+'.cir'))], cwd=destination,
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=30)
    path = destination/(name+'.dat')
    if proc.returncode or not path.is_file():
        raise RuntimeError(proc.stdout.decode('utf8', 'replace')[-1200:])
    return [list(map(float, row.split())) for row in path.read_text().splitlines()[1:]]


def db(v):
    return 20*math.log10(abs(v))


def audio(f, load=10_000, c=4.7e-6):
    w = math.tau*f
    z = 1/(1/load + 1j*w*2.2e-9)
    r = 1/(1/load + 1/100_000)
    return (db(z/(470+z)), db(r/(r+1.5+1/(1j*w*c))))


def resonance(l_nh, c_pf):
    return 1e-6/(math.tau*math.sqrt(l_nh*1e-9*c_pf*1e-12))


def main():
    program = os.environ.get('REDA_NGSPICE') or shutil.which('ngspice_con') or shutil.which('ngspice')
    if not program:
        raise RuntimeError('Set REDA_NGSPICE or put ngspice on PATH')
    version = subprocess.check_output([program,'-v'],timeout=10).decode('utf8','replace')
    with TemporaryDirectory() as tmp:
        a = sweep(program, 'lineout', Path(tmp))
        rf = sweep(program, 'antenna', Path(tmp))
    if len(a) != 601 or len(rf) != 10001:
        raise ValueError('Incomplete AC sweep')
    err = max(abs(m-n) for f, *measured in a for m, n in zip(measured, audio(f), strict=True))
    peak, _ = max(rf, key=lambda row:row[1])
    if not math.isfinite(err) or err > 1e-5 or abs(peak/1e6 - resonance(100,26.9)) > .01:
        raise ValueError('Numerical / analytic disagreement')
    for f, dac, fm in a:
        if not all(math.isfinite(v) for v in (f,dac,fm)):
            raise ValueError('Invalid AC results')
    if any(not all(math.isfinite(v) for v in row) for row in rf):
        raise ValueError('Invalid antenna branch results')
    result = dict(scope='Ideal-source small-signal sensitivity only. No system or receiver model.',
                  program=next(s.strip('* ') for s in version.splitlines() if 'ngspice-' in s),
                  inputs={p.name:sha256(p.read_bytes()).hexdigest() for p in sorted(ROOT.glob('*.cir'))},
                  lineout=dict(ac_points=len(a),load_ohm=10000,peak_error_db=round(err,10),
                               analytic_db={str(f):dict(dac=round(audio(f)[0],5),fm=round(audio(f)[1],5),
                                                        fm_half_cap=round(audio(f,c=2.35e-6)[1],5))
                                            for f in [20,1000,20000]},
                               dac_pole_hz=round((1/470+1/10000)/(math.tau*2.2e-9),1),
                               fm_pole_hz=round(1/(math.tau*(1.5+100000/11)*4.7e-6),3)),
                  antenna=dict(ac_points=len(rf),unloaded_peak_mhz=peak/1e6,
                               ideal_lc_mhz_by_extra_pf={str(c):round(resonance(100,24+c),3)
                                                         for c in [0,2.9,3.5,5.5,8]}),
                  bench='unmeasured',production='blocked')
    print(json.dumps(result,ensure_ascii=False,indent=2))


if __name__ == '__main__':
    main()
