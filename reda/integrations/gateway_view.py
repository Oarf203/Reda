"""Gateway 2.0.1 视图契约及纯内存预览。图片可解码不等于工程已验证。"""
from base64 import b64decode, b64encode
from fractions import Fraction
from io import BytesIO
from math import ceil, floor

from reda.understanding.raster_input import MAX_PIXELS, MAX_SIDE, _png


_VIEWS = {
    'screenshot': ('take_screenshot', '2d'),
    'preview3d': ('take_screenshot_3d', '3d'),
    'render': ('render_page', 'render'),
}
# 三项都调用 saveImage；不传 path 仍可能弹保存框，超限结果还可能写入 blob。
# 3D 会开关预览页，render_page 也可能激活文档。外层须在每次发送前显式确认。
CONFIRM_VIEW_ACTIONS = frozenset(_VIEWS)
_FIELDS = frozenset({
    'ok', 'action', 'warnings', 'saved', 'browser', 'fileName', 'bytes', 'mime',
    'base64', 'tabId', 'note', 'previewType', 'previewTabId', 'format', 'region',
    'page', 'schematicName',
})
_MAX_INLINE = 256 * 1024  # Gateway 的上限作用于编码后的业务结果，而非原始像素。
_MAX_PNG = 4 * 1024 * 1024


def view_args(action: str) -> dict:
    """仅构造参数，确认由调用方负责。永不指定文件、页面、标签或视口。"""
    if type(action) is not str or action not in _VIEWS:
        raise ValueError('不支持的视图动作')
    args = {'action': _VIEWS[action][0]}
    if action == 'render':
        args['format'] = 'png'
    return args


def _inline(action, data):
    args = view_args(action)
    if (type(data) is not dict or len(data) > len(_FIELDS) or not _FIELDS.issuperset(data)
            or data.get('ok', True) is not True or data.get('saved', False) is not False
            or data.get('action', args['action']) != args['action']
            or data.get('previewType', _VIEWS[action][1]) != _VIEWS[action][1]
            or ('format' in data and data['format'] != args.get('format'))):
        raise ValueError
    name = data.get('fileName', '')
    if type(name) is not str or len(name) > 255 or any(c in name for c in '/\\:\0'):
        raise ValueError
    encoded = data.get('base64')
    if type(encoded) is not str or not 0 < len(encoded) <= _MAX_INLINE:
        raise ValueError
    raw = b64decode(encoded, validate=True)
    size = data.get('bytes', len(raw))
    if type(size) is not int or size != len(raw):
        raise ValueError
    # blob.type 为空时扩展返回 application/octet-stream，仍须核对真实格式。
    if raw.startswith(b'\x89PNG\r\n\x1a\n'):
        fmt = 'PNG'
    elif action != 'render' and raw.startswith(b'\xff\xd8') and raw.endswith(b'\xff\xd9'):
        fmt = 'JPEG'
    else:
        raise ValueError
    if data.get('mime', 'application/octet-stream') not in (
            'application/octet-stream', 'image/' + fmt.lower()):
        raise ValueError
    # 在 Pillow 展开压缩注释前剔除元数据，检查 CRC、帧及文件尾。
    return (_png(raw) if fmt == 'PNG' else raw), fmt


def _box(region, width, height):
    if region is None:
        return 0, 0, width, height
    if (type(region) not in (list, tuple) or len(region) != 4
            or any(type(n) not in (int, float) or not 0 <= n <= 100 for n in region)):
        raise ValueError
    # 按十进制百分数向外取整，避免浮点误差多裁一列或丢失小于一个像素的选区。
    x, y, w, h = (Fraction(str(n)) for n in region)
    if not w or not h or x + w > 100 or y + h > 100:
        raise ValueError
    return (floor(x * width / 100), floor(y * height / 100),
            ceil((x + w) * width / 100), ceil((y + h) * height / 100))


class _Preview(BytesIO):
    def write(self, chunk):
        if self.tell() + len(chunk) > _MAX_PNG:
            raise ValueError
        return super().write(chunk)


def image_result(action: str, data: dict, region=None) -> dict:
    """只消费已解包的内联图片；region 是本地百分比 [左, 上, 宽, 高]。"""
    result = dict(complete=False, issues=[], summary={}, items=[], image='')
    try:
        raw, fmt = _inline(action, data)
        from PIL import Image
        with Image.open(BytesIO(raw), formats=[fmt]) as source:
            w, h = source.size
            if (min(w, h) < 1 or max(w, h) > MAX_SIDE or w * h > MAX_PIXELS
                    or source.format != fmt or getattr(source, 'n_frames', 1) != 1):
                raise ValueError
            box = _box(region, w, h)
            mode = 'RGBA' if 'A' in source.getbands() or 'transparency' in source.info else 'RGB'
            with source.crop(box).convert(mode) as crop, _Preview() as output:
                crop.info.clear()
                crop.save(output, format='PNG')
                uri = 'data:image/png;base64,' + b64encode(output.getvalue()).decode('ascii')
                summary = dict(format='PNG', width=crop.width, height=crop.height,
                               cropped=crop.size != source.size, verified=False)
        result.update(complete=True, summary=summary, image=uri)
    except ImportError:
        result['issues'].append('缺少本地图片解码支持')
    except Exception:
        # 不回传解码器异常、工程名称、文件名、标签页、原始告警或引用。
        result['issues'].append('需要匹配动作的限额内单帧内联图片和有效裁剪范围，不读取文件或外部引用')
    return result
