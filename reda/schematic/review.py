"""Independent physical endpoint and saved drawing checks, without invoking the editor."""
from collections import Counter, defaultdict
from reda.checks import schematic
from reda.core.digest import fingerprint
from reda.core.jsonio import load_json
from reda.hardware_ir.document import Document, number
from reda.hardware_ir.layout import units
from reda.ops import evidence
from .semantics import port_index, topology
from .layout import DIR, intersects, label_box, translate


def freeze(ir, intent):
    expected = {ref+'.'+n:net for ref,c in ir['components'].items() for n,net in c['pins'].items()}
    if not intent or expected!=intent:
        missing = [k for k in sorted(expected.keys()|intent.keys()) if expected.get(k)!=intent.get(k)]
        raise ValueError('独立引脚意图差异 '+','.join(missing[:8]))
    classes = defaultdict(list)
    for pin,net in sorted(intent.items()):
        if net:
            classes[net].append(pin)
    if (not classes or len({name.casefold() for name in classes})!=len(classes)
            or any(len(v)<2 for v in classes.values())
            or classes!={n:sorted(pins) for n,pins in ir['nets'].items()}):
        raise ValueError('物理引脚等价类或网络作用域错误')
    return dict(intent_sha256=fingerprint(intent), classes=dict(classes),
                nc=sorted(pin for pin,net in intent.items() if not net))


def _rect(a,b):
    return (min(a[0],b[0]),min(a[1],b[1]),max(a[0],b[0]),max(a[1],b[1]))


def check_page(expected, pins, nc, segments, labels, external=(), boxes=None, directions=None):
    """Rebuild copper islands from segment ends. Names alone cannot prove a join."""
    if not expected or expected.keys()!=pins.keys() or len(set(pins.values()))!=len(pins):
        raise ValueError('引脚坐标缺失或重合')
    if Counter(nc)!=Counter(k for k,v in expected.items() if not v):
        raise ValueError('明确未接脚不匹配')
    if len(segments)>2048 or len(pins)>768 or len(labels)>2048:
        raise ValueError('图面复核预算超限')
    boxes = boxes or {}
    adj = defaultdict(set)
    names = {}
    length = 0
    for i,(net,a,b) in enumerate(segments):
        if not net or a==b or (a[0]!=b[0] and a[1]!=b[1]):
            raise ValueError('图面冲突 非正交或无名线段 '+str(net))
        for p in (a,b):
            if names.setdefault(p,net)!=net:
                raise ValueError('图面冲突 异网接触 '+net)
        for ref,box in boxes.items():
            if intersects(a,b,box):
                # A short pin exit can start inside the library fullBBox.
                own = [p for pin,p in pins.items() if pin.startswith(ref+'.') and p in (a,b)]
                if not own or all(intersects(p,p,box) for p in (a,b)):
                    raise ValueError('图面冲突 穿越器件 '+ref+' '+net)
        rect = _rect(a,b)
        for j in range(i):
            other,c,d = segments[j]
            if not intersects(c,d,rect):
                continue
            if other!=net or not (a in (c,d) or b in (c,d)):
                raise ValueError('图面冲突 假交点或未分段 '+net+' '+other)
            if any(schematic.on_segment(p,c,d) for p in (a,b) if p not in (c,d)) or (
                    any(schematic.on_segment(p,a,b) for p in (c,d) if p not in (a,b)) or {a,b}=={c,d}):
                raise ValueError('图面冲突 导线重叠 '+net)
        adj[a].add(b)
        adj[b].add(a)
        length += abs(a[0]-b[0])+abs(a[1]-b[1])
    terminals = {}
    for pin,p in pins.items():
        net = expected[pin]
        if (names.get(p,'')!=net or
                any(p not in (a,b) and schematic.on_segment(p,a,b) for _,a,b in segments)):
            raise ValueError('图面冲突 漏接或错接 '+pin)
        if net:
            if directions:
                dx,dy = directions[pin]
                if len(adj[p])!=1 or any((x-p[0])*dx+(y-p[1])*dy<=0 for x,y in adj[p]):
                    raise ValueError('图面冲突 引脚反向出线 '+pin)
            terminals[p] = pin
    visible = set()
    text_boxes = []
    for net,p in labels:
        hits = [(a,b) for n,a,b in segments if n==net and schematic.on_segment(p,a,b)]
        if not hits:
            raise ValueError('图面冲突 标签未落线 '+net)
        visible.add(hits[0][0])
        rect = label_box(p,net)
        if (any(intersects(rect[:2],rect[2:],r) for r in (*boxes.values(),*text_boxes))
                or any(n!=net and intersects(a,b,rect) for n,a,b in segments)):
            raise ValueError('图面冲突 标签遮挡 '+net)
        text_boxes.append(rect)
    seen, islands = set(), defaultdict(list)
    for start in adj:
        if start in seen:
            continue
        stack, nodes = [start], set()
        while stack:
            p = stack.pop()
            if p not in nodes:
                nodes.add(p)
                stack.extend(adj[p]-nodes)
        seen.update(nodes)
        net = names[start]
        if nodes.isdisjoint(terminals):
            raise ValueError('图面冲突 孤立线段 '+net)
        islands[net].append(bool(nodes & visible))
        if any(len(adj[p])==1 and p not in terminals and (net,p) not in labels for p in nodes):
            raise ValueError('图面冲突 孤立线端 '+net)
    for net, flags in islands.items():
        if (len(flags)>1 or net in external) and not all(flags):
            raise ValueError('图面冲突 缺少同名标签 '+net)
    bends = junctions = 0
    for around in adj.values():
        if len(around)>=3:
            junctions += 1
        if len(around)==2:
            a,b = around
            bends += int(a[0]!=b[0] and a[1]!=b[1])
    return dict(pins=len(pins),nc=len(nc),segments=len(segments),labels=len(labels),
                wire_length=length,bends=bends,junctions=junctions,crossings=0,
                islands={n:len(v) for n,v in sorted(islands.items())})


