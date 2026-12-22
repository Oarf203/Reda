"""Z17–20/24: bounded structural motifs and physical-path hypotheses, never pin facts."""
from collections import defaultdict
from math import dist, isfinite
import re

from reda.knowledge.rules import manual

RAIL = re.compile(r'\+?(?:V(?:DD[A-Z]*|CC[A-Z]*|BUS|SYS|IN|OUT|BAT|REF)|BAT|\d+(?:\.\d+)?V\d*)(?:[_-]\w+)?$', re.I)
GND = re.compile(r'(?:[ADP]?GND|VSS|GROUND|0V)\d*$', re.I)
PAIR = re.compile(r'(.+?)([+-]|_P|_N)$')
INPUT = {'VIN','IN','VBUS','VBIAS','VCC','VDD','VBAT','VSYS'}
OUTPUT = {'VOUT','OUT','VO','VREG','LDO_OUT'}
# Two or more distinct local signal roles or a known part and supporting topology.
MOTIFS = (
    ('USB', (r'(USB_?)?D(P|\+)',r'(USB_?)?D(M|N|-)'), (18,24,42)),
    ('I²C', (r'.*SDA\d*',r'.*SCL\d*'), (31,52)),
    ('SPI', (r'.*(SCK|SCLK)',r'.*(MOSI|MISO)',r'.*(CS|NSS)\d*'), (22,31)),
    ('调试接口', (r'.*SWDIO',r'.*SWCLK'), (4,50)),
    ('UART', (r'.*(TX|TXD)',r'.*(RX|RXD)'), (4,50)),
    ('晶振', (r'.*(XI|OSC_IN|XTAL1)',r'.*(XO|OSC_OUT|XTAL2)'), (15,41)),
    ('电池管理', (r'(V?BAT|BATT)',r'(VIN|VBUS|CHG|STAT)'), (29,37,44)),
    ('音频', (r'.*(SPK|HP|AUDIO)P',r'.*(SPK|HP|AUDIO)(N|M)'), (16,17)),
    ('电机驱动', (r'(OUT|PHASE|MOTOR)_?A',r'(OUT|PHASE|MOTOR)_?B',r'(PWM|IN1)'), (29,36)),
    ('主控最小系统', (r'(N?RST|RESET)',r'(BOOT\d*|SWDIO|XTAL1)'), (4,14,52)),
)


def trace(rows, pads):
    """Lengths of explicitly joined chains only. No via, stub or branch guesses."""
    def point(row, xy):
        layer = row.get('layer')
        if layer is None or layer == '' or not isinstance(xy,(tuple,list)) or len(xy)!=2:
            return None
        if not all(type(v) in (float,int) and isfinite(v) for v in xy):
            return None
        return str(layer), *xy

    def pending(reason):
        return dict(status='unknown', reason=reason, length_mm=None)

    if not rows:
        return pending('缺少走线')
    graph = defaultdict(set)
    for r in rows:
        a, b = point(r,r.get('a')), point(r,r.get('b'))
        if not a or not b or a==b or b in graph[a] or r.get('arc') or r.get('via'):
            return pending('线段缺失、重复或含不支持的弧线/换层')
        graph[a].add(b)
        graph[b].add(a)
    ends = {p for p in graph if len(graph[p])==1}
    if len(ends)!=2 or any(len(v)>2 for v in graph.values()):
        return pending('需确认分支、环路或换层')
    points = [point(r,[r.get('x'),r.get('y')]) for r in pads]
    if len(points)!=2 or set(points)!=ends:
        return pending('多焊盘或锚点未配准，需指定主路径')
    prev, cur = None, points[0]
    path = [cur]
    length = 0
    while cur!=points[1]:
        options = graph[cur] - {prev}
        if len(options)!=1 or len(path)>len(graph):
            return pending('路径不唯一')
        nxt = next(iter(options))
        length += dist(cur[1:],nxt[1:])
        prev, cur = cur, nxt
        path.append(cur)
    if len(path)!=len(graph):
        return pending('有孤立走线')
    return dict(status='conditional', length_mm=round(length,6), endpoints=points,
                reason='仅同层显式中心线，未验证覆铜、延迟与阻抗')


