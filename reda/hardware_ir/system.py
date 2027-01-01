"""Versioned, declared system interfaces over observed Hardware IR pin assignments."""
from graphlib import CycleError, TopologicalSorter

from reda.core.contracts import check_status
from reda.checks.electrical import _interval
from reda.core.digest import fingerprint
from reda.core.jsonio import mapping


def _label(text):
    if not isinstance(text, str) or not text or text.strip()!=text or len(text)>160:
        raise ValueError('名称或依据须为 1–160 字符且无首尾空白')
    return text


def _names(values):
    if not isinstance(values,list) or len(values)>256 or len({_label(v) for v in values})!=len(values):
        raise ValueError('需要不重复的名称列表，最多 256 项')
    return values


def _table(values, name):
    rows = mapping(values,name)
    _names(list(rows))
    return rows


def _endpoint(model, owners, pin):
    ref, _, number = _label(pin).rpartition('.')
    if not number or ref not in owners:
        raise ValueError('端口必须使用已声明模块中的位号.引脚：'+pin)
    part = model['components'].get(ref,{})
    return dict(module=owners[ref],ref=ref,pin=pin,mpn=part.get('mpn'),
                actual_net=part.get('pins',{}).get(number))


def _interface(model, owners, net, rule, used, failures, unknown):
    if (not isinstance(rule,dict) or set(rule)-{'kind','driver','loads','voltage','basis'}
            or rule.get('kind') not in ('power','signal') or 'driver' not in rule):
        raise ValueError(net+' 需指定 power 或 signal、驱动引脚和接收端')
    driver = _endpoint(model,owners,rule['driver'])
    loads = _table(rule.get('loads'),net+' loads')
    targets = [_endpoint(model,owners,pin) for pin in loads]
    for end in [driver,*targets]:
        pin = end['pin']
        if pin in used:
            raise ValueError('端口重复声明：'+pin)
        used.add(pin)
        if end['actual_net']!=net:
            failures.append(f"{pin} 应接 {net}，实际为 {end['actual_net'] or '未接或缺失'}")
    basis = rule.get('basis')
    if basis is None:
        unknown.append(net+' 缺少方向与限值依据')
    else:
        _label(basis)
    voltage = rule.get('voltage')
    rail = model['rails'].get(net)
    if voltage is None:
        unknown.append(net+' 缺少驱动电压范围')
    else:
        low,high = _interval(voltage)
        if rail is not None and (rail[0]<low or rail[1]>high):
            failures.append(net+' 工程电源范围超出声明范围')
    for target in targets:
        pin = target['pin']
        span = loads[pin]
        target['accepts'] = span
        if span is None:
            unknown.append(pin+' 缺少输入限值')
            continue
        low,high = _interval(span)
        for out in (voltage,rail):
            if out is not None and (out[0]<low or out[1]>high):
                failures.append(f'{net} → {pin} 电压不兼容：{out} V 超出 {span} V')
                break
    omitted = sorted(set(model['nets'].get(net,()))-{driver['pin'],*loads})
    return dict(kind=rule['kind'],driver=driver,loads=targets,voltage=voltage,rail=rail,basis=basis,
                other_pins=omitted)


