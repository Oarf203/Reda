"""Bounded JSON excerpts with character offsets."""
import json


def page(text,digest,offset=0):
    size = 1200
    while len(json.dumps(text[offset:offset+size],ensure_ascii=False))>1650:
        size //= 2
    return dict(sha256=digest,excerpt=text[offset:offset+size],
                next_offset=offset+size if offset+size<len(text) else None)
