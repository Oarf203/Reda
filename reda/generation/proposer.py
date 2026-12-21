"""Model output is a selection over normalized goals, never a new instruction."""
from .catalog import KINDS
from .contracts import goal


def select(req, rejected):
    allowed = {}
    for field in ('goals', 'llm'):
        for index, raw in enumerate(req.get(field, [])):
            try:
                item = goal(raw, req['cards'])
                key = (item['kind'], tuple(item['claim_ids']), tuple(sorted(item['params'].items())))
                if field == 'goals':
                    if key in allowed:
                        raise ValueError('duplicate_goal')
                    allowed[key] = item
                elif key in allowed:
                    allowed[key]['via_llm'] = True
                else:
                    raise ValueError('unapproved_selection')
            except ValueError as exc:
                kind = raw.get('kind') if type(raw) is dict else None
                rejected.append(dict(source=field, index=index, reason=str(exc),
                                     kind=kind if kind in KINDS else None))

    groups = {}
    for item in allowed.values():
        groups.setdefault(item['kind'], []).append(item)
    return groups
