"""Policy for reading ordinary, non-private project text."""
import os
from pathlib import Path, PureWindowsPath
import re


EXT = {'.txt','.md','.csv','.json','.xml','.c','.cpp','.h','.py','.cir','.sp','.sch',
       '.kicad_sch','.kicad_pcb','.esch2','.epcb2','.yaml','.toml','.v','.sv','.log'}
PRIVATE = re.compile(r'password|passwd|secret|credential|token|provider|api[-_]?key|private|^id_rsa',re.I)


def reserved(name):
    return os.path.isreserved(name) if hasattr(os.path,'isreserved') else PureWindowsPath(name).is_reserved()


def local_drive(path):
    if os.name != 'nt':
        return True
    from ctypes import windll
    return not path.drive.startswith('\\\\') and windll.kernel32.GetDriveTypeW(path.anchor) in (2,3,5,6)


def relative(path):
    parts = path.replace('\\','/').split('/')
    if len(path)>240 or len(parts)>16 or any(
            not re.fullmatch(r'[\w()+-][\w .()+-]*',p) or p.endswith(('.', ' '))
            or reserved(p)
            or PRIVATE.search(p) for p in parts):
        raise ValueError('需要相对路径，禁止隐私或特殊文件')
    if Path(path).suffix.lower() not in EXT:
        raise ValueError('不支持该文件类型')
    return '/'.join(parts)


def linked(path):
    return path.is_symlink() or bool(getattr(path.lstat(),'st_file_attributes',0) & 0x400)


_INTERNAL = {'.pipeline','.git','.local','.reda','native-attempts'}


def internal_engineering_name(name):
    return name.casefold() in _INTERNAL


def engineering_files(project,suffixes=('.eprj3','.epcb2')):
    """The same visible tree for desktop, diagnostics, and read-only PCB indexes."""
    def ordinary(path):
        try:
            return not linked(path)
        except OSError:
            return False

    files = []
    for root,folders,names in os.walk(project):
        directory = Path(root)
        folders[:] = [f for f in folders if not internal_engineering_name(f) and ordinary(directory/f)]
        files.extend(directory/f for f in names if f.casefold().endswith(suffixes)
                     and ordinary(directory/f) and (directory/f).is_file())
    return sorted(files)
