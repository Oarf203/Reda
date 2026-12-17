"""Generate a logical candidate, then verify against original instance pin assignments."""
from collections import Counter
import re

from reda.checks import electrical, topology


def generate(design,selected,models):
    numbers = Counter()
    refs,records,rails,rules = {},{},{},{}
    targets = {dst:src for src,dst in design['connections']}
    for key,part in sorted(design['components'].items()):
        alias,ref = key.split('.',1)
        prefix = re.match('[a-zA-Z]+',ref)
        if not prefix:
            raise ValueError('无法重新编号 '+key)
        prefix = prefix[0].upper()
        numbers[prefix] += 1
        new = refs[key] = prefix+str(numbers[prefix])
        props = {'Designator':new,'Manufacturer Part':part.get('mpn',''),'Value':part.get('value',''),
                 'FootprintName':part.get('package') or part.get('footprint_name','')}
        names = part.get('pin_names') or {}
        records[new] = dict(props=props,pinInfoMap={p:dict(net=n,name=names.get(p,''))
                            for p,n in part['pins'].items()})
    for alias,m in selected.items():
        ir = models[m['source']]
        for net in m['nets']:
            local = alias+'.'+net
            dest = targets.get(local,local)
            if dest!=local:
                continue
            voltage = ir['rails'].get(net)
            port = m['ports'].get(net)
            if port and port['type'] in ('power','ground'):
                lo,hi = port['voltage']
                if voltage and (lo>voltage[0] or hi<voltage[1]):
                    raise ValueError(local+' 输出声明未覆盖原工程电压')
                if port['type']=='ground' and (lo or hi):
                    raise ValueError(local+' 地端电压不为零')
                voltage = port['voltage']
            if voltage is not None:
                rails[dest] = voltage
        for c in m['checks']:
            model = c['model']
            if c['status']!='pass' or electrical._builtin(model):
                continue
            rule = ir['datasheets'][model]
            if rules.setdefault(model,rule)!=rule:
                raise ValueError(model+' 手册约束冲突')
    profile = dict(rails_v=rails,source='Reda module snapshots and declared interfaces',datasheets=rules)
    return dict(components=records),profile,refs


def verify(document,profile,refs,selected,connections):
    circuit = topology.from_netlist(document,profile)
    wanted = {a+'.'+r for a,m in selected.items() for r in m['components']}
    if wanted!=refs.keys() or len(wanted)!=len(circuit.parts) or set(refs.values())!=circuit.parts.keys():
        raise ValueError('回读器件清单不符')
    links = {dst:src for src,dst in connections}
    count = 0
    for alias,m in selected.items():
        for ref,part in m['components'].items():
            new = refs[alias+'.'+ref]
            actual = circuit.parts[new]
            if (actual['mpn']!=part.get('mpn','') or actual['value']!=part.get('value','') or
                    actual['footprint_name']!=(part.get('package') or part.get('footprint_name',''))):
                raise ValueError(new+' 回读物料不符')
            pins = {}
            for pin,name in part['pins'].items():
                local = alias+'.'+name
                pins[pin] = links.get(local,local) if name else ''
                count += 1
            if not pins or circuit.pins[new]!=pins:
                raise ValueError(new+' 回读引脚网络不符')
    issues = [c['ref']+' '+c['reason'] for c in circuit.checks if c['status']!='pass']
    if issues:
        raise ValueError('组合供电检查未通过 · '+' / '.join(issues))
    return dict(status='PASS',pins=count,nets=len(circuit.nets),components=len(circuit.parts),
                constraints=circuit.checks,branches=circuit.branches,scope='网表回读、物料及已知供电约束')
