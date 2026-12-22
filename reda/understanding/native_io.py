"""限定读取本地普通文件及 ZIP 中的指定数据流。绝不按清单中的路径打开文件。"""
import io
import os
from pathlib import Path, PureWindowsPath
import stat
import struct
import unicodedata
import zipfile
import zlib

from .native_common import require

FILE_LIMIT = 24 * 1024**2
TOTAL_LIMIT = 48 * 1024**2
ENTRY_LIMIT = 2048
RATIO_LIMIT = 160
FOLDER_DOCS = ('.epcb2', '.esch2', '.ecfg')
ARCHIVE_DOCS = FOLDER_DOCS + ('.eprj3', '.epru', '.epcb', '.esch', '.efoo')


def _stat(path):
    info = path.lstat()
    require(not stat.S_ISLNK(info.st_mode) and not getattr(info, 'st_file_attributes', 0)
            & stat.FILE_ATTRIBUTE_REPARSE_POINT, '不读取链接或重解析点')
    return info


def _signature(info):
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns


def _file(path, info):
    require(stat.S_ISREG(info.st_mode) and info.st_size <= FILE_LIMIT, '需要大小受限的普通文件')
    with path.open('rb') as f:
        require(_signature(os.fstat(f.fileno())) == _signature(info), '读取前文件发生变化')
        data = f.read(info.st_size + 1)
        require(len(data) == info.st_size and _signature(os.fstat(f.fileno())) == _signature(info)
                and _signature(_stat(path)) == _signature(info),
                '读取过程中文件发生变化')
        return data


def _inventory(root):
    # 只进入工程自身的 pcb/sch 和图页目录，不扫描同级的其他工程或读取附件。
    queue = [(root, 0)]
    found = {}
    count = total = 0
    while queue:
        folder, depth = queue.pop()
        with os.scandir(folder) as entries:
            for entry in entries:
                count += 1
                require(count <= ENTRY_LIMIT, '工程目录条目超出上限')
                path = Path(entry.path)
                name = entry.name.casefold()
                if not depth and name not in ('pcb', 'sch') and not name.endswith('.eprj3'):
                    continue
                info = _stat(path)
                if stat.S_ISDIR(info.st_mode):
                    require(depth < 4, '工程目录嵌套过深')
                    queue.append((path, depth + 1))
                elif name.endswith(FOLDER_DOCS + ('.eprj3',)):
                    total += info.st_size
                    key = path.relative_to(root).as_posix()
                    require(total <= TOTAL_LIMIT and len(key) <= 512, '工程大小或路径超出上限')
                    found[key] = info
    require(sum(n.lower().endswith('.eprj3') for n in found) == 1, '多个工程清单，版本不明确')
    require(len({n.casefold() for n in found}) == len(found), '工程文件名冲突')
    return found


def _folder(path):
    before = _inventory(path.parent)
    require(any(path == path.parent / n for n in before), '工程入口已变化')
    result = {name: _file(path.parent / name, before[name]) for name in sorted(before)}
    after = _inventory(path.parent)
    require(before.keys() == after.keys()
            and all(_signature(before[n]) == _signature(after[n]) for n in before),
            '工程文件在读取期间发生变化')
    return result


def _central_directory(raw):
    # ZipFile 会先为所有目录项分配对象。在实例化之前检查 EOCD 和真实目录项数量。
    pos = raw.rfind(b'PK\x05\x06', max(0, len(raw)-65557))
    require(0 <= pos <= len(raw)-22, '缺少 ZIP 结束记录')
    disk, start, local, count, size, offset, comment = struct.unpack_from('<4H2IH', raw, pos+4)
    require(disk == start == 0 and 0 < local == count <= ENTRY_LIMIT and pos+22+comment == len(raw)
            and size <= 2*1024**2 and offset+size == pos, 'ZIP 分卷、目录大小或条目数量异常')
    for _ in range(count):
        require(offset+46 <= pos and raw[offset:offset+4] == b'PK\x01\x02', 'ZIP 中央目录损坏')
        name, extra, note = struct.unpack_from('<HHH', raw, offset+28)
        require(0 < name <= 1024, 'ZIP 文件名长度异常')
        offset += 46+name+extra+note
    require(offset == pos and raw[pos-20:pos-16] != b'PK\x06\x07', 'ZIP 目录不一致或使用 ZIP64')


