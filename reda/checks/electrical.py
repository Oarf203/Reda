"""Nominal passive networks and sourced operating limits for a logical board."""
from fractions import Fraction
import math
import re

from reda.core.arguments import reject_if, require
from reda.core.jsonio import mapping


def passive(text, kind, *, exact=False):
    """Return positive SI values, preserving decimal markings as fractions on request."""
    if not isinstance(text, str):
        return None
    text = re.sub(r'(?<=\d)\s+(?=[a-zA-ZµμΩΩ])', '', text.strip()).replace('µ', 'u').replace('μ', 'u')
    if kind == 'resistor':
        text = re.sub(r'(?:Ω|Ω|ohms?)$', '', text, flags=re.I)
        factors = {'':1, 'R':1, 'r':1, 'k':1e3, 'K':1e3, 'M':1e6, 'm':1e-3}
    else:
        text = text.removesuffix('F').removesuffix('f')
        factors = {'p':1e-12, 'n':1e-9, 'u':1e-6, 'm':1e-3}
    match = re.fullmatch(r'(\d{1,12}(?:\.\d{1,12})?|\.\d{1,12})([a-zA-Z]?)(\d{0,9})', text)
    if not match:
        return None
    number, scale, fraction = match.groups()
    if scale not in factors or (fraction and (not scale or '.' in number)):
        return None
    digits = number + ('.'+fraction if fraction else '')
    value = Fraction(digits)*Fraction(str(factors[scale])) if exact else float(digits)*factors[scale]
    return value if value > 0 else None


def _interval(value):
    reject_if(not isinstance(value, list) or len(value) != 2
              or any(type(v) not in (int, float) or not -1e6 <= v <= 1e6 for v in value)
              or value[0] > value[1], '电压范围应为按升序排列的两个有限数值，单位 V')
    return value


def _label(value):
    require(isinstance(value, str) and value.strip(), '料号、引脚、网络和来源必须是非空文本')
    return value.strip()


def _builtin(model):
    # Only the listed eight-pin packages have this pin map.
    timer = re.fullmatch(r'TLC555([CIQM])(?:D|DR|DRG4|DG4|P|PS|PSR|JG)?', model)
    if timer:
        minimum = {'C':2, 'I':3, 'Q':5, 'M':5}[timer[1]]
        return dict(positive='8', negative='1', supply_v=[minimum,15],
                    source='TI SLFS043K §4、§5.3，TLC555'+timer[1])
    if re.fullmatch(r'TLV9002(?:ID|IDR|IDGKR|IPWR)?', model):
        return dict(positive='8', negative='4', supply_v=[1.8,5.5],
                    source='TI SBOS833R §6、§7.3，TLV9002')


def profile_for(parts, data):
    if not isinstance(data, dict) or data.keys() - {'rails_v','values','source','datasheets'}:
        raise ValueError('无效的拓扑分析配置或未知字段')
    rails, values, specs = (data.get(k,{}) for k in ('rails_v','values','datasheets'))
    require(all(isinstance(d,dict) for d in (rails,values,specs)), '网络范围、器件参数和手册规则应为对象')
    if rails or values or 'source' in data:
        _label(data.get('source'))
    for name, voltage in rails.items():
        _label(name)
        _interval(voltage)
    for ref, value in values.items():
        if ref not in parts:
            raise ValueError(f'找不到补充值对应的器件 {ref}')
        _label(value)
    rules = {}
    for model, entry in specs.items():
        key = _label(model).upper()
        if key in rules or _builtin(key):
            raise ValueError(f'手册规则重复 {model}')
        spec = mapping(entry, key)
        if set(spec) != {'supply_v','positive','negative','source'}:
            raise ValueError(f'{model} 手册规则需提供供电脚、范围和来源')
        _interval(spec['supply_v'])
        if _label(spec['positive']) == _label(spec['negative']) or spec['supply_v'][0] <= 0:
            raise ValueError(f'{model} 供电脚或电压范围无效')
        _label(spec['source'])
        rules[key] = spec
    return rails, values, rules


