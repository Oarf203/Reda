"""Z25–28 单页栅格输入。只读本地图片，按需导入 Pillow，无模型、网络或进程调用。

read(Path("图.png"), region=[12, 30, 180, 90], ocr=True)
坐标始终为原始像素（不应用 EXIF 旋转），左上为原点，框不含右、下边界。
局部结果只覆盖指定区域，不能以缺失项删除整图中的对象。status=candidates
仍需人工或原生数据复核。ref、pin 为空表示未读出，不能据此合并引脚。
mode="pcb" 只返回 locations 和可选文字位置，不推导网络、板面、尺寸或极性。
可选的 adapt_sina 只接收离线产生的受限字典，协议见 raster_sina。
"""
from pathlib import Path

from .raster_input import COLLECTIONS, _Invalid, _image, _result


def _mask(gray):
    """大津法在选区内单独估阈值，允许深色背景。"""
    hist = gray.histogram()
    count = sum(hist)
    total = sum(i*n for i, n in enumerate(hist))
    best = left = weighted = threshold = 0
    for i, n in enumerate(hist):
        left += n
        weighted += i*n
        if 0 < left < count:
            score = (weighted*count - total*left)**2 / (left*(count-left))
            if score > best:
                best, threshold = score, i
    dark = sum(hist[:threshold+1])
    reverse = dark > count/2
    mask = gray.point([255 if (v <= threshold) != reverse else 0 for v in range(256)])
    return mask, dict(threshold=threshold, inverted=reverse,
                      foreground_ratio=round(min(dark, count-dark)/count, 6))


def _edge_strength(gray, contrast):
    """相邻像素梯度的加权均值。平坦区不计入，避免把大面积留白当模糊。"""
    from PIL import ImageChops
    if not contrast or min(gray.size) < 2:
        return None
    total = squared = 0
    for x, y in ((1, 0), (0, 1)):
        delta = ImageChops.difference(gray, ImageChops.offset(gray, x, y))
        delta.paste(0, (0, 0, gray.width if y else 1, gray.height if x else 1))
        hist = delta.histogram()
        total += sum(i*n for i, n in enumerate(hist))
        squared += sum(i*i*n for i, n in enumerate(hist))
    return round(squared/(total*contrast), 3) if total else None


def _skew(mask):
    """按行列投影的集中度粗估小角度倾斜，峰值不清晰时不报角度。"""
    from PIL import Image
    if min(mask.size) < 32 or max(mask.size) < 96:
        return None
    sample = mask.copy() if max(mask.size) <= 384 else mask.reduce((max(mask.size)+383)//384)
    scores = {}
    for angle in range(-6, 7):
        rotated = sample.rotate(-angle, resample=Image.Resampling.BILINEAR)
        score = 0
        for size in ((1, sample.height), (sample.width, 1)):
            projection = rotated.resize(size, Image.Resampling.BOX)
            score += sum(i*i for i in projection.tobytes())
        scores[angle] = score
    best = max(scores, key=scores.get)
    if scores[best] > 1.4*sorted(scores.values())[6]:
        return best
    return None


def _analyze(rgb, out, zoom, ocr):
    from PIL import Image
    from . import raster_geometry as geometry

    w, h = rgb.size
    gray = rgb.convert('L')
    lo, hi = gray.getextrema()
    strength = _edge_strength(gray, hi-lo)
    scale = 2 if zoom and w*h <= 2_000_000 else 1
    if zoom and scale == 1:
        out['issues'].append('选区较大，按原分辨率复查')
    if scale == 2:
        # 最近邻保持原始空隙，避免插值把无点交叉涂粗成连接点。
        gray = gray.resize((2*w, 2*h), Image.Resampling.NEAREST)
    mask, quality = _mask(gray)
    quality.update(contrast=hi-lo, compression='jpeg' if out['format'] == 'JPEG' else 'lossless',
                   edge_strength=strength, skew_degrees=None)
    out.update(scale=scale, quality=quality)
    if out['mode'] == 'schematic' and hi-lo >= 20:
        quality['skew_degrees'] = _skew(mask)
        if quality['skew_degrees']:
            out['issues'].append('疑似存在倾斜，横竖线可能断裂，请校正方向后复查')
        if strength is not None and strength < 0.3:
            out['issues'].append('边缘模糊或噪声较大，请使用清晰原图复查')
    if ocr:
        out['ocr'] = dict(status='unknown', engine='local_glyphs')
    if hi-lo < 20:
        out['issues'].append('选区灰度对比度过低，无法可靠识别线条或文字')
    if ocr and hi-lo >= 20:
        from . import raster_ocr
        try:
            raster_ocr.recognize(mask, out)
        except raster_ocr._Invalid as exc:
            # A dense page may exhaust only the text quota. Do not discard
            # independent geometry or use a partially erased mask.
            out['issues'].append(str(exc))
            out['texts'].clear()
            out['labels'].clear()
            mask, _ = _mask(gray)
    if out['mode'] == 'pcb':
        geometry.locate(rgb, out)
    elif hi-lo >= 20:
        geometry.trace(mask, out)
        if ocr:
            raster_ocr.bind(out)
    if out['parts'] and any(not pin['ref'] or not pin['pin'] for pin in out['pins']):
        out['issues'].append('部分引脚缺少位号或编号，须按符号和原图复核')
    if any(out[key] for key in COLLECTIONS):
        out['status'] = 'candidates'
    else:
        out['issues'].append('未提取到可靠候选，不能据此判断图中没有器件或连接')


def read(path: Path, *, mode='schematic', region=None, ocr=False) -> dict:
    """解析本地图片。局部放大最多 2 倍，输出仍位于原图像素坐标系。"""
    out = _result()
    try:
        if type(mode) is not str or mode not in ('schematic', 'pcb', 'pcb_photo', 'photo'):
            raise _Invalid('模式应为 schematic 或 pcb')
        if type(ocr) is not bool:
            raise _Invalid('ocr 仅接受布尔值')
        out['mode'] = 'schematic' if mode == 'schematic' else 'pcb'
        rgb = _image(path, region, out)
        _analyze(rgb, out, region is not None, ocr)
        return out
    except _Invalid as exc:
        reason = str(exc)
    except ImportError:
        reason = '栅格解析需要可用的 Pillow'
    except (OSError, ValueError, TypeError, OverflowError, MemoryError):
        reason = '无法读取本地图片，文件损坏或超出资源限制'
    except Exception:
        # Pillow 的各格式解码器可抛出不同类型的异常，禁止返回部分拓扑。
        reason = '图片解码或识别失败，须复核输入'
    return dict(_result(), issues=[reason])


def adapt_sina(path: Path, payload: dict, *, enabled=False, region=None) -> dict:
    """显式导入离线的 SINA 类结果。不会加载或运行模型。"""
    from .raster_sina import adapt
    return adapt(path, payload, enabled=enabled, region=region)
