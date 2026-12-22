"""AA-06..10. Pure, offline retrieval of review-only grouping and proximity hints.

A case is one explicit JSON object: id, parts, optional constraints, and at
least one of groups or near. Both lists use *case* designators. For example:

    parts = {'U1': {'role': 'driver', 'pins': {'OUT': 'gate'}},
             'R1': {'role': 'gate_r', 'pins': {'1': 'gate', '2': 'GND'}}}
    design = dict(parts=parts, constraints={'input_v': 5, 'layers': 2})
    case = dict(id='demo', parts=parts, near=[['U1', 'R1']],
                constraints={'input_v': [4, 6], 'layers': 2})
    hints = retrieve(design, [case])

Constraints are a conjunction of named dimensions, with units in the keys.
A number denotes a point, [low, high] a closed interval, strings and bools
are exact categories. A case must cover the entire target interval. Unknown
conditions on either side block transfer. Omission on both sides requests
structural advice only. No case supplies verification or approval.

Use unique ASCII ids and designators (1..64 letters, digits, dots, hyphens,
underscores, starting with a letter or digit). Pin keys are strings. Empty
net names, NC, N/C and DNC are open. Each group contains 2..48 distinct
designators from a single signal component. A near pair must share a local
signal. Groups may not overlap. No other case or part fields are accepted.
Constraint keys use lower-case letters, digits and underscores (letter first).
"""
from collections import Counter, defaultdict
from dataclasses import dataclass
import re

from reda.checks.topology import GROUND, SUPPLY
from reda.core.digest import fingerprint


_ID = re.compile(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,63}')
_KEY = re.compile(r'[a-z][a-z0-9_]{0,47}')
_CASE = {'id', 'parts', 'constraints', 'groups', 'near'}
_UNKNOWN = {'unknown', 'unspecified', 'none', 'n/a', '?', '未知'}
_MAX_FANOUT = 8


def _fields(row, allowed):
    return (type(row) is dict and len(row) <= len(allowed)
            and all(type(k) is str and k in allowed for k in row))


def _text(value):
    return (type(value) is str and 0 < len(value) <= 128 and value.isprintable()
            and value == value.strip())


def _number(value):
    # Also excludes bool, NaN, infinity and integers outside the JSON safe range.
    return type(value) in (int, float) and -1e15 <= value <= 1e15


def _constraints(row):
    if type(row) is not dict or len(row) > 32:
        raise ValueError('invalid_constraints')
    result = {}
    for key, value in row.items():
        if type(key) is not str or not _KEY.fullmatch(key):
            raise ValueError('invalid_constraint_key')
        if _number(value):
            result[key] = (value, value)
        elif (type(value) is list and len(value) == 2 and all(map(_number, value))
              and value[0] <= value[1]):
            result[key] = tuple(value)
        elif type(value) is bool or (_text(value) and value.casefold() not in _UNKNOWN):
            result[key] = value
        else:
            raise ValueError('invalid_constraint_value')
    return result


def _check_conditions(target, case):
    if target.keys() != case.keys():
        raise ValueError('missing_constraint')
    for key in sorted(target):
        need = target[key]
        have = case[key]
        if type(have) is not type(need):
            raise ValueError('constraint_type')
        if type(need) is tuple:
            if not have[0] <= need[0] <= need[1] <= have[1]:
                raise ValueError('constraint_range')
        elif have != need:
            raise ValueError('constraint_mismatch')


def _net_kind(net, fanout):
    if not net or net.upper() in ('NC', 'N/C', 'DNC'):
        return 'open'
    if GROUND.fullmatch(net) or re.fullmatch(r'0|EARTH|GND(?:A|D|P|\d+)', net, re.I):
        return 'ground'
    if SUPPLY.fullmatch(net) or re.fullmatch(
            r'[+-]?(?:VCC|VDD|VSS|VREF|VOUT|AVDD|DVDD|VEE|VPP|VCCIO|VAA|PWR)'
            r'(?:[_-].+|\d+(?:V\d*)?)?|-\d+(?:\.\d+)?V\d*',
            net, re.I):
        return 'supply'
    return 'bus' if fanout > _MAX_FANOUT else 'signal'


@dataclass
class _Block:
    refs: tuple
    digest: str
    colors: dict
    # Full pin-to-net incidence under the proposed correspondence, including
    # distinct rails and repeated pins. A digest alone never authorizes reuse.
    incidence: tuple


