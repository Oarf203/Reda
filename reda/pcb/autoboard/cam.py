"""Trace independent Gerber copper components through plated drills and IPC ownership.

Adapted from the frozen MP4-FM-R1 acceptance checks. No reliance on solver
connectivity, screenshots, cached fill names or counts from the editor.
"""
from collections import defaultdict
import math
import re
from zipfile import ZipFile

from shapely import STRtree, get_parts
from shapely.affinity import scale
from shapely.geometry import LineString, Point, box
from shapely.ops import unary_union

from reda.core import security
from reda.hardware_ir.document import require
from reda.pcb import dfm
from reda.pcb.coordinates import MM
from reda.pcb.geometry import pad_shape
from reda.understanding.native import read
from .plot_reader import capsule, drills, parse_plot, union

COPPER = ('GTL', 'G1', 'G2', 'GBL')
PLOTS = (*COPPER, 'GTO', 'GBO', 'GTS', 'GBS', 'GTP', 'GKO')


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
        require(len(z.infolist())<=48 and sum(f.file_size for f in z.infolist())<=48000000,
                'Gerber exceeds CAM limits')
        require(all('/' not in n and '\\' not in n and
                    (n.rsplit('.',1)[-1] in (*PLOTS,'GDL','GDD','DRL') or
                     n in ('FlyingProbeTesting.json','PCB下单必读.txt'))
                    for n in z.namelist()),'Unexpected file or extra plot layer in Gerber')
        require(all(n in ('Drill_PTH_Through.DRL','Drill_NPTH_Through.DRL','Drill_PTH_Through_Via.DRL')
                    for n in z.namelist() if n.upper().endswith('.DRL')), 'Unsupported drill layer')
        require(z.testzip() is None and len(set(z.namelist())) == len(z.namelist()), 'Damaged archive or duplicate files')
        for ext in PLOTS:
            security.checkpoint()
            found=[n for n in z.namelist() if n.endswith('.'+ext)]
            if not found and ext in ('GBS','GTP'):
                layers[ext]={}
                continue
            require(len(found)==1,'Expected a single '+ext+' plot')
            name=found[0]
            flashes = None
            if apertures is not None and ext in COPPER:
                flashes = apertures[ext] = defaultdict(list)
            layers[ext] = parse_plot(z.read(name).decode('utf8'), flashes=flashes)
            if ext in COPPER:
                require(layers[ext].keys()<={'Copper','Pad','Via','Track'},'Unexpected copper primitive')
        def drill(key):
            file='Drill_'+key+'.DRL'
            if key in ('NPTH_Through','PTH_Through_Via') and file not in z.namelist():return []
            require(file in z.namelist(),'Missing '+file)
            return drills(z.read(file).decode('utf8'))
        pth = drill('PTH_Through')
        via = drill('PTH_Through_Via')
        npth = drill('NPTH_Through')
    require(len(set(pth)) == len(pth) and len(set(via)) == len(via) and set(via) <= set(pth), 'Drills and via subset disagree')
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
    surfaces = {k: list(get_parts(union(layers[k]))) for k in COPPER}
    trees = {k: STRtree(v) for k, v in surfaces.items()}
    barrels = [capsule(a, b, d) for a, b, d in pth]
    holes = STRtree(barrels)
    flashes = {k: STRtree(layers[k].get('Via',[]) + layers[k].get('Pad',[])) for k in COPPER}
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
    # Only absorb floating-point noise at the nominal 0.15 mm minimum.
    require(annulus >= .15 - 1e-9, 'Insufficient plated annulus')
    return surfaces, {k: [next(iter(labels[root((k, i))]), '') for i in range(len(v))]
                      for k, v in surfaces.items()}, annulus


def spacing(items, nets=None):
    """Nearest separated pair (or pair on different nets), in mm."""
    index = STRtree(items)
    distances = (geom.distance(items[j]) for i, geom in enumerate(items)
                 for j in index.query(geom, predicate='dwithin', distance=1.0)
                 if j > i and (nets is None or nets[i] != nets[j]))
    return min(distances,default=1.)



LAYERS = dict(zip(('top', 'inner1', 'inner2', 'bottom'), COPPER))
TOL = .00002  # mm, two grid steps in metric Gerber 4.5