def analyze(parts, pins, tracks, *, compute=None):
    """Do not model a component as a short. Keep input/output transitions conditional."""
    by_ref, by_net, copper = defaultdict(list), defaultdict(list), defaultdict(list)
    for pin in pins:
        if pin.get('net') and pin.get('ref'):
            by_ref[pin['ref']].append(pin)
            by_net[pin['net']].append(pin)
    for row in tracks:
        if row.get('net'):
            copper[row['net']].append(row)
    parts = {p['ref']:p for p in parts if p.get('ref')}
    out = dict(blocks=[], domains=[], transitions=[], pairs=[], issues=[], intents=[])
    topics = {1, 55, 66}
    def block(kind, refs, nets, rules):
        topics.update(rules)
        out['blocks'].append(dict(kind=kind,refs=sorted(set(refs)),nets=sorted(set(nets)),
                                 rules=list(rules),method='semantic_inference',status='unknown'))

    rails = {n for n in by_net if RAIL.fullmatch(n)}
    for ref, rows in sorted(by_ref.items()):
        names = defaultdict(set)
        for p in rows:
            name = str(p.get('name') or p.get('pin_name') or '').upper()
            if name:
                names[name].add(p['net'])
            names[p['net'].upper()].add(p['net'])
        inputs = {p['net'] for p in rows if (p.get('name') or '').upper() in INPUT}
        outputs = {p['net'] for p in rows if (p.get('name') or '').upper() in OUTPUT}
        rails.update(inputs | outputs)
        for name, patterns, rules in MOTIFS:
            matches = [{n for k,ns in names.items() if re.fullmatch(pat,k) for n in ns}
                       for pat in patterns]
            if all(matches) and len(set.union(*matches))>=len(patterns):
                block(name,[ref],set.union(*matches),rules)
        nets = {p['net'] for p in rows}
        if inputs and outputs and inputs.isdisjoint(outputs):
            description = ' '.join(str(parts.get(ref,{}).get(k) or '') for k in ('mpn','value')).upper()
            typ = '电源转换/开关'
            if re.search(r'\bLDO\b|1117|78L\d\d',description):
                typ='LDO'
            elif {'SW','FB'} <= names.keys():
                typ='开关稳压'
            block(typ,[ref],inputs|outputs,(14,29,33,37,38))
            out['transitions'].append(dict(ref=ref,inputs=sorted(inputs),outputs=sorted(outputs),
                                           status='unknown',requires='手册引脚、使能与工作范围'))
        if any(re.fullmatch(r'(ANT|RF_?(IN|OUT)|ANTENNA)',k) for k in names):
            block('射频端口',[ref],nets,(12,39,43))
        for signal in nets:
            if re.fullmatch(r'ADC\d*|AIN\d*',signal,re.I) and len(by_net[signal])<=128:
                rs={p['ref'] for p in by_net[signal] if re.fullmatch(r'R\d+',p['ref'],re.I)}
                if len(rs)>=2 and not ref.upper().startswith('R'):
                    block('采样分压',[ref,*rs],[signal],(16,41,50))
    traces = {}
    for name, rows in sorted(by_net.items()):
        if name in rails:
            topics.update([14,29,33,38])
            out['domains'].append(dict(net=name,refs=sorted({p['ref'] for p in rows}),
                status='unknown',basis='pin_or_label',question='核对电源来源、开关条件和负载工作范围'))
        match = PAIR.fullmatch(name)
        if not match or match[2] not in ('+','_P'):
            continue
        other = match[1]+('-' if match[2]=='+' else '_N')
        if other not in by_net:
            continue
        for n in (name,other):
            args = (copper[n],by_net[n])
            traces[n] = trace(*args) if compute is None else compute('trace',args,lambda:trace(*args))
        lengths = [traces[n]['length_mm'] for n in (name,other)]
        common = sorted({p['ref'] for p in rows} & {p['ref'] for p in by_net[other]})
        delta = None
        if None not in lengths and len(common)==2:
            delta = round(abs(lengths[0]-lengths[1]),6)
        if delta is None:
            out['issues'].append(f'{name}/{other} 主路径或物理焊盘未确认，不计算偏斜')
        block('差分候选',common,[name,other],(10,22,24,25))
        out['pairs'].append(dict(nets=[name,other],paths=[traces[name],traces[other]],
                                 length_delta_mm=delta,delay_ps=None,status='unknown'))
    if not by_net:
        out['issues'].append('没有可追踪的引脚网络，功能划分待验')
    for block_row in out['blocks']:
        out['intents'].append(dict(module=block_row['kind'],refs=block_row['refs'],
              constraints_ref=block_row['rules'],action='derive_constraints',authorized=False))
    out['review'] = list(manual(sorted(topics)))
    return out
