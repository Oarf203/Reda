"""Check each native trace, pad centre and via against R1 CAM geometry and IPC ownership.

Print the per-net planar centreline ledger as CSV. Exclude pads, copper fills,
via barrel depth, external modules and cables from the length columns.
"""
from collections import Counter
import csv
from io import StringIO
import json
from math import dist
import sys

from shapely import STRtree
from shapely.geometry import Point

from board_index import BOARD, ROOT
from check_copper import COPPER, group_pins, ipc_points, read_data
from plot_reader import capsule, require
from reda.understanding.native import read

LAYERS = dict(zip(('top', 'inner1', 'inner2', 'bottom'), COPPER))
TOL = .00002  # mm, two grid steps in metric Gerber 4.5


def materialize():
    apertures = {}
    layers, plated, vias, _ = read_data(ROOT / 'fab/MP4-FM-R1-Gerber.zip', apertures=apertures)
    ipc = (ROOT / 'fab/MP4-FM-R1.356a').read_text('utf8')
    intent = json.loads((ROOT / 'engineering-intent.json').read_bytes())
    points = list(ipc_points(ipc, intent))
    surfaces, names, _ = group_pins(layers, points, plated, vias, apertures)
    return layers, apertures, vias, surfaces, names


def aligned_index(index, point, label):
    hits = index.query(point, predicate='dwithin', distance=TOL)
    require(len(hits) == 1, 'Ambiguous or absent ' + label)
    return int(hits[0])


def check(pcb, cam):
    layers, apertures, vias, surfaces, names = cam
    require(len(vias) == len(pcb['vias']) and all(a == b for a, b, _ in vias), 'Via drill count or type')
    drill_tree = STRtree([Point(a) for a, _, _ in vias])
    used = set()
    for via in pcb['vias']:
        pt = Point(via['x'], via['y'])
        index = aligned_index(drill_tree, pt, via['net'] + ' via drill')
        require(index not in used and abs(vias[index][2] - via['drill']) <= TOL, 'Via drill mismatch')
        used.add(index)

    for side, ext in LAYERS.items():
        copper = STRtree(surfaces[ext])

        def owner(pt):
            return names[ext][aligned_index(copper, pt, ext + ' copper')]

        flashes = apertures[ext]['Via']
        via_tree = STRtree([Point(pos) for pos, _, _ in flashes])
        require(len(flashes) == len(vias), 'Via count ' + ext)
        for via in pcb['vias']:
            pt = Point(via['x'], via['y'])
            _, kind, dims = flashes[aligned_index(via_tree, pt, ext + ' via')]
            require(kind == 'C' and abs(dims[0] - via['diameter']) <= TOL
                    and owner(pt) == via['net'], 'Via flash or net mismatch ' + ext)

        pads = apertures[ext]['Pad']
        # A custom pad's geometric components can be offset from its anchor.
        # In R1 every solderable terminal has one centred flash.
        terminals = STRtree([Point(pos) for pos, _, _ in pads])
        used = set()
        for pad in pcb['pins']:
            if ext != 'GTL' and pad['layer'] != 'both':
                continue
            key = pad['ref'] + '.' + pad['pin']
            pt = Point(pad['x'], pad['y'])
            idx = aligned_index(terminals, pt, ext + ' ' + key)
            require(idx not in used and owner(pt) == (pad['net'] or 'NC.' + key),
                    'Pad flash or net mismatch ' + key)
            used.add(idx)
        require(len(used) == len(pads), 'Extra component flash ' + ext)

        tracks = layers[ext].get('Track', [])
        tree = STRtree(tracks)
        used = set()
        for track in pcb['tracks']:
            if track['layer'] != side:
                continue
            shape = capsule(track['a'], track['b'], track['width'])
            pt = shape.representative_point()
            # The midpoint may also be under adjacent segments or pads. Compare
            # complete buffered strokes, independent of direction and file order.
            hits = [j for j in tree.query(pt, predicate='within')
                    if shape.hausdorff_distance(tracks[j]) <= TOL]
            require(len(hits) == 1 and hits[0] not in used and owner(pt) == track['net'],
                    f"Track geometry or net mismatch {ext} {track['net']} {track['a']}")
            used.add(hits[0])
        require(len(used) == len(tracks), 'Extra plotted track ' + ext)


def ledger(pcb):
    result = StringIO()
    rows = csv.writer(result, lineterminator='\n')
    rows.writerow(['net', 'pads', 'vias', 'segments', *(k + '_mm' for k in COPPER),
                   'total_mm', 'min_width_mm', 'max_width_mm'])
    pins = Counter(p['net'] for p in pcb['pins'] if p['net'])
    vias = Counter(v['net'] for v in pcb['vias'])
    require(set(pins) == {t['net'] for t in pcb['tracks']} and set(vias) <= set(pins),
            'Unexpected net population')
    for net in sorted(pins):
        tracks = [t for t in pcb['tracks'] if t['net'] == net]
        lengths = Counter()
        widths = []
        for track in tracks:
            lengths[LAYERS[track['layer']]] += dist(track['a'], track['b'])
            widths.append(track['width'])
        values = [*(lengths[k] for k in COPPER), lengths.total(), min(widths), max(widths)]
        rows.writerow([net, pins[net], vias[net], len(tracks), *(f'{v:.4f}' for v in values)])
    return result.getvalue().encode('ascii')


def run():
    pcb = read(ROOT / BOARD)
    check(pcb, materialize())
    return ledger(pcb)


if __name__ == '__main__':
    sys.stdout.buffer.write(run())