def supply_checks(circuit, rules):
    checks = []
    for ref, part in circuit.parts.items():
        model = part.get('mpn','').strip().upper()
        rule = _builtin(model) or rules.get(model)
        if not rule:
            if re.fullmatch(r'(U|IC)\d+[A-Z]?', ref, re.I):
                checks.append(dict(ref=ref, model=model, status='unverified', reason='没有匹配的手册规则'))
            continue
        pins = circuit.pins[ref]
        pos, neg = rule['positive'], rule['negative']
        high, low = pins.get(pos), pins.get(neg)
        limits = rule['supply_v']
        check = dict(ref=ref, model=model, status='unverified', source=rule['source'],
                     pins={pos:high,neg:low}, recommended_v=limits)
        checks.append(check)
        if pos not in pins or neg not in pins:
            check['reason'] = '缺少供电脚记录'
        elif not high or not low or high == low:
            check.update(status='fail', reason='供电脚悬空或正负端同网')
        elif high not in circuit.voltages or low not in circuit.voltages:
            check['reason'] = '供电或参考地电压未知'
        else:
            hi, lo = circuit.voltages[high], circuit.voltages[low]
            actual = [hi[0]-lo[1],hi[1]-lo[0]]
            ok = limits[0] <= actual[0] and actual[1] <= limits[1]
            check.update(actual_v=actual, status='pass' if ok else 'fail',
                         reason='供电在推荐范围内' if ok else '供电超出推荐工作范围')
    checks.sort(key=lambda row: {'fail':0,'unverified':1,'pass':2}[row['status']])
    return checks


