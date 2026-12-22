"""AA-20..24. Negotiated routing on a trial board, in mil.

The cost map is advisory. Only geometrically legal, complete jobs can be
published. A job is a whole net or both rails of a differential pair.
"""
from collections import Counter, defaultdict
from dataclasses import dataclass, replace
import math

from shapely import LineString, STRtree
from shapely.ops import nearest_points, unary_union

from reda.core import security
from . import router
from .electrical import pin_loop_issues
from .geometry import CopperIndex
from .rules import fabrication_issues, net_width, reference_planes, width_issue
from .spacing import resolve


# Extra channel candidates and maximum number of displaced jobs per repair.
_MODES = {'light': (2, 1), 'standard': (8, 2), 'full': (20, 4)}


@dataclass
class _Result:
    steps: list
    copper: list
    taps: int = 0


class _Channels:
    """Sparse layer cells. Measure usable transverse spans against fixed geometry."""
    def __init__(self, board, r, log):
        self.r = r
        self.log = log
        self.fixed = board.copper
        self.tree = STRtree([c.shape for c in self.fixed])
        self.keepouts = STRtree(board.keepouts)
        self.inside = board.outline.buffer(-r['clearance'])
        x, y, a, b = board.outline.bounds
        self.origin = x, y
        self.size = max(4*(r['width']+r['clearance']), 2*r['grid'], (a-x)/256, (b-y)/256)
        self.spans = {}
        self.history = Counter()
        self.load = Counter()

    def cell(self, x, y, layer):
        return (math.floor((x-self.origin[0])/self.size),
                math.floor((y-self.origin[1])/self.size), layer)

    def cells(self, a, b, layer):
        # Midpoint quadrature also bounds work when grid pitch is tiny.
        count = min(1024, max(1, math.ceil(2*math.dist(a,b)/self.size)))
        for i in range(count):
            t = (i+.5)/count
            yield self.cell(a[0]+t*(b[0]-a[0]), a[1]+t*(b[1]-a[1]), layer)

    def capacity(self, cell, horizontal, pitch):
        key = cell, horizontal
        gap = self.r['clearance']
        if key not in self.spans:
            if len(self.spans)%64==0:
                security.checkpoint()
            i,j,k = cell
            s = self.size
            x,y = self.origin[0]+i*s, self.origin[1]+j*s
            gate = LineString([(x+s/2,y),(x+s/2,y+s)] if horizontal else
                              [(x,y+s/2),(x+s,y+s/2)])
            free = gate.intersection(self.inside)
            hits = self.tree.query(gate, predicate='dwithin', distance=gap)
            shapes = [self.fixed[h].shape for h in hits if k in self.fixed[h].layers]
            shapes.extend(self.keepouts.geometries[h] for h in
                          self.keepouts.query(gate, predicate='dwithin', distance=gap))
            if shapes:
                free = free.difference(unary_union(shapes).buffer(gap))
            self.spans[key] = [g.length for g in getattr(free,'geoms',[free]) if g.length]
        return sum(math.floor((length+gap+1e-7)/pitch) for length in self.spans[key])

    def occupy(self, results):
        self.load.clear()
        for result in results:
            occupied = {}
            for c in result.copper:
                for layer in c.layers:
                    cells = (self.cells(*c.path,layer) if c.path else
                             [self.cell(*c.center,layer)])
                    for cell in cells:
                        key = cell,c.net
                        occupied[key] = max(occupied.get(key,0), c.width+self.r['clearance'])
            for (cell,_),width in occupied.items():
                self.load[cell] += width

    def price(self, net, mode):
        pitch = net_width(self.r,net)+self.r['clearance']
        cache = {}
        def cost(path):
            total = 0.
            for (x,y,k),(u,v,l) in zip(path,path[1:]):
                if k != l:
                    total += self.r['via']*self.history[self.cell(x,y,l)]
                    continue
                horizontal = abs(u-x) >= abs(v-y)
                weights = []
                for cell in self.cells((x,y),(u,v),k):
                    key = cell,horizontal
                    if key not in cache:
                        lanes = self.capacity(cell,horizontal,pitch)
                        demand = 1 + self.load[cell]/pitch
                        pressure = demand/max(1,lanes)
                        self.log['capacity_checks'] += 1
                        if demand > lanes:
                            self.log['overflows'] += 1
                        if self.history[cell]:
                            self.log['history_hits'] += 1
                        cache[key] = (.12*max(0,pressure-.25) + .4*max(0,demand-lanes)
                                      + 1.5*self.history[cell])
                    weights.append(cache[key])
                total += math.hypot(u-x,v-y)*sum(weights)/len(weights)
            return total
        cost.lookahead = _MODES[mode][0]
        return cost


