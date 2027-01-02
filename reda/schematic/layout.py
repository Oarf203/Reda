"""Semantic page packing and bounded orthogonal routing in native editor coordinates."""
from collections import Counter, defaultdict
from math import ceil
from reda.core.arguments import reject_if
from reda.components import number, verify_device
from .semantics import kinds, natural, topology


def groups(ir, capacity=20):
    reject_if(type(capacity)!=int or not 1<=capacity<=36, '每页器件数须为 1–36')
    components = ir['components']
    reject_if(sum(len(c['pins']) for c in components.values())>8192, '原理图引脚超过规划预算')
    roles, anchors, edges = topology(ir)
    graph = defaultdict(Counter)
    types = kinds(ir)
    for net,pins in ir['nets'].items():
        refs = {p.split('.')[0] for p in pins}
        weight = {'feedback':8, 'control':4, 'power':0.1, 'ground':0.05}.get(types[net], 2)
        for a in refs:
            for b in refs-{a}:
                graph[a][b] += weight/len(refs)
    for a,b in anchors.items():
        graph[a][b] += 12
        graph[b][a] += 12
    remaining = set(components)
    pages = []
    while remaining:
        current = []
        while remaining and len(current)<capacity:
            options = [r for r in remaining if not current or
                       components[r]['group']==components[current[0]]['group']]
            if not options:
                break
            def score(r):
                return (sum(graph[r][q] for q in current), r not in anchors, sum(graph[r].values()))
            ref = max(sorted(options,key=natural),key=score)
            remaining.remove(ref)
            current.append(ref)
        # Stable directed order. Cycles are broken by the existing connectivity rank.
        ordered = []
        while current:
            ready = [r for r in current if not any((q,r) in edges for q in current)]
            ref = min(ready or current, key=lambda r: {'input':0,'output':2}.get(roles[r],1))
            current.remove(ref)
            ordered.append(ref)
        pages.append(ordered)
        reject_if(len(pages)>32, '超过 32 页')
    return pages


def intersects(a,b,rect):
    x,y = a
    u,v = b
    l,t,r,h = rect
    return max(x,u)>=l and min(x,u)<=r and max(y,v)>=t and min(y,v)<=h


def translate(rect,x,y):
    l,b,r,t = rect
    return [x+l,y+b,x+r,y+t]


