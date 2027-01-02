"""Read-only logical connectivity. A pin assignment is not proof of routed copper."""
from collections import defaultdict
import re

from reda.core.graph import path_to, predecessors
from reda.core.arguments import reject_if, require
from reda.core.jsonio import load_json, mapping
from reda.checks import electrical


GROUND = re.compile(r'(?:GND|AGND|DGND|PGND|VSS|0V)(?:[_-].*)?', re.I)
SUPPLY = re.compile(r'\+?(?:VCC|VDD|VDDA|VIN|VBUS|VBAT|BAT|USB|[0-9]+(?:\.[0-9]+)?V[0-9]*)(?:[_-](?:[0-9.]+V[0-9]*|IN|OUT))?', re.I)
KT_LED = re.compile(r'KT-0805[RGBY]', re.I)


def _kind(ref, part):
    model = part.get('mpn', '').upper()
    package = part.get('footprint_name', '').upper()
    if re.fullmatch(r'(?:TLC|NE|LM|LMC)555[A-Z0-9-]*', model):
        return '555'
    if model.startswith('TLV9002'):
        return 'dual_opamp'
    if model.startswith('TP4056'):
        return 'charger'
    if ref.upper().startswith('LED') or package.startswith('LED') or KT_LED.fullmatch(model):
        return 'led'
    for prefix, kind in (('R', 'resistor'), ('C', 'capacitor')):
        if re.fullmatch(prefix + r'\d+[A-Z]?', ref, re.I):
            return kind
    return 'unknown'


