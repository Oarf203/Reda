"""Build dist/Reda.exe on Windows with Rust, Python and .NET Framework 4.5+."""
import argparse
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
from urllib.request import urlretrieve
from zipfile import ZipFile, ZIP_DEFLATED

ROOT = Path(__file__).resolve().parents[1]
URL = 'https://www.python.org/ftp/python/3.13.9/python-3.13.9-embed-amd64.zip'
SHA = '91d828c2da3a029b41699e918674a0cb379c02cf20dab9c501306885f837402a'


def build(out):
    home = Path(os.environ.get('CARGO_HOME') or Path.home()/'.cargo')
    cargo = shutil.which('cargo') or home/'bin/cargo.exe'
    subprocess.run([cargo,'build','--locked','--release','--manifest-path','shell/Cargo.toml'],cwd=ROOT,check=True)
    runtime = Path(tempfile.gettempdir())/'reda-python-3.13.9-embed-amd64.zip'
    if not runtime.exists():
        urlretrieve(URL,runtime)
    if hashlib.sha256(runtime.read_bytes()).hexdigest() != SHA:
        raise ValueError('Embedded Python checksum mismatch')
    out = out.resolve()
    out.parent.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        payload=Path(tmp)/'payload.zip'
        with ZipFile(payload,'w',compression=ZIP_DEFLATED) as archive, ZipFile(runtime) as distribution:
            for member in distribution.namelist():
                data = distribution.read(member)
                if member.endswith('._pth'):
                    data += b'\n..\n'
                archive.writestr('runtime/'+member,data)
            for folder,pattern in [('reda','*.py'),('reda','*.js'),('steps','*.json'),
                                   ('reda/skill_engine/hardware','*.md'),('reda/skill_engine/hardware','*.calc')]:
                for file in sorted((ROOT/folder).rglob(pattern)):
                    archive.write(file,file.relative_to(ROOT))
            for sample in ('pins.enet.json','intent.json','pcb-drc-pass.json','pcb-drc-fail.json'):
                relative = Path('examples/breath555') / sample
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