def planned(ir, intent, geometry, boxes, routes, nc, index):
    pins, marks, directions = {}, {}, {}
    for ref,item in geometry.items():
        for pin in item['pins']:
            key = ref+'.'+str(pin['pinNumber'])
            pins[key] = (pin['x'],pin['y'])
            directions[key] = DIR[pin['side'].lower()]
            if not intent[key]:
                marks[item['primitiveId'],pin['pinId']] = key
    expected = {k:v for k,v in intent.items() if k.split('.')[0] in geometry}
    segments = [(net,tuple(a),tuple(b)) for net,line,_ in routes for a,b in zip(line,line[1:])]
    labels = [(net,tuple(line[1])) for net,line,label in routes if label]
    must_label = [n for n,v in index.items() if len(v['pages'])>1 or v['kind'] in ('power','ground')]
    return check_page(expected,pins,[marks.get(tuple(k)) for k in nc],segments,labels,must_label,boxes,directions)


def readback(path, ir, intent, refs, index, devices):
    """Recover pin numbers from the embedded SYMBOL records, not placement receipts."""
    page, = evidence.parse(path)
    doc = Document(path.read_bytes(),'SCH_PAGE')
    pins, boxes, marks, segments, labels, nets = {}, {}, [], [], [], {}
    positions, owners, directions = {}, {}, {}
    if sorted(p['ref'] for p in page['parts'])!=sorted(refs):
        raise ValueError('图页作用域或位号不符 '+page['title'])
    for part,_,body,rows in units(path,doc,page):
        ref = part['ref']
        c = ir['components'][ref]
        x,y = number(body['x']), number(body['y'])
        if body.get('rotation',0)!=0 or c.get('locked') and (x,y)!=(c['x'],c['y']):
            raise ValueError('符号方向或锁定位置改变 '+ref)
        positions[ref] = [x,y]
        owners[ref] = part['object']
        box = devices[c['chosen']['code']]['box']
        boxes[ref] = translate([number(box[k]) for k in ('minX','minY','maxX','maxY')],x,y)
        for pin,dx,dy,u,v in rows:
            if pin in pins:
                raise ValueError('重复物理引脚 '+pin)
            pins[pin] = (x+dx,y+dy)
            directions[pin] = (u,v)
    by_point = {v:k for k,v in pins.items()}
    for _,body in doc.all('ATTR'):
        if body['key']=='NO_CONNECT':
            if body.get('value')!='yes':
                raise ValueError('未接标志无效')
            key = by_point.get(schematic.point(body,'x','y'))
            if not key or not body['parentId'].startswith(owners[key.split('.')[0]]+'-'):
                raise ValueError('未接标志归属错误')
            marks.append(key)
        elif body['key']=='NET':
            wire,net = body['parentId'],body['value']
            if nets.setdefault(wire,net)!=net:
                raise ValueError('异名网络合并 '+net)
            if body.get('valueVisible') is not False:
                labels.append((net,schematic.point(body,'x','y')))
    for _,body in doc.all('LINE'):
        segments.append((nets.get(body['lineGroup']),schematic.point(body,'startX','startY'),
                         schematic.point(body,'endX','endY')))
    expected = {k:v for k,v in intent.items() if k.split('.')[0] in refs}
    must_label = [n for n,v in index.items() if len(v['pages'])>1 or v['kind'] in ('power','ground')]
    result = dict(check_page(expected,pins,marks,segments,labels,must_label,boxes,directions),
                  page=page['page'],schematic=page['schematic'],positions=positions)
    if 'reflow' in ir:
        # The native adapter uses visible project labels as off-sheet ports.
        # Bind the port index to their saved locations, never to a route hint.
        result['ports'] = {n:[list(p) for net,p in labels if net==n]
                           for n in result['islands'] if len(index[n]['pages'])>1}
    return result