class Networks:
    def __init__(self, circuit, values):
        self.c = circuit
        self.values = {}
        self.filled = set()
        for ref, kind in circuit.kind.items():
            if kind not in ('resistor','capacitor'):
                if ref in values:
                    raise ValueError(f'{ref} 不是支持的阻容器件')
                continue
            raw = circuit.parts[ref].get('value')
            value = passive(raw, kind)
            if ref in values:
                extra = passive(values[ref], kind)
                if extra is None or (raw and (not value or not math.isclose(value, extra))):
                    raise ValueError(f'{ref} 补充值无效或与器件值冲突')
                if not value:
                    self.filled.add(ref)
                value = extra
            self.values[ref] = value

    def _inputs(self, branch, refs):
        branch['inputs_si'] = {r:self.values[r] for r in refs}
        missing = [r for r in refs if self.values[r] is None]
        filled = sorted(self.filled.intersection(refs))
        if filled:
            branch['supplemented'] = filled
        if missing:
            branch['pending'] = '缺少有效标称值 ' + '、'.join(missing)
        return not missing

    def timer(self, branch, discharge, ramp, charge, chain, caps):
        rb = [r for _,r,_,_ in chain]
        if (len(charge) != 1 or len(caps) != 1 or len(self.c.nets[discharge]) != 3
                or any(len(self.c.nets[n]) != 2 for n, *_ in chain[:-1])
                or any(self.c.kind[p.rsplit('.',1)[0]] == 'capacitor' and p.rsplit('.',1)[0] not in caps
                       for p in self.c.nets[ramp])
                or len(self.c.edges[ramp]) != 1):
            branch['pending'] = '定时网络含额外支路，未套用简单串联公式'
            return
        if not self._inputs(branch, [*charge,*rb,*caps]):
            return
        a, b, cap = self.values[charge[0]], sum(self.values[r] for r in rb), self.values[caps[0]]
        rise = math.log(2)*(a+b)*cap
        fall = math.log(2)*b*cap
        branch.update(formula='T = ln(2) × (RA + 2RB) × C，理想阈值、忽略负载',
                      nominal=dict(ra_ohm=a, rb_ohm=b, rise_s=rise, fall_s=fall,
                                   period_s=rise+fall, frequency_hz=1/(rise+fall)))

    def _arm(self, start, edge):
        """Walk only untapped, two-terminal series junctions."""
        net, ref, *_ = edge
        refs, nets, seen = [ref], [net], {start,net}
        while net not in self.c.rails and len(self.c.nets[net]) == 2 and len(self.c.edges.get(net,())) == 2:
            other = next(e for e in self.c.edges[net] if e[1] != ref)
            net, ref, *_ = other
            if net in seen:
                return None
            seen.add(net)
            nets.append(net)
            refs.append(ref)
        return refs, nets

    def divider(self, node, edges, outputs):
        arms = [self._arm(node,e) for e in edges]
        if not all(arms):
            return
        arms.sort(key=lambda arm: arm[1][-1] in self.c.grounds)
        (upper, high), (lower, low) = arms
        source, ground = high[-1], low[-1]
        if ground not in self.c.grounds or (source not in self.c.supplies and source not in outputs):
            return
        refs = upper + lower
        branch = self.c._add('divider', f'{source} 经电阻链分压到 {node}，按空载估算',
                             refs, [*high,node,*low])
        if not self._inputs(branch, refs):
            return
        a = sum(self.values[r] for r in upper)
        b = sum(self.values[r] for r in lower)
        ratio = b/(a+b)
        result = dict(upper_ohm=a, lower_ohm=b, ratio=ratio)
        branch.update(nominal=result, formula='k = R下 / (R上 + R下)，忽略负载')
        if source in self.c.voltages:
            lo, hi = self.c.voltages[source]
            result.update(output_v=[lo*ratio,hi*ratio], current_a=[lo/(a+b),hi/(a+b)],
                          max_power_w=(max(abs(lo),abs(hi))**2)/(a+b))

    def recognize(self, amps):
        c = self.c
        outputs = {out for _,out,_,_ in amps}
        for node, edges in list(c.edges.items()):
            if node in c.rails or node in outputs:
                continue
            if len(edges) == 2 and (len(c.nets[node]) > 2 or
                                    any(e[0] in c.rails or e[0] in outputs for e in edges)):
                self.divider(node, edges, outputs)
            if len(edges) != 1:
                continue
            end, ref, *_ = edges[0]
            if end in c.rails and any(c.kind[p.rsplit('.',1)[0]] == 'unknown' for p in c.nets[node]):
                up = end in c.supplies
                c._add('pull_up' if up else 'pull_down',
                       f'{ref} 将 {node} 接至 {end}，可能用于{"上拉" if up else "下拉"}',
                       [ref], [node,end])
        for cap, pins in c.pins.items():
            if c.kind[cap] != 'capacitor' or len(pins) != 2 or not all(pins.values()):
                continue
            a,b = sorted(pins.values(), key=lambda n: n in c.grounds)
            if a in c.rails or len(c.edges.get(a,())) != 1:
                continue
            end, resistor, *_ = c.edges[a][0]
            if b in c.grounds and end not in c.rails:
                kind, title = 'rc_lowpass', 'RC 低通候选'
            elif end in c.grounds and b not in c.rails and a != b and not c.edges.get(b):
                kind, title = 'rc_highpass', 'RC 高通候选'
            else:
                continue
            if any(c.kind[p.rsplit('.',1)[0]] in ('555','capacitor') and p.rsplit('.',1)[0] != cap
                   for p in c.nets[a]):
                continue
            branch = c._add(kind, f'{resistor}、{cap} 在 {a} 构成{title}', [resistor,cap], [a,b,end])
            if self._inputs(branch, [resistor,cap]):
                tau = self.values[resistor]*self.values[cap]
                branch.update(formula='τ = RC，fc = 1 / (2πRC)，理想源、空载',
                              nominal=dict(tau_s=tau, cutoff_hz=1/(math.tau*tau)))