def _project(pin, segment):
    """Closest tap on a real, already routed segment, preserving its layer."""
    (x,y),(u,v) = segment.path
    dx,dy = u-x,v-y
    t = ((pin.center[0]-x)*dx+(pin.center[1]-y)*dy)/(dx*dx+dy*dy)
    if 0 < t < 1:
        return (x+t*dx,y+t*dy), True
    return segment.path[int(t>=1)], False


def _tree(board, pins, net, r, budget, variant, slots):
    """Grow a trunk and attach remaining terminals to pads, bends or interior taps."""
    before = len(board.copper)
    steps = []
    taps = 0
    pins = list(pins)
    width = net_width(r,net)
    layers = set(r['signal_layers'])
    engine = router.channel if r.get('engine')=='channel' else router.search
    for i,p in enumerate(pins):
        if p.ref not in r['fanout']:
            continue
        if budget[0]<=0 or len(steps)>=slots:
            return None
        budget[0] -= 1
        dx,dy = r['fanout'][p.ref]
        end = p.center[0]+dx,p.center[1]+dy
        k = p.layers[0]
        if (len(p.layers)!=1 or k not in layers or
                not router.RoutingSpace(board,net,r).clear(LineString([p.center,end]).buffer(width/2),(k,))):
            return None
        steps.extend(router.emit(board,net,[(*p.center,k),(*end,k)],r))
        pins[i] = replace(p,center=end)

    # Prefer an axial trunk with a wide span. Do not force an impossible
    # layer transition on the single-layer channel engine.
    def rank(pair):
        a,b = pair
        x,y = a.center
        u,v = b.center
        return (bool(layers.intersection(a.layers,b.layers)), max(abs(x-u),abs(y-v)),
                -min(abs(x-u),abs(y-v)))
    a,b = max(((a,b) for i,a in enumerate(pins) for b in pins[i+1:]), key=rank)
    pending = [p for p in pins if p is not a and p is not b]
    nearest = {}
    tap = False
    while True:
        security.checkpoint()
        if budget[0]<=0 or len(steps)>=slots:
            return None
        pos = len(board.copper)
        if a.center==b.center and layers.intersection(a.layers,b.layers):
            budget[0] -= 1
        else:
            path = engine(board,net,a,b,r,budget,variant)
            if not path:
                return None
            steps.extend(router.emit(board,net,path,r))
            taps += int(tap)
        if len(steps)>slots:
            return None
        if not pending:
            return _Result(steps,board.copper[before:],taps)
        for i,p in enumerate(pending):
            def offer(center, ls, interior):
                common = layers.intersection(ls,p.layers)
                dist = math.dist(center,p.center)
                distance = dist if common else dist+max(5*r['grid'],2*r['via'])
                key = (not common and engine is router.channel, distance, dist)
                if i not in nearest or key<nearest[i][0]:
                    nearest[i] = key,replace(p,center=center,layers=ls),interior
            for end in (a,b):
                offer(end.center,end.layers,False)
            for c in board.copper[pos:]:
                if c.path:
                    xy,inside = _project(p,c)
                    offer(xy,c.layers,inside)
                else:
                    offer(c.center,c.layers,False)
        index = min(range(len(pending)),key=lambda i:nearest[i][0])
        _,a,tap = nearest.pop(index)
        b = pending.pop(index)
        nearest = {i-(i>index):value for i,value in nearest.items()}


def _collision(a, b, board, r):
    layers = set(a.layers).intersection(b.layers)
    if not layers or (a.net==b.net and not a.kind==b.kind=='via'):
        return False
    gap = r['clearance']
    if a.kind==b.kind=='trace':
        gap = max(gap,r.get('trace_gap',0))
    spacing = board.rules.get('spacing')
    if spacing:
        def kind(c):
            return 'pth' if c.kind=='pad' and len(c.layers)>1 else c.kind
        limit = resolve(spacing,(kind(a),a.net),(kind(b),b.net),layers,gap)
        gap = max(gap,limit['limit_mil'])
    return a.shape.distance(b.shape)<gap-1e-7


def _radius(board, r):
    spacing = board.rules.get('spacing')
    return max(r['clearance'],r.get('trace_gap',0),
               spacing['max_mil'] if spacing and spacing['resolved'] else 0)


