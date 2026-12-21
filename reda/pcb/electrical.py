"""Declared electrical layout constraints. All distances are geometric proxies in mil."""
from collections import defaultdict
import heapq
import math

from reda.hardware_ir.document import number, require
from .geometry import rectangle


def validate(rows,ir):
    require(isinstance(rows,list) and len(rows)<=32,'电气布局规则最多 32 条')
    validated=[]
    for row in rows:
        require(isinstance(row,dict) and isinstance(row.get('source'),str)
                and 0<len(row['source'].strip())<=160,'电气布局规则需要来源')
        kind = row.get('kind')
        if kind=='isolation':
            require(set(row)=={'kind','source','area'},'隔离区需指定矩形 area')
            rectangle(row['area'])
        elif kind in ('loop','bypass'):
            refs = row.get('refs')
            require(set(row)=={'kind','source','refs','max_mil'} and isinstance(refs,list)
                    and 2<=len(refs)<=(2 if kind=='bypass' else 16) and all(isinstance(k,str) and k in ir['components'] for k in refs)
                    and len(set(refs))==len(refs),'回路需指定 2–16 个不同的有效位号')
        elif kind in ('sense','timing'):
            require(set(row)=={'kind','source','net','max_mil'} and isinstance(row['net'],str)
                    and len(ir['nets'].get(row['net'],()))>=2,'采样或时序长度约束需指定至少两个引脚的网络')
        elif kind=='pin_loop':
            row=_pin_loop(row,ir)
        else:
            raise ValueError('未知电气布局规则')
        if kind!='isolation':
            require(0<number(row['max_mil'])<=1e7,'电气布局长度上限无效')
        validated.append(row)
    return validated


def _pin_loop(row,ir):
    """Bind both ends to the input netlist, never to names inferred from the candidate."""
    require(set(row)=={'kind','source','supply','return_pins','max_mil'},'供回回路需明确两组引脚')
    for key in ('supply','return_pins'):
        pair=row[key]
        require(isinstance(pair,list) and len(pair)==2 and all(
                isinstance(pin,str) and pin.rpartition('.')[0] in ir['components']
                and pin.rpartition('.')[2].strip() for pin in pair),'供回引脚需为两个 位号.引脚')
    pins=row['supply']+row['return_pins']
    refs=[p.rpartition('.')[0] for p in pins]
    require(len(set(pins))==4 and len(set(refs[:2]))==2 and set(refs[:2])==set(refs[2:]),
            '供回路径需要同一对器件的四个不同引脚')
    bindings={}
    for net,endpoints in ir['nets'].items():
        for endpoint in endpoints:
            label=endpoint if isinstance(endpoint,str) else '.'.join(endpoint)
            if label in pins:
                require(label not in bindings,'供回引脚映射不唯一')
                bindings[label]=net
    require(len(bindings)==4,'供回引脚未进入网表')
    a,b,c,d=(bindings[p] for p in pins)
    require(a and c and a==b and c==d and a!=c,'供回引脚网络不匹配')
    return dict(row,refs=refs[:2],supply_net=a,return_net=c)


def perimeter(refs,locations):
    return sum(math.dist(locations[a],locations[b]) for a,b in zip(refs,refs[1:]+refs[:1]))


def loop_length(item,locations):
    refs=item['refs']
    if item['kind']=='bypass':
        return math.dist(locations[refs[0]],locations[refs[1]])
    return perimeter(refs,locations)


def _pin_index(pads):
    index=defaultdict(list)
    for pad in pads:index[pad.ref+'.'+pad.pin].append(pad)
    return index


def _legs(row,index):
    for key,net in (('supply',row['supply_net']),('return_pins',row['return_net'])):
        pins=row[key]
        if any(len(index[p])!=1 or index[p][0].net!=net for p in pins):
            yield key,net,None
        else:
            yield key,net,[index[p][0] for p in pins]


def pin_loop_issues(board,rows):
    """A straight-line lower bound can reject a placement, never certify it."""
    loops=[row for row in rows if row['kind']=='pin_loop']
    if not loops:return []
    index=_pin_index(board.pads())
    issues=[]
    for row in loops:
        legs=[pair for _,_,pair in _legs(row,index)]
        if not all(legs):
            issues.append('供回引脚映射缺失或冲突 · '+row['source'])
        elif sum(math.dist(a.center,b.center) for a,b in legs)>row['max_mil']+1e-7:
            issues.append('当前位置供回引脚距离下界超限 · '+row['source'])
    return issues


