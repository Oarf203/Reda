"""Opt-in archive edits via groups={"reflow":["R1","R2"],"nets":{"VIN":{"scope":"project"}}}.

Keep page membership, place each selected row in request order, and move only
attributable wires. A project label needs both an explicit rule and file evidence.
"""
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path

from reda.checks import schematic
from reda.core.jsonio import load_json
from reda.schematic import review, semantics
from reda.schematic.layout import intersects
from .document import Document, number, require
from .symbol_units import _units


@dataclass
class _Page:
    units: dict
    pins: dict
    directions: dict
    marks: dict
    lines: dict
    attrs: dict
    ports: dict
    boxes: dict


def _scope(root, model, groups):
    refs = groups.get('reflow')
    rules = groups.get('nets', {})
    parts = model['components']
    require(not groups.keys()-{'reflow','nets'} and isinstance(refs,list) and refs
            and all(isinstance(r,str) and r in parts for r in refs)
            and len(set(refs))==len(refs), '局部重排需要非空、无重复的已知位号列表')
    require(isinstance(rules,dict) and all(
        net in model['nets'] and rule in ({'scope':'project'},{'scope':'page'})
        for net,rule in rules.items()), '网络或标签作用域无效')
    require(model['intent']['independent'] and model['pages']
            and all(link['status']=='matched' for link in model['links']),
            '局部重排需要独立 ENET 和已匹配的 PCB 与原理图')
    pages = model['pages']
    ids = {p['page'] for p in pages}
    require(len(ids)==len(pages) and all(p['audit']['status']=='pass' for p in pages),
            '图页重复或结构未通过核验')
    require(all('.' not in r and c['pins'] and all('.' not in n for n in c['pins'])
                for r,c in parts.items()), '引脚归属不明确')
    ir = dict(components={r:dict(pins=c['pins'],pin_names=dict.fromkeys(c['pins'],''))
                          for r,c in parts.items()}, nets=model['nets'],net_rules=rules,reflow=refs)
    review.freeze(ir, model['intent']['pins'])
    index = semantics.port_index(ir, [[p['ref'] for p in page['parts']] for page in pages])
    cross = {net for net,row in index.items() if len(row['pages'])>1}
    manifest = load_json(root/Path(model['source']).name)
    profile = manifest.get('profile',{})
    if len(pages)>1 or 'sheets' in profile:
        sheets = profile.get('sheets',{})
        parents = {p['schematic'] for p in pages}
        require(len(parents)==1 and '' not in parents and parents<=profile.get('schematics',{}).keys()
                and sheets.keys()==ids and all(sheets[p['page']].get('schematic_uuid')==p['schematic']
                                               for p in pages), '图页层级或索引不符')
        settings = manifest.get('config',{}).get('settings',{}).get('UNIVERSAL',{}).get('data',{})
        require(not cross or settings.get('netLabelCrossPageConnection') is True,
                '工程清单未明确启用跨页标签作用域')
    return cross


