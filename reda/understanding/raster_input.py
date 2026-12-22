"""只读图片边界、坐标校验与候选容器，供栅格解析和离线适配共用。"""
from hashlib import sha256
from io import BytesIO
import os
from pathlib import Path, PureWindowsPath
import stat
from zlib import crc32

from reda.core.paths import linked


MAX_BYTES = 16 * 1024 * 1024
MAX_PIXELS = 8_000_000
MAX_SIDE = 8192
FORMATS = {'.png': 'PNG', '.jpg': 'JPEG', '.jpeg': 'JPEG', '.bmp': 'BMP'}
COLLECTIONS = ('parts', 'segments', 'labels', 'junctions', 'pins', 'symbols',
               'crossings', 'gaps', 'texts', 'locations')


class _Invalid(ValueError):
    """仅含固定诊断，避免向上层回显不可信路径和解码器错误。"""


def _result(source='raster'):
    return dict({key: [] for key in COLLECTIONS}, issues=[], source=source,
                status='unknown', verified=False, review_required=True, page='1',
                units='px', ocr={'status': 'disabled'}, model_calls=0)


def _local_bytes(path):
    if not isinstance(path, Path) or len(str(path)) > 1024 or len(path.parts) > 64:
        raise _Invalid('需要本地图片路径')
    if (path.suffix.lower() not in FORMATS or str(path).startswith(('\\\\', '//'))
            or (path.drive and not path.is_absolute())):
        raise _Invalid('仅支持本地 PNG、JPEG、BMP 普通文件')
    for part in path.parts[bool(path.anchor):]:
        if (':' in part or part.endswith(('.', ' ')) or any(ord(c) < 32 for c in part)
                or (os.path.isreserved(part) if hasattr(os.path, 'isreserved')
                    else PureWindowsPath(part).is_reserved())):
            raise _Invalid('拒绝特殊路径或设备文件')
    path = path.absolute()
    if os.name == 'nt':
        from ctypes import windll
        if path.drive.startswith('\\\\') or windll.kernel32.GetDriveTypeW(path.anchor) not in (2, 3, 5, 6):
            raise _Invalid('拒绝远程驱动器')
    if any(linked(item) for item in (*reversed(path.parents), path)):
        raise _Invalid('拒绝链接或重解析点')
    info = path.stat()
    if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= MAX_BYTES:
        raise _Invalid('文件为空、非常规文件或超过 16 MiB')
    with path.open('rb') as stream:
        if not os.path.samestat(info, os.fstat(stream.fileno())):
            raise _Invalid('打开时文件发生变化')
        data = stream.read(MAX_BYTES + 1)
    after = path.stat()
    if (len(data) != info.st_size or info.st_mtime_ns != after.st_mtime_ns
            or not os.path.samestat(info, after)):
        raise _Invalid('读取时文件发生变化')
    return data


def _png(data):
    # 忽略压缩注释、配置文件等非像素数据，在 Pillow 展开元数据前检查块边界。
    if not data.startswith(b'\x89PNG\r\n\x1a\n'):
        raise _Invalid('PNG 标识不符')
    pos = 8
    clean = bytearray(data[:pos])
    for _ in range(4096):
        length = int.from_bytes(data[pos:pos+4], 'big')
        kind = data[pos+4:pos+8]
        end = pos + 12 + length
        if end > len(data) or crc32(memoryview(data)[pos+4:end-4]) != int.from_bytes(data[end-4:end], 'big'):
            raise _Invalid('PNG 数据缺失或校验不符')
        if kind in (b'IHDR', b'PLTE', b'IDAT', b'tRNS', b'IEND'):
            clean.extend(data[pos:end])
        elif kind == b'acTL' or not kind[:1].islower():
            raise _Invalid('不支持动画或未知 PNG 关键块')
        pos = end
        if kind == b'IEND':
            if length or pos != len(data):
                raise _Invalid('PNG 尾部异常')
            return clean
    raise _Invalid('PNG 数据块过多')


def _region(box, size):
    w, h = size
    if box is None:
        return [0, 0, w, h]
    if (type(box) not in (tuple, list) or len(box) != 4
            or any(type(n) is not int for n in box)
            or not (0 <= box[0] < box[2] <= w and 0 <= box[1] < box[3] <= h)):
        raise _Invalid('区域必须为原图范围内非空的整数框 [x0,y0,x1,y1]')
    return list(box)


def _image(path, box, out):
    from PIL import Image
    data = _local_bytes(path)
    fmt = FORMATS[path.suffix.lower()]
    digest = sha256(data).hexdigest()
    if fmt == 'PNG':
        data = _png(data)
    elif fmt == 'JPEG' and not data.endswith(b'\xff\xd9'):
        raise _Invalid('JPEG 末尾缺失')
    elif fmt == 'BMP' and (len(data) < 54 or data[14:18] != b'\x28\0\0\0' or any(data[30:34])):
        raise _Invalid('仅支持未压缩的常规 BMP')
    with Image.open(BytesIO(data), formats=[fmt]) as image:
        w, h = image.size
        if min(w, h) < 1 or max(w, h) > MAX_SIDE or w*h > MAX_PIXELS:
            raise _Invalid('原图超过 8192 像素边长或 800 万像素限制')
        if image.format != fmt or getattr(image, 'n_frames', 1) != 1:
            raise _Invalid('图片格式不符或含多帧')
        region = _region(box, image.size)
        crop = image.crop(region)
        if 'A' in crop.getbands() or 'transparency' in crop.info:
            alpha = crop.convert('RGBA')
            crop = Image.new('RGB', crop.size, 'white')
            crop.paste(alpha, mask=alpha.getchannel('A'))
        out.update(image_sha256=digest, width=w, height=h, format=fmt, region=region)
        return crop.convert('RGB')
