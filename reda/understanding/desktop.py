"""The WebView cannot supply external paths. The host opens selected files only."""
import os
from pathlib import Path

from reda.core import security
from reda.core.jsonio import parse_json


def choose():
    if os.name!='nt':
        raise ValueError('桌面文件选择仅支持 Windows；其他平台请用 python -m reda.understanding')
    import ctypes as c
    from ctypes import wintypes as w

    class OpenFile(c.Structure):
        _fields_=[
            ('size',w.DWORD),('hwnd',w.HWND),('instance',w.HINSTANCE),
            ('filter',w.LPCWSTR),('custom',w.LPWSTR),('custom_len',w.DWORD),
            ('index',w.DWORD),('file',w.LPWSTR),('max_file',w.DWORD),('title_file',w.LPWSTR),
            ('max_title',w.DWORD),('initial',w.LPCWSTR),('title',w.LPCWSTR),
            ('flags',w.DWORD),('offset',w.WORD),('extension',w.WORD),('default',w.LPCWSTR),
            ('data',c.c_void_p),('hook',c.c_void_p),('template',w.LPCWSTR),
            ('reserved',c.c_void_p),('dwReserved',w.DWORD),('flagsEx',w.DWORD)]
    buf=c.create_unicode_buffer(32768)
    patterns='*.eprj3;*.epro;*.epro2;*.kicad_sch;*.kicad_pcb;*.enet.json;*.pdf;*.svg;*.png;*.jpg;*.jpeg;*.csv;*.tsv;*.zip;*.step;*.stp;*.dxf'
    dialog=OpenFile(size=c.sizeof(OpenFile),file=c.cast(buf,w.LPWSTR),max_file=len(buf),
                    title='工程理解 · 选择同版资料（只读，Ctrl 可多选）',
                    filter='工程资料\0'+patterns+'\0全部文件\0*.*\0\0',
                    flags=0x80000|0x1000|0x800|0x200|0x8|0x4)
    api=c.WinDLL('comdlg32')
    if not api.GetOpenFileNameW(c.byref(dialog)):
        if api.CommDlgExtendedError():
            raise ValueError('文件选择失败，请缩小范围')
        return []
    names=buf[:].split('\0\0',1)[0].split('\0')
    if len(names)==1:
        return [Path(names[0])]
    if any(not n or n!=Path(n).name for n in names[1:]):
        raise ValueError('需要同目录普通文件')
    return [Path(names[0])/n for n in names[1:]]


def run(root, artifact):
    options=parse_json(artifact or '{}')
    if (type(options)!=dict or options.keys()-{'mode','ocr','query'}
            or options.get('mode','schematic') not in ('schematic','pcb')
            or type(options.get('ocr',False))!=bool or type(options.get('query',''))!=str
            or len(options.get('query',''))>240):
        raise ValueError('只接受图像模式、本机 OCR 开关和手册检索词')
    from .service import analyze
    with security.session(root,'project'),security.guard(root,'project','analysis','understand',options):
        paths=choose()
        if not paths:
            return dict(cancelled=True)
        if options.get('query'):
            pdf=[p for p in paths if p.suffix.lower()=='.pdf']
            if len(pdf)!=1:
                raise ValueError('手册检索时请只选一份 PDF；解析原理图请清空检索词')
            options['manual']=pdf[0]
            paths.remove(pdf[0])
        security.checkpoint()
        result=analyze(paths,**options)
        # Show the primary once. Keep secondary evidence available for cross-probing.
        for key in result['primary']:
            if key in result['observations']:
                for name in ('parts','pins','tracks','segments'):
                    result['observations'][key].pop(name,None)
        return result