def _member(raw, archive, obj):
    # ZipExtFile.read 会在声明长度处截断，不能据此证明解压流已结束。
    # 先由标准库检查文件名、局部头和重叠，再对原始压缩区限定实际输出、验证 EOF 和 CRC。
    with archive.open(obj):
        offset = obj.header_offset
        flags, method = struct.unpack_from('<HH', raw, offset+6)
        name, extra = struct.unpack_from('<HH', raw, offset+26)
        require(method == obj.compress_type and flags == obj.flag_bits, 'ZIP 局部头与目录不一致')
        start = offset + 30 + name + extra
        body = memoryview(raw)[start:start+obj.compress_size]
        if method == zipfile.ZIP_DEFLATED:
            inflater = zlib.decompressobj(-15)
            data = inflater.decompress(body, obj.file_size+1)
            require(inflater.eof and not inflater.unused_data and not inflater.unconsumed_tail,
                    'ZIP 压缩流未完整结束或实际展开超限')
        else:
            require(len(body) == obj.file_size, 'ZIP 存储长度异常')
            data = body.tobytes()
        require(len(data) == obj.file_size and zlib.crc32(data) == obj.CRC, 'ZIP 成员长度或校验值不符')
        return data


def _archive(raw):
    _central_directory(raw)
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        names = set()
        selected = []
        total = compressed = 0
        for obj in archive.infolist():
            name = obj.orig_filename
            key = unicodedata.normalize('NFC', name.removesuffix('/')).casefold()
            require(name == obj.filename and '\\' not in name and ':' not in name
                    and all(p and not p.endswith(('.', ' ')) for p in key.split('/'))
                    and key not in names and len(key) <= 512 and key.count('/') <= 12
                    and all(ord(c) >= 32 for c in name), 'ZIP 路径不安全或名称重复')
            names.add(key)
            mode = stat.S_IFMT(obj.external_attr >> 16)
            require(not obj.flag_bits & (1 | 0x40) and mode in (0, stat.S_IFREG, stat.S_IFDIR)
                    and obj.compress_type in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED),
                    '不支持加密、链接或非常规 ZIP 条目')
            total += obj.file_size
            compressed += obj.compress_size
            require(total <= TOTAL_LIMIT and obj.file_size <= FILE_LIMIT
                    and obj.file_size <= RATIO_LIMIT * obj.compress_size
                    and compressed <= len(raw), 'ZIP 展开大小或压缩比超出上限')
            if not obj.is_dir() and (key.endswith(ARCHIVE_DOCS)
                                     or key.split('/')[-1] in ('project.json', 'project2.json')):
                selected.append(obj)
        return {obj.filename: _member(raw, archive, obj) for obj in selected}


def sources(path):
    require(isinstance(path, (Path, str)), '需要本地文件路径')
    path = Path(path)
    require(len(str(path)) <= 1024 and '..' not in path.parts and not path.drive.startswith('\\')
            and all(':' not in p and not p.endswith((' ', '.')) for p in path.parts if p != path.anchor),
            '不接受远程、设备或越界路径')
    path = path.absolute()
    if os.name == 'nt':
        require(not path.drive.startswith('\\') and not any(
                (os.path.isreserved(p) if hasattr(os.path, 'isreserved') else PureWindowsPath(p).is_reserved())
                for p in path.parts[1:]), '不接受设备或保留路径')
    for parent in reversed(path.parents):
        _stat(parent)
    info = _stat(path)
    ext = path.suffix.lower()
    if ext == '.eprj3':
        require(stat.S_ISREG(info.st_mode), '需要工程清单文件')
        return _folder(path)
    data = _file(path, info)
    if ext in ('.epro', '.epro2'):
        return _archive(data)
    return {path.name: data}
