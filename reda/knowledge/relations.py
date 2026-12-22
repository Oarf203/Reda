"""X-05/20: directed engineering dependencies and process-local pure check reuse.

Impact is a scheduling hint, never a verification verdict. An edge points from
an input to a dependent; bidirectional coupling needs both directed edges.
"""
from collections import OrderedDict, defaultdict, deque
from decimal import getcontext
import json
from math import copysign
import re
from threading import Lock
from weakref import ref

from reda.core.digest import sha


KINDS = frozenset(('electrical', 'function', 'power', 'current', 'signal',
                   'thermal', 'mechanical', 'verification'))


def example():
    """A small independent graph on each call; try changing U1 or Q1."""
    links = [
        ('electrical', 'U1', 'VDD'),
        ('function', 'U1', 'driver'),
        ('power', 'VDD', 'driver'),
        ('signal', 'driver', 'Q1'),
        ('current', 'Q1', 'loop'),
        ('thermal', 'Q1', 'heatsink'),
        ('mechanical', 'heatsink', 'enclosure'),
        ('verification', 'loop', 'check:return'),
        ('verification', 'enclosure', 'check:clearance'),
    ]
    return {'edges': [{'kind': kind, 'from': src, 'to': dst} for kind, src, dst in links]}


def _node(value):
    return isinstance(value, str) and bool(value.strip())


def analyze(graph, changed):
    """Find downstream changes and a shortest typed witness for each node.

    On full=True the list is only the known scope. Recheck the entire project,
    not just this list. Producers must mark partial graphs with complete=False.
    A valid empty change list means an explicitly unchanged revision.
    """
    graph = graph if isinstance(graph, dict) else {}
    edges = graph.get('edges')
    links = defaultdict(set)
    known = set()
    errors = set()
    if graph.get('complete', True) is not True:
        errors.add('incomplete_graph')
    if not isinstance(edges, list) or not edges:
        errors.add('missing_edges')
        edges = []
    for edge in edges:
        if not isinstance(edge, dict):
            errors.add('invalid_edge')
            continue
        src, dst, kind = edge.get('from'), edge.get('to'), edge.get('kind')
        known.update(name for name in (src, dst) if _node(name))
        if not (_node(src) and _node(dst)):
            errors.add('invalid_edge')
        elif not isinstance(kind, str) or kind not in KINDS:
            errors.add('unknown_kind')
        else:
            links[src].add((dst, kind))

    if not isinstance(changed, list):
        errors.add('invalid_change')
        changed = [changed] if _node(changed) else []
    roots = {name for name in changed if _node(name)}
    if not all(_node(name) for name in changed):
        errors.add('invalid_change')
    if roots - known:
        errors.add('unknown_node')
    if errors:
        return dict(full=True, impacted=sorted(known | roots), reasons=sorted(errors), trace={})

    # Multi-source BFS stores just one predecessor per node, even on long,
    # cyclic or diamond-shaped dependencies. Sorting makes ties reproducible.
    queue = deque(sorted(roots))
    trace = dict.fromkeys(queue)
    while queue:
        src = queue.popleft()
        for dst, kind in sorted(links.get(src, ())):
            if dst not in trace:
                trace[dst] = {'from': src, 'to': dst, 'kind': kind}
                queue.append(dst)
    return dict(full=False, impacted=sorted(trace), reasons=[], trace=trace)


def chain(result, node):
    """Expand a witness on demand. No witness is claimed on full fallback."""
    if result['full'] or node not in result['trace']:
        return None
    path = []
    while (edge := result['trace'][node]) is not None:
        path.append(edge.copy())
        node = edge['from']
    return path[::-1]


_ENTRIES = 32
_BYTES = 64 * 1024
_cache = OrderedDict()
_lock = Lock()
_FILE_KEY = re.compile(r'(?:^|_)(?:paths?|files?|filenames?|dirs?|folders?|directory|root|urls?|uris?)$', re.I)
# Ref.pin identifiers and finding IDs also contain dots (U1.OUT, power.stackup).
_FILE_NAME = re.compile(r'\.(?:eprj3|epcb2|esch2|ecfg|json|pdf|csv|tsv|step|stp|txt|md|xml|xlsx|docx)$', re.I)


