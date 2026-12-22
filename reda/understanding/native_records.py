"""把两代嘉立创记录整理成按文档隔离的图元表。只保留提取所需的字段类型。"""
from collections import defaultdict
from dataclasses import dataclass, field as data_field
from io import BytesIO
import json
from pathlib import PurePosixPath

from .native_common import field, issue, parse, require

TAGS = {
    'PCB': {'META', 'COMPONENT', 'ATTR', 'PAD_NET', 'LINE', 'VIA', 'LAYER', 'LAYER_PHYS'},
    'SCH_PAGE': {'META', 'COMPONENT', 'ATTR', 'WIRE', 'LINE'},
    'SYMBOL': {'PIN', 'ATTR'},
    'FOOTPRINT': {'META', 'PAD'}, 'DEVICE': {'META'}, 'SCH': {'META'},
}
OTHER_COPPER = {'POUR', 'POURED', 'ARC', 'REGION', 'FILL', 'PAD', 'REUSE_BLOCK'}


@dataclass
class Document:
    kind: str
    uid: str
    source: str
    rows: dict = data_field(default_factory=lambda: defaultdict(dict))
    duplicates: set = data_field(default_factory=set)

    def put(self, tag, key, body):
        key = field(key, required=True)
        table = self.rows[tag]
        if body is None:
            table.pop(key, None)
            self.duplicates.discard((tag, key))
        else:
            require(isinstance(body, dict), '图元内容不是对象')
            if key in table:
                self.duplicates.add((tag, key))
            table[key] = body

    @property
    def meta(self):
        records = self.rows.get('META', {})
        require(len(records) <= 1, '文档元数据版本冲突')
        return next(iter(records.values()), {})


def _lines(data, budget):
    for index, raw in enumerate(BytesIO(data)):
        require(len(raw) <= 2*1024**2, '记录行过长')
        if index == 0:
            raw = raw.removeprefix(b'\xef\xbb\xbf')
        budget[0] -= 1
        budget[1] -= raw.count(b',') + raw.count(b'[') + raw.count(b'{')
        require(min(budget) >= 0, '记录数或 JSON 结构超出上限')
        if raw.strip():
            yield index, raw.strip().decode('utf-8')


def _modern(name, data, budget, out):
    docs = []
    current = None
    for _, line in _lines(data, budget):
        head, sep, payload = line.partition('||')
        require(sep, '缺少嘉立创记录分隔符')
        head = parse(head)
        tag = field(head['type'], required=True)
        payload = payload.removesuffix('|')
        body = parse(payload) if payload else None
        require(body is not None or not payload, '不接受含糊的 null 图元')
        if tag == 'DOCHEAD':
            require(len(docs) < 4096, '文档数量超出上限')
            current = Document(field(body['docType'], required=True), field(body.get('uuid')), name)
            docs.append(current)
            continue
        require(current is not None, '记录位于文档头之前')
        if tag in TAGS.get(current.kind, ()):
            key = head.get('id')
            if tag == 'META' and not key:
                key = 'META'
            current.put(tag, key, body)
        elif current.kind == 'PCB' and tag in OTHER_COPPER:
            issue(out, '未重建覆铜或复杂铜图元')
    return docs


def _legacy_record(doc, r, index, out):
    tag = r[0]
    pcb = doc.kind == 'PCB'
    if tag == 'HEAD':
        if doc.kind == 'FOOTPRINT':
            doc.uid = field(r[1].get('uuid')) or doc.uid
            doc.put('META', 'META', r[1])
    elif doc.kind == 'FOOTPRINT' and tag == 'PAD':
        doc.put(tag, r[1], dict(layerId=r[4], num=r[5], centerX=r[6], centerY=r[7]))
    elif doc.kind in ('PCB', 'SCH_PAGE'):
        if tag == 'COMPONENT':
            props = r[7] if len(r) > 7 else {}
            body = dict(x=r[4], y=r[5], layerId=r[3], angle=r[6]) if pcb else {}
            doc.put(tag, r[1], dict(body, attrs=props))
        elif tag == 'ATTR':
            parent, key, value = (r[3], r[7], r[8]) if pcb else (r[2], r[3], r[4])
            doc.put(tag, r[1], dict(parentId=parent, key=key, value=value))
        elif tag == 'PAD_NET' and pcb:
            # 旧版还保存了大量无编号、无网名的机械占位项。
            if field(r[2]) or field(r[3]):
                key = json.dumps([tag, *r[1:3], r[4] if len(r) > 4 else ''], ensure_ascii=False)
                doc.put(tag, key, dict(padNet=r[3]))
        elif tag == 'VIA' and pcb:
            doc.put(tag, r[1], dict(netName=r[3], centerX=r[5], centerY=r[6],
                    holeDiameter=r[7], viaDiameter=r[8], viaType='NORMAL' if r[9]==0 else 'UNKNOWN'))
        elif tag == 'LINE' and pcb:
            body = dict(groupId=r[2], netName=r[3], layerId=r[4], startX=r[5],
                        startY=r[6], endX=r[7], endY=r[8])
            if len(r) > 9:
                body['width'] = r[9]
            doc.put(tag, r[1], body)
        elif tag == 'WIRE' and not pcb:
            doc.put(tag, r[1], {})
            require(isinstance(r[2], list), '旧版导线格式无效')
            require(len(r[2]) + len(doc.rows['LINE']) <= 50000, '旧版导线数量超限')
            for j, points in enumerate(r[2]):
                require(isinstance(points, list) and len(points) == 4, '旧版导线端点无效')
                doc.put('LINE', f'{index}.{j}', dict(lineGroup=r[1], startX=points[0],
                        startY=points[1], endX=points[2], endY=points[3]))
        elif pcb and tag in OTHER_COPPER:
            issue(out, '未重建覆铜或复杂铜图元')


