"""Z26 离线 SINA 类候选接口。使用方在受控环境另行导出下列 JSON。

    {"image_sha256": "<原图文件的 SHA-256>",
     "region": [20, 10, 200, 100], "coordinates": "region",
     "components": [{"ref": "R2", "value": "10k", "bbox": [40, 20, 72, 35],
                     "pins": [{"pin": "1", "point": [40, 27]}]}],
     "segments": [{"a": [3, 27], "b": [40, 27]}],
     "labels": [{"text": "VIN", "point": [3, 27]}], "junctions": []}

也可直接给 parts（ref,value,x,y）和 pins（ref,pin,point）。默认原图整数像素，
region 相对坐标须明确指定 coordinates="region"，不接受缩放后的坐标。
区域必须匹配调用参数，整图时可省略。候选不与本地识别结果自动合并。
不接收模型路径、命令、网络、结论或审批信息，摘要绑定不证明内容真实。
"""
import re

from .raster_input import _image, _Invalid, _region, _result


def _fields(row, *keys):
    allowed = (*keys, 'confidence', 'page')
    if (type(row) is not dict or len(row) > len(allowed)
            or any(type(k) is not str or k not in allowed for k in row)
            or row.get('page', '1') != '1'):
        raise _Invalid('离线候选含未支持的字段或页码')
    score = row.get('confidence', 0)
    if type(score) not in (int, float) or not 0 <= score <= 1:
        raise _Invalid('候选分数超出范围')


def _string(row, key):
    value = row.get(key, '')
    if (type(value) is not str or len(value) > 64 or (not value and key != 'value')
            or value != value.strip() or not value.isprintable()
            or (key in ('ref', 'pin') and not re.fullmatch(r'[A-Za-z0-9_.+-]{1,32}', value))):
        raise _Invalid('候选标识或文字异常')
    return value


def _rows(obj, key, cap):
    rows = obj.get(key, [])
    if type(rows) is not list or len(rows) > cap:
        raise _Invalid('离线候选列表无效或超限')
    return rows


def _parse(payload, out):
    a, b, r, d = out['region']
    frame = payload.get('coordinates', 'image')
    if type(frame) is not str or frame not in ('region', 'image'):
        raise _Invalid('离线坐标系无效')
    dx, dy = (a, b) if frame == 'region' else (0, 0)

    def point(raw):
        if type(raw) is not list or len(raw) != 2 or any(type(n) is not int for n in raw):
            raise _Invalid('候选坐标必须为二元整数列表')
        x, y = raw
        if not (a-dx <= x < r-dx and b-dy <= y < d-dy):
            raise _Invalid('候选坐标越出图像区域')
        return [x+dx, y+dy]

    refs, identities = set(), set()

    def add_pin(row, ref):
        pin = _string(row, 'pin')
        if ref not in refs or (ref, pin) in identities or len(identities) >= 2048:
            raise _Invalid('引脚无对应器件、编号重复或数量超限')
        identities.add((ref, pin))
        out['pins'].append(dict(ref=ref, pin=pin, point=point(row.get('point')), page='1'))

    for key in ('components', 'parts'):
        for row in _rows(payload, key, 256):
            if key == 'components':
                _fields(row, 'ref', 'value', 'bbox', 'pins')
                box = row.get('bbox')
                if type(box) is not list:
                    raise _Invalid('器件缺少边界框')
                x0, y0, x1, y1 = _region(box, (r-dx, d-dy))
                point([x0, y0])
                x, y = point([(x0+x1-1)//2, (y0+y1-1)//2])
                out['symbols'].append(dict(bbox=[x0+dx, y0+dy, x1+dx, y1+dy],
                                           ref=_string(row, 'ref'), page='1'))
            else:
                _fields(row, 'ref', 'value', 'x', 'y')
                x, y = point([row.get('x'), row.get('y')])
            ref = _string(row, 'ref')
            if ref in refs:
                raise _Invalid('候选位号重复')
            refs.add(ref)
            out['parts'].append(dict(ref=ref, value=_string(row, 'value'), x=x, y=y, page='1'))
            for pin in _rows(row, 'pins', 256):
                _fields(pin, 'pin', 'point')
                add_pin(pin, ref)
    for row in _rows(payload, 'pins', 2048):
        _fields(row, 'ref', 'pin', 'point')
        add_pin(row, _string(row, 'ref'))
    for row in _rows(payload, 'segments', 1600):
        _fields(row, 'a', 'b')
        start, end = point(row.get('a')), point(row.get('b'))
        if start == end:
            raise _Invalid('拒绝零长度候选线段')
        out['segments'].append(dict(a=start, b=end, page='1'))
    for row in _rows(payload, 'junctions', 1024):
        _fields(row, 'point')
        out['junctions'].append(dict(point=point(row.get('point')), page='1'))
    for row in _rows(payload, 'labels', 512):
        _fields(row, 'point', 'text', 'scope')
        out['labels'].append(dict(point=point(row.get('point')), page='1',
                                  text=_string(row, 'text'), scope='unknown'))
    if not any(out[k] for k in ('parts', 'segments', 'junctions', 'labels')):
        raise _Invalid('没有可用的离线候选')
    out.update(status='candidates', mode='schematic', evidence='vlm_proposal_unverified')
    out['issues'].append('SINA 离线候选未验证，须独立核对器件、引脚、交叉点和标签作用域')


def adapt(path, payload, *, enabled, region):
    out = _result('sina')
    if enabled is not True:
        return dict(out, issues=['离线 SINA 适配默认禁用'])
    try:
        _fields(payload, 'image_sha256', 'region', 'coordinates', 'components', 'parts',
                'pins', 'segments', 'junctions', 'labels')
        _image(path, region, out)
        digest = payload.get('image_sha256')
        if type(digest) is not str or digest != out['image_sha256']:
            raise _Invalid('离线候选与原图摘要不匹配')
        if _region(payload.get('region'), (out['width'], out['height'])) != out['region']:
            raise _Invalid('离线候选与复查区域不匹配')
        _parse(payload, out)
        return out
    except _Invalid as exc:
        reason = str(exc)
    except Exception:
        reason = '无法读取原图或离线候选'
    return dict(_result('sina'), issues=[reason])
