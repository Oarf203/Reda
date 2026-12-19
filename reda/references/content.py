"""L-01. Revision-keyed retrieval features. Never used as verification records."""
from collections import Counter, defaultdict
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from reda.checks import topology, electrical
from reda.core import security
from reda.core.jsonio import _unique_object
from reda.hardware_ir import _circuit
from reda.ops import evidence
from .catalog import local_bytes, sha


def features(circuit):
    # A net is a multiset of typed pin endpoints, independent of net and reference labels.
    edges = defaultdict(list)
    terms = set()
    for ref, part in circuit.parts.items():
        kind = circuit.kind[ref]
        terms.update(str(part.get(k) or '')[:100] for k in ('mpn','value','package','footprint_name'))
        terms.add(kind)
        for pin, net in circuit.pins[ref].items():
            if net:
                edges[net].append((kind,pin))
    terms.update(b['kind'] for b in circuit.branches)
    graph = Counter(sha(json.dumps(sorted(pins)).encode()) for pins in edges.values())
    return dict(text=' '.join(sorted(terms))[:32768],graph=dict(graph))


def summary(project,index,candidate):
    key = candidate['id']
    cached = index.get('retrieval-v1',key,{})
    if cached:
        return cached
    if candidate['source']!='local':
        return {}
    boards, measured = [], False
    for f in candidate['files']:
        name = f['path']
        if name!='reference.json' and f['kind']!='netlist' and not name.lower().endswith('.epcb2'):
            continue
        security.checkpoint()
        try:
            data = local_bytes(project,candidate['origin'],name)
            if sha(data)!=f['sha256']:
                raise ValueError('建立索引时文件变化')
            if name=='reference.json':
                measured = metadata(data).get('measurement',{}).get('status')=='pass'
            elif f['kind']=='netlist':
                boards.append(features(topology.from_netlist(json.loads(data,object_pairs_hook=_unique_object))))
            else:
                with TemporaryDirectory(dir=index.root) as folder:
                    path = Path(folder)/'board.epcb2'
                    path.write_bytes(data)
                    boards.append(features(_circuit(evidence.parse(path),{})))
        except (ValueError,OSError,KeyError,TypeError,AttributeError,IndexError,ArithmeticError,RecursionError):
            # Preserve the metadata hit. Detailed parse errors belong to reference_analyze.
            continue
    result = dict(boards=boards,measured=measured)
    index.save('retrieval-v1',key,result)
    return result


def similarity(anchor,other):
    best = 0
    for a in anchor.get('boards',[]):
        x = Counter(a['graph'])
        for b in other.get('boards',[]):
            y = Counter(b['graph'])
            best = max(best,sum((x & y).values()) / max(1,sum((x | y).values())))
    return round(best,4)


def metadata(data):
    raw = json.loads(data,object_pairs_hook=_unique_object)
    result = {}
    if 'input_v' in raw:
        result['input_v'] = electrical._interval(raw['input_v'])
    for key in ('measurement','availability','manufacturing','safety'):
        item = raw.get(key)
        if isinstance(item,dict) and all(isinstance(item.get(k),str) and item[k].strip()
                                         for k in ('source','result','date')):
            result[key] = {k:item[k][:200] for k in ('source','result','date')}
            result[key]['status'] = item.get('status') if item.get('status') in ('pass','fail') else 'unverified'
    return result
