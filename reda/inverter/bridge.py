"""M-02 and M-08. Infer switch legs from named pins, inspect actual copper separately."""
from collections import defaultdict
from itertools import combinations
from math import dist


def _passive_stages(parts,pins,roles,switches):
    diodes,coils,transformers = [],[],[]
    for ref,p in pins.items():
        if ref.upper().startswith('L') and len(p)==2 and len(set(p.values()))==2 and all(p.values()):
            coils.append((ref,set(p.values())))
        names = roles.get(ref) or parts[ref].get('pin_names') or {}
        by_name = {name.upper():p.get(pin) for pin,name in names.items() if p.get(pin)}
        if ref.upper().startswith('D') and {'A','K'}<=by_name.keys():
            diodes.append((ref,by_name['A'],by_name['K']))
        if ref.upper().startswith('T') and {'P+','P-','S+','S-'}<=by_name.keys():
            transformers.append((ref,by_name))
    if len(switches)*len(diodes)*(len(coils)+len(transformers))>100000:
        return
    for q,(d,g,s) in switches.items():
        for diode,a,k in diodes:
            if k==s and len({d,s,a})==3:
                for coil,ends in coils:
                    if s in ends and not ends.intersection((a,d)):
                        yield dict(kind='buck',refs=[q,diode,coil],node=s)
            if a==d and len({d,s,k})==3:
                for coil,ends in coils:
                    if d in ends and not ends.intersection((s,k)):
                        yield dict(kind='boost',refs=[q,diode,coil],node=d)
            for transformer,n in transformers:
                if n['P-']==d and n['S-']==a and len({d,s,k,a,n['P+'],n['S+']})==6:
                    yield dict(kind='flyback',refs=[q,diode,transformer],node=d)


def identify(parts,pins,roles=None):
    legs,bridges,converters = [],[],[]
    rows = {}
    for ref,part in parts.items():
        names = (roles or {}).get(ref) or part.get('pin_names') or {}
        grouped = defaultdict(set)
        for pin,name in names.items():
            role = {'DRAIN':'D','SOURCE':'S','GATE':'G'}.get(name.upper(),name.upper())
            grouped[role].add(pins[ref].get(pin,''))
        if all(len(grouped[k])==1 for k in 'DGS'):
            d,g,s = (next(iter(grouped[k])) for k in 'DGS')
            if d and g and s and len({d,g,s})==3:
                rows[ref] = (d,g,s)
    if len(rows)>128:
        return dict(legs=[],bridges=[],converters=[],status='UNVERIFIED',reason='功率开关超过 128 个')
    for hi,(vbus,gh,node) in rows.items():
        for lo,(middle,gl,ret) in rows.items():
            if node!=middle or len({vbus,node,ret,gh,gl})!=5:
                continue
            legs.append(dict(high=hi,low=lo,positive=vbus,negative=ret,mid=node,gates=[gh,gl]))
            if len(legs)>128:
                return dict(legs=[],bridges=[],converters=[],status='UNVERIFIED',reason='桥臂歧义过多')
    for a,b in combinations(legs,2):
        if (a['positive'],a['negative'])!=(b['positive'],b['negative']):
            continue
        refs = [a['high'],a['low'],b['high'],b['low']]
        nets = [a['positive'],a['negative'],a['mid'],b['mid'],*a['gates'],*b['gates']]
        if len(set(refs))==4 and len(set(nets))==8:
            bridges.append(dict(kind='full_bridge',refs=refs,rails=nets[:2],outputs=nets[2:4],gates=nets[4:]))
    for leg in legs:
        for ref,p in pins.items():
            if ref.upper().startswith('L') and len(p)==2 and leg['mid'] in p.values():
                other = set(p.values())-{leg['mid'],leg['negative'],leg['positive'],''}
                if other:
                    converters.append(dict(kind='synchronous_buck_or_boost',inductor=ref,
                                           port=next(iter(other)),leg=leg))
    converters.extend(_passive_stages(parts,pins,roles or {},rows))
    return dict(legs=legs,bridges=bridges,converters=converters,
                status='PASS' if len(bridges)==1 else 'UNVERIFIED',
                scope='按 D/G/S 网络识别候选，开关极性、能量方向及驱动时序需另核对')


def layout(project,ir,bridge,limits):
    from reda.pcb.geometry import extract
    from pathlib import Path
    board = extract((project/ir['source']).parent/ir['pcb'],ir)
    copper = defaultdict(list)
    for c in board.copper:
        if c.kind=='trace':
            copper[c.net].append(c)
    unknown,failures,advice = [],[],[]
    lengths,widths = {},{}
    for net in bridge['rails']+bridge['outputs']:
        if not copper[net]:
            unknown.append(net+' 缺少走线，需单独核实覆铜')
            continue
        width = min(c.width for c in copper[net])
        widths[net] = width
        if width<limits['min_width_mil']:
            failures.append(net+' 存在窄段')
            advice.append(dict(net=net,min_width_mil=limits['min_width_mil'],op='widen'))
    for gate in bridge['gates']:
        if not copper[gate]:
            unknown.append(gate+' 无栅极走线')
            continue
        length = sum(dist(*c.path) for c in copper[gate])
        lengths[gate] = length
        if length>limits['max_gate_mil']:
            failures.append(gate+' 栅极走线总长超限')
            advice.append(dict(net=gate,op='shorten',max_length_mil=limits['max_gate_mil']))
    for ref in bridge['refs']:
        if ref not in board.parts:
            unknown.append(ref+' 缺少坐标')
    for high,low in (bridge['refs'][:2],bridge['refs'][2:]):
        if high in board.parts and low in board.parts:
            gap = dist(board.parts[high],board.parts[low])
            if gap>limits['max_pair_mil']:
                failures.append(high+' 与 '+low+' 桥臂中心距超限')
                advice.append(dict(op='cluster',refs=[high,low],gap_mil=gap))
    for sense in limits.get('sense_nets',[]):
        if not copper[sense]:
            unknown.append(sense+' 缺少采样走线')
        for net in bridge['outputs']:
            if any(a.layers==b.layers and a.shape.distance(b.shape)<limits['sense_gap_mil']
                   for a in copper[net] for b in copper[sense]):
                failures.append(sense+' 过于靠近开关节点 '+net)
                advice.append(dict(op='separate',nets=[sense,net]))
    return dict(status='FAIL' if failures else 'UNVERIFIED' if unknown else 'PASS',
                failures=failures,unknown=unknown,advice=advice,widths_mil=widths,gate_lengths_mil=lengths,
                scope='直线铜段和桥臂中心距，不含覆铜载流、热验证及绝缘签认')
