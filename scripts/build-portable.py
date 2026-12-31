"""Build dist/Reda.exe on Windows with Rust, Python and .NET Framework 4.5+."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
from urllib.request import urlretrieve
from zipfile import ZipFile, ZIP_DEFLATED

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.release_version import checked_version
from reda.engine.schematic_eval import R3_OFFLINE, SAMPLE

URL = 'https://www.python.org/ftp/python/3.13.9/python-3.13.9-embed-amd64.zip'
SHA = '91d828c2da3a029b41699e918674a0cb379c02cf20dab9c501306885f837402a'


def add_archify(archive, node_dir=None):
    """Ship the pinned local runtime, never its tests, workspace caches or a venv."""
    base = ROOT/'third_party/archify'
    manifest = json.loads((base/'UPSTREAM.json').read_text(encoding='utf8'))
    for name, record in manifest['files'].items():
        if not name.startswith('archify/') or name.startswith('archify/examples/'):
            continue
        file = base/name
        if file.resolve() != file or not file.is_relative_to(base/'archify'):
            raise ValueError('Invalid Archify runtime path: ' + name)
        data = file.read_bytes()
        if hashlib.sha256(data).hexdigest() != record['sha256']:
            raise ValueError('Archify runtime checksum mismatch: ' + name)
        archive.writestr(file.relative_to(ROOT).as_posix(), data)
    for name in ('index.mjs','cli.mjs','analysis.mjs','package.json','UPSTREAM.json','README.md'):
        archive.write(base/name, (base/name).relative_to(ROOT))
    bridge = Path('reda/integrations/archify.mjs')
    archive.write(ROOT/bridge, bridge)
    if node_dir:
        # Opt-in only: use the supplied Windows distribution, not an arbitrary PATH binary.
        for name in ('node.exe', 'LICENSE'):
            archive.write(node_dir/name, 'runtime/node/'+name)


def add_samples(archive, root=ROOT):
    """Bundle only the diagnostic inputs, even when the checkout holds live projects."""
    groups = (
        (R3_OFFLINE, ('pins.enet.json', 'intent.json', 'pcb-drc-pass.json',
                      'pcb-drc-fail.json', 'r3.topology.json')),
        ('examples/inverter48', ('demo.json', 'measurements.template.json')),
        ('examples', (SAMPLE,)),
    )
    for folder, names in groups:
        for name in names:
            relative = Path(folder) / name
            path = root / relative
            if path.resolve() != path:
                raise ValueError('Redirected diagnostic input: ' + str(relative))
            archive.write(path, relative)


def launcher_version(label=None):
    version = checked_version(ROOT)
    if label is not None and not re.fullmatch(r'[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*',label):
        raise ValueError('Invalid build label')
    product = version + ('+' + label if label else '')
    return ('using System.Reflection;\n'
            f'[assembly: AssemblyVersion("{version}.0")]\n'
            f'[assembly: AssemblyFileVersion("{version}.0")]\n'
            f'[assembly: AssemblyInformationalVersion("{product}")]\n')


def build_portable_shell():
    # The portable shell expects a sibling engine. Keep the runnable source build intact.
    target = ROOT/'shell/target/portable'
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
    subprocess.run([cargo,'build','--locked','--release','--target-dir',str(target),
                    '--manifest-path','shell/Cargo.toml'],
                   cwd=ROOT, env=build_env, check=True)
    executable = target/'release/reda-shell.exe'
    shell = executable.read_bytes().lower()
    for path in (Path.home(), home, ROOT):
        for prefix in {str(path), path.as_posix()}:
            if any(prefix.encode(enc).lower() in shell for enc in ('utf-8', 'utf-16le')):
                raise ValueError('Local build path in portable shell')
    return executable


def build(out, node_dir=None, label=None):
    attributes = launcher_version(label)
    executable = build_portable_shell()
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
            add_archify(archive, node_dir)
            add_samples(archive)
            archive.write(ROOT/'LICENSE','LICENSE')
            archive.write(executable,'reda-shell.exe')
        version_file = Path(tmp)/'Version.cs'
        version_file.write_text(attributes, encoding='ascii')
        compiler=Path(os.environ['WINDIR'])/'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
        subprocess.run([str(compiler),'/nologo','/target:winexe','/platform:x64','/optimize+',
                        '/reference:System.IO.Compression.dll','/reference:System.IO.Compression.FileSystem.dll',
                        '/reference:System.Windows.Forms.dll',f'/win32icon:{ROOT}/shell/icons/icon.ico',
                        f'/resource:{payload},payload.zip',f'/out:{out}',str(ROOT/'scripts/PortableLauncher.cs'),
                        str(version_file)],check=True)
    print(out, out.stat().st_size, hashlib.sha256(out.read_bytes()).hexdigest())


if __name__=='__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', type=Path, default=ROOT/'dist/Reda.exe')
    parser.add_argument('--node-dir', type=Path, help='optional extracted Windows Node.js directory with node.exe and LICENSE')
    parser.add_argument('--build-label', help='optional local build metadata, e.g. test.17. Use release_version.py --set for milestones')
    args = parser.parse_args()
    build(args.output, args.node_dir, args.build_label)
