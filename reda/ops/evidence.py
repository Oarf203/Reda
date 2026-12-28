"""Board-scoped links between LCEDA instances, library metadata and page evidence."""
from collections import Counter, defaultdict

from reda.checks import schematic
from reda.ops import parse_eprj3


FIELDS = {'Unique ID':'instance', 'Device':'device', 'Footprint':'footprint',
          'Manufacturer Part':'mpn', 'Supplier Part':'supplier_part',
          'Manufacturer':'manufacturer', 'Supplier Footprint':'package', 'Value':'value'}


def text(value):
    return value.strip() if isinstance(value,str) and not value.startswith('={') else ''


class Metadata:
    def __init__(self):
        self.kind = self.uuid = ''
        self.devices, self.footprints, self.meta = {}, {}, {}
        self.pcb = {}

    def __call__(self, header, body, number):
        kind = header['type']
        if kind == 'DOCHEAD':
            self.kind, self.uuid = body['docType'], text(body.get('uuid'))
        elif kind == 'META':
            if self.kind == 'DEVICE':
                if self.uuid and self.uuid in self.devices:
                    raise ValueError('重复器件库 UUID')
                if self.uuid:
                    self.devices[self.uuid] = (body.get('attributes') or {}, number)
            elif self.kind == 'FOOTPRINT':
                if self.uuid in self.footprints:
                    raise ValueError('重复封装库 UUID')
                if self.uuid:
                    self.footprints[self.uuid] = text(body.get('title'))
            elif self.kind in ('PCB','SCH','SCH_PAGE'):
                key = (self.kind, self.uuid)
                if key in self.meta:
                    raise ValueError('重复文档元数据')
                self.meta[key] = body
        elif self.kind == 'PCB' and kind in ('COMPONENT','ATTR'):
            if header['id'] in self.pcb:
                raise ValueError('PCB 图元 ID 重复')
            self.pcb[header['id']] = (kind,body,number)

    def parts(self, records):
        attrs = defaultdict(dict)
        for kind,body,_ in records.values():
            if kind=='ATTR' and body['key'] in (*FIELDS,'Designator'):
                parent = attrs[body['parentId']]
                if body['key'] in parent:
                    raise ValueError('重复器件属性：'+body['key'])
                parent[body['key']] = text(body.get('value'))
        parts = []
        for obj,(kind,body,line) in records.items():
            if kind!='COMPONENT' or not attrs[obj].get('Designator'):
                continue
            local = body.get('attrs') or {}
            explicit = attrs[obj]
            device = explicit.get('Device') or text(local.get('Device'))
            library, origin = self.devices.get(device,({},None))
            part = dict(ref=explicit['Designator'],object=obj,line=line)
            if text(body.get('partId')):
                part['unit']=text(body['partId'])
            inherited = []
            for field, key in FIELDS.items():
                value = explicit.get(field) or text(local.get(field))
                if not value and field not in ('Unique ID','Device'):
                    value = text(library.get(field))
                    if value:
                        inherited.append(key)
                if value:
                    part[key] = value
            if inherited:
                part['from_device'] = inherited
            if origin:
                part['device_line'] = origin
            if part.get('footprint') in self.footprints:
                part['footprint_name'] = self.footprints[part['footprint']]
            parts.append(part)
        return parts


def parse(path, *, geometry=None, inventory=False):
    meta = Metadata()
    if path.suffix.lower()=='.epcb2':
        from .board_facts import BoardFacts
        facts = BoardFacts() if inventory else None
        active = False
        def collect(head,body,line):
            nonlocal active
            meta(head,body,line)
            if head['type']=='DOCHEAD':
                active = body['docType']=='PCB'
            elif active and facts is not None:
                facts.add(head,body)
            if active and geometry is not None and head['type'] in ('LINE','VIA'):
                if head['id'] in geometry:
                    raise ValueError('PCB 走线或过孔 ID 重复')
                geometry[head['id']] = body
        board = parse_eprj3.read_pcb(path,collect=meta if geometry is None and not inventory else collect)
        if facts is not None:
            board['inventory']=facts.summary()
        board['parts'] = meta.parts(meta.pcb)
        for (kind,uuid),body in meta.meta.items():
            if kind=='PCB':
                board.update(board_id=text(body.get('board')),pcb_id=uuid)
        return board
    pages = schematic.read_pages(path.read_bytes(),collect=meta)
    if path.suffix.lower()=='.ecfg':
        return {uuid:text(body.get('board')) for (kind,uuid),body in meta.meta.items() if kind=='SCH' and uuid}
    if not pages:
        raise ValueError('未找到 SCH_PAGE')
    sheets = []
    for uuid,records in pages.items():
        if geometry is not None:
            geometry.update({key:body for key,(tag,body,_) in records.items() if tag=='LINE'})
        head = meta.meta.get(('SCH_PAGE',uuid),{})
        try:
            audit = schematic.inspect(records)
        except (KeyError,TypeError,ValueError,ArithmeticError) as exc:
            audit = dict(status='unverified',error=str(exc))
        nets = sorted({text(b.get('value')) for k,b,_ in records.values() if k=='ATTR' and b.get('key')=='NET'}-{''})
        sheets.append(dict(page=uuid,title=text(head.get('title')),schematic=text(head.get('schematic')),
                           parts=meta.parts(records),nets=nets,audit=audit))
    return sheets


def correlate(board, sheets):
    by_ref, by_id = defaultdict(list), defaultdict(list)
    for sheet in sheets:
        for part in sheet['parts']:
            candidate = dict(part,page=sheet['page'],file=sheet['file'])
            by_ref[part['ref'].casefold()].append(candidate)
            if part.get('instance'):
                by_id[part['instance']].append(candidate)
    duplicates = Counter(p.get('instance') for p in board['parts'])
    rows = []
    for part in board['parts']:
        uid = part.get('instance')
        refs = by_ref[part['ref'].casefold()]
        hits = by_id.get(uid,[])
        row = dict(ref=part['ref'],status='missing',pcb=part)
        if (uid and len(hits)==len(refs) and hits==refs and schematic.distinct_units(refs)):
            row['units']=refs
            refs=hits=refs[:1]
        if len(refs)>1 or len(hits)>1 or (uid and duplicates[uid]>1) or (refs and hits and refs[0] is not hits[0]):
            row.update(status='ambiguous',candidates=sorted({p['page'] for p in refs+hits}))
        elif hits or refs:
            other = (hits or refs)[0]
            differences = [key for key in ('ref','instance','device','footprint','mpn','supplier_part','package','footprint_name')
                           if part.get(key) and other.get(key) and part[key]!=other[key]]
            status = 'conflict' if differences else 'matched' if hits else 'candidate'
            row.update(status=status,schematic=other,differences=differences)
        rows.append(row)
    return rows
