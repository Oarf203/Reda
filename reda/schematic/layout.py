"""Topology traversal, page packing and orthogonal routes in editor coordinates."""
from collections import Counter,defaultdict
from math import ceil
from reda.components import number,verify_device


def groups(ir, capacity=20):
    if type(capacity)!=int or not 1<=capacity<=36:
        raise ValueError('每页器件数须为 1–36')
    components=ir['components']
    graph=defaultdict(Counter)
    for pins in ir['nets'].values():
        refs={p.split('.')[0] for p in pins}
        for a in refs:
            for b in refs-{a}:
                graph[a][b]+=1/len(refs)
    remaining=set(components)
    pages=[]
    while remaining:
        current=[]
        while remaining and len(current)<capacity:
            def score(r):
                return (bool(current and components[current[-1]]['group']==components[r]['group']),
                        sum(graph[r][q] for q in current),sum(graph[r].values()))
            r=max(sorted(remaining),key=score)
            if current and components[r]['group']!=components[current[-1]]['group']:
                break
            current.append(r)
            remaining.remove(r)
        pages.append(current)
    if len(pages)>32:
        raise ValueError('超过 32 页')
    return pages


def place(ir,refs,devices,spacing=120):
    result,boxes=[],{}
    x,y,height=100,1000,0
    for i,ref in enumerate(refs):
        part=ir['components'][ref]['chosen']
        d=devices.get(part['code'],{})
        verify_device(part,d)
        b=d['box']
        left,bottom,right,top=[b.get(k) for k in ('minX','minY','maxX','maxY')]
        if not all(map(number,(left,bottom,right,top))) or left>right or bottom>top:
            raise ValueError('符号几何无效')
        w,h=ceil(max(right-left,8*len(d['mpn']),100)),ceil(max(top-bottom,60))
        if i and x+w>1550:
            x,y,height=100,y-height-spacing,0
        ax,ay=round((x-left)/10)*10,round((y-top)/10)*10
        boxes[ref]=[ax+left,ay+bottom,ax+right,ay+top]
        result.append([ref,d['code'],ax,ay,d['device']])
        x+=w+spacing
        height=max(height,h)
    return result,boxes


DIR={'left':(-1,0),'right':(1,0),'top':(0,1),'bottom':(0,-1)}


def intersects(a,b,rect):
    x,y=a
    u,v=b
    l,t,r,h=rect
    return max(x,u)>=l and min(x,u)<=r and max(y,v)>=t and min(y,v)<=h


def route(ir,geometry,boxes,stubs=False):
    ends=defaultdict(list)
    nc=[]
    if set(geometry)!=set(boxes):
        raise ValueError('放置后位号不全')
    for ref,item in geometry.items():
        comp=ir['components'][ref]
        if len(item['pins'])!=len(comp['pins']):
            raise ValueError('引脚数量错误 '+ref)
        seen=set()
        for p in item['pins']:
            n=str(p['pinNumber'])
            if n in seen or n not in comp['pins'] or (p.get('pinName') or n)!=comp['pin_names'][n]:
                raise ValueError('引脚功能变化 '+ref+'.'+n)
            seen.add(n)
            net=comp['pins'][n]
            if not net:
                nc.append([item['primitiveId'],p['pinId']])
                continue
            side=DIR.get(str(p['side']).lower())
            x,y=p['x'],p['y']
            if not side or not number(x) or not number(y):
                raise ValueError('引脚朝向或坐标无效')
            ends[net].append((ref,[x,y],[x+30*side[0],y+30*side[1]]))
    routes,tracks=[],[]
    def clear(line,net,owners):
        for a,b in zip(line,line[1:]):
            if any(intersects(a,b,box) for ref,box in boxes.items() if ref not in owners):
                return False
            if any(n!=net and intersects(a,b,rect) for n,rect in tracks):
                return False
        return True
    def add(line,net):
        for (x,y),(u,v) in zip(line,line[1:]):
            tracks.append((net,[min(x,u),min(y,v),max(x,u),max(y,v)]))
        routes.append([net,line,True])
    # Reserve local exits first, so a direct connection cannot block a later pin.
    for net,pins in ends.items():
        for ref,a,b in pins:
            if not clear([a,b],net,{ref}):
                raise ValueError('图面冲突 '+ref+' '+net)
            add([a,b],net)
    routes.clear()
    for net,pins in ends.items():
        if not stubs and len(pins)==2:
            (r,a,b),(s,z,c)=pins
            if r!=s and abs(b[0]-c[0])+abs(b[1]-c[1])<=480:
                for m in ([b[0],c[1]],[c[0],b[1]]):
                    if clear([b,m,c],net,set()):
                        path=[a,b]
                        for pt in (m,c,z):
                            if pt!=path[-1]:
                                path.append(pt)
                        add(path,net)
                        routes[-1][2]=False
                        break
                else:
                    path=None
                if path:
                    continue
        for _,a,b in pins:
            add([a,b],net)
    return routes,nc
