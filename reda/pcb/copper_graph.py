"""Layer geometry and single-hole connectivity; no project access."""
from collections import defaultdict
from dataclasses import dataclass

from shapely import Polygon, STRtree, box
from shapely.errors import GEOSException

from reda.hardware_ir.document import require
from .review_schedule import StepLimit

EPS = 1e-7
VIAS = {'via', 'thermal_via', 'stitch'}
PLATED = VIAS | {'pth', 'plated_slot'}


def pieces(shape):
    if shape.is_empty:
        return
    if shape.geom_type == 'Polygon':
        yield shape
    elif hasattr(shape, 'geoms'):
        for child in shape.geoms:
            yield from pieces(child)


@dataclass
class Item:
    id: str
    kind: str
    net: str
    domain: str
    layer: int
    shape: object

    @property
    def key(self):
        return self.net, self.domain


class Groups:
    def __init__(self, n):
        self.parent = list(range(n))

    def root(self, i):
        while i != self.parent[i]:
            self.parent[i] = self.parent[self.parent[i]]
            i = self.parent[i]
        return i

    def join(self, a, b):
        self.parent[self.root(b)] = self.root(a)


def _window(review, hole, key):
    # Clip *before* finding paths. A distant detour on the same fill or trace
    # must not turn two local islands into one node.
    x, y, X, Y = hole['shape'].bounds
    margin = 2 * max(X - x, Y - y)
    region = box(x-margin, y-margin, X+margin, Y+margin)
    hits = review.tree.query(region, predicate='intersects')
    review.spend(len(hits))
    nodes = []
    for index in sorted(map(int, hits)):
        c = review.items[index]
        if c.key != key:
            continue
        for shape in pieces(c.shape.intersection(region)):
            require(len(nodes) < 192, '局部铜片超出预算')
            nodes.append(Item(c.id, c.kind, c.net, c.domain, c.layer, shape))
    return region, nodes


def _graph(review, nodes, holes, subject):
    """Keep lateral and vertical paths separate, including the witness contacts."""
    tree = STRtree([c.shape for c in nodes])
    lateral = Groups(len(nodes))
    rings = defaultdict(list)
    contacts = []
    neighbors = set()
    for i, c in enumerate(nodes):
        if c.id in review.bridges:
            rings[c.id].append(i)
        hits = tree.query(c.shape, predicate='intersects')
        review.spend(len(hits))
        for j in sorted(map(int, hits)):
            b = nodes[j]
            if j <= i or c.layer != b.layer:
                continue
            joint = c.shape.intersection(b.shape)
            if joint.area <= EPS and joint.length <= EPS:
                continue
            lateral.join(i, j)
            if c.id == subject or b.id == subject:
                neighbors.add(b.id if c.id == subject else c.id)
            if c.kind in PLATED or b.kind in PLATED:
                ring, other = (c, b) if c.kind in PLATED else (b, c)
                pad = review.rows[ring.id]['_shape']
                contacts.append(dict(hole=ring.id, layer=c.layer, subject=other.id,
                                     kind=other.kind, area_mil2=round(joint.area, 7),
                                     extends_beyond_ring=not pad.covers(other.shape)))

    combined = Groups(len(nodes))
    combined.parent = lateral.parent.copy()
    bridges = []
    for ident, indices in rings.items():
        # T removes overlapping drills from bridges. Also check that the
        # interior surviving in the window is this drill's own complete rim.
        drill = holes[ident]['shape']
        if (len(indices) != len(review.layers)
                or {nodes[i].layer for i in indices} != set(review.layers)
                or not all(any(Polygon(r).equals(drill) for r in nodes[i].shape.interiors)
                           for i in indices)):
            continue
        if 'layers' in review.d and len(indices) > 1:
            bridges.append(ident)
            for i in indices[1:]:
                combined.join(indices[0], i)
    return lateral, combined, bridges, contacts, sorted(neighbors - {subject})


