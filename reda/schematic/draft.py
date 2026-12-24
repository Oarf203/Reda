"""Project-local L0/L1 views. No ENET, library calls, stage records or sign-off."""
from collections import Counter
from pathlib import Path
import re
from sqlite3 import Error as DatabaseError

from reda.core import security
from reda.core.digest import sha
from reda.core.jsonio import mapping, parse_json, store
from reda.core.locks import writer
from reda.hardware_ir import checked
from . import diagram
from .semantics import compile_design

MARKER = '.pipeline/schematic-draft.json'
SOURCES = ('design.json','engineering-intent.json','intent.json','arch.md','stages/P2/arch.draft.md',
           'spec.md','stages/P0/spec.draft.md')
GUARDS = dict(authorized=False, release='BLOCKED', hardware='UNVERIFIED')
ERRORS = (ValueError,OSError,TypeError,KeyError,IndexError,AttributeError,OverflowError,RecursionError,DatabaseError)


def _label(value):
    if (not isinstance(value,str) or not 1<=len(value)<=72 or value!=value.strip()
            or not value.isprintable()):
        raise ValueError('功能块和连接名称需为 1–72 字可见文本')
    return value


def _functional(blocks, links):
    if not isinstance(blocks,list) or not 1<=len(blocks)<=64 or not isinstance(links,list) or len(links)>128:
        raise ValueError('需要 1–64 个功能块 blocks 和至多 128 条连接 links')
    names = list(map(_label,blocks))
    if len(set(names))!=len(names):
        raise ValueError('功能块名称重复')
    edges = []
    for link in links:
        if not isinstance(link,list) or len(link) not in (2,3):
            raise ValueError('连接应为 [起点,终点,可选名称]')
        a,b = map(_label,link[:2])
        if a not in names or b not in names or a==b:
            raise ValueError('功能连接需要两个不同的已知端点')
        edges.append([a,b,_label(link[2]) if len(link)==3 else '功能连接'])
    if len(set(map(tuple,edges)))!=len(edges):
        raise ValueError('功能连接重复')
    return dict(blocks=names,links=sorted(edges))


def _from_text(text):
    """Only explicit arrows imply edges. Unordered features have no inferred wires."""
    from reda.requirements import LABELS, parse
    if not isinstance(text,str) or not text.strip() or len(text)>64000:
        raise ValueError('请提供功能说明 text 或功能块 blocks')
    blocks,links = {},[]
    # Shared drafts include evidence and headings. Only the declared values
    # are design input. A source citation must not turn into a functional block.
    values = re.findall(r'^- 内容：(.+)$',text,re.M)
    if values:
        text = '\n'.join(values)
    for line in text.splitlines():
        chain = [part.strip() for part in re.split('→|->',line.lstrip('#> -*'))]
        if len(chain)>1 and all(0<len(s)<=72 for s in chain):
            blocks.update(dict.fromkeys(chain))
            links.extend([a,b] for a,b in zip(chain,chain[1:]))
    if not blocks:
        fields = parse(text.strip()[:8000])['fields']
        blocks.update({LABELS[k]:None for k,v in fields.items() if k in LABELS and v['value'] is True})
    if not blocks:
        lines = [' '.join(s.lstrip('#> -*').split()) for s in text.splitlines()]
        blocks.update(dict.fromkeys(s for s in lines if s and len(s)<=72))
    return _functional(list(blocks),links)


def _logical(pins):
    pins = mapping(pins,'pins')
    if len(pins)>8192:
        raise ValueError('逻辑草稿超过 8192 个引脚')
    for pin,net in pins.items():
        if (not re.fullmatch(r'[A-Z]{1,6}[1-9][0-9]{0,5}\.[A-Za-z0-9_+-]{1,16}',pin)
                or not isinstance(net,str)):
            raise ValueError('请用 位号.引脚 映射到网络名，空串为明确 NC')
        if net:
            _label(net)
    return dict(pins=dict(sorted(pins.items())))


def _graph(data):
    mapping(data,'data')
    if set(data)=={'pins'}:
        return _logical(data['pins'])
    if set(data)=={'text'}:
        return _from_text(data['text'])
    if 'blocks' in data and not data.keys()-{'blocks','links'}:
        return _functional(data['blocks'],data.get('links',[]))
    raise ValueError('L0 需要 blocks 和可选 links 或 text，L1 需要 pins')


def _input(root, name, limit=2**20):
    path = checked(root,name)
    if path.stat().st_nlink!=1 or path.stat().st_size>limit:
        raise ValueError(name+' 超过大小限制或不是独立文件')
    return path.read_bytes()


def _design(root, data):
    # A flat draft can show incomplete net assignments without inventing candidates.
    if 'parts' in data and 'instances' not in data and 'composition' not in data:
        return _logical({r+'.'+n:net for r,c in mapping(data['parts'],'parts').items()
                         for n,net in mapping(c['nets'],r).items()})
    ir = compile_design(data,root)
    return _logical({r+'.'+n:net for r,c in ir['components'].items() for n,net in c['pins'].items()})


def _source(root, name):
    raw = _input(root,name)
    text = raw.decode('utf-8-sig')
    if name.endswith('.md'):
        graph = _from_text(text)
    elif name=='design.json':
        graph = _design(root,parse_json(text))
    else:
        # A view of the intent is not an independently generated netlist.
        graph = _logical(parse_json(text))
    return graph,sha(raw)


