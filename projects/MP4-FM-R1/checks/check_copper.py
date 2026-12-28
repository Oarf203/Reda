"""Reconstruct connected copper for MP4-FM-R1 from the released review plots.

Requires shapely 2.x. Run without -O from this directory or the repository.
The check uses the project's own restricted Gerber dialect, not a general CAM.
"""
from collections import Counter, defaultdict
from hashlib import sha256
import json
import math
from pathlib import Path
import re
import sys
from zipfile import ZipFile

from shapely import STRtree
from shapely.geometry import LineString, Point, box
from shapely.ops import unary_union

from plot_reader import capsule, drills, parse_plot, require, union

ROOT = Path(__file__).resolve().parents[1]
COPPER = ('GTL', 'G1', 'G2', 'GBL')


def ipc_points(text, pins):
    require('P  UNITS  CUST 0' in text and text.rstrip().endswith('999'), 'Unexpected IPC units or EOF')
    seen = set()
    for line in text.splitlines():
        if line[:3] not in ('317', '327'):
            continue
        code = line[:3]
        net = line[3:17].strip()
        ref = line[20:26].strip()
        pin = line[27:31].strip()
        m = re.search(r'X\s*(-?\d+)Y\s*(-?\d+)X', line)
        require(m, 'Missing IPC coordinates')
        pt = Point(int(m[1])*.00254, int(m[2])*.00254)
        if ref == 'VIA':
            require(code == '317' and net in pins.values(), 'Unrecognized plated via')
            key = 'VIA@%.4f,%.4f' % (pt.x, pt.y)
        else:
            key = ref+'.'+pin
            require(key in pins and (pins[key] or 'N/C') == net, 'IPC net differs from intent ' + key)
            require(key not in seen, 'Duplicate IPC component pin ' + key)
            seen.add(key)
        yield key, net if net != 'N/C' else 'NC.'+key, pt, code == '317'
    require(seen == set(pins), 'Missing IPC component pins')


def read_data(archive, *, apertures=None):
    layers = {}
    with ZipFile(archive) as z:
        require(z.testzip() is None and len(set(z.namelist())) == len(z.namelist()), 'Damaged archive or duplicate files')
        for ext in (*COPPER, 'GTO', 'GBO', 'GTS', 'GBS', 'GTP', 'GKO'):
            name, = [n for n in z.namelist() if n.endswith('.'+ext)]
            flashes = None
            if apertures is not None and ext in COPPER:
                flashes = apertures[ext] = defaultdict(list)
            layers[ext] = parse_plot(z.read(name).decode('utf8'), flashes=flashes)
        def drill(key):
            return drills(z.read('Drill_'+key+'.DRL').decode('utf8'))
        pth = drill('PTH_Through')
        via = drill('PTH_Through_Via')
        npth = drill('NPTH_Through')
    require(len(set(pth)) == len(pth) and set(via) < set(pth), 'Drills and via subset disagree')
    require(len(pth) - len(via) == 59 and len(npth) == 9, 'Drill population differs from R1')
    return layers, pth, via, npth


def find_one(tree, pt, what):
    match = tree.query(pt, predicate='within')
    require(len(match) == 1, f'{what} at {pt} matches {len(match)} shapes')
    return int(match[0])


def ring_width(aperture, drill):
    """Analytic inset of a round drill or slot from a circular, oblong or rectangular pad."""
    (x, y), kind, sizes = aperture
    a, b, diameter = drill
    if kind == 'C':
        inset = sizes[0]/2 - max(math.dist((x, y), p) for p in (a, b))
    elif kind == 'O':
        w, h = sizes
        radius = min(w, h)/2
        dx, dy = w/2 - radius, h/2 - radius
        axis = LineString([(x-dx, y-dy), (x+dx, y+dy)])
        inset = radius - max(axis.distance(Point(p)) for p in (a, b))
    else:
        require(kind == 'R', 'Unsupported plated aperture')
        w, h = sizes
        inset = min(min(w/2 - abs(px-x), h/2 - abs(py-y)) for px, py in (a, b))
    return inset - diameter/2