def _read(doc, page, model, cross):
    """Rebuild every endpoint from saved symbols and compare to the frozen ENET."""
    units, pins, directions, expected = {}, {}, {}, {}
    archive = dict(boxes={},owners={})
    for part,key,body,rows in _units(doc.lines,doc,page,archive=archive):
        ref = part['ref']
        x,y = number(body['x']),number(body['y'])
        units[ref] = key,body,rows
        for pin,dx,dy,u,v in rows:
            require(pin not in pins,'重复引脚 '+pin)
            pins[pin] = x+dx,y+dy
            directions[pin] = u,v
        for n in model['components'][ref]['pins']:
            pin = ref+'.'+n
            expected[pin] = model['intent']['pins'][pin]

    at = {p:k for k,p in pins.items()}
    wires = dict(doc.all('WIRE'))
    attrs, marks, labels = {}, {}, []
    for key,a in doc.all('ATTR'):
        parent = a['parentId']
        if a['key']=='NET':
            require(parent in wires and parent not in attrs and type(a.get('valueVisible')) is bool,
                    '网络标签归属、可见性不明或重复')
            attrs[parent] = key,a
            if a['valueVisible']:
                labels.append((a['value'],schematic.point(a,'x','y')))
        elif a['key']=='NO_CONNECT':
            pin = at.get(schematic.point(a,'x','y'))
            require(pin and pin not in marks and a['value']=='yes'
                    and parent==archive['owners'][pin], '未接标志归属不符')
            marks[pin] = key
        else:
            require(parent not in wires,'不支持附加导线属性')
    lines = defaultdict(list)
    segments = []
    for key,line in doc.all('LINE'):
        wire = line['lineGroup']
        require(wire in attrs,'导线缺少明确网络')
        a,b = schematic.point(line,'startX','startY'),schematic.point(line,'endX','endY')
        lines[wire].append((key,a,b))
        segments.append((attrs[wire][1]['value'],a,b))
    require(lines.keys()==attrs.keys()==wires.keys(),'导线与标签不完整')
    for wire,(_,attr) in attrs.items():
        if attr['valueVisible']:
            p = schematic.point(attr,'x','y')
            require(any(schematic.on_segment(p,a,b) for _,a,b in lines[wire]),'标签未落在所属导线')
    review.check_page(expected,pins,list(marks),segments,labels,cross,directions=directions)
    ports = defaultdict(list)
    for net,p in labels:
        if net in cross:
            ports[net].append(list(p))
    return _Page(units,pins,directions,marks,lines,attrs,dict(ports),archive['boxes'])


def _positions(refs, data, model):
    # Compact one row in caller order. For a singleton use a facing, fixed peer.
    units,pins,directions = data.units,data.pins,data.directions
    if len(refs)>1:
        xs = [units[r][1]['x'] for r in refs]
        require(max(xs)-min(xs)>=180*(len(refs)-1),'原功能块横向空间不足')
        return {r:(min(xs)+180*i,units[refs[0]][1]['y']) for i,r in enumerate(refs)}
    ref, = refs
    for pin,dx,dy,u,v in units[ref][2]:
        pair = model['nets'].get(model['intent']['pins'][pin],[])
        if len(pair)!=2:
            continue
        other = pair[1] if pair[0]==pin else pair[0]
        if other in pins and not other.startswith(ref+'.') and directions[other]==(-u,-v):
            x,y = pins[other]
            if (x-pins[pin][0])*u+(y-pins[pin][1])*v>=140:
                return {ref:(x-dx-140*u,y-dy-140*v)}
    raise ValueError('单器件重排缺少同页相向的双端网络 '+ref)


def _shift(doc, key, dx, dy):
    attr = doc.get('ATTR',key)
    if attr.get('x') is not None or attr.get('y') is not None:
        attr.update(x=number(attr['x'])+dx,y=number(attr['y'])+dy)


