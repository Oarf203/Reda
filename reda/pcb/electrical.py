"""Declared electrical layout constraints. All distances are geometric proxies in mil."""
import math

from reda.hardware_ir.document import number, require
from .geometry import rectangle


def validate(rows,ir):
    require(isinstance(rows,list) and len(rows)<=32,'电气布局规则最多 32 条')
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
        else:
            raise ValueError('未知电气布局规则')
        if kind!='isolation':
            require(0<number(row['max_mil'])<=1e7,'电气布局长度上限无效')


def perimeter(refs,locations):
    return sum(math.dist(locations[a],locations[b]) for a,b in zip(refs,refs[1:]+refs[:1]))


def loop_length(item,locations):
    refs=item['refs']
    if item['kind']=='bypass':
        return math.dist(locations[refs[0]],locations[refs[1]])
    return perimeter(refs,locations)


def preference(board,ref,rows):
    # Rank violations before wire length. Final audit checks the whole variant.
    loops = [item for item in rows if item['kind'] in ('loop','bypass') and ref in item['refs']]
    senses = [(item['net'],item['max_mil']) for item in rows if item['kind'] in ('sense','timing')]
    x,y = board.parts[ref]
    pads = board.pads()
    limits = []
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
        for axis,lo,hi,left,right,maximum in limits:
            center = (a,b)[axis]
            span = max(center+hi,right)-min(center+lo,left)
            score += max(0,span-maximum)
        return score
    return penalty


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
            detail.update(status='FAIL',reason=reason)
            faults.add(reason+' · '+row['source'])
        results.append(detail)
    return results