def group_pins(layers, points, pth, vias, apertures):
    # Compute copper by layer independently of IPC net names. Each plated
    # barrel must have an unbroken annulus on all four layers before joining.
    surfaces = {k: list(union(layers[k]).geoms) for k in COPPER}
    trees = {k: STRtree(v) for k, v in surfaces.items()}
    barrels = [capsule(a, b, d) for a, b, d in pth]
    holes = STRtree(barrels)
    flashes = {k: STRtree(layers[k]['Via'] + layers[k]['Pad']) for k in COPPER}
    tools = {k: apertures[k]['Via'] + apertures[k]['Pad'] for k in COPPER}
    used = defaultdict(set)
    parent = {}

    def root(k):
        while k in parent:
            k = parent[k]
        return k

    owners = []
    annulus = math.inf
    for ref, net, pt, through in points:
        plated = None
        if through:
            plated = find_one(holes, pt, ref)
            require((pth[plated] in vias) == ref.startswith('VIA@'), 'Hole type mismatch ' + ref)
            require(plated not in used['holes'] and pt.distance(barrels[plated].centroid) < .003,
                    'Wrong or repeated hole ' + ref)
            used['holes'].add(plated)
        for layer in COPPER if through else ('GTL',):
            mark = find_one(flashes[layer], pt, layer+' '+ref)
            require(mark not in used[layer], 'Multiple IPC records in one flash')
            used[layer].add(mark)
            flash = flashes[layer].geometries[mark]
            require(pt.distance(flash.centroid) < .003, 'Wrong pad center ' + ref)
            node = layer, find_one(trees[layer], pt, layer+' '+ref)
            if through:
                barrel = barrels[plated]
                require(flash.contains(barrel), 'Drill outside copper annulus ' + ref)
                annulus = min(annulus, ring_width(tools[layer][mark], pth[plated]))
            if layer == 'GTL':
                top = node
                owners.append((node, ref, net))
            elif root(node) != root(top):
                parent[root(node)] = root(top)

    require(len(used['holes']) == len(barrels), 'Missing plated drill')
    for k in COPPER:
        require(len(used[k]) == len(flashes[k].geometries), 'Extra pad or via in '+k)
    labels = defaultdict(set)
    islands = defaultdict(set)
    for node, ref, net in owners:
        labels[root(node)].add(net)
        islands[net].add(root(node))
    shorted = [sorted(nets) for nets in labels.values() if len(nets) > 1]
    opened = [net for net, nodes in islands.items() if len(nodes) > 1]
    require(not shorted and not opened, f'Copper bridges {shorted}, split nets {opened}')
    # R1 has a nominal 0.1500 mm minimum. Only absorb floating-point noise.
    require(annulus >= .15 - 1e-9, 'Insufficient plated annulus')
    return surfaces, {k: [next(iter(labels[root((k, i))]), '') for i in range(len(v))]
                      for k, v in surfaces.items()}, annulus


def spacing(items, nets=None):
    """Nearest separated pair (or pair on different nets), in mm."""
    index = STRtree(items)
    distances = (geom.distance(items[j]) for i, geom in enumerate(items)
                 for j in index.query(geom, predicate='dwithin', distance=1.0)
                 if j > i and (nets is None or nets[i] != nets[j]))
    return min(distances)