def _encode(value):
    """Accept bounded, file-independent JSON trees only, preserving types/order."""
    remaining = _BYTES
    keys = set()

    def safe(item, depth):
        nonlocal remaining
        remaining -= 1
        if remaining < 0 or depth > 24:
            return False
        if type(item) is str:
            remaining -= len(item)
            return (remaining >= 0 and not ('/' in item or '\\' in item
                    or ('.' in item and _FILE_NAME.search(item.strip()))))
        if type(item) is dict:
            if len(item) > remaining:
                return False
            for k, v in item.items():
                if type(k) is not str or not safe(k, depth + 1):
                    return False
                if k not in keys:
                    if _FILE_KEY.search(k):
                        return False
                    keys.add(k)
                if not safe(v, depth + 1):
                    return False
            return True
        if type(item) is list:
            if len(item) > remaining:
                return False
            for v in item:
                if not safe(v, depth + 1):
                    return False
            return True
        if type(item) is int:
            return item.bit_length() <= 256
        return item is None or type(item) in (float, bool)

    if not safe(value, 0):
        return None
    try:
        raw = json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(',', ':')).encode()
    except ValueError:
        return None
    return raw if len(raw) <= _BYTES else None


def checked(domain, data, evaluator):
    """Return (rows, hit) for a pure, read-free evaluator of the exact input.

    Include project/revision and rule context in domain or data if relevant.
    Never use this for external reads, mandatory checks or mutable context.
    A miss may run concurrently; no user code runs under the cache lock.
    """
    raw = _encode(data) if _node(domain) and len(domain) <= 256 else None
    if raw is None:
        return evaluator(data), False
    try:
        identity = ref(evaluator)
    except TypeError:
        return evaluator(data), False
    # A weak identity guard prevents both retaining project closures and
    # reusing a result after Python recycles a dead evaluator's address.
    key = (domain, id(evaluator), sha(raw))
    with _lock:
        entry = _cache.get(key)
        if entry and entry[0]() is evaluator:
            _cache.move_to_end(key)
        else:
            entry = None
    if entry:
        return json.loads(entry[1]), True

    rows = evaluator(data)
    if type(rows) is list and all(type(row) is dict for row in rows):
        payload = _encode(rows)
        if payload is not None:
            with _lock:
                _cache[key] = (identity, payload)
                _cache.move_to_end(key)
                if len(_cache) > _ENTRIES:
                    _cache.popitem(last=False)
    return rows, False


# Y-06 keeps one complete generation per project/snapshot and domain. Only
# the domain adapters below may declare tasks. The generic checked() cache
# and its file guard are deliberately independent of these projections.
_generations = OrderedDict()


def _same_json(value, saved):
    """Compare against a private, already guarded JSON tree, including order.

    Plain equality conflates booleans, integers, floats and signed zeros.
    The saved tree bounds traversal even for a malformed new input.
    """
    kind = type(saved)
    if type(value) is not kind:
        return False
    if kind is dict:
        if len(value) != len(saved):
            return False
        for (key, item), (old_key, old_item) in zip(value.items(), saved.items()):
            if type(key) is not str or key != old_key or not _same_json(item, old_item):
                return False
        return True
    if kind is list:
        if len(value) != len(saved):
            return False
        for item, old_item in zip(value, saved):
            if not _same_json(item, old_item):
                return False
        return True
    if kind is float and saved == 0:
        return value == 0 and copysign(1, value) == copysign(1, saved)
    return value == saved