def preference(board,ref,rows):
    # Rank violations before wire length. Final audit checks the whole variant.
    loops = [item for item in rows if item['kind'] in ('loop','bypass') and ref in item['refs']]
    senses = [(item['net'],item['max_mil']) for item in rows if item['kind'] in ('sense','timing')]
    x,y = board.parts[ref]
    pads = board.pads()
    limits = []
    pin_loops=[]
    critical=[item for item in rows if item['kind']=='pin_loop' and ref in item['refs']]
    if critical:index=_pin_index(pads)
    for item in critical:
        legs=[pair for _,_,pair in _legs(item,index)]
        if all(legs):pin_loops.append((legs,item['max_mil']))
    for net,maximum in senses:
        local = [(p.center[0]-x,p.center[1]-y) for p in pads if p.ref==ref and p.net==net]
        others = [p.center for p in pads if p.ref!=ref and p.net==net]
        if local and others:
            # Axis extremes bound the span without a quadratic pad-pair scan per position.
            for axis in (0,1):
                offsets = [p[axis] for p in local]
                fixed = [p[axis] for p in others]
                limits.append((axis,min(offsets),max(offsets),min(fixed),max(fixed),maximum))
    def penalty(a,b):
        score = 0
        for item in loops:
            refs = item['refs']
            locations = {k:board.parts[k] if k!=ref else (a,b) for k in refs}
            score += max(0,loop_length(item,locations)-item['max_mil'])
        if pin_loops:
            def location(p):
                if p.ref!=ref:return p.center
                return p.center[0]+a-x,p.center[1]+b-y
            for legs,maximum in pin_loops:
                span=sum(math.dist(location(u),location(v)) for u,v in legs)
                score+=max(0,span-maximum)
        for axis,lo,hi,left,right,maximum in limits:
            center = (a,b)[axis]
            span = max(center+hi,right)-min(center+lo,left)
            score += max(0,span-maximum)
        return score
    return penalty


def _path_length(lines,pair):
    """Shortest explicit same-layer centerline path. No inference from copper proximity."""
    start,end=pair
    graph=defaultdict(list)
    for line in lines:
        layer=line.layers[0]
        a,b=line.path
        length=math.dist(a,b)
        graph[layer,a].append((length,(layer,b)))
        graph[layer,b].append((length,(layer,a)))
    queue=[(0,(layer,start.center)) for layer in start.layers if (layer,start.center) in graph]
    heapq.heapify(queue)
    seen=set()
    while queue:
        distance,node=heapq.heappop(queue)
        if node in seen:continue
        seen.add(node)
        layer,point=node
        if layer in end.layers and point==end.center:
            return distance or None
        for length,next_node in graph[node]:
            if next_node not in seen:heapq.heappush(queue,(distance+length,next_node))


def _inspect_pin_loop(board,row,metrics,detail):
    index=_pin_index(board.pads())
    paths={}
    missing=[]
    total=0
    for key,net,pair in _legs(row,index):
        path=paths[key]=dict(net=net,pins=row[key],length_mil=None)
        if not pair:
            missing.append(net+' 引脚缺失、重复或网络变化')
            continue
        path['locations']=[list(p.center) for p in pair]
        path['pin_distance_mil']=round(math.dist(pair[0].center,pair[1].center),5)
        if metrics[net]['islands']!=1 or metrics[net]['vias']:
            missing.append(net+' 断开或含未建模过孔路径')
            continue
        length=_path_length((c for c in board.copper if c.net==net and c.kind=='trace'),pair)
        if length is None:
            missing.append(net+' 缺少引脚中心间完整分段路径')
            continue
        path['length_mil']=round(length,5)
        total+=length
    detail.update(paths=paths,length_mil=None,scope='供回引脚间显式走线中心线，不含平面或器件内部回流')
    if missing:
        detail['status']='UNVERIFIED'
        return '供回回路待核对 '+', '.join(missing)
    detail['length_mil']=round(total,5)
    if total>row['max_mil']+1e-7:
        return '供回引脚路径总长超限 '+','.join(row['refs'])


def inspect(board,r,metrics,faults):
    if not r['electrical']:
        return []
    boxes = board.bounds()
    results = []
    for row in r['electrical']:
        kind = row['kind']
        detail = dict(row,status='PASS')
        reason = None
        if kind=='isolation':
            area = rectangle(row['area'])
            hits = {ref for ref,shape in boxes.items() if shape.distance(area)<r['clearance']-1e-7}
            hits.update(c.net or c.ref or '铜箔' for c in board.copper
                        if c.shape.distance(area)<r['clearance']-1e-7)
            detail['hits'] = sorted(hits)
            if hits:
                reason = '隔离区净距不足 '+', '.join(sorted(hits))
        elif kind=='pin_loop':
            reason=_inspect_pin_loop(board,row,metrics,detail)
        elif kind in ('loop','bypass'):
            refs = row['refs']
            detail['locations'] = {k:list(board.parts[k]) for k in refs}
            if any(ref not in boxes for ref in refs):
                reason = '回路缺少焊盘几何 '+','.join(refs)
            else:
                span = loop_length(row,board.parts)
                detail['distance_mil' if kind=='bypass' else 'perimeter_mil'] = round(span,5)
                if span>row['max_mil']+1e-7:
                    reason = ('旁路中心距超限 ' if kind=='bypass' else '器件中心回路周长超限 ')+','.join(refs)
        else:
            net = row['net']
            data = metrics[net]
            detail['locations'] = sorted((dict(ref=p.ref,pin=p.pin,at=list(p.center))
                                          for p in board.pads() if p.net==net),
                                         key=lambda p:(p['ref'],p['pin'],p['at']))
            label = '采样' if kind=='sense' else '时序约束'
            detail['length_mil'] = data['length_mil']
            if data['islands']!=1 or data['pins']<2 or not data['length_mil'] or data['vias']:
                reason = net+' '+label+'路径缺少完整无过孔走线'
            elif data['length_mil']>row['max_mil']:
                reason = net+' '+label+'网络总线长超限'
        if reason:
            if detail['status']=='PASS':detail['status']='FAIL'
            detail['reason']=reason
            faults.add(reason+' · '+row['source'])
        results.append(detail)
    return results