class Circuit:
    def __init__(self, parts, pads, profile=None):
        self.parts = parts
        self.pins = {ref: {} for ref in parts}
        self.nets = defaultdict(list)
        self.kind = {ref: _kind(ref, part) for ref, part in parts.items()}
        self.edges = defaultdict(list)
        self.branches = []
        for ref, number, net in pads:
            if ref not in parts or not isinstance(number, str) or not number.strip() or not isinstance(net, str):
                raise ValueError('无效的器件、引脚或网络')
            number, net = number.strip(), net.strip()
            pins = self.pins[ref]
            if number in pins:
                if pins[number] != net:
                    raise ValueError(f'{ref}.{number} 的多个焊盘网络冲突')
                continue
            pins[number] = net
            if net.strip():
                self.nets[net].append(f'{ref}.{number}')
        for ref, pins in self.pins.items():
            if self.kind[ref] == 'resistor' and len(pins) == 2:
                (a, x), (b, y) = pins.items()
                if x and y and x != y:
                    self.edges[x].append((y, ref, a, b))
                    self.edges[y].append((x, ref, b, a))
        profile = {} if profile is None else profile
        rails, values, rules = electrical.profile_for(parts, profile)
        reject_if(rails.keys() - self.nets.keys(), '配置中存在本板没有的电源网络')
        self.profile_source = profile.get('source','')
        self.grounds = {n for n in self.nets if GROUND.fullmatch(n)}
        self.voltages = {n:[0,0] for n in self.grounds}
        self.voltages.update(rails)
        self.grounds = {n for n,v in self.voltages.items() if v == [0,0]}
        self.supplies = ({n for n in self.nets if SUPPLY.fullmatch(n)} | set(rails)) - self.grounds
        self.rails = self.grounds | self.supplies
        self.networks = electrical.Networks(self, values)
        self.checks = electrical.supply_checks(self, rules)
        self._recognize()

    @property
    def chip_supply(self):
        """Exclude only known two-pin R/C parts, headers and test points."""
        if self.checks:
            return self.checks[0]['status']  # supply_checks orders failures and unknowns first
        for ref,kind in self.kind.items():
            count = len(self.pins[ref])
            part = self.parts[ref]
            if kind in ('resistor','capacitor') and count==2 and electrical.passive(part.get('value'),kind):
                continue
            if kind=='unknown' and re.fullmatch(r'TP\d+',ref,re.I) and count==1:
                continue
            if (kind=='unknown' and count and re.fullmatch(r'(?:J|P|CN)\d+',ref,re.I)
                    and re.match(r'(?:HDR|HEADER|CONN?|PINHD|SOCKET)(?:[-_ ]|$)',part.get('footprint_name',''),re.I)):
                continue
            return 'unverified'
        return 'not_applicable' if self.parts else 'unverified'

    def _forward(self, ref, anode, cathode):
        # Prefer explicit symbol pin names. Only assume a pinout for known parts.
        part = self.parts[ref]
        names = part.get('pin_names', {})
        if any(names.values()):
            a = [p for p, name in names.items() if name in ('A', 'ANODE', '+')]
            k = [p for p, name in names.items() if name in ('K', 'C', 'CATHODE', '-')]
            if len(a) != 1 or len(k) != 1:
                return False
            pair = a[0], k[0]
        elif KT_LED.fullmatch(part.get('mpn', '')):
            pair = '1', '2'
        else:
            return False
        return tuple(self.pins[ref].get(p) for p in pair) == (anode, cathode)

    def _add(self, kind, summary, refs, nets):
        refs = sorted(set(refs))
        nets = set(nets)
        evidence = defaultdict(list)
        for ref in refs:
            for pin, net in sorted(self.pins[ref].items()):
                if net and net in nets:
                    evidence[net].append(f'{ref}.{pin}')
        evidence = dict(sorted(evidence.items()))
        self.branches.append(dict(kind=kind, summary=summary, refs=refs, evidence=evidence))
        return self.branches[-1]

    def _recognize(self):
        from reda.inverter.bridge import identify
        if any(p.get('pin_names') for p in self.parts.values()):
            detected = identify(self.parts,self.pins)
            for stage in detected['converters'][:32]:
                if 'refs' in stage:
                    self._add(stage['kind'],'功率转换候选，需核实极性和负载',stage['refs'],[stage['node']])
            for bridge in detected['bridges'][:32]:
                self._add('full_bridge','两组 D/G/S 桥臂共用母线，需核对开关类型和驱动时序',
                          bridge['refs'],bridge['rails']+bridge['outputs']+bridge['gates'])
            for leg in detected['legs'][:32]:
                self._add('half_bridge','共用开关节点的上下管候选',[leg['high'],leg['low']],
                          [leg['positive'],leg['negative'],leg['mid'],*leg['gates']])
        timers, amps, lamps = [], [], []
        for ref, pins in self.pins.items():
            kind = self.kind[ref]
            net = pins.get
            if kind == '555' and len(pins) <= 8 and net('2') and net('2') == net('6') and net('7') and net('8'):
                ramp = net('2')
                if (net('1') not in self.grounds or net('8') not in self.supplies
                        or net('4') != net('8') or ramp == net('7')
                        or {ramp, net('7')} & self.rails):
                    continue
                caps = self._between(ramp, net('1'), 'capacitor')
                charge = self._between(net('7'), net('8'), 'resistor')
                chain = self._route(net('7'), ramp)
                if caps and charge and chain:
                    timers.append((ref, ramp, net('3'), net('1')))
                    branch = self._add('timer_rc', f'{ref} 的触发和阈值脚共用定时节点 {ramp}，符合 555 自激振荡接法',
                              [ref, *caps, *charge, *(r for _,r,_,_ in chain)],
                              [net('1'), net('8'), net('7'), *(n for n,_,_,_ in chain)])
                    self.networks.timer(branch, net('7'), ramp, charge, chain, caps)
            elif kind == 'dual_opamp' and len(pins) <= 8:
                if net('4') not in self.grounds or net('8') not in self.supplies:
                    continue
                for out, minus, plus in [('1','2','3'), ('7','6','5')]:
                    x, y, z = net(out), net(minus), net(plus)
                    if x and y and z and z not in (x,y) and not {x,y,z} & self.rails:
                        amps.append((ref, x, y, z))
                        if x == y:
                            self._add('follower', f'{ref}.{out} 回接反相端，构成电压跟随器', [ref], [x,z])
            elif kind == 'led' and len(pins)==2 and all(pins.values()) and len(set(pins.values()))==2:
                lamps.append(ref)
            elif kind == 'capacitor' and len(pins)==2:
                a,b = pins.values()
                if {a,b} & self.grounds and {a,b} & self.supplies:
                    self._add('supply_cap', f'{ref} 跨接供电与地，可能用于旁路或储能', [ref], [a,b])
            elif kind == 'charger':
                for neighbor, r, _, _ in self.edges.get(net('2'), []):
                    if neighbor == net('3') and neighbor in self.grounds:
                        self._add('charge_program', f'{r} 从 {ref}.2 接地，参与设定充电电流',
                                  [ref,r], [net('2'),neighbor])
        self.networks.recognize(amps)
        for led in lamps:
            terminals = set(self.pins[led].values())
            for junction in sorted(terminals):
                if len(self.nets[junction]) != 2 or junction in self.rails:
                    continue
                for source, resistor, _, _ in self.edges.get(junction, []):
                    if source in terminals:
                        continue
                    self._add('series_led', f'{resistor} 和 {led} 串联，共用节点 {junction} 无其他引脚',
                              [resistor,led], [source,*terminals])
                    for timer, ramp, output, ground in timers:
                        if (output == source and source not in self.rails
                                and source not in (ramp, self.pins[timer]['7'])
                                and self._forward(led, junction, ground)):
                            self._add('switched_led', f'{timer}.3 经 {resistor} 直接驱动 {led}，预期为亮灭切换，未见渐变控制',
                                      [timer,resistor,led], [source,*terminals])
            for amp,out,minus,plus in amps:
                if terminals != {out,minus} or plus in terminals:
                    continue
                feedback = self._between(out,minus,'resistor')
                if not feedback:
                    continue
                self._add('led_feedback', f'{led} 与电阻并联在 {amp} 输出和反相输入之间，属于反馈支路',
                          [amp,led,*feedback], terminals)
                returns = self._between(minus, self.pins[amp]['4'], 'resistor')
                if not returns or not self._forward(led, out, minus):
                    continue
                for buf,signal,neg,pos in amps:
                    if signal != neg or signal in terminals or signal == plus:
                        continue
                    for timer, ramp, _, ground in timers:
                        if (ramp != pos or ramp in terminals or ramp == plus
                                or ground != self.pins[amp]['4'] or ground != self.pins[buf]['4']):
                            continue
                        chain = self._route(signal,plus)
                        if chain and not (terminals | {ramp}).intersection(n for n,_,_,_ in chain):
                            self._add('ramp_led', f'{timer} 定时电压经 {buf} 缓冲和电阻网络送入 {amp}，{led} 位于反馈支路，具备渐变驱动结构，亮度需实测',
                                      [timer,buf,amp,led,*feedback,*returns,*(r for _,r,_,_ in chain)],
                                      [ground,ramp,signal,*terminals,*(n for n,_,_,_ in chain)])

    def _between(self, a, b, kind):
        refs = {p.rsplit('.',1)[0] for p in self.nets.get(a, [])}
        return sorted(r for r in refs if self.kind[r]==kind and len(self.pins[r])==2
                      and set(self.pins[r].values())=={a,b})

    def _route(self, start, end):
        # Shortest resistor path. Shared supplies must never connect unrelated branches.
        def outgoing(net):
            return (edge for edge in self.edges.get(net,()) if edge[0]==end or edge[0] not in self.rails)
        return path_to(predecessors([start],outgoing,target=end),end)

    def _endpoint(self, name):
        ref, _, pin = name.rpartition('.')
        matches = [pins[pin] for r,pins in self.pins.items()
                   if r.casefold()==ref.casefold() and pin in pins]
        matches += [n for n in self.nets if n.casefold()==name.casefold()]
        return None if len(matches)!=1 or not matches[0] else matches[0]

    def describe(self, query=''):
        query = query.strip().casefold()
        if '->' in query:
            left,right = (s.strip() for s in query.split('->',1))
            a,b = self._endpoint(left),self._endpoint(right)
            if not a or not b:
                return dict(status='unverified', message='端点不唯一、缺失或未连接，请用位号.引脚或网名')
            path = self._route(a,b)
            if path is None:
                return dict(status='unverified', message='未找到同网或电阻路径，不能据此判定断路')
            steps = [a]
            for net, ref, x, y in path:
                steps.extend([f'{ref}.{x} ↔ {ref}.{y}', net])
            return dict(status='pass', path=steps, message='同网连接' if not path else '电阻路径，未推断电流方向')
        refs = {r for r in self.parts if r.casefold()==query}
        names = {n for n in self.nets if n.casefold()==query}
        selected = {f'{r}.{p}':net for r,pins in self.pins.items() for p,net in pins.items()
                    if query and (r in refs or net in names or f'{r}.{p}'.casefold()==query)}
        found = [b for b in self.branches if not query or refs.intersection(b['refs'])
                 or names.intersection(b['evidence'])
                 or any(pin in selected for pins in b['evidence'].values() for pin in pins)]
        connections = []
        for pin, net in list(selected.items())[:30]:
            others = self.nets.get(net, [])
            connections.append(dict(pin=pin,net=net,peers=[p for p in others[:13] if p!=pin][:12],
                                    peer_count=max(0,len(others)-1)))
        found.sort(key=lambda b: b['kind'] not in ('switched_led','ramp_led'))
        involved = refs | {p.rsplit('.',1)[0] for p in selected}
        involved.update(r for branch in found for r in branch['refs'])
        checks = [row for row in self.checks if not query or row['ref'] in involved]
        status = ('fail' if any(row['status']=='fail' for row in checks) else
                  'pass' if checks and all(row['status']=='pass' for row in checks) else 'unverified')
        return dict(branches=found[:40], branch_count=len(found), connections=connections,
                    constraints=checks, constraint_status=status, chip_supply=self.chip_supply,
                    profile_source=self.profile_source,
                    pin_count=len(selected), logical_pins=sum(map(len,self.pins.values())),
                    components=len(self.parts), nets=len(self.nets))


