"""Build dist/Reda.exe on Windows with Rust, Python and .NET Framework 4.5+."""
import hashlib
import os
from pathlib import Path
import subprocess
import tempfile
from urllib.request import urlretrieve
from zipfile import ZipFile, ZIP_DEFLATED

ROOT = Path(__file__).resolve().parents[1]
URL = 'https://www.python.org/ftp/python/3.13.9/python-3.13.9-embed-amd64.zip'
SHA = '91d828c2da3a029b41699e918674a0cb379c02cf20dab9c501306885f837402a'


def build():
    subprocess.run(['cargo','build','--locked','--release','--manifest-path','shell/Cargo.toml'],cwd=ROOT,check=True)
    runtime = Path(tempfile.gettempdir())/'reda-python-3.13.9-embed-amd64.zip'
    if not runtime.exists():
        urlretrieve(URL,runtime)
    if hashlib.sha256(runtime.read_bytes()).hexdigest() != SHA:
        raise ValueError('Embedded Python checksum mismatch')
    out = ROOT/'dist/Reda.exe'
    out.parent.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        payload=Path(tmp)/'payload.zip'
        with ZipFile(payload,'w',compression=ZIP_DEFLATED) as archive, ZipFile(runtime) as distribution:
            for member in distribution.namelist():
                data = distribution.read(member)
                if member.endswith('._pth'):
                    data += b'\n..\n'
                archive.writestr('runtime/'+member,data)
            for folder,pattern in [('reda','*.py'),('reda','*.js'),('steps','*.json')]:
                for file in sorted((ROOT/folder).rglob(pattern)):
                    archive.write(file,file.relative_to(ROOT))
            archive.write(ROOT/'LICENSE','LICENSE')
            archive.write(ROOT/'shell/target/release/reda-shell.exe','reda-shell.exe')
        compiler=Path(os.environ['WINDIR'])/'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
        subprocess.run([str(compiler),'/nologo','/target:winexe','/platform:x64','/optimize+',
                        '/reference:System.IO.Compression.dll','/reference:System.IO.Compression.FileSystem.dll',
                        '/reference:System.Windows.Forms.dll',f'/win32icon:{ROOT}/shell/icons/icon.ico',
                        f'/resource:{payload},payload.zip',f'/out:{out}',str(ROOT/'scripts/PortableLauncher.cs')],check=True)
    print(out, out.stat().st_size)


if __name__=='__main__':
    build()