def _legal(board, result, r):
    """Recheck the emitted, compressed strokes and intra-job via/pair spacing."""
    overlay = board._index.overlay(board)
    radius = _radius(board,r)
    spaces = {}
    added = result.copper
    tree = STRtree([c.shape for c in added])
    for i,c in enumerate(added):
        if i%64==0:
            security.checkpoint()
        if c.net not in spaces:
            spaces[c.net] = router.RoutingSpace(board,c.net,r)
        if not spaces[c.net].clear(c.shape,c.layers):
            return False
        if any(_collision(c,d,board,r) for d in overlay.near(c.shape,radius)):
            return False
        for j in tree.query(c.shape,predicate='dwithin',distance=radius):
            if i<j and _collision(c,added[j],board,r):
                return False
    return True


def _blockers(probe, movable, channels, board, r):
    """Return only owners in actual clearance conflict and charge their cells."""
    owners = [(job,c) for job,result in movable.items() for c in result.copper]
    tree = STRtree([c.shape for _,c in owners])
    blocked = set()
    hot = set()
    for i,c in enumerate(probe.copper):
        if i%32==0:
            security.checkpoint()
        for j in tree.query(c.shape,predicate='dwithin',distance=_radius(board,r)):
            job,d = owners[j]
            if _collision(c,d,board,r):
                blocked.add(job)
                point,_ = nearest_points(c.shape,d.shape)
                for layer in set(c.layers).intersection(d.layers):
                    hot.add(channels.cell(point.x,point.y,layer))
    channels.history.update(hot)
    return [job for job in movable if job in blocked]


def _preflight(job, pads, board, existing, r, slots):
    for net in job:
        width = net_width(r,net)
        issue = width_issue(board,r,width)
        if issue:
            return f'{net} {issue} ({width} mil)'
        if net in board.locked_nets:
            return net+' 网络已锁定'
        if net in existing or len(pads[net])<2:
            return net+' 已有铜线或不足两焊盘'
        if net in r.get('reference_nets',()):
            if not set(r['signal_layers']).intersection(r['_planes']):
                return net+' 无参考平面证据'
            if any(not router._referenced_pad(p,r['_planes'],r) for p in pads[net]):
                return net+' 焊盘出线跨参考平面缺口'
        if len(pads[net])-1>slots:
            return net+' 端点数超过剩余操作预算'
    if len(job)==2 and any(len(pads[n])!=2 for n in job):
        return '/'.join(job)+' 成对布线需要双端网络'