def board_topology(board, query):
    try:
        parts = {part['ref']:part for part in board['parts']}
        reject_if(len(parts) != len(board['parts']) or any(not r.strip() for r in parts), 'PCB 位号为空或重复')
        return Circuit(parts, ((p['ref'],p['pin'],p['net']) for p in board['pads']),
                       board.get('topology_profile')).describe(query)
    except ValueError as exc:
        return dict(status='unverified', message=str(exc))


def from_netlist(document, profile=None):
    parts, pads = {}, []
    for record in mapping(mapping(document,'enet').get('components'),'components').values():
        props = mapping(mapping(record,'component').get('props'),'props')
        ref = props.get('Designator')
        reject_if(not isinstance(ref,str) or not ref.strip() or ref.strip() in parts, '网表位号为空或重复')
        ref = ref.strip()
        pins = mapping(record.get('pinInfoMap'),ref)
        names = {}
        parts[ref] = dict(mpn=_text(props.get('Manufacturer Part')),
                          value=_text(props.get('Value')),
                          footprint_name=_text(props.get('FootprintName') or props.get('Footprint Name')),
                          pin_names=names)
        for number,info in pins.items():
            info = mapping(info,ref)
            if not isinstance(number, str) or number.strip() in names:
                raise ValueError(f'{ref} 引脚编号无效或重复')
            names[number.strip()] = _text(info.get('name')).upper()
            pads.append((ref,number,info.get('net')))
    require(pads, '网表中没有引脚')
    return Circuit(parts,pads,profile)


def _text(value):
    return value.strip() if isinstance(value, str) else ''


def check(path, query='', profile=None, strict=False):
    config = None
    if profile:
        from pathlib import Path
        from reda.checks.datasheet import resolve_profile
        config = resolve_profile(load_json(profile),Path(profile).resolve().parent)
    result = from_netlist(load_json(path),config).describe(query)
    if 'status' not in result:
        if query.strip() and not result['pin_count']:
            result.update(status='unverified', message='未找到匹配的位号、引脚或网络')
        else:
            result['status'] = result['constraint_status'] if strict else 'pass'
    elif strict and 'path' in result:
        result.update(status='unverified', message='路径查询不执行供电检查')
    return dict(check='topology', **result)