class _Graph:
    def __init__(self, parts):
        if type(parts) is not dict or not 1 <= len(parts) <= 1024:
            raise ValueError('invalid_parts')
        self.roles, self.pins = {}, {}
        endpoints = defaultdict(list)
        count = 0
        for ref, part in parts.items():
            if (type(ref) is not str or not _ID.fullmatch(ref)
                    or not _fields(part, {'role', 'pins'})):
                raise ValueError('invalid_part')
            role, pins = part.get('role'), part.get('pins')
            if not _text(role) or role.casefold() in _UNKNOWN:
                raise ValueError('invalid_role')
            if type(pins) is not dict or not 1 <= len(pins) <= 256:
                raise ValueError('invalid_pins')
            count += len(pins)
            if count > 8192:
                raise ValueError('too_many_pins')
            self.roles[ref] = role.casefold()
            for pin, net in pins.items():
                if not _text(pin) or type(net) is not str or (net and not _text(net)):
                    raise ValueError('invalid_pin')
                endpoints[net].append((ref, pin))
            self.pins[ref] = sorted(pins.items())

        self.kinds = {n: _net_kind(n, len({r for r, _ in ends})) for n, ends in endpoints.items()}
        self.role_counts = Counter(self.roles.values())
        self.edges = Counter()
        self.bus_context = {}
        links = defaultdict(set)
        for n, ends in endpoints.items():
            kind = self.kinds[n]
            if kind == 'open':
                continue
            typed = tuple(sorted((self.roles[r], pin) for r, pin in ends))
            self.edges[kind, typed] += 1
            if kind == 'bus':
                self.bus_context[n] = fingerprint(typed)
            if kind == 'signal':
                members = {r for r, _ in ends}
                for r in members:
                    links[r].update(members - {r})
        self.links = links
        self.blocks = []
        self.owner = {}
        for start in sorted(parts):
            if start in self.owner:
                continue
            seen, todo = {start}, [start]
            while todo:
                new = links[todo.pop()] - seen
                seen.update(new)
                todo.extend(new)
            block = self._block(tuple(sorted(seen)))
            self.blocks.append(block)
            for ref in seen:
                self.owner[ref] = block
        # Local blocks omit global connections. Keep the whole-board net
        # multiset as well, so splitting a common rail changes the fingerprint.
        self.digest = fingerprint((sorted(b.digest for b in self.blocks), sorted(self.edges.items())))

    def _block(self, refs):
        # Refine the bipartite graph using pin-labelled messages. Global rails
        # never propagate between blocks. Net and part names are not colors.
        nets = defaultdict(list)
        for ref in refs:
            for pin, n in self.pins[ref]:
                if self.kinds[n] != 'open':
                    nets[n].append((ref, pin))
        colors = {r: self.roles[r] for r in refs}
        for _ in range(3):
            labels = {n: fingerprint((self.kinds[n], sorted((colors[r], p) for r, p in ends)))
                      for n, ends in nets.items()}
            colors = {r: fingerprint((colors[r], [(p, labels.get(n, 'open'))
                                                  for p, n in self.pins[r]])) for r in refs}
        digest = fingerprint(sorted(colors.values()))
        # Retain exact rail domains and the roles/pins across each bus cut.
        incidence = []
        for n, ends in nets.items():
            kind = self.kinds[n]
            domain = n if kind in ('ground', 'supply') else self.bus_context.get(n, '')
            incidence.append((kind, domain, sorted((colors[r], p) for r, p in ends)))
        return _Block(refs, digest, colors, tuple(sorted(incidence)))


def _patterns(case, graph):
    rows, grouped = [], set()
    for key, maximum in (('groups', 48), ('near', 2)):
        entries = case.get(key, [])
        if type(entries) is not list or len(entries) > 128:
            raise ValueError('invalid_patterns')
        for refs in entries:
            if (type(refs) is not list or not 2 <= len(refs) <= maximum
                    or any(type(r) is not str or r not in graph.owner for r in refs)
                    or len(set(refs)) != len(refs)):
                raise ValueError('invalid_refs')
            if any(graph.owner[r] is not graph.owner[refs[0]] for r in refs):
                raise ValueError('cross_block')
            if key == 'near':
                if refs[1] not in graph.links[refs[0]]:
                    raise ValueError('no_local_net')
            else:
                if grouped.intersection(refs):
                    raise ValueError('overlapping_groups')
                grouped.update(refs)
            rows.append((key, tuple(sorted(refs))))
    if not rows or len(set(rows)) != len(rows):
        raise ValueError('invalid_patterns')
    return sorted(rows)


def _jaccard(a, b):
    intersection = sum((a & b).values())
    return intersection / max(1, sum(a.values()) + sum(b.values()) - intersection)