def _select(root, level, data):
    if level not in ('auto','L0','L1'):
        raise ValueError('草稿仅支持 auto、L0 或 L1')
    if data is not None:
        if not isinstance(data,str) or len(data)>64000:
            raise ValueError('data 需要至多 64000 字的 JSON 字符串')
        return _graph(parse_json(data)), 'data', '', []
    missing = []
    for name in SOURCES:
        if not (root/name).exists() or level=='L0' and name.endswith('.json'):
            continue
        try:
            graph,digest = _source(root,name)
            return graph, name, digest, missing
        except (security.AccessDenied,security.ApprovalRequired):
            raise
        except ERRORS as exc:
            missing.append(f'请修正 {name} · {str(exc)[:120]}')
    return None, '', '', missing


def _result(graph,source,issues):
    if not graph:
        return dict(level=None,scope='none',status='BLOCKED',next='draw_draft',
                    missing=[*issues,'请提供功能块 blocks、功能说明 text 或逻辑连接 pins'],**GUARDS)
    svg = diagram.render(graph)
    digest = sha(svg.encode())
    result = dict(status='UNVERIFIED',source=source,sha256=digest,svg=svg,
                  file='schematic-drafts/'+digest+'.svg',**GUARDS)
    if 'pins' in graph:
        pins = graph['pins']
        counts = Counter(v for v in pins.values() if v)
        single = sorted(n for n,c in counts.items() if c==1)
        if single:
            issues.append('补齐悬空网络 '+'、'.join(single[:8]))
        if source in ('engineering-intent.json','intent.json'):
            issues.append('仅为引脚意图视图，不能用作独立导出网表')
        issues.append('工程图需核实真实器件、符号、封装和逐脚意图，再用 draw_native 重开检查')
        return dict(result,level='L1',scope='logical_draft',pins=len(pins),nets=len(counts),
                    nc=sum(v=='' for v in pins.values()),dangling=len(single),missing=issues,
                    next='draw_native' if source=='design.json' and not single else 'prepare_design')
    return dict(result,level='L0',scope='functional_structure',blocks=len(graph['blocks']),
                links=len(graph['links']),next='draw_draft',
                missing=[*issues,'补充位号和引脚到网络的映射 pins，生成 L1 逻辑草稿'])


def _marker(root):
    marker = root/MARKER
    if marker.resolve()!=marker:
        raise ValueError('草稿索引路径无效')
    return marker


def current(root):
    """Never relay imported SVG. Regenerate from a validated graph and compare bytes."""
    marker = _marker(root)
    if not marker.exists():
        return None
    if marker.stat().st_size>2**21:
        raise ValueError('草稿索引过大')
    row = parse_json(marker.read_text(encoding='utf8'))
    source = row['source']
    graph = _graph(row['graph'])
    if source!='data':
        if source not in SOURCES or _source(root,source)!=(graph,row['input_sha256']):
            raise ValueError('草稿来源已变化，请重新绘制')
    result = _result(graph,source,[])
    if row['sha256']!=result['sha256'] or _input(root,result['file'],8*2**20)!=result['svg'].encode():
        raise ValueError('草图内容已变化，请重新绘制')
    return result


def head(root):
    """Small, byte-checked current view, never an SVG or a search match from history."""
    try:
        saved = current(root.resolve())
    except (security.AccessDenied, security.ApprovalRequired):
        raise
    except ERRORS:
        return dict(status='BLOCKED', reason='草图或来源已变化，请重新绘制', **GUARDS)
    if not saved:
        return None
    keys = ('level','status','source','sha256','file','pins','nets','dangling','nc',
            'blocks','links','authorized','release')
    return {key:saved[key] for key in keys if key in saved}


def preview(root):
    """Read-only projection for the dashboard and failed native attempts."""
    try:
        saved = current(root)
        if saved:
            return saved
    except (security.AccessDenied,security.ApprovalRequired):
        raise
    except ERRORS as exc:
        return _result(None,'',[str(exc)[:180]])
    graph,source,_,issues = _select(root,'auto',None)
    result = _result(graph,source,issues)
    result.pop('file',None)
    return result


def draw(project, level='auto', data=None):
    root = Path(project).resolve(strict=True)
    marker = _marker(root)
    lock = root/'.pipeline/locks/write.lock'
    if lock.resolve()!=lock:
        raise ValueError('绘图锁路径无效')
    with writer(root):
        graph,source,digest,issues = _select(root,level,data)
        if graph and level=='L0' and 'pins' in graph:
            raise ValueError('L0 需要功能块或功能说明')
        if level=='L1' and (not graph or 'pins' not in graph):
            issues.append('缺少 L1 逐脚逻辑连接')
        result = _result(graph,source,issues)
        if graph:
            path = root/result['file']
            if security.safe_path(root,result['file'])!=path:
                raise ValueError('草图路径无效')
            security.checkpoint()
            path.parent.mkdir(exist_ok=True)
            svg = result.pop('svg').encode()
            if not path.exists():
                with path.open('xb') as out:
                    out.write(svg)
            if _input(root,result['file'],8*2**20)!=svg or source!='data' and _source(root,source)!=(graph,digest):
                raise ValueError('草图或输入已变化')
            security.checkpoint()
            marker.parent.mkdir(exist_ok=True)
            if 'pins' not in graph:
                previous = head(root)
                if previous and previous.get('level')=='L1':
                    # A separate block diagram may be useful. It cannot supersede a pin map.
                    return dict(result,current=False,retained=previous['sha256'],
                                note='已另存功能图，当前接线草图仍为 L1')
            store(marker,dict(graph=graph,source=source,input_sha256=digest,sha256=result['sha256']))
        return result