def review(folder, ir, intent, report):
    pages = report['pages']
    index = port_index(ir,pages)
    manifest = load_json(folder/(folder.name+'.eprj3'))
    if any(len(i['pages'])>1 for i in index.values()) and (
            manifest['config']['settings']['UNIVERSAL']['data'].get('netLabelCrossPageConnection') is not True):
        raise ValueError('跨页标签作用域未启用')
    sheets = manifest['profile']['sheets']
    if len(sheets)!=len(pages) or len({s['schematic_uuid'] for s in sheets.values()})!=1:
        raise ValueError('图页层级不符')
    result = []
    for i,refs in enumerate(pages):
        title = 'P5' if i==0 else 'P5_'+str(i+1)
        data = readback(folder/'sch'/'Schematic1'/(title+'.esch2'),ir,intent,refs,index,report['devices'])
        sheet = sheets[data['page']]
        if (sheet['title']!=title or sheet['schematic_uuid']!=data['schematic']
                or data['schematic'] not in manifest['profile']['schematics']):
            raise ValueError('图页索引不符 '+title)
        result.append(data)
    roles,anchors,edges = topology(ir)
    xy = {r:p for row in result for r,p in row['positions'].items()}
    if 'reflow' in ir:
        trace = report['reflow']
        if trace['mode'] not in ('local','full') or trace['requested']!=ir['reflow']:
            raise ValueError('重排范围记录不符')
        if trace['mode']=='local':
            fixed = trace['fixed']
            affected = set(trace['affected'])
            locked = {r for r,c in ir['components'].items() if c.get('locked')}
            if (not set(ir['reflow'])<=affected<=xy.keys() or
                    fixed.keys()!=((xy.keys()-affected)|locked) or
                    any(xy.get(r)!=pt for r,pt in fixed.items())):
                raise ValueError('图面冲突 局部重排改变了保留坐标')
        if sum(row['pins'] for row in result)!=len(intent):
            raise ValueError('网表差异 回读未覆盖全部引脚')
    sheet = {ref:i for i,refs in enumerate(pages,1) for ref in refs}
    moved = [ref for ref,c in ir['components'].items() if 'x' in c and xy[ref]!=[c['x'],c['y']]]
    support = {ref:dict(anchor=anchor,role=roles[ref],same_page=sheet[ref]==sheet[anchor],
                        distance=sum(abs(a-b) for a,b in zip(xy[ref],xy[anchor]))
                        if sheet[ref]==sheet[anchor] else None)
               for ref,anchor in anchors.items()}
    backward = [[a,b] for a,b in sorted(edges) if sheet[a]==sheet[b] and xy[a][0]>=xy[b][0]]
    return dict(frozen=freeze(ir,intent),ports=index,readback=result,
                support=support,backward=backward,moved=sorted(moved),
                page_jumps=sum(len(i['pages'])-1 for i in index.values()),blind_review='PENDING')