def analyze(gerber, ipc, intent):
    apertures = {}
    layers, pth, vias, npth = read_data(gerber, apertures=apertures)
    require(len(intent) == 217 and sum(not n for n in intent.values()) == 15 and
            len(set(intent.values()) - {''}) == 46, 'Unexpected pin population')
    points = list(ipc_points(ipc.read_text('utf8'), intent))
    surfaces, names, annulus = group_pins(layers, points, pth, vias, apertures)
    require(len(points) == len(vias)+217, 'IPC point count')
    bare = unary_union([capsule(*d) for d in npth])
    drills_area = unary_union([capsule(*d) for d in pth+npth])
    require(len(drills_area.geoms) == len(pth+npth), 'Overlapping drilled features')
    outline = union(layers['GKO'])
    board = box(0, 0, 98, 76)
    require(outline.symmetric_difference(board.boundary.buffer(.0508, quad_segs=24)).area < .001,
            'Incorrect board outline')
    report = {}
    for k, geoms in surfaces.items():
        require(all(names[k]), 'Copper with no IPC owner on '+k)
        plane = [(name, round(g.area, 2)) for name, g in zip(names[k], geoms) if g.area > 200]
        copper = unary_union(geoms)
        require(board.contains(copper), 'Copper beyond outline '+k)
        clearance = spacing(geoms, names[k])
        edge = copper.distance(board.boundary)
        np_gap = copper.distance(bare)
        require(clearance >= .18 and edge >= .35 and np_gap >= .25,
                f'{k} spacing/edge/NPTH under review threshold')
        if k in ('GTL', 'G1', 'GBL'):
            require(len(plane) == 1 and plane[0][0] == 'GND' and plane[0][1] > 5600,
                    f'GND pour missing or fragmented on {k}')
        else:
            require(sorted(n for n, _ in plane) == ['V30', 'V33'], 'Missing regulated plane')
        report[k] = dict(connected_shapes=len(geoms),
                         copper_area_before_drill_mm2=round(copper.area, 3),
                         different_net_clearance_mm=round(clearance, 4),
                         board_edge_mm=round(edge, 4), npth_mm=round(np_gap, 4),
                         large_regions_mm2=dict(plane))

    masks = {}
    for side, mask_key, silk_key, count in [('top', 'GTS', 'GTO', 217), ('bottom', 'GBS', 'GBO', 59)]:
        mask = union(layers[mask_key])
        silk = union(layers[silk_key])
        require(len(mask.geoms) == count and not silk.is_empty, 'Missing openings or silk '+side)
        silk_gap = silk.distance(mask)
        web = spacing(list(mask.geoms))
        require(board.contains(silk) and silk_gap >= .10 and web >= .10,
                f'{side} mask web or silk interference')
        require(not silk.intersects(bare), 'Silk over unplated drill')
        masks[side] = dict(openings=count, mask_web_mm=round(web, 4),
                           silk_gap_mm=round(silk_gap, 4),
                           silk_edge_mm=round(silk.distance(board.boundary), 4))
    paste = union(layers['GTP'])
    require(len(paste.geoms) == 158 and union(layers['GTS']).covers(paste), 'Top paste mismatch')
    solder = {k: STRtree(layers[k]['Pad']) for k in ('GTS', 'GBS')}
    paste_tree = STRtree(list(paste.geoms))
    for ref, _, pt, through in points:
        if ref.startswith('VIA@'):
            require(all(len(tr.query(pt, predicate='within')) == 0 for tr in solder.values()), 'Exposed via')
        else:
            find_one(solder['GTS'], pt, ref)
            if through:
                find_one(solder['GBS'], pt, ref)
            else:
                find_one(paste_tree, pt, ref)
        if through:
            require(not paste.contains(pt), 'Paste on plated hole '+ref)
    return dict(scope='MP4-FM-R1 · Gerber geometry + IPC-D-356A + independent pin intent',
                status='pass', production='blocked', gerber_sha256=sha256(gerber.read_bytes()).hexdigest(),
                ipc_sha256=sha256(ipc.read_bytes()).hexdigest(), board_mm=[98, 76], pins=len(intent),
                nets=46, isolated_nc=15, smd_paste_openings=158, plated_component_holes=len(pth)-len(vias),
                plated_slots=sum(a != b for a, b, _ in pth), plated_including_vias=len(pth),
                vias=len(vias), npth=len(npth), annulus_min_mm=round(annulus, 7),
                copper=report, mask=masks, opens=0, shorts=0, unassigned_copper=0)


def current():
    folder = ROOT/'fab'
    return analyze(folder/'MP4-FM-R1-Gerber.zip', folder/'MP4-FM-R1.356a',
                   json.loads((ROOT/'engineering-intent.json').read_bytes()))


if __name__ == '__main__':
    print(json.dumps(current(), ensure_ascii=False, indent=2))