def _case(review, finding, holes):
    ident, other = finding['subject'], finding.get('other')
    row = review.rows[ident]
    gaps = []
    case = dict(code=finding['code'], subject=ident, layer=finding['layer'], at=finding['at'],
                hole=other, geometry='unresolved', gaps=gaps)
    if row.get('_kind') != 'trace':
        gaps.append('not_a_trace')
        return case
    if other not in holes:
        gaps.append('single_drill_not_identified')
        return case
    hole = holes[other]
    net, domain = row['_net'], row['_domain']
    case.update(net=net, domain=domain, hole_kind=hole['kind'], plated=hole['plated'])
    if not net:
        gaps.append('missing_net')
        return case
    if not domain:
        gaps.append('missing_domain')
    if review.outline is None or not review.outline.covers(row['_shape']):
        gaps.append('outline_unverified')
        return case
    region, nodes = _window(review, hole, (net, domain))
    lateral, combined, bridges, contacts, neighbors = _graph(review, nodes, holes, ident)
    layers = sorted({c.layer for c in nodes if c.id == other})
    case.update(window_mil=list(region.bounds), ring_layers=layers, bridges=bridges,
                contacts=contacts[:32], neighbors=neighbors[:32])
    if len(contacts) > 32 or len(neighbors) > 32:
        gaps.append('contacts_truncated')
    if bridges:
        gaps.append('barrel_unverified')
    if hole['kind'] in PLATED:
        if not hole['plated']:
            gaps.append('not_plated')
        elif hole['net'] != net or hole['domain'] != domain:
            gaps.append('hole_net_or_domain_mismatch')
        elif other not in review.bridges or not layers:
            gaps.append('incomplete_ring')
        elif len(review.layers) > 1 and other not in bridges:
            gaps.append('layer_bridge_unverified')

    if finding['code'] == 'trace_cut':
        ends = [i for i, c in enumerate(nodes) if c.id == ident]
        case['fragments'] = len(ends)
        if len(ends) < 2 or any(nodes[i].shape.distance(hole['shape']) > EPS for i in ends):
            gaps.append('fragment_coverage')
            return case
        case['local_groups'] = len({combined.root(i) for i in ends})
        if len({lateral.root(i) for i in ends}) == 1:
            case['geometry'] = 'same_layer_path'
        elif case['local_groups'] == 1:
            case['geometry'] = 'cross_layer_path'
        else:
            case['geometry'] = 'local_separation'
        return case

    # An entirely removed primitive cannot be an endpoint. Require a surviving
    # lead on its original layer overlapping it before drilling, and another
    # lead on a different layer. Both must extend beyond the annulus.
    if other not in bridges or not hole['shape'].covers(row['_shape']):
        gaps.append('no_spanning_via')
        return case
    external = set()
    leads = set()
    for contact in contacts:
        if (contact['hole'] != other or contact['kind'] != 'trace'
                or contact['area_mil2'] <= EPS or not contact['extends_beyond_ring']):
            continue
        trace = review.rows[contact['subject']]['_shape']
        if (contact['layer'] != case['layer']
                or trace.intersection(row['_shape']).area > EPS):
            external.add(contact['layer'])
            leads.add(contact['subject'])
    case['neighbors'] = sorted(leads)[:32]
    if case['layer'] in external and len(external) >= 2:
        case['geometry'] = 'cross_layer_path'
    else:
        gaps.append('missing_adjacent_trace')
    return case


def _report():
    return dict(schema='reda.pcb.local_copper.v1', status='UNVERIFIED', authorized=False,
                scope='仅核对单孔周围各延伸两倍孔径的回读铜形。跨层路径假设设计孔壁连续，'
                      '不证明实物导通、整网通断、原生 DRC 或制造放行。',
                cases=[], gaps=[])


def _cases(review, findings, report):
    data, gaps = review.d, report['gaps']
    report['layers'] = list(review.layers)
    if 'layers' not in data:
        gaps.append('missing_layers')
    if not any(review.planes.values()) or data.get('_pours', 0) > len(data.get('fills', [])):
        gaps.append('missing_fill')
    if data.get('_unknown'):
        gaps.append('native_unverified')
    if len(findings) > 32:
        gaps.append('case_limit')
    holes = {h['id']: h for h in review.holes}
    cases = []
    for finding in findings[:32]:
        try:
            cases.append(_case(review, finding, holes))
        except StepLimit:
            gaps.append('step_budget')
            break
    return cases


def _from_review(review, result, findings):
    """Use only the in-flight review's drill graph, never a caller-supplied receipt."""
    report = _report()
    report.update(source=result['source'], snapshot=result['snapshot'], pcb_sha256=result['pcb_sha256'],
                  finding_count=len(findings))
    if result['truncated']:
        report['gaps'].append('t_report_truncated')
    try:
        report['cases'] = _cases(review, findings, report)
    except (ValueError, KeyError, TypeError, AttributeError, IndexError, ArithmeticError,
            GEOSException) as exc:
        report.update(status='BLOCKED', reason=str(exc)[:240])
        report['gaps'].append('invalid_readback')
    return report
