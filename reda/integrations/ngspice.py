"""Fixed simulation jobs and local binary discovery."""
import math
import os
from pathlib import Path
import subprocess
from functools import partial
from reda.core.arguments import reject_if as _reject_if


DEFAULT = r'D:\ngspice\Spice64\bin\ngspice_con.exe'


class SimulationError(ValueError):
    pass


reject_if = partial(_reject_if, error=SimulationError)


def require(condition, message):
    if not condition:
        raise SimulationError(message)


def number(value, name, *, positive=False, nonzero=False):
    require(not isinstance(value,bool) and isinstance(value,(int,float)) and math.isfinite(value),
            f'{name} 必须是有限数')
    require(not positive or value>0, f'{name} 必须大于 0')
    require(not nonzero or value!=0, f'{name} 不能为 0')
    return float(value)


def locate(path=None):
    path = Path(path or os.environ.get('REDA_NGSPICE') or DEFAULT)
    if not path.is_file():
        raise SimulationError('未找到 ngspice 可执行文件')
    return path.resolve(strict=True)


def run(executable, folder, *, timer=False, timeout=30):
    # Only the 555 template needs the Reda-generated PSpice compatibility file.
    deck = ['circuit.cir'] if timer else ['filter.cir']
    options = [] if timer else ['-n']
    return subprocess.run([str(executable), *options, '-b', *deck, '-o', 'run.log'],
                          cwd=folder, timeout=timeout, capture_output=True, stdin=subprocess.DEVNULL)