def aligned_index(index, point, label):
    hits = index.query(point, predicate='dwithin', distance=TOL)
    require(len(hits) == 1, 'Ambiguous or absent ' + label)
    return int(hits[0])


def compare_artwork(pcb, cam):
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
        # This CAM profile requires one centred flash per terminal.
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



def compare_footprints(d,poses,layers,pth,vias):
    """Compare flashed terminals and plated slots with the original embedded library."""
    library,*_=dfm.extras(d.path)
    holes=STRtree([capsule(*r) for r in pth if r not in vias])
    copper={k:STRtree(layers[k].get('Pad',[])) for k in COPPER}
    seen=set()

    def check(tree,shape,label):
        # The native save rounds coordinates. The circle approximations used
        # for library shapes and Gerber also have different chord resolutions.
        expected=scale(shape,MM,MM,origin=(0,0))
        target=tree.geometries[find_one(tree,expected.centroid,label)]
        require(max(abs(a-b) for a,b in zip(expected.bounds,target.bounds))<=.001 and
                expected.hausdorff_distance(target)<=.002,'Footprint geometry mismatch '+label)

    for ref,(x,y,angle) in poses.items():
        loc=dict(x=x/MM,y=y/MM,angle=angle,layerId=1)
        for item in library[d.model['components'][ref]['footprint']].values():
            key=ref+'.'+str(item['num'])
            require(key in d.pads and key not in seen,'Unknown or repeated terminal '+key)
            seen.add(key)
            through=d.pads[key].through
            shape=pad_shape(item,loc)
            for k in COPPER if through else ('GTL',):
                check(copper[k],shape,k+' '+key)
            hole=item.get('hole') or {}
            if through:
                require(item.get('plated') is True and hole.get('holeType') in ('ROUND','SLOT'),
                        'Unrecognized plated drill '+key)
                check(holes,dfm.drill(item,hole,loc)[0],'PTH '+key)
            else:
                require(not hole.get('width'),'Unexpected SMD drill '+key)
    require(seen==d.pads.keys(),'Missing footprint records')


def _surfaces(d,layers,surfaces,names,bare,fields):
    board=box(0,0,d.w,d.h)
    outline=union(layers['GKO'])
    require(outline.symmetric_difference(board.boundary.buffer(.0508,quad_segs=24)).area<.006,
            'Gerber outline differs from the intended rectangle')
    reports={}
    for layer,geoms in surfaces.items():
        security.checkpoint()
        require(geoms and all(names[layer]), 'Copper with no IPC owner on '+layer)
        copper=unary_union(geoms)
        require(board.contains(copper),'Copper beyond board '+layer)
        clearance=spacing(geoms,names[layer])
        edge=copper.distance(board.boundary)
        gap=None if bare.is_empty else copper.distance(bare)
        require(clearance>=.18 and edge>=.35 and (gap is None or gap>=.25),
                f'{layer} spacing/edge/NPTH below .18/.35/.25 mm')
        regions={}
        expected=d.planes if layer=='G2' else [d.ground]
        for n in expected:
            rect=box(*fields[n])
            threshold=.75 if layer in ('GTL','GBL') else .80
            largest=max((g.intersection(rect).area for g,name in zip(geoms,names[layer]) if n==name),default=0)
            require(largest>=rect.area*threshold,f'{layer} {n} fill missing or fragmented')
            regions[n]=round(largest,3)
        reports[layer]=dict(shapes=len(geoms),different_net_clearance_mm=round(clearance,5),
                            board_edge_mm=round(edge,5),npth_mm=None if gap is None else round(gap,5),
                            plane_area_mm2=regions,copper_before_drill_mm2=round(copper.area,3))
    return reports


