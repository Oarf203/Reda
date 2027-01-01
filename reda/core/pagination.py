"""Bounded JSON excerpts with character offsets."""
from bisect import bisect_right
import json


def json_size(value):
    """Measure the serialized character budget, including quoting and escaped controls."""
    return len(json.dumps(value,ensure_ascii=False))


def json_prefix(text, room):
    """Longest prefix that fits inside an already counted pair of JSON quotes."""
    if room <= 0:
        return ''
    lengths = range(min(len(text), room) + 1)
    end = bisect_right(lengths, room, key=lambda n: json_size(text[:n]) - 2)
    return text[:end - 1]


def json_rows(rows, room, *, compact=False):
    """Yield whole rows, charging only the new JSON inside an empty array."""
    for i, row in enumerate(rows):
        size = len(json.dumps(row, ensure_ascii=False, separators=(',', ':'))) if compact else json_size(row)
        room -= size + ((1 if compact else 2) if i else 0)
        if room < 0:
            break
        yield row


def page(text,digest,offset=0):
    size = 1200
    while json_size(text[offset:offset+size])>1650:
        size //= 2
    return dict(sha256=digest,excerpt=text[offset:offset+size],
                next_offset=offset+size if offset+size<len(text) else None)
