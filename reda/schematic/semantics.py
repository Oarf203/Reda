"""Bounded semantic hints for the native renderer. Never derive wiring from hints."""
import re
from collections import defaultdict
from reda.core.arguments import reject_if, require
from reda.components import number, passives
from reda.checks import divider
from reda.pipeline.prerequisites import current_divider
from reda.core.digest import fingerprint
from reda.hardware_ir.expansion import expand

SUPPLY = re.compile(r'(?:[ADP]?V(?:CC|DD|SS|IN|BAT|BUS|REF|\d+V?\d*)|[ADPS]?GND|GROUND|RTN|HVRET|VSS[A-Z]?|[35]V)\d*$')
FEEDBACK = re.compile(r'(?:FB|VFB|FEEDBACK|SENSE|COMP)\d*$')
KINDS = {'signal', 'feedback', 'power', 'ground', 'control', 'bus', 'differential'}
ROLES = {'input', 'core', 'output', 'feedback', 'decoupling', 'control'}


def natural(name):
    return tuple(int(s) if s.isdigit() else s for s in re.split(r'(\d+)', name))


def compile_design(design, root):
    """Keep drawing-only hints out of the physical hierarchy compiler."""
    physical = {k:v for k,v in design.items() if k not in ('schematic','requirements','divider_revision')}
    ir = expand(physical,root)
    if 'requirements' in design:
        ir['requirements'] = design['requirements']
        passives.check(ir)
    result = current_divider(root)
    if 'divider_revision' in design and (not result or design['divider_revision']!=result['revision']):
        raise ValueError('分压复算条件已变化，请按最新调研重新准备设计')
    if result:
        divider.bind(ir,result['inputs'])
        ir['divider_revision'] = result['revision']
        ir['requirements'] = passives.merge(ir.get('requirements',{}),result['requirements'])
        passives.check(ir)
    if 'schematic' not in design:
        if len(physical)!=len(design):
            ir['snapshot'] = fingerprint(design)
        return ir
    hints = design['schematic']
    reject_if(not isinstance(hints, dict) or hints.keys() - {'symbols', 'nets', 'reflow'}, '原理图约束格式无效')
    if 'reflow' in hints:
        refs = hints['reflow']
        reject_if(type(refs) is not list or not refs or
                  any(type(r) is not str or r not in ir['components'] for r in refs)
                  or len(set(refs)) != len(refs), '局部重排需要非空、无重复的已知位号列表')
        ir['reflow'] = sorted(refs, key=natural)
    symbols, nets = hints.get('symbols', {}), hints.get('nets', {})
    require(isinstance(symbols, dict) and isinstance(nets, dict), '原理图约束缺少对象')
    for ref, item in symbols.items():
        if ref not in ir['components'] or not isinstance(item, dict) or item.keys()-{'role','locked','x','y','anchor'}:
            raise ValueError('未知原理图器件或约束 '+ref)
        if 'role' in item and item['role'] not in ROLES:
            raise ValueError('器件角色无效 '+ref)
        if type(item.get('locked', False)) != bool or (item.get('locked') or 'x' in item or 'y' in item) and not all(
                number(item.get(k)) and abs(item[k]) <= 1e6 for k in ('x','y')):
            raise ValueError('缺少锁定坐标或原稿坐标 '+ref)
        comp = ir['components'][ref]
        if 'anchor' in item:
            owner = ir['components'].get(item['anchor'])
            if not owner or item['anchor']==ref or owner['group']!=comp['group'] or not (
                    set(owner['pins'].values()) & set(comp['pins'].values()) - {''}):
                raise ValueError('关联器件无同组连接 '+ref)
        comp.update(item)
    for net, rule in nets.items():
        if net not in ir['nets'] or not isinstance(rule, dict) or rule.keys()-{'kind','scope','domain','drivers'}:
            raise ValueError('未知网络或约束 '+net)
        if rule.get('kind','signal') not in KINDS or rule.get('scope','auto') not in ('auto','page','project'):
            raise ValueError('网络类别或作用域错误 '+net)
        if 'domain' in rule and (not isinstance(rule['domain'], str) or not rule['domain'].strip()):
            raise ValueError('缺少电源域 '+net)
        drivers = rule.get('drivers', [])
        if not isinstance(drivers, list) or len(set(drivers))!=len(drivers) or set(drivers)-set(ir['nets'][net]):
            raise ValueError('方向端点错误 '+net)
    ir.update(snapshot=fingerprint(design), net_rules=nets)
    return ir


def direction(name):
    token = name.upper().split('_')[-1]
    if re.fullmatch(r'(?:OUT|DOUT|TX|TXD|Q|VOUT|DO)\d*[PN+-]?', token):
        return 'out'
    if re.fullmatch(r'(?:IN|DIN|RX|RXD|DI|VIN|FB|EN)\d*[PN+-]?', token):
        return 'in'
    return 'unknown'