def _openings(d,layers,points,bare):
    through=sum(p.through for p in d.pads.values())
    board=box(0,0,d.w,d.h)
    masks={}
    for side,mask_key,silk_key,count in [('top','GTS','GTO',len(d.pads)),('bottom','GBS','GBO',through)]:
        mask=union(layers[mask_key])
        silk=union(layers[silk_key])
        openings=list(get_parts(mask))
        require(len(openings)==count and not silk.is_empty,'Missing openings or silk '+side)
        gap=silk.distance(mask) if openings else None
        web=spacing(openings)
        require(board.covers(silk) and (gap is None or gap>=.10) and web>=.10,
                side+' mask web, silk gap or edge interference')
        require(not silk.intersects(bare),'Silk over non-plated drill')
        masks[side]=dict(openings=count,mask_web_mm=round(web,5),
                         silk_gap_mm=None if gap is None else round(gap,5),
                         silk_edge_mm=round(silk.distance(board.boundary),5))
    paste=union(layers['GTP'])
    windows=list(get_parts(paste))
    require(len(windows)==len(d.pads)-through and (not windows or union(layers['GTS']).covers(paste)),
            'Top paste count or exposed opening mismatch')
    solder={k:STRtree(layers[k].get('Pad',[])) for k in ('GTS','GBS')}
    paste_tree=STRtree(windows)
    used=set()
    for ref,_,pt,barrel in points:
        if ref.startswith('VIA@'):
            require(all(len(tr.query(pt,predicate='within'))==0 for tr in solder.values()),'Exposed via')
        else:
            find_one(solder['GTS'],pt,ref)
            if barrel:
                find_one(solder['GBS'],pt,ref)
            else:
                mark=find_one(paste_tree,pt,ref)
                require(mark not in used,'Merged stencil windows')
                used.add(mark)
        if barrel:require(not paste.contains(pt),'Paste on plated hole '+ref)
    return masks,len(windows)


def analyze(d,pcb_path,gerber,ipc,layout,routing):
    """Check actual copper, openings, route geometry and drills against input pins."""
    from reda.ops.driver import sha
    require(gerber.stat().st_size<=12000000 and ipc.stat().st_size<=4000000,'CAM files too large')
    pins=d.model['intent']['pins']
    require(pins=={k:p.net for k,p in d.pads.items()},'Source pin intent differs')
    apertures={}
    layers,pth,vias,npth=read_data(gerber,apertures=apertures)
    points=list(ipc_points(ipc.read_text('utf-8-sig'),pins))
    require(len(points)==len(pins)+len(vias) and len(vias)==routing['vias'],'IPC or via count mismatch')
    require(len(pth)==sum(p.through for p in d.pads.values())+len(vias) and
            len(npth)==len(layout['holes']),'Unexpected drilled features')
    for ref,_,_,through in points:
        require(ref.startswith('VIA@') or d.pads[ref].through==through,'IPC mounting type mismatch '+ref)
    for x,y,dia in layout['holes']:
        require(sum(a==b and math.dist((x,y),a)<.0001 and abs(diameter-dia)<.0001
                    for a,b,diameter in npth)==1,'NPTH size or location mismatch')
    drills_area=unary_union([capsule(*r) for r in pth+npth])
    require(len(get_parts(drills_area))==len(pth+npth),'Overlapping drilled features')
    bare=unary_union([capsule(*r) for r in npth])
    security.checkpoint()
    compare_footprints(d,layout['poses'],layers,pth,vias)
    surfaces,names,annulus=group_pins(layers,points,pth,vias,apertures)
    copper=_surfaces(d,layers,surfaces,names,bare,routing['fields'])
    masks,stencil=_openings(d,layers,points,bare)
    native=read(pcb_path)
    require(len(native['tracks'])==routing['lines'] and len(native['pins'])==len(pins),
            'PCB readback count mismatch')
    compare_artwork(native,(layers,apertures,vias,surfaces,names))
    return dict(status='PASS',scope='Gerber + IPC-D-356A + PCB + input pins',production='blocked',
                pin_intent=d.model['intent']['origin'],independent_netlist=d.model['intent']['independent'],
                gerber_sha256=sha(gerber),ipc_sha256=sha(ipc),pcb_sha256=sha(pcb_path),
                board_mm=[d.w,d.h],pins=len(pins),nets=len(d.by_net),isolated_nc=sum(not n for n in pins.values()),
                tracks=len(native['tracks']),vias=len(vias),component_pth=len(pth)-len(vias),
                annulus_min_mm=round(annulus,6) if pth else None,npth=len(npth),copper=copper,
                mask=masks,smd_paste_openings=stencil,opens=0,shorts=0,unassigned_copper=0,
                spacing_search_radius_mm=1)