def _move(doc, data, positions, model):
    units,pins,directions = data.units,data.pins,data.directions
    marks,lines,attrs = data.marks,data.lines,data.attrs
    moved, boxes = {}, {}
    for ref,(key,body,rows) in units.items():
        x,y = positions.get(ref,(body['x'],body['y']))
        xs = [a for a,b in data.boxes[ref]]+[p[1] for p in rows]
        ys = [b for a,b in data.boxes[ref]]+[p[2] for p in rows]
        box = [x+min(-30,*xs),y+min(-25,*ys),x+max(30,*xs),y+max(25,*ys)]
        require(not any((r in positions or ref in positions) and intersects(box[:2],box[2:],other)
                        for r,other in boxes.items()), '局部重排器件重叠 '+ref)
        boxes[ref] = box
        if ref not in positions:
            continue
        require(not body.get('groupId') and not body.get('locked'),'目标器件已锁定或成组 '+ref)
        dx,dy = x-body['x'],y-body['y']
        doc.get('COMPONENT',key).update(x=x,y=y)
        for k,a in doc.all('ATTR'):
            if a['parentId']==key:
                _shift(doc,k,dx,dy)
        for pin,a,b,_,_ in rows:
            moved[pin] = (x+a,y+b)
            if pin in marks:
                _shift(doc,marks[pin],dx,dy)

    at = {p:k for k,p in pins.items()}
    degree = Counter(p for row in lines.values() for _,a,b in row for p in (a,b))
    stubs = {}
    for wire,row in lines.items():
        if not any(at.get(p) in moved for _,a,b in row for p in (a,b)):
            continue
        require(len(row)==1 and not doc.get('WIRE',wire).get('groupId'),'不支持移动折线或成组导线')
        (key,a,b), = row
        if at.get(a) not in moved:
            a,b = b,a
        pin = at[a]
        start = moved[pin]
        label,attr = attrs[wire]
        line = doc.get('LINE',key)
        if b in at:
            require(not attr['valueVisible'],'不支持移动带可见标签的共用实线')
            end = moved.get(at[b],b)
        else:
            require(degree[b]==1 and attr['valueVisible'],'不支持移动共用分支')
            dx,dy = start[0]-a[0],start[1]-a[1]
            end = b[0]+dx,b[1]+dy
            _shift(doc,label,dx,dy)
            stubs[pin] = wire,key,label
        line.update(startX=start[0],startY=start[1],endX=end[0],endY=end[1])

    # Two selected, facing pins can share one short solid line without
    # consuming a fixed peer's stub or hiding a project port.
    joined = []
    for net,pair in model['nets'].items():
        if len(pair)!=2 or not all(p in stubs for p in pair):
            continue
        left,right = pair
        a,b = moved[left],moved[right]
        dx,dy = directions[left]
        if (directions[right]!=(-dx,-dy) or (b[0]-a[0])*dy!=(b[1]-a[1])*dx
                or not 0<(b[0]-a[0])*dx+(b[1]-a[1])*dy<=220):
            continue
        _,key,label = stubs[left]
        doc.get('LINE',key).update(endX=b[0],endY=b[1])
        doc.get('ATTR',label).update(valueVisible=False,x=None,y=None)
        w,k,l = stubs[right]
        doc.remove('ATTR',l)
        doc.remove('LINE',k)
        doc.remove('WIRE',w)
        joined.append(net)
    for _,line in doc.all('LINE'):
        a,b = schematic.point(line,'startX','startY'),schematic.point(line,'endX','endY')
        for ref,box in boxes.items():
            if intersects(a,b,box):
                require(any((moved.get(pin,pins[pin]) in (a,b)) for pin,*_ in units[ref][2]),
                        '导线穿越器件 '+ref)
    return joined


def generate_local(rev, groups):
    model = rev.model
    cross = _scope(rev.root,model,groups)
    placements, fixed, joined = [], {}, []
    for page in model['pages']:
        name = page['file']
        doc = rev.doc(name)
        data = _read(doc,page,model,cross)
        units = data.units
        refs = [r for r in groups['reflow'] if r in units]
        for ref,(_,body,_) in units.items():
            if ref not in refs:
                fixed[ref] = [body['x'],body['y']]
        if refs:
            require(all(not units[r][1].get('locked') for r in refs),'目标器件已锁定')
            positions = _positions(refs,data,model)
            joined.extend(_move(doc,data,positions,model))
            rev.geometry[name] = dict(doc.all('LINE'))
            for ref,(x,y) in positions.items():
                placements.append(dict(ref=ref,page=page['page'],x=x,y=y,unit=units[ref][1]['partId']))
    return dict(placements=placements,reflow=dict(mode='local',affected=groups['reflow'],
                                                fixed=fixed,joined=joined))


def verify(root, model, groups, rendered=None):
    """Read all pages, including those outside the requested area, before publication."""
    cross = _scope(root,model,groups)
    ports = {n:dict(scope='project',pages={}) for n in sorted(cross)}
    count = 0
    for page in model['pages']:
        name = page['file']
        raw = rendered[name].render() if rendered is not None else (root/name).read_bytes()
        doc = Document(raw,'SCH_PAGE')
        data = _read(doc,page,model,cross)
        count += len(data.pins)
        for net,points in data.ports.items():
            ports[net]['pages'][page['page']] = points
    require(count==len(model['intent']['pins']),'回读未覆盖全部引脚')
    return dict(pins=count,ports=ports)
