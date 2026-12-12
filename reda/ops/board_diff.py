"""Compare board placements and physical pad assignments by designator."""
from collections import defaultdict


def connections(board):
    nets = defaultdict(list)
    for pad in board['pads']:
        nets[(pad['ref'],pad['pin'])].append(pad['net'])
    return {key: sorted(values) for key,values in nets.items()}


def compare(before, after):
    left, right = before['components'], after['components']
    old, new = connections(before), connections(after)
    return dict(added=sorted(right.keys()-left.keys()), removed=sorted(left.keys()-right.keys()),
                placements=[dict(ref=k,before=left[k],after=right[k])
                            for k in sorted(left.keys() & right.keys()) if left[k]!=right[k]],
                connections=[dict(ref=k[0],pin=k[1],before=old.get(k),after=new.get(k))
                             for k in sorted(old.keys() | new.keys()) if old.get(k)!=new.get(k)])