def place(ir,refs,devices,spacing=120,*,local=False):
    parts = ir['components']
    roles, anchors, edges = topology(ir)
    shapes, margins, positions, occupied = {}, {}, {}, {}
    for ref in refs:
        part = parts[ref]['chosen']
        d = devices.get(part['code'],{})
        verify_device(part,d)
        rect = [d['box'].get(k) for k in ('minX','minY','maxX','maxY')]
        if not all(map(number,rect)) or rect[0]>rect[2] or rect[1]>rect[3]:
            raise ValueError('符号几何无效 '+ref)
        shapes[ref] = rect
        l,b,r,t = rect
        margins[ref] = [l,b-20,max(r,l+7*len(d['mpn']),l+70),t+20]

    def free(ref,x,y):
        l,b,r,t = translate(margins[ref],x,y)
        gap = spacing/2
        return not any(intersects((l-gap,b-gap),(r+gap,t+gap),box) for box in occupied.values())

    def put(ref,x,y):
        positions[ref] = (x,y)
        occupied[ref] = translate(margins[ref],x,y)

    for ref in refs:
        c = parts[ref]
        if c.get('locked'):
            x,y = c.get('x'),c.get('y')
            if not all(map(number,(x,y))) or not free(ref,x,y):
                raise ValueError('锁定器件坐标冲突 '+ref)
            put(ref,x,y)
    main = [r for r in refs if anchors.get(r) not in refs]
    # Search neighbouring slot orders for shorter loops without reversing the signal flow.
    local_nets = [[pin.split('.')[0] for pin in pins] for pins in ir['nets'].values() if len(pins)<=4]
    def cost(order):
        rank = {r:i for i,r in enumerate(order)}
        score = sum(12*int(rank[a]>rank[b])+abs(rank[a]-rank[b])
                    for a,b in edges if a in rank and b in rank)
        for net_refs in local_nets:
            ranks = [rank[r] for r in net_refs if r in rank]
            if 1<len(ranks)<=4:
                score += max(ranks)-min(ranks)
        return score
    best = cost(main)
    for i in range(min(35,len(main)-1)):
        a,b = main[i:i+2]
        if roles[a]!=roles[b] or parts[a].get('locked') or parts[b].get('locked'):
            continue
        candidate = main.copy()
        candidate[i:i+2] = [b,a]
        score = cost(candidate)
        if score < best:
            main,best = candidate,score

    x,y,height = 100,1000,0
    order = main + [r for r in refs if r not in main]
    for ref in order:
        if ref in positions:
            continue
        l,b,r,t = margins[ref]
        w,h = ceil(r-l),ceil(t-b)
        owner = anchors.get(ref)
        trials = []
        if 'x' in parts[ref] and 'y' in parts[ref]:
            trials.append((parts[ref]['x'],parts[ref]['y']))
        if owner in occupied:
            left,bottom,right,top = occupied[owner]
            for sign in ((1,-1) if roles[ref]=='decoupling' else (-1,1)):
                for dx in (0,w+spacing,-w-spacing):
                    trials.append(((left+right-l-r)/2+dx, top+spacing-b if sign>0 else bottom-spacing-t))
        elif local:
            # Keep a short two-terminal link near its fixed peer even when
            # the existing drawing is far from the default grid origin.
            for pair in local_nets:
                if len(pair)!=2 or ref not in pair:
                    continue
                peer = pair[1] if pair[0]==ref else pair[0]
                if peer not in occupied or not parts[peer].get('locked'):
                    continue
                left,_,right,_ = occupied[peer]
                xs = [left-spacing-r,right+spacing-l]
                if refs.index(peer)<refs.index(ref):
                    xs.reverse()
                trials.extend((px,positions[peer][1]) for px in xs)
        for ax,ay in trials:
            # A symbol's bounding box may have fractional edges. Snap generated
            # origins before clearance checks, never the pins or a locked origin.
            ax,ay = round(ax/10)*10,round(ay/10)*10
            if free(ref,ax,ay):
                put(ref,ax,ay)
                break
        else:
            for _ in range(80):
                if x>100 and x+w>1550:
                    x,y,height = 100,y-max(60,height)-spacing,0
                ax,ay = round((x-l)/10)*10,round((y-t)/10)*10
                x += w+spacing
                height = max(height,h)
                if free(ref,ax,ay):
                    put(ref,ax,ay)
                    break
            else:
                raise ValueError('图面冲突 无可用位置 '+ref)
    boxes = {r:translate(shapes[r],*positions[r]) for r in refs}
    result = []
    for ref in refs:
        code = parts[ref]['chosen']['code']
        result.append([ref,code,*positions[ref],devices[code]['device']])
    return result,boxes


DIR = {'left':(-1,0),'right':(1,0),'top':(0,1),'bottom':(0,-1)}


def distance(a,b):
    return abs(a[0]-b[0])+abs(a[1]-b[1])


def compact(points):
    line = []
    for p in points:
        if line and line[-1]==p:
            continue
        if len(line)>1 and any(line[-2][i]==line[-1][i]==p[i] for i in (0,1)):
            if distance(line[-2],p)<max(distance(line[-2],line[-1]), distance(line[-1],p)):
                return []
            line.pop()
        line.append(p)
    return line


def _paths(a,b):
    x,y = a
    u,v = b
    yield [a,[x,v],b]
    yield [a,[u,y],b]
    for m in (round((x+u)/20)*10, min(x,u)-40, max(x,u)+40):
        yield [a,[m,y],[m,v],b]
    for m in (round((y+v)/20)*10, min(y,v)-40, max(y,v)+40):
        yield [a,[x,m],[u,m],b]


