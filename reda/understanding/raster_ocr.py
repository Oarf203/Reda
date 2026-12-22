"""离线、小字符集 OCR。用 Pillow 内置字体即时生成字形，不读取用户字体或运行外部引擎。"""
from collections import Counter, defaultdict
from functools import lru_cache
from math import dist
import re

from PIL import Image, ImageDraw, ImageFont

from .raster_input import _Invalid
from .raster_geometry import blobs


REF = re.compile(r'(?:R|C|L|D|Q|U|J|F|Y|X|P|LED|SW|TP|IC)[0-9]{1,5}')
VALUE = re.compile(r'[0-9]{1,6}(?:[RKMkunpm][0-9]{0,4}[FH]?|[FH])')
ALPHABET = '0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZknpum+'
SIZE = (16, 24)


def _feature(image):
    norm = image.resize(SIZE, Image.Resampling.BILINEAR)
    bits = norm.convert('1', dither=Image.Dither.NONE).tobytes()
    return int.from_bytes(bits, 'big'), image.width/image.height


@lru_cache(maxsize=1)
def _templates():
    result = []
    for size in (None, 12, 14, 16, 18, 20, 24, 32):
        try:
            font = ImageFont.load_default() if size is None else ImageFont.load_default(size=size)
        except (TypeError, OSError):
            break
        for char in ALPHABET:
            canvas = Image.new('L', (56, 56))
            ImageDraw.Draw(canvas).text((2, 2), char, fill=255, font=font)
            for level in (90, 142):
                glyph = canvas.point([255 if i >= level else 0 for i in range(256)])
                box = glyph.getbbox()
                if box:
                    result.append((char, *_feature(glyph.crop(box))))
    return tuple(result)


def _match(glyph):
    bits, aspect = _feature(glyph)
    scores = {}
    for char, pattern, ratio in _templates():
        loss = (bits ^ pattern).bit_count()/384 + 0.32*abs(aspect-ratio)
        scores[char] = min(scores.get(char, 1), loss)
    if not scores:
        return None
    best, runner = sorted(scores, key=scores.get)[:2]
    if scores[best] > 0.19 or scores[runner]-scores[best] < 0.012:
        return None
    return best, 1-scores[best]


def _words(mask, scale):
    # 按基线再按间隔分组。整词中一个字形不可靠时不输出残缺位号。
    rows = defaultdict(list)
    count = 0
    for x, y, r, b, area in blobs(mask):
        h, w = b-y, r-x
        if not (5*scale <= h <= 72*scale and 0.12*h <= w <= 1.25*h
                and w*h*0.12 <= area < w*h*0.96):
            continue
        count += 1
        if count > 768:
            raise _Invalid('OCR 字符候选过多，请缩小区域')
        key = next((n for n in range(b-scale, b+scale+1) if n in rows), b)
        rows[key].append((x, y, r, b))
    for row in rows.values():
        group = []
        for box in sorted(row):
            if group:
                x, y, r, b = group[-1]
                height = min(b-y, box[3]-box[1])
                if box[0]-r > max(2*scale, height*0.55) or box[0] < r:
                    yield group
                    group = []
            group.append(box)
        if group:
            yield group


def _role(word):
    if REF.fullmatch(word):
        return 'ref'
    if VALUE.fullmatch(word):
        return 'value'
    if word.isdigit():
        return 'number'
    if re.fullmatch(r'[A-Z+][A-Z0-9+]{1,23}', word):
        return 'label'
    return 'text'


def recognize(mask, out):
    """独立文字候选保留框和匹配分。该分数不是正确率。"""
    dx, dy = out['region'][:2]
    scale = out['scale']
    rejected = 0
    for group in _words(mask, scale):
        if len(group) > 24:
            rejected += 1
            continue
        matches = [_match(mask.crop(box)) for box in group]
        if not all(matches):
            rejected += 1
            continue
        word = ''.join(char for char, _ in matches)
        role = _role(word)
        if len(word) == 1 and role != 'number':
            continue
        x = group[0][0]//scale+dx
        y = min(box[1] for box in group)//scale+dy
        r = (group[-1][2]+scale-1)//scale+dx
        b = (max(box[3] for box in group)+scale-1)//scale+dy
        point = [(x+r-1)//2, (y+b-1)//2]
        out['texts'].append(dict(text=word, role=role, bbox=[x, y, r, b], point=point, page='1',
                                 score=round(min(score for _, score in matches), 3)))
        if out['mode'] == 'schematic':
            # 删除字形自身笔画，防止字符竖笔被认成导线。
            for box in group:
                mask.paste(0, box)
            if role == 'label':
                out['labels'].append(dict(text=word, point=point, page='1', scope='unknown'))
    if out['texts']:
        out['ocr']['status'] = 'candidates'
        out['issues'].append('OCR 候选仅适用于清晰的拉丁字母和数字，位号、参数、编号和标签作用域须复核')
    else:
        out['issues'].append('OCR 未读出可用文字，建议缩小区域重试')
    out['ocr']['rejected'] = rejected


def bind(out):
    """双向排歧。仅将唯一邻近且不冲突的文字附到候选，保留所有原文字框。"""
    refs = Counter(t['text'] for t in out['texts'] if t['role'] == 'ref')
    pending = defaultdict(list)
    for text in out['texts']:
        role = text['role']
        x, y = text['point']
        height = text['bbox'][3]-text['bbox'][1]
        choices = []
        if role == 'number':
            for i, pin in enumerate(out['pins']):
                gap = dist(pin['point'], (x, y))
                if gap <= 2*height:
                    choices.append((gap, i))
        elif role == 'value' or (role == 'ref' and refs[text['text']] == 1):
            boxes = {s['id']: s['bbox'] for s in out['symbols']}
            for i, part in enumerate(out['parts']):
                a, b, r, d = boxes[part['symbol_id']]
                gap = dist((x, y), (max(a, min(x, r)), max(b, min(y, d))))
                if gap <= 3*height:
                    choices.append((gap, i))
        choices.sort()
        if choices and (len(choices) == 1 or choices[1][0]-choices[0][0] > height):
            pending[role, choices[0][1]].append(text['text'])
    for (role, i), words in pending.items():
        if len(words) == 1:
            if role == 'number':
                out['pins'][i]['pin'] = words[0]
            else:
                out['parts'][i][role] = words[0]
    by_id = {part['symbol_id']: part['ref'] for part in out['parts']}
    numbers = Counter((p['symbol_id'], p['pin']) for p in out['pins'])
    for pin in out['pins']:
        pin['ref'] = by_id[pin['symbol_id']]
        if numbers[pin['symbol_id'], pin['pin']] > 1:
            pin['pin'] = ''