def _legacy(name, data, budget, out):
    docs = []
    path = PurePosixPath(name)
    for index, line in _lines(data, budget):
        row = parse(line)
        require(isinstance(row, list) and row, '旧版记录不是非空数组')
        if row[0] == 'DOCTYPE':
            require(len(docs) < 4096, '文档数量超出上限')
            kind = field(row[1], required=True)
            kind = 'SCH_PAGE' if kind == 'SCH' else kind
            docs.append(Document(kind, path.stem if kind != 'FOOTPRINT' or
                                 name.lower().endswith('.efoo') else '', name))
        else:
            require(docs, '旧版记录缺少 DOCTYPE')
            _legacy_record(docs[-1], row, index, out)
    return docs


def _archive_scope(files):
    """分文件档案必须位于同一工程根下。不能把旧版的库或图页套用到新版 PCB。"""
    roots = set()
    layout = {'.epcb': ('pcb',), '.epcb2': ('pcb',), '.esch': ('sheet', 'sch'),
              '.esch2': ('sheet', 'sch'), '.ecfg': ('sch', 'pcb'), '.efoo': ('footprint',)}
    for name in files:
        path = PurePosixPath(name.casefold())
        if path.suffix == '.epru':
            # 单一自包含工程流可以放在子目录中，不从别的文档补图元。
            require(all(n == name or PurePosixPath(n).name.lower() == 'project2.json' for n in files),
                    '发现多个工程流或混合版本')
            return
        dirs = path.parts[:-1]
        for i, folder in enumerate(dirs):
            if folder in layout.get(path.suffix, ()):
                dirs = dirs[:i]
                break
        roots.add(dirs)
    require(len(roots) <= 1, '档案包含不同工程目录或版本，禁止拼接')


def _manifest(files, ext):
    names = [n for n in files if n.lower().endswith('.eprj3') or
             PurePosixPath(n).name.lower() in ('project.json', 'project2.json')]
    require(len(names) <= 1, '多个工程或版本清单，禁止拼接')
    if not names:
        require(ext != '.eprj3', '缺少工程清单')
        return {}
    name = names[0]
    manifest = parse(files[name].decode('utf-8-sig'))
    require(isinstance(manifest, dict), '工程清单无效')
    if name.lower().endswith('.eprj3'):
        require(manifest.get('format') == 'folder', '仅支持 folder 工程')
    return manifest


