"""Static SVG for unverified drafts. User text is never markup or an attribute."""
from collections import defaultdict
from html import escape
from unicodedata import east_asian_width

from .semantics import natural


def _width(label):
    return sum(16 if east_asian_width(c) in ('W', 'F') or c in 'MW@' else 10 for c in label)


def _text(x, y, label, color='#17334c', weight=400, size=14):
    return (f'<text x="{x}" y="{y}" fill="{color}" font-size="{size}" '
            f'font-weight="{weight}">{escape(label)}</text>')


def _path(points, color):
    return f'<path d="{points}" stroke="{color}" fill="none" stroke-width="2"/>'


def render(graph):
    """Draw each connection once. A dot joins a rail, a crossing does not."""
    logical = 'pins' in graph
    rows = defaultdict(list)
    if logical:
        for pin in sorted(graph['pins'], key=lambda s: (natural(s), s)):
            net = graph['pins'][pin]
            rows[pin.split('.')[0]].append((pin, net or '× NC', net, False))
        title = 'L1   逻辑草稿'
        note = '圆点表示同网连接，交叉无点不相连。橙色端点待补，× 表示明确未接。'
    else:
        for name in graph['blocks']:
            rows[name] = []
        rank = {name:i for i,name in enumerate(rows)}
        for index, (a,b,label) in enumerate(graph['links'], 1):
            rows[a].append(('输出', label, index, False))
            rows[b].append(('输入', label, index, True))
        for ports in rows.values():
            ports.sort(key=lambda port:rank[graph['links'][port[2]-1][0 if port[3] else 1]])
        title = 'L0   功能结构'
        note = ('箭头表示声明的功能流向。未声明的接口和物理引脚待确认。' if graph['links']
                else '仅列已知功能，模块之间的接口、方向和连线待确认。')
    left = max(228, max(_width(name)+max((_width(p[0]) for p in ports),default=0)+86
                        for name,ports in rows.items()))
    wire = left + max([210]+[_width(label)+52 for ports in rows.values() for _,label,_,_ in ports])
    ink, rails, dots = [], defaultdict(list), []
    top = 116
    for name, ports in rows.items():
        height = max(64, len(ports)*34+20)
        ink.append(f'<rect x="28" y="{top}" width="{left-28}" height="{height}" rx="8" '
                   'fill="#eff6fc" stroke="#8caec6"/>')
        ink.append(_text(44, top+height//2+5, name, weight=700, size=16))
        for i,(pin,label,key,incoming) in enumerate(ports):
            y = top+34+i*34
            ink.append(_text(left+18, y-6 if key else y+5, label, '#425e73'))
            if logical:
                ink.append(_text(left-_width(pin)-14, y+5, pin, '#425e73'))
            if key:
                rails[key].append((y,incoming))
        top += height+22
    # Reuse lanes only when their vertical extents are disjoint.
    ends = []
    palette = ('#006e76','#475fc0','#98509c','#2373a2','#237956')
    for i,ports in enumerate(rails.values()):
        start,end = ports[0][0],ports[-1][0]
        lane = next((j for j,y in enumerate(ends) if y < start), len(ends))
        ends[lane:lane+1] = [end]
        x = wire + 32 + lane*24
        color = palette[i%len(palette)] if start!=end else '#b4510e'
        if start!=end:
            ink.append(_path(f'M{x} {start}V{end}',color))
        for y,incoming in ports:
            ink.append(_path(f'M{left} {y}H{x}',color))
            if incoming:
                ink.append(f'<path d="M{left} {y}l9 -5v10z" fill="{color}"/>')
            else:
                ink.append(f'<circle cx="{left}" cy="{y}" r="3" fill="{color}"/>')
            dots.append(f'<circle cx="{x}" cy="{y}" r="3.5" fill="{color}"/>')
    width = max(580,wire+64+len(ends)*24)
    return '\n'.join([
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{top+10}" '
        f'viewBox="0 0 {width} {top+10}" font-family="Microsoft YaHei, sans-serif" role="img">',
        f'<title>{title} · 未核验</title>',
        '<rect width="100%" height="100%" fill="#ffffff"/>',
        _text(28,40,title,weight=700,size=22),
        _text(width-202,38,'未核验  /  禁止用于制造','#a8440b',600),
        _text(28,76,note,'#425e73'),
        _path(f'M28 92H{width-28}','#dbe7f0'),
        *ink,*dots,'</svg>',''])
