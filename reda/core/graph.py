"""Graph traversal and disjoint sets. Callers decide which edges are admissible."""
from collections import defaultdict, deque


def reachable(links, seeds):
    """Follow a set-valued adjacency map, including each seed in the result."""
    seen = set(seeds)
    pending = list(seen)
    while pending:
        new = links[pending.pop()] - seen
        seen.update(new)
        pending.extend(new)
    return seen


def predecessors(roots, outgoing, *, target=None):
    """Shortest paths with stable ties. Each edge starts with its destination."""
    parents = dict.fromkeys(roots)
    queue = deque(parents)
    while queue:
        source = queue.popleft()
        if source == target:
            break
        for edge in outgoing(source):
            if edge[0] not in parents:
                parents[edge[0]] = source, edge
                queue.append(edge[0])
    return parents


def path_to(parents, target):
    if target not in parents:
        return None
    edges = []
    while parents[target] is not None:
        target, edge = parents[target]
        edges.append(edge)
    return edges[::-1]


class _Roots:
    def root(self, i):
        while i != self.parent[i]:
            self.parent[i] = self.parent[self.parent[i]]
            i = self.parent[i]
        return i


class Groups(_Roots):
    """Dense integer indices. Join always keeps the first component as owner."""
    def __init__(self, n):
        self.parent = list(range(n))

    def join(self, a, b):
        self.parent[self.root(b)] = self.root(a)


class Partition(_Roots):
    """按大小合并任意可排序标识，导出顺序由标识决定，与内部代表元无关。"""
    def __init__(self, ids):
        self.parent = {i: i for i in ids}
        self.size = dict.fromkeys(self.parent, 1)

    def join(self, ids):
        it = iter(ids)
        first = next(it, None)
        if first is None:
            return
        a = self.root(first)
        for i in it:
            b = self.root(i)
            if a != b:
                if self.size[a] < self.size[b]:
                    a, b = b, a
                self.parent[b] = a
                self.size[a] += self.size[b]

    def groups(self):
        groups = defaultdict(list)
        for i in sorted(self.parent):
            groups[self.root(i)].append(i)
        return list(groups.values())