def _scope(docs, manifest, legacy, out):
    """独立核对清单、文档头和父子标识。单板也不能套用另一版的图页。"""
    kinds = defaultdict(list)
    for d in docs:
        require(not d.duplicates, '同一文档存在重复图元或多版记录')
        kinds[d.kind].append(d)
    boards, pcbs, schematics, pages = (kinds[k] for k in ('BOARD', 'PCB', 'SCH', 'SCH_PAGE'))
    require(len(boards) <= 1 and len(pcbs) <= 1 and len(schematics) <= 1,
            '发现多板、多 PCB 或多套原理图，禁止拼接')
    require(pcbs or pages, '没有支持的 PCB 或原理图页')
    require(len(pages) <= 128 and len({d.uid or d.source for d in pages}) == len(pages),
            '图页重复、含多版或超出页数上限')
    ids = {'boards': set(), 'pcbs': set(), 'schematics': set()}

    def link(kind, value):
        if field(value):
            ids[kind].add(field(value))

    designs = dict(boards=boards, pcbs=pcbs, schematics=schematics)
    for key, items in designs.items():
        for doc in items:
            link(key, doc.uid)
            link('boards', doc.meta.get('board'))
    for doc in pcbs:
        require(not doc.meta.get('parent') and not doc.meta.get('parent_uuid'), 'PCB 存在派生版关联')
    for page in pages:
        link('schematics', page.meta.get('schematic'))
        link('boards', page.meta.get('board'))

    profile = manifest.get('profile', {})
    require(isinstance(profile, dict), '清单 profile 无效')
    for section in (manifest, profile):
        for key in ids:
            records = section.get(key, {})
            require(isinstance(records, (dict, list)) and len(records) <= 1,
                    '清单存在多板或多个设计版本')
            if key == 'pcbs':
                require(not records or pcbs, '清单引用的 PCB 缺失')
            if key == 'schematics':
                require(not records or pages or schematics, '清单引用的原理图缺失')
            for uid, item in (records.items() if isinstance(records, dict) else [('', r) for r in records]):
                if not legacy or key != 'boards':
                    link(key, uid)
                if isinstance(item, dict):
                    link(key, item.get('uuid'))
                    link('boards', item.get('board'))
                    link('pcbs', item.get('pcb'))
                    link('schematics', item.get('schematic'))
                    if key == 'pcbs':
                        require(not item.get('parent_uuid') and not item.get('parent'), '清单含派生 PCB')
                    if legacy and key == 'schematics' and 'sheets' in item:
                        sheets = item['sheets']
                        require(isinstance(sheets, list) and len(sheets) == len(pages)
                                and {field(s['id']) for s in sheets} == {d.uid for d in pages},
                                '旧版图页与工程清单不符')
                        for page in pages:
                            parent = PurePosixPath(page.source).parent
                            if parent.parent.name.lower() in ('sheet', 'sch'):
                                require(parent.name == uid, '旧版图页位于其他原理图目录')
    if 'sheets' in profile:
        sheets = profile['sheets']
        require(isinstance(sheets, dict) and set(sheets) == {d.uid for d in pages},
                '图页集合与清单不一致')
        for uid, item in sheets.items():
            require(item.get('uuid', uid) == uid, '图页标识冲突')
            link('schematics', item.get('schematic_uuid'))
    require(all(len(v) <= 1 for v in ids.values()), '工程、板或原理图标识不一致，禁止跨版拼接')
    if len(pages) > 1:
        if legacy:
            require(len({PurePosixPath(p.source).parent for p in pages}) == 1
                    and manifest.get('schematics'), '多页所属工程不明确')
        else:
            require(profile.get('sheets') or all(p.meta.get('schematic') for p in pages),
                    '多页原理图缺少共同归属')
    if pcbs and pages and not legacy and not (ids['boards'] and ids['schematics']):
        issue(out, '板与原理图缺少完整归属标识，分别提取，未合并器件')
    out['pages'] = [p.uid or p.source for p in pages]
    out['board_id'] = next(iter(ids['boards']), '')
    return kinds


def documents(files, ext, out):
    if ext in ('.epro', '.epro2'):
        _archive_scope(files)
    manifest = _manifest(files, ext)
    legacy = ext in ('.epro', '.epcb', '.esch')
    names = [n for n in files if n.lower().endswith(
             ('.epru', '.epcb2', '.esch2', '.ecfg', '.epcb', '.esch', '.efoo'))]
    suffixes = [PurePosixPath(n).suffix.lower() for n in names]
    require(all((s in ('.epcb', '.esch', '.efoo')) == legacy for s in suffixes),
            '档案混有不同代工程，禁止拼接')
    require(suffixes.count('.epcb') + suffixes.count('.epcb2') <= 1, '多个 PCB 文件，禁止跨版拼接')
    docs = []
    budget = [120000, 1600000]
    for name, suffix in zip(names, suffixes):
        group = (_legacy if legacy else _modern)(name, files[name], budget, out)
        expected = {'.epcb': 'PCB', '.epcb2': 'PCB', '.esch': 'SCH_PAGE',
                    '.esch2': 'SCH_PAGE', '.efoo': 'FOOTPRINT'}.get(suffix)
        if expected:
            require(any(d.kind == expected for d in group) and all(
                d.kind not in ('PCB', 'SCH_PAGE') or d.kind == expected for d in group),
                '文档类型与文件不符或混入其他设计')
        docs.extend(group)
        require(len(docs) <= 4096, '文档数量超出上限')
    return _scope(docs, manifest, legacy, out), manifest