def route(board, r, variant, budget):
    """Mutate the trial board only at commit. All speculative work shares budget."""
    cfg = r['_aa']
    mode = cfg['mode']
    _,max_blockers = _MODES[mode]
    log = r['_aa_log']
    initial = budget[0]
    log.update(mode=mode,rounds=0,attempts=0,spent=0,order=[],critical=[],trees=0,
               tree_taps=0,capacity_checks=0,overflows=0,history_cells=0,history_hits=0,
               conflicts=0,ripups=0,repairs=0,rollbacks=0,routed=0)
    security.checkpoint()
    issues = fabrication_issues(r)+pin_loop_issues(board,r['electrical'])
    if issues:
        return [],issues
    if not r['signal_layers'] or not set(r['signal_layers'])<=set(board.routable):
        return [],['未启用、锁定或非信号层']
    r = dict(r,_planes=reference_planes(r))
    pads = defaultdict(list)
    for p in board.pads():
        if p.net:
            pads[p.net].append(p)
    existing = {c.net for c in board.copper if c.kind!='pad'}
    names = set(r['route'] or [n for n in pads if len(pads[n])>1 and n not in existing])
    names.update(r['reroute'])
    jobs = [tuple(pair) for pair in r['pairs'] if names.intersection(pair)]
    jobs.extend((n,) for n in sorted(names.difference(n for pair in jobs for n in pair)))
    priority = router.priority(board,r)
    roles = (r.get('strategy') or {}).get('roles',{})
    for n,ps in pads.items():
        if any(roles.get(p.ref) in ('critical','driver','sense') for p in ps):
            priority[n] = min(priority[n],1)
        if n in r.get('reference_nets',()) or any(n in g for g in r['groups']):
            priority[n] = min(priority[n],3)
    def rank(job):
        return min(priority[n] for n in job)
    jobs.sort(reverse=bool(variant%2))
    if jobs:
        pivot = (variant//2)%len(jobs)
        jobs = jobs[pivot:]+jobs[:pivot]
    # Soft advice may break ties within a safety tier; it cannot displace
    # a more critical job or authorize a new net.
    preferred=set(cfg.get('priority',()))
    jobs.sort(key=lambda job:(rank(job),not preferred.intersection(job),len(pads[job[0]])))
    log['order'] = [n for job in jobs for n in job]
    log['critical'] = [n for job in jobs if rank(job)<4 for n in job]
    # The caller has already removed and recorded each requested reroute.
    slots = 64-len(r['reroute'])
    base = board.clone()
    if base._index is None:
        base._index = CopperIndex(base)
    channels = _Channels(base,r,log)
    accepted = {}
    failures = {}
    retry = []
    def assemble(results):
        work = base.clone()
        for result in results.values():
            work.copper.extend(result.copper)
        return work

    def attempt(job, results, turn, allowance):
        room = slots-sum(len(v.steps) for v in results.values())
        remaining = [min(budget[0],allowance)]
        if remaining[0]<len(job) or room<sum(len(pads[n])-1 for n in job):
            return None
        security.checkpoint()
        log['attempts'] += 1
        work = assemble(results)
        start = remaining[0]
        try:
            if len(job)==2:
                remaining[0] -= 2
                offset = len(work.copper)
                steps = router.paired(work,pads,job,r,remaining)
                result = _Result(steps,work.copper[offset:]) if steps else None
            else:
                net = job[0]
                channels.occupy(results.values())
                opts = dict(r,_route_price=channels.price(net,mode))
                result = _tree(work,pads[net],net,opts,remaining,variant+turn,room)
        finally:
            budget[0] -= start-remaining[0]
        if result is not None and _legal(assemble(results),result,r):
            return result
        return None

    rounds = max(0,cfg['rounds'])
    for i,job in enumerate(jobs):
        security.checkpoint()
        issue = _preflight(job,pads,board,existing,r,slots)
        if issue:
            failures[job] = issue
            continue
        # Reserve work for untried jobs and a rollback-safe repair.
        reserve = min(budget[0]//2,2*(len(jobs)-i-1))
        if rounds and accepted:
            reserve = max(reserve,budget[0]//3)
        allowance = max(len(job),budget[0]-reserve)
        result = attempt(job,accepted,0,allowance)
        if result is not None:
            accepted[job] = result
        else:
            failures[job] = '/'.join(job)
            retry.append(job)

    for turn in range(1,rounds+1):
        if not retry or budget[0]<=0:
            break
        log['rounds'] = turn
        previous = budget[0]
        for job in retry.copy():
            if budget[0]<=0:
                break
            # Probe on immutable copper and higher priorities. Only the exact
            # conflict set may subsequently be displaced, as whole jobs.
            fixed = {k:v for k,v in accepted.items() if rank(k)<rank(job)}
            movable = {k:v for k,v in accepted.items() if k not in fixed}
            probe = attempt(job,fixed,turn,budget[0])
            if probe is None:
                continue
            blocked = _blockers(probe,movable,channels,base,r)
            log['conflicts'] += len(blocked)
            if len(blocked)>max_blockers:
                continue
            trial = {k:v for k,v in accepted.items() if k not in blocked}
            if sum(len(v.steps) for v in trial.values())+len(probe.steps)>slots:
                continue
            trial[job] = probe
            log['ripups'] += len(blocked)
            if turn%2==0:
                blocked.reverse()
            for displaced in blocked:
                replacement = attempt(displaced,trial,turn,budget[0])
                if replacement is None:
                    log['rollbacks'] += 1
                    break
                trial[displaced] = replacement
            else:
                accepted = trial
                retry.remove(job)
                del failures[job]
                log['repairs'] += 1
        if previous==budget[0]:
            break

    steps = [s for result in accepted.values() for s in result.steps]
    for job in retry:
        reason = (' 搜索或操作预算耗尽' if budget[0]<len(job) or
                  len(steps)+sum(len(pads[n])-1 for n in job)>slots
                  else ' 在板框、禁布区和铜间距约束下未找到完整路径')
        failures[job] += reason
    log.update(spent=initial-budget[0],history_cells=len(channels.history),
               failed_nets=[n for job in failures for n in job],
               channel_sections=len(channels.spans),
               trees=sum(len(pads[job[0]])>2 for job in accepted),
               tree_taps=sum(v.taps for v in accepted.values()),
               routed=sum(len(job) for job in accepted))
    if accepted:
        board.copper = assemble(accepted).copper
    return steps,list(failures.values())
