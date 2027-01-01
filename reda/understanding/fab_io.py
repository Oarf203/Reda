"""制造输入只读边界。对原文件、归档目录、实际展开量和表格分别设限，不解包到磁盘。"""
import io
import os
import stat
import struct
import zipfile
import zlib
from pathlib import Path

from reda.core.arguments import reject_if
from reda.core.paths import linked, reserved

MB = 1024 * 1024
MAX_FILE = 16 * MB
MAX_TOTAL = 48 * MB
MAX_ROWS = 20000
MAX_COLS = 96


def read_file(path, limit=MAX_FILE):
    reject_if(type(limit) is not int or limit < 0 or limit > 128 * MB, '文件读取上限无效')
    reject_if(not isinstance(path, Path) or len(str(path)) > 1024 or path.drive.startswith('\\\\'), '需要本地普通文件路径')
    reject_if(any(p == '..' or ':' in p or p.endswith((' ', '.')) or
              reserved(p)
              for p in path.parts[bool(path.anchor):]), '文件路径不安全')
    for item in [*reversed(path.parents), path]:
        reject_if(linked(item), '拒绝链接或重解析点')
    info = path.stat()
    reject_if(not stat.S_ISREG(info.st_mode) or info.st_size > limit, '不是普通文件或超出读取上限')
    return stable_bytes(path,info,ValueError,'打开时文件变化','读取期间文件变化')


def stable_bytes(path, info, error, before, during):
    """Read at most one byte past the checked size, preserving caller-specific diagnostics."""
    with path.open('rb') as stream:
        if not os.path.samestat(info,os.fstat(stream.fileno())):
            raise error(before)
        data = stream.read(info.st_size+1)
    after = path.stat()
    if len(data)!=info.st_size or after.st_mtime_ns!=info.st_mtime_ns or not os.path.samestat(info,after):
        raise error(during)
    return data


def archive(data, limit=32 * MB):
    """仅支持小型单卷 ZIP。构造 ZipFile 之前先限制中央目录，避免海量空成员。"""
    pos = data.rfind(b'PK\x05\x06', max(0, len(data) - 65557))
    reject_if(pos < 0 or pos + 22 > len(data), 'ZIP 尾部缺失')
    disk, start, count, total, size, offset, comment = struct.unpack_from('<4H2IH', data, pos + 4)
    reject_if(disk or start or count != total or not 0 < total <= 256 or size > 65536
              or offset + size != pos or pos + 22 + comment != len(data)
              or data[pos-20:pos-16] == b'PK\x06\x07', 'ZIP 目录超限或格式不支持')
    seen = set()
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            reject_if(len(z.infolist()) != total, 'ZIP 目录数量不一致')
            for info in z.infolist():
                name = info.orig_filename
                pieces = name.removesuffix('/').split('/')
                mode = stat.S_IFMT(info.external_attr >> 16)
                if (name != info.filename or len(name) > 256 or '\\' in name or ':' in name
                        or any(not p or p.endswith(('.', ' ')) for p in pieces)
                        or any(ord(ch) < 32 for ch in name)
                        or mode not in (0, stat.S_IFREG, stat.S_IFDIR)
                        or name.casefold() in seen or info.flag_bits & 1
                        or info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)):
                    raise ValueError('ZIP 成员不安全、重名或压缩方式不支持')
                seen.add(name.casefold())
                limit -= info.file_size
                reject_if(limit < 0 or info.file_size > MAX_FILE
                          or info.file_size > max(65536, info.compress_size * 250), 'ZIP 展开大小或压缩比超限')
                if info.is_dir():
                    reject_if(info.file_size, 'ZIP 目录带数据')
                    continue
                with z.open(info) as stream:
                    raw = stream.read(info.file_size + 1)
                reject_if(len(raw) != info.file_size, 'ZIP 成员长度错误')
                yield name, raw
    except (zipfile.BadZipFile, EOFError, RuntimeError, zlib.error, struct.error, UnicodeError) as exc:
        raise ValueError('ZIP 目录、压缩流或校验码错误') from exc


def decode(data):
    reject_if(not data or len(data) > 6 * MB, '空文件或表格大小超限')
    if data.startswith((b'\xff\xfe', b'\xfe\xff')):
        encoding = 'utf-16'
    elif data.startswith(b'\xef\xbb\xbf'):
        encoding = 'utf-8-sig'
    elif b'\0' in data[:256]:
        sample = data[:256]
        encoding = 'utf-16-le' if sample[1::2].count(0) > sample[::2].count(0) else 'utf-16-be'
    else:
        try:
            return 'utf-8', data.decode('utf-8')
        except UnicodeDecodeError:
            encoding = 'gb18030'
    result = data.decode(encoding)
    reject_if('\0' in result, '文本含 NUL')
    return encoding, result