def kinds(ir):
    result = {}
    for net, pins in ir.get('nets', {}).items():
        token = net.upper().split('_')[-1]
        funcs = [ir['components'][ref]['pin_names'][n].upper().split('_')[-1]
                 for ref,n in (p.split('.') for p in pins)]
        if FEEDBACK.fullmatch(token) or any(map(FEEDBACK.fullmatch, funcs)):
            kind = 'feedback'
        elif SUPPLY.fullmatch(token) or any(map(SUPPLY.fullmatch, funcs)):
            kind = 'ground' if re.search('GND|GROUND|RET|RTN|VSS', token) else 'power'
        elif token in ('EN','RESET','NRST','CTRL','ENABLE'):
            kind = 'control'
        elif re.search(r'(_[PN]|[+-])$', net):
            kind = 'differential'
        elif re.search(r'\d+$', net):
            kind = 'bus'
        else:
            kind = 'signal'
        result[net] = ir.get('net_rules', {}).get(net, {}).get('kind', kind)
    return result


def topology(ir):
    """Return roles, local support owners and directed main-path edges."""
    parts = ir['components']
    types = kinds(ir)
    roles, anchors, edges = {}, {}, set()
    for ref, comp in parts.items():
        tags = {types[n] for n in comp['pins'].values() if n}
        role = 'core'
        if ref.startswith(('R','C','L')) and 'feedback' in tags:
            role = 'feedback'
        elif ref.startswith('C') and tags & {'power','ground'} and len(tags) <= 2:
            role = 'decoupling' if tags <= {'power','ground'} else 'control'
        elif ref.startswith('R') and 'control' in tags:
            role = 'control'
        roles[ref] = comp.get('role', role)
    candidates = defaultdict(dict)
    for net, pins in ir['nets'].items():
        refs = {p.split('.')[0] for p in pins}
        local = types[net] in ('feedback','control')
        drivers = set(ir.get('net_rules',{}).get(net,{}).get('drivers',[]))
        if not drivers:
            drivers = {p for p in pins for r,n in [p.split('.')]
                       if direction(parts[r]['pin_names'][n])=='out' or roles[r]=='input'}
        driving_refs = {p.split('.')[0] for p in drivers}
        for ref in refs:
            if roles[ref] in ('feedback','decoupling','control'):
                for r in refs-{ref}:
                    if roles[r]=='core' and parts[r]['group']==parts[ref]['group']:
                        score = (local, types[net]!='ground', r.startswith(('U','Q')), len(parts[r]['pins']))
                        candidates[ref][r] = max(score, candidates[ref].get(r, ()))
            elif not local and types[net] not in ('power','ground'):
                for r in driving_refs:
                    if r!=ref and roles[r] in ('input','core','output'):
                        edges.add((r,ref))
    for ref, choices in candidates.items():
        anchors[ref] = max(sorted(choices,key=natural),key=choices.get)
    for ref, comp in parts.items():
        if comp.get('anchor'):
            anchors[ref] = comp['anchor']
    reject_if(anchors.keys() & set(anchors.values()), '关联器件不能循环或嵌套')
    return roles, anchors, edges


def port_index(ir, pages):
    sheet = {ref:i for i,refs in enumerate(pages,1) for ref in refs}
    reject_if(set(sheet)!=set(ir['components']) or len(sheet)!=sum(map(len,pages)), '分页位号缺失或重复')
    result = {}
    types = kinds(ir)
    for net in sorted(ir['nets'],key=natural):
        rule = ir.get('net_rules',{}).get(net,{})
        ports = defaultdict(list)
        for pin in sorted(ir['nets'][net],key=natural):
            ref,n = pin.split('.')
            flow = direction(ir['components'][ref]['pin_names'][n])
            if rule.get('drivers'):
                flow = 'out' if pin in rule['drivers'] else 'in'
            ports[sheet[ref]].append(dict(pin=pin, direction=flow))
        scope = rule.get('scope','auto')
        if scope not in ('auto','page','project'):
            raise ValueError('标签作用域不明 '+net)
        if len(ports)>1 and scope=='page':
            raise ValueError('页内网络跨页重名 '+net)
        if len(ports)>1 and 'reflow' in ir and scope!='project':
            raise ValueError('跨页端口须明确 project 标签作用域 '+net)
        result[net] = dict(kind=types[net],domain=rule.get('domain', net),
                           scope='project' if len(ports)>1 else rule.get('scope','page').replace('auto','page'),
                           pages=[dict(page=i, endpoints=ports[i]) for i in sorted(ports)])
    return result