def _transfer(source, target, index, patterns):
    mapped, used = {}, set()
    nets, reverse = {}, {}
    for _, refs in patterns:
        block = source.owner[refs[0]]
        if block.refs[0] in mapped:
            continue
        candidates = index.get(block.digest, ())
        if not candidates:
            raise ValueError('topology_mismatch')
        targets = [b for b in candidates if b.incidence == block.incidence]
        if not targets:
            raise ValueError('domain_mismatch')
        if len(targets) != 1 or targets[0].refs in used:
            raise ValueError('ambiguous_block')
        dest = targets[0]
        by_color = {color: r for r, color in dest.colors.items()}
        if len(by_color) != len(dest.refs) or len(set(block.colors.values())) != len(block.refs):
            raise ValueError('ambiguous_role')
        used.add(dest.refs)
        # Verify the correspondence on actual pins. A bus shared between two
        # transferred blocks must remain shared, and distinct nets stay distinct.
        for r in block.refs:
            t = by_color[block.colors[r]]
            mapped[r] = t
            if source.roles[r] != target.roles[t] or len(source.pins[r]) != len(target.pins[t]):
                raise ValueError('topology_mismatch')
            for (pin, a), (other, b) in zip(source.pins[r], target.pins[t]):
                if pin != other or source.kinds[a] != target.kinds[b]:
                    raise ValueError('topology_mismatch')
                if source.kinds[a] != 'open':
                    if nets.setdefault(a, b) != b or reverse.setdefault(b, a) != a:
                        raise ValueError('topology_mismatch')
    hints = [(key, tuple(sorted(mapped[r] for r in refs))) for key, refs in patterns]
    return hints, {r: mapped[r] for _, refs in patterns for r in refs}


def _case_id(case):
    if type(case) is dict and len(case) <= len(_CASE) and all(type(k) is str for k in case):
        name = case.get('id')
        if type(name) is str and _ID.fullmatch(name):
            return name
    return None


def retrieve(design, cases, limit=3):
    """Return a detached JSON preview. Invalid requests raise ValueError.

    Cases must be a list of up to 128 in-memory objects. Invalid or unsafe
    rows are rejected individually. Only the top 1..32 compatible cases can
    contribute. The two lists groups and near are for separate human review.
    Subgraphs describe the target even when no case can be transferred.
    """
    if (type(design) is not dict or type(cases) is not list or len(cases) > 128
            or type(limit) is not int or not 1 <= limit <= 32):
        raise ValueError('invalid_request')
    target = _Graph(design.get('parts'))
    constraints = _constraints(design.get('constraints', {}))
    index = defaultdict(list)
    for block in target.blocks:
        index[block.digest].append(block)
    result = dict(fingerprint=target.digest,
                  subgraphs=[dict(refs=list(b.refs), fingerprint=b.digest) for b in target.blocks],
                  groups=[], near=[], matches=[], rejected=[], recommendations=[],
                  authorized=False, review_required=True)
    ids = [_case_id(c) for c in cases]
    counts = Counter(ids)
    ranked = []
    for i, (name, case) in enumerate(zip(ids, cases)):
        evidence = {}
        try:
            if not name or not _fields(case, _CASE):
                raise ValueError('invalid_case')
            if counts[name] != 1:
                raise ValueError('duplicate_id')
            _check_conditions(constraints, _constraints(case.get('constraints', {})))
            source = _Graph(case.get('parts'))
            patterns = _patterns(case, source)
            # Whole-board context ranks compatible local patterns. Approximate
            # similarity is diagnostic only and cannot bypass local checks.
            topology = _jaccard(target.edges, source.edges)
            roles = _jaccard(target.role_counts, source.role_counts)
            score = round(0.7 * topology + 0.3 * roles, 6)
            evidence = dict(score=score, topology=round(topology, 6), roles=round(roles, 6))
            hints, mapping = _transfer(source, target, index, patterns)
        except ValueError as exc:
            result['rejected'].append(dict(index=i, id=name, reason=str(exc), **evidence))
            continue
        match = dict(id=name, fingerprint=source.digest, conditions=sorted(constraints),
                     mapping=mapping, **evidence)
        ranked.append((match, hints, i))

    assigned, emitted = {}, set()
    for match, hints, i in sorted(ranked, key=lambda row: (-row[0]['score'], row[0]['id'])):
        if len(result['matches']) >= limit:
            break
        if any(assigned.get(r, refs) != refs for key, refs in hints if key == 'groups' for r in refs):
            result['rejected'].append(dict(index=i, id=match['id'], reason='group_conflict'))
            continue
        result['matches'].append(match)
        for key, refs in hints:
            if key == 'groups':
                assigned.update(dict.fromkeys(refs, refs))
            if (key, refs) not in emitted:
                result[key].append(list(refs))
                emitted.add((key, refs))
            kind = 'group' if key == 'groups' else 'near'
            result['recommendations'].append(dict(case_id=match['id'], kind=kind,
                                                  refs=list(refs), status='review_required'))
    return result