def assess(model, system):
    """A PASS only covers declared ports, not the board or the truth of a cited limit."""
    if not isinstance(system,dict) or set(system)-{'required','modules','links'}:
        raise ValueError('整机声明仅支持 required、modules 和 links')
    required = _names(system.get('required'))
    if not required:
        raise ValueError('至少声明一个必需模块')
    modules = _table(system.get('modules'),'modules')
    failures,unknown,owners = [],[],{}
    for name in required:
        if name not in modules:
            failures.append('缺少必需模块 '+name)
    for name,refs in modules.items():
        if not _names(refs):
            raise ValueError(name+' 缺少模块位号')
        for ref in refs:
            if ref in owners:
                raise ValueError(ref+' 归属多个模块')
            owners[ref] = name
            if ref not in model['components']:
                failures.append(f'{name} 缺少器件 {ref}')
    used = set()
    links = {net:_interface(model,owners,net,rule,used,failures,unknown)
             for net,rule in _table(system.get('links'),'links').items()}
    connected = {owners[pin.rpartition('.')[0]] for pin in used}
    for name in required:
        if name in modules and name not in connected:
            unknown.append(name+' 缺少接口声明')
    if model['baseline']['failures']:
        failures.append('工程基线存在冲突，请复核 baseline')
    return dict(schema='reda.system.v1',snapshot=model['snapshot'],source=model['source'],
                revision=fingerprint(system),declaration=system,links=links,
                power_domains=[n for n,v in links.items() if v['kind']=='power'],
                baseline=model['baseline'],failures=failures,unknown=unknown,
                status=check_status(failures, unknown),
                scope='仅核对声明的模块、引脚、同网关系与电压，不证明驱动方向或实物性能',
                authorized=False)


def _inputs(model, refs, nets):
    """Fingerprint endpoint parts too: swapping a driver need not rename a net."""
    endpoints = {pin.rpartition('.')[0] for n in nets for pin in model['nets'].get(n,())}
    rules = {r['ref']:r for r in model['constraints']}
    parts = {}
    for ref in refs|endpoints:
        part = model['components'].get(ref,{})
        manual = model['manual_evidence'].get(part.get('mpn','').strip().upper())
        parts[ref] = fingerprint([part,model['bom'].get(ref),rules.get(ref),manual])
    wires = {}
    for net in nets:
        pins = {p:parts[p.rpartition('.')[0]] for p in model['nets'].get(net,())}
        wires[net] = fingerprint([pins,model['rails'].get(net)])
    return parts,wires


def impact(before, after, reviews):
    rows = _table(reviews,'reviews')
    dependencies = {}
    for name,row in rows.items():
        if not isinstance(row,dict) or set(row)-{'refs','nets','after','stage_key','evidence'}:
            raise ValueError(name+' 复核依赖字段无效')
        deps = _names(row.get('after',[]))
        refs,nets = _names(row.get('refs',[])),_names(row.get('nets',[]))
        if (not (refs or nets or deps) or set(deps)-rows.keys()
                or set(refs)-before['components'].keys() or set(nets)-before['nets'].keys()):
            raise ValueError(name+' 需要有效的基线位号、网络或前置复核项')
        for key in ('stage_key','evidence'):
            if key in row:
                _label(row[key])
        dependencies[name] = deps
    try:
        order = list(TopologicalSorter(dependencies).static_order())
    except CycleError as exc:
        raise ValueError('复核依赖成环') from exc
    all_refs = {r for row in rows.values() for r in row.get('refs',[])}
    all_nets = {n for row in rows.values() for n in row.get('nets',[])}
    a,b = (_inputs(m,all_refs,all_nets) for m in (before,after))
    records,changed,stable = {},[],[]
    for name in order:
        row = rows[name]
        refs,nets = row.get('refs',[]),row.get('nets',[])
        def revision(state,side):
            return fingerprint([{r:state[0][r] for r in refs},{n:state[1][n] for n in nets},
                                {k:records[k][side] for k in dependencies[name]}])
        causes = [k for k in dependencies[name] if k in changed]
        parts = [r for r in refs if a[0][r]!=b[0][r]]
        wires = [n for n in nets if a[1][n]!=b[1][n]]
        dirty = bool(causes or parts or wires)
        (changed if dirty else stable).append(name)
        records[name] = dict(status='RECHECK' if dirty else 'UNCHANGED',changed_refs=parts,
                             changed_nets=wires,upstream=causes,stage_key=row.get('stage_key'),
                             evidence=row.get('evidence'),before=revision(a,'before'),after=revision(b,'after'))
    return dict(recheck=changed,unchanged=stable,items=records,dependencies=reviews,
                scope='仅限声明的依赖，未变化不代表已通过或可以沿用签认')