def _trees(pins):
    # Each branch terminates at an explicit vertex of the split trunk.
    for axis in (0,1):
        other = 1-axis
        along = sorted({b[axis] for _,_,b in pins})
        across = sorted(b[other] for _,_,b in pins)
        if len(along)<2:
            continue
        # Any point between the middle two exits minimizes total branch length.
        # Offer a centred trunk so native midpoint labels clear both symbol rows.
        lower,upper = across[(len(across)-1)//2],across[len(across)//2]
        mids = [upper,min(across)-30,max(across)+30]
        centre = round((lower+upper)/20)*10
        if lower<centre<upper:
            mids.append(centre)
        for mid in mids:
            def node(v):
                return [v,mid] if axis==0 else [mid,v]
            tree = [[node(a),node(b)] for a,b in zip(along,along[1:])]
            sides = set()
            for _,a,b in pins:
                end = node(b[axis])
                side = (b[axis], (a[other]>mid)-(a[other]<mid))
                path = compact([a,b,end])
                if not path or side in sides:
                    break
                sides.add(side)
                tree.append(path)
            else:
                yield tree


def label_box(pt, text):
    return [pt[0],pt[1],pt[0]+6*len(text),pt[1]+9]


def label_point(line,explicit,native_labels):
    if explicit:
        return tuple(line[1])
    if native_labels:
        # Source places a visible default on the first segment of each wire.
        return tuple((a+b)/2 for a,b in zip(line[0],line[1]))


def route(ir,geometry,boxes,stubs=False,*,prefer_short=False,native_labels=False):
    reject_if(not geometry or set(geometry)!=set(boxes), '放置后位号不全')
    ends, nc, points = defaultdict(list), [], {}
    types = kinds(ir)
    for ref,item in geometry.items():
        comp = ir['components'][ref]
        if len(item['pins'])!=len(comp['pins']):
            raise ValueError('引脚数量错误 '+ref)
        seen = set()
        for p in item['pins']:
            n = str(p['pinNumber'])
            if n in seen or n not in comp['pins'] or (p.get('pinName') or n)!=comp['pin_names'][n]:
                raise ValueError('引脚功能变化 '+ref+'.'+n)
            seen.add(n)
            net = comp['pins'][n]
            side = DIR.get(str(p['side']).lower())
            x,y = p['x'],p['y']
            if not side or not number(x) or not number(y) or (x,y) in points:
                raise ValueError('引脚朝向或坐标无效 '+ref+'.'+n)
            points[x,y] = net
            if not net:
                nc.append([item['primitiveId'],p['pinId']])
                continue
            ends[net].append((ref,[x,y],[x+30*side[0],y+30*side[1]]))
    reject_if(len(points)>768, '单页引脚超过布线预算')
    routes, tracks, texts = [], [], []
    def clear(line,net,owners):
        for a,b in zip(line,line[1:]):
            if any(intersects(a,b,box) for ref,box in boxes.items() if ref not in owners):
                return False
            if any(n!=net and intersects(a,b,rect) for n,rect in tracks):
                return False
            if any(intersects(a,b,rect) for rect in texts):
                return False
        return True

    def reserve(line,net):
        for (x,y),(u,v) in zip(line,line[1:]):
            tracks.append((net,[min(x,u),min(y,v),max(x,u),max(y,v)]))

    def label(pt,net):
        rect = label_box(pt,net)
        if (any(intersects(rect[:2],rect[2:],box) for box in (*boxes.values(),*texts)) or
                any(n!=net and intersects(rect[:2],rect[2:],r) for n,r in tracks)):
            return False
        texts.append(rect)
        return True

    def stub(pin,net):
        ref,a,b = pin
        for length in (exits[tuple(a)],30,50,80,110,150,200,260,340,460):
            end = [x+(y-x)*length/30 for x,y in zip(a,b)]
            if clear([a,end],net,{ref}) and label(end,net):
                routes.append([net,[a,end],True])
                reserve([a,end],net)
                return
        raise ValueError('图面冲突 标签遮挡 '+ref+' '+net)

    # Reserve every pin exit, including deliberate open circuits.
    for (x,y),net in points.items():
        tracks.append((net,[x,y,x,y]))
    exits = {}
    lanes = defaultdict(list)
    for net,pins in ends.items():
        for ref,a,b in pins:
            if a[0]==b[0]:
                lanes[ref,a[1],b[1]].append((a[0],6*len(net)))
    for (_,y,_),lane in lanes.items():
        for x,width in sorted(lane,reverse=True):
            exits[x,y] = max([30]+[exits[u,y]+20 for u,_ in lane if x<u<=x+width])
    for net,pins in ends.items():
        for ref,a,b in pins:
            if not clear([a,b],net,{ref}):
                raise ValueError('图面冲突 '+ref+' '+net)
            length = exits.setdefault(tuple(a),max(30,10+10*ceil(6*len(net)/10)) if b[0]<a[0] else 30)
            end = [x+(y-x)*length/30 for x,y in zip(a,b)]
            reserve([a,end],net)
            # Prevent earlier detours from consuming the last readable label position.
            tracks.append((net,label_box(end,net)))

    def pair(pins,net,need_label):
        (_,a,b),(_,z,c) = pins
        options = []
        for middle in _paths(b,c):
            path = compact([a,*middle,z])
            if path and clear(middle,net,set()):
                cost = sum(distance(u,v) for u,v in zip(path,path[1:]))+40*(len(path)-2)
                options.append((cost,middle,path))
        for cost,middle,path in sorted(options):
            # Include exits and bends. Nearby exit points alone can hide a
            # long detour around another symbol.
            if prefer_short and cost > limit:
                break
            if need_label:
                # Use an interior vertex, never a label on the remote pin itself.
                if label(b,net):
                    path = [a,b] + [p for i,p in enumerate(middle[1:],1) if p!=middle[i-1]] + [z]
                elif label(c,net):
                    rev = middle[::-1]
                    path = [z,c] + [p for i,p in enumerate(rev[1:],1) if p!=rev[i-1]] + [a]
                else:
                    continue
            routes.append([net,path,need_label])
            reserve(path,net)
            return True
        return False

    def branch(pins,net,need_label):
        options = []
        for tree in _trees(pins):
            if any(not clear(line,net,set()) for line in tree[:-len(pins)]):
                continue
            if any(not clear([b,line[-1]],net,set()) for (_,_,b),line in zip(pins,tree[-len(pins):])):
                continue
            score = sum(distance(a,b) for line in tree for a,b in zip(line,line[1:]))
            options.append((score+40*sum(len(line)-2 for line in tree),tree))
        for cost,tree in sorted(options):
            if prefer_short and cost > limit*(len(pins)-1):
                break
            before = len(texts)
            index = None
            if need_label:
                index = next((i for i,line in enumerate(tree) if label(line[1],net)),None)
                if index is None:
                    continue
            if native_labels and not all(label(label_point(line,False,True),net)
                                         for i,line in enumerate(tree) if i!=index):
                # Only this tree is tentative. Keep previously routed nets and pin exits.
                del texts[before:]
                continue
            for i,line in enumerate(tree):
                routes.append([net,line,i==index])
                reserve(line,net)
            return True
        return False

    priority = {'feedback':0,'control':1,'differential':2,'bus':2,'signal':3,'power':4,'ground':4}
    for net in sorted(ends,key=lambda n:(priority.get(types.get(n),5),natural(n))):
        pins = ends[net]
        total = len(ir.get('nets',{}).get(net,pins))
        kind = types.get(net)
        limit = {'feedback':680,'control':500,'power':220,'ground':220}.get(kind,420)
        remaining = pins.copy()
        while remaining:
            local = [remaining.pop(0)]
            if not stubs and len({r for r,_,_ in pins})>1:
                candidates = remaining.copy()
                if prefer_short:
                    candidates.sort(key=lambda p:(distance(local[0][2],p[2]),natural(p[0]),p[1]))
                for pin in candidates:
                    if len(local)<8 and all(distance(pin[2],p[2])<=limit for p in local):
                        local.append(pin)
                        remaining.remove(pin)
            visible = total>len(local) or kind in ('power','ground','bus','differential')
            if len(local)>=3 and branch(local,net,visible):
                continue
            # The Source wire API supplies a visible midpoint name even on
            # local pairs. Reserve an explicit safe anchor before routing.
            if len(local)==2 and pair(local,net,visible or native_labels):
                continue
            for pin in local:
                stub(pin,net)
    return routes,nc