class _Tasks:
    def __init__(self, key):
        self.key = key
        with _lock:
            self.previous, self.whole = _generations.get(key, ({}, None))
        self.current = {}
        self.encoded_rows = {}
        self.stats = dict(hits=0, computed=0, bypassed=0)
        self.size = 0

    @staticmethod
    def digest(inputs):
        # Only called by the domain adapters on subsets of the guarded
        # private snapshot, guarded task results and internal constants.
        raw = json.dumps(inputs, ensure_ascii=False, allow_nan=False,
                         separators=(',', ':')).encode()
        if len(raw) > _BYTES:
            raise ValueError('不缓存未通过保护的任务输入')
        return sha(raw)

    def run(self, kind, inputs, calculate, *args, with_digest=False):
        """Exact, ordered dependency values include branch selectors and IDs."""
        key = (kind, calculate, self.digest(inputs))
        payload = self.previous.get(key)
        if payload is None:
            result = calculate(*args)
            payload = _encode(result)
            if payload is None:
                raise ValueError('不缓存未通过保护的计算结果')
            self.stats['computed'] += 1
        else:
            result = json.loads(payload)
            self.stats['hits'] += 1
        self._record(key, payload, result)
        return (result, key[2]) if with_digest else result

    def _record(self, key, payload, result):
        self.current[key] = payload
        self.size += len(payload)
        if type(result) is dict:
            self.encoded_rows[id(result)] = (result, payload)

    def match_fields(self, data, adapter):
        """Check the new private tree against the last validated generation."""
        saved = self.whole[1] if self.whole and self.whole[0] is adapter else {}
        self.unchanged = {k for k in data if k in saved and _same_json(data[k], saved[k])}
        return self.unchanged

    def replay(self, fields, handlers):
        """Carry over a complete independent group only if every input matches."""
        if not self.unchanged.issuperset(fields):
            return None
        entries = [(key, raw) for key, raw in self.previous.items() if key[0] in handlers]
        if not entries or any(handlers[key[0]] is not key[1] for key, _ in entries):
            return None
        results = []
        decoded = json.loads(b'[' + b','.join(raw for _, raw in entries) + b']')
        for (key, raw), result in zip(entries, decoded):
            self._record(key, raw, result)
            results.append((key[0], result))
        self.stats['hits'] += len(entries)
        return results

    def exact(self, data, module):
        """Skip projection and encoding only for an exact validated snapshot."""
        if not self.whole:
            return None
        adapter, saved, payload, count = self.whole
        if adapter is not module._incremental or not _same_json(data, saved):
            return None
        # Retain the same code-identity rule as individual task hits.
        if any(getattr(module, getattr(fn, '__name__', ''), None) is not fn
               for _,fn,_ in self.previous):
            return None
        return json.loads(payload), dict(hits=count, computed=0, bypassed=0)

    def publish(self, adapter, saved, input_size, rows):
        # Replace the entire dependency set, including deletions and disabled
        # branches. Never expose partially evaluated or over-budget snapshots.
        if not self.current or self.size > _BYTES:
            raise ValueError('无可缓存的任务或结果超出预算')
        whole = None
        # Reassemble in final display order from individually guarded results.
        # Missing-group diagnostics and nested overlap rows need their own guard.
        if self.size + input_size < _BYTES:
            parts = [self.encoded_rows[id(row)][1] if id(row) in self.encoded_rows
                     else _encode(row) for row in rows]
            if all(parts) and self.size + input_size + sum(map(len, parts)) + len(parts) + 1 <= _BYTES:
                payload = b'[' + b','.join(parts) + b']'
                whole = (adapter, saved, payload, self.stats['hits'] + self.stats['computed'])
        with _lock:
            _generations[self.key] = (self.current,whole)
            _generations.move_to_end(self.key)
            if len(_generations) > _ENTRIES:
                _generations.popitem(last=False)


def incremental(name, data, scope, *, complete=False):
    """Return (findings, task counts) for a scoped, read-only preview.

    scope is the caller's project and snapshot fingerprint. Rebuild the
    active task list on every changed input, never trust a change hint.
    hits and computed count pure subtasks. A bypass counts as one full pass.
    """
    if name == 'power':
        from . import power as module
    elif name == 'production':
        from . import production as module
    else:
        raise ValueError('增量预审仅支持 power 和 production')
    options = dict(complete=complete) if name == 'production' else {}
    if (type(scope) is str and 0 < len(scope) <= 256 and scope.strip()
            and _encode(scope) is not None):
        rules = module._CHECKS if name == 'power' else module._GROUPS
        key = ('Y-06.v2', name, scope, repr(rules), str(getcontext()), complete)
        try:
            if type(data) is not dict:
                raise ValueError('领域输入需要 JSON 对象')
            tasks = _Tasks(key)
            exact = tasks.exact(data, module)
            if exact is not None:
                return exact
            # Only power has a schema-specific representation of path IDs.
            projected = module._projection(data) if name == 'power' else data
            raw = _encode(projected)
            if raw is not None:
                # Comparison and computation read the same private snapshot.
                adapter = module._incremental
                saved = json.loads(raw)
                if name == 'power':
                    saved = module._restore(saved)
                rows = adapter(saved, tasks, **options)
                tasks.publish(adapter, saved, len(raw), rows)
                return rows, tasks.stats
        except ValueError:
            # Validation errors use the original per-field diagnostics.
            pass
        # A missing dependency breaks continuity even if an old input
        # reappears later. Forget only this project's affected domain.
        with _lock:
            _generations.pop(key, None)
    rows = module.evaluate(data, **options)
    return rows, dict(hits=0, computed=1, bypassed=1)
