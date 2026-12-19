"""Build dist/Reda.exe on Windows with Rust, Python and .NET Framework 4.5+."""
import argparse
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from urllib.request import urlretrieve
from zipfile import ZipFile, ZIP_DEFLATED

ROOT = Path(__file__).resolve().parents[1]
URL = 'https://www.python.org/ftp/python/3.13.9/python-3.13.9-embed-amd64.zip'
SHA = '91d828c2da3a029b41699e918674a0cb379c02cf20dab9c501306885f837402a'


def build(out):
    home = Path(os.environ.get('CARGO_HOME') or Path.home()/'.cargo')
    cargo = shutil.which('cargo') or home/'bin/cargo.exe'
    # Remap paths in Rust diagnostics, including dependency sources under Cargo home.
    build_env = dict(os.environ, REDA_PORTABLE_BUILD='1')
    flags = build_env.get('CARGO_ENCODED_RUSTFLAGS')
    flags = flags.split('\x1f') if flags else build_env.get('RUSTFLAGS', '').split()
    flags.extend(f'--remap-path-prefix={path}={label}' for path, label in (
        (Path.home(), '/build/home'), (ROOT, '/build/reda')))
    if not home.is_relative_to(Path.home()):
        flags.append(f'--remap-path-prefix={home}=/build/cargo')
    build_env['CARGO_ENCODED_RUSTFLAGS'] = '\x1f'.join(flags)
    subprocess.run([cargo,'build','--locked','--release','--manifest-path','shell/Cargo.toml'],
                   cwd=ROOT, env=build_env, check=True)
    shell = (ROOT/'shell/target/release/reda-shell.exe').read_bytes().lower()
    for path in (Path.home(), home, ROOT):
        for prefix in {str(path), path.as_posix()}:
            if any(prefix.encode(enc).lower() in shell for enc in ('utf-8', 'utf-16le')):
                raise ValueError('Local build path in portable shell')
    runtime = Path(tempfile.gettempdir())/'reda-python-3.13.9-embed-amd64.zip'
    if not runtime.exists():
        urlretrieve(URL,runtime)
    if hashlib.sha256(runtime.read_bytes()).hexdigest() != SHA:
        raise ValueError('Embedded Python checksum mismatch')
    out = out.resolve()
    out.parent.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        # The build host may run a different Python ABI from the embedded interpreter.
        deps = Path(tmp)/'deps'
        subprocess.run([
            sys.executable, '-m', 'pip', 'install', '--disable-pip-version-check',
            '--target', str(deps), '--no-compile', '--only-binary=:all:',
            '--platform', 'win_amd64', '--implementation', 'cp', '--python-version', '3.13',
            '--abi', 'cp313', '--abi', 'abi3', '--abi', 'none',
            '-r', 'requirements-pcb.txt', '-r', 'requirements-datasheet.txt',
        ], cwd=ROOT, check=True)
        payload=Path(tmp)/'payload.zip'
        with ZipFile(payload,'w',compression=ZIP_DEFLATED) as archive, ZipFile(runtime) as distribution:
            for member in distribution.namelist():
                data = distribution.read(member)
                if member.endswith('._pth'):
                    data += b'\n..\n'
                archive.writestr('runtime/'+member,data)
            for file in sorted(deps.rglob('*')):
                relative = file.relative_to(deps)
                # Console wrappers point to the build host. Keep native DLLs and licenses.
                if file.is_file() and relative.parts[0].lower() not in ('scripts', 'bin'):
                    archive.write(file, Path('runtime')/relative)
            for folder,pattern in [('reda','*.py'),('reda','*.js'),('steps','*.json'),
                                   ('reda/skill_engine/hardware','*.md'),('reda/skill_engine/hardware','*.calc')]:
                for file in sorted((ROOT/folder).rglob(pattern)):
                    archive.write(file,file.relative_to(ROOT))
            archive.write(ROOT/'reda/checks/ocr.ps1', 'reda/checks/ocr.ps1')
            for sample in ('pins.enet.json','intent.json','pcb-drc-pass.json','pcb-drc-fail.json','r3.topology.json'):
                relative = Path('examples/breath555') / sample
                archive.write(ROOT/relative, relative)
            for sample in ('demo.json','measurements.template.json'):
                relative = Path('examples/inverter48') / sample
                archive.write(ROOT/relative, relative)
            archive.write(ROOT/'examples/schematic-v1.esch2','examples/schematic-v1.esch2')
            archive.write(ROOT/'LICENSE','LICENSE')
            archive.write(ROOT/'shell/target/release/reda-shell.exe','reda-shell.exe')
        compiler=Path(os.environ['WINDIR'])/'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
        subprocess.run([str(compiler),'/nologo','/target:winexe','/platform:x64','/optimize+',
                        '/reference:System.IO.Compression.dll','/reference:System.IO.Compression.FileSystem.dll',
                        '/reference:System.Windows.Forms.dll',f'/win32icon:{ROOT}/shell/icons/icon.ico',
                        f'/resource:{payload},payload.zip',f'/out:{out}',str(ROOT/'scripts/PortableLauncher.cs')],check=True)
    print(out, out.stat().st_size, hashlib.sha256(out.read_bytes()).hexdigest())


if __name__=='__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', type=Path, default=ROOT/'dist/Reda.exe')
    build(parser.parse_args().output)
