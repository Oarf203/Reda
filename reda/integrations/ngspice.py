"""Fixed simulation jobs and local binary discovery."""
import os
from pathlib import Path
import subprocess


DEFAULT = r'D:\ngspice\Spice64\bin\ngspice_con.exe'


class SimulationError(ValueError):
    pass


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
