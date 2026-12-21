"""JSON boundaries for advisory generation. Reject, never strip, extra fields."""
import json

from reda.core.digest import encode, fingerprint
from .catalog import identifier, parameters


_DEFAULTS = dict(parallel=2, k=3, top=3, timeout_ms=500)
_MAXIMUM = dict(parallel=14, k=16, top=32, timeout_ms=10000)
_RESOURCES = frozenset(('compute', 'minutes', 'money', 'delay_s', 'tokens'))
_PROPOSAL = frozenset((
    'plugin', 'intent', 'claim_ids', 'actions', 'cost', 'risk', 'assumptions',
    'expected_effects', 'constraints_ref', 'suggested_checks', 'rollback_policy',
    'provenance',
))
_PROVENANCE = frozenset(('plugin', 'version', 'kind', 'source', 'generator', 'via_llm'))


def _text(value, limit=256):
    if (type(value) is not str or len(value) > limit or not value.strip()
            or not value.isprintable()):
        raise ValueError('invalid_text')
    return value


def _advice(value, limit=256):
    text = _text(value, limit)
    if text.strip().upper() in ('PASS', 'FAIL', 'AUTHORIZED', 'APPROVED', 'SUPPORTED', 'REFUTED'):
        raise ValueError('unexpected_verdict')
    return text


def _rows(value, limit=256):
    if type(value) is not list or len(value) > limit:
        raise ValueError('invalid_list')
    return value


def request(req):
    """Validate the envelope. Individual goal failures stay local to their row."""
    required = {'snapshot', 'context_digest', 'cards', 'goals'}
    if (type(req) is not dict or not required <= req.keys()
            or req.keys() - required - {'available', 'limits', 'llm'}):
        raise ValueError('invalid_request')
    _text(req['snapshot'], 1024)
    _text(req['context_digest'])
    cards = req['cards']
    if type(cards) is not dict or len(cards) > 256:
        raise ValueError('invalid_cards')
    for key, card in cards.items():
        _text(key, 128)
        if (type(card) is not dict or card.get('verdict') not in
                ('unknown', 'conflict', 'refuted', 'supported')):
            raise ValueError('invalid_card')
    limits = req.get('limits', {})
    if type(limits) is not dict or limits.keys() - _DEFAULTS.keys():
        raise ValueError('invalid_limits')
    limits = {**_DEFAULTS, **limits}
    for key, value in limits.items():
        if type(value) is not int or not 1 <= value <= _MAXIMUM[key]:
            raise ValueError('invalid_limits')
    available = [identifier(name) for name in _rows(req.get('available', []))]
    _rows(req['goals'])
    _rows(req.get('llm', []))
    try:
        # Detach host data and reject non-finite numbers before any worker runs.
        data = encode(dict(req, limits=limits, available=available))
        if len(data.encode()) > 2 * 1024 * 1024:
            raise ValueError('request_too_large')
        return json.loads(data)
    except (TypeError, RecursionError) as exc:
        raise ValueError('invalid_request') from exc


def _claims(values, cards):
    ids = [_text(key, 128) for key in _rows(values)]
    if not ids or len(set(ids)) != len(ids) or not set(ids) <= cards.keys():
        raise ValueError('invalid_claim_ids')
    return sorted(ids)


def goal(row, cards):
    if type(row) is not dict or row.keys() != {'kind', 'claim_ids', 'params'}:
        raise ValueError('invalid_goal')
    kind = row['kind']
    return dict(kind=kind, params=parameters(kind, row['params']),
                claim_ids=_claims(row['claim_ids'], cards))


def _cost(value):
    if (type(value) is not dict or value.keys() - _RESOURCES or 'compute' not in value
            or any(type(n) not in (float, int) or not 0 <= n <= 1e12 for n in value.values())
            or not value['compute']):
        raise ValueError('invalid_cost')
    return value.copy()


def _provenance(value, goal):
    # Flat metadata only. In particular, no embedded evidence or permissions.
    if type(value) is not dict or value.keys() - _PROVENANCE:
        raise ValueError('invalid_provenance')
    for key, item in value.items():
        if key == 'via_llm':
            if item is not goal.get('via_llm', False):
                raise ValueError('invalid_provenance')
        elif key == 'version' and type(item) is int and 0 <= item <= 10**6:
            continue
        else:
            identifier(item)
    return value.copy()


def proposal(row, kind, req, goals):
    """Bind the action back to a *single* approved goal, outside the worker."""
    if (type(row) is not dict or not _PROPOSAL <= row.keys()
            or row.keys() - _PROPOSAL - {'hypothesis', 'confidence'}):
        raise ValueError('invalid_proposal_fields')
    if row['intent'] not in ('verify', 'repair') or row['risk'] not in ('low', 'medium', 'high'):
        raise ValueError('invalid_intent_or_risk')
    actions = _rows(row['actions'], 1)
    if (not actions or type(actions[0]) is not dict or actions[0].keys() != {'type', 'params'}
            or actions[0]['type'] != kind):
        raise ValueError('invalid_action')
    params = parameters(kind, actions[0]['params'])
    claims = _claims(row['claim_ids'], req['cards'])
    approved = next((g for g in goals if g['kind'] == kind and g['params'] == params
                     and g['claim_ids'] == claims), None)
    if approved is None:
        raise ValueError('outside_goal')
    action = dict(type=kind, params=params)
    result = dict(plugin=identifier(row['plugin']), intent=row['intent'],
                  actions=[action], claim_ids=claims, cost=_cost(row['cost']),
                  risk=row['risk'], rollback_policy=_advice(row['rollback_policy']),
                  provenance=_provenance(row['provenance'], approved))
    result['constraints_ref'] = [identifier(item) for item in _rows(row['constraints_ref'], 32)]
    for field in ('assumptions', 'expected_effects', 'suggested_checks'):
        result[field] = [_advice(item) for item in _rows(row[field], 32)]
    if 'hypothesis' in row:
        result['hypothesis'] = _advice(row['hypothesis'], 1024)
    if 'confidence' in row:
        confidence = row['confidence']
        if type(confidence) not in (float, int) or not 0 <= confidence <= 1:
            raise ValueError('invalid_confidence')
        result['confidence'] = float(confidence)
    # Claims, costs and prose cannot turn the same experiment into another one.
    result['id'] = fingerprint(['reda.proposal.v1', req['snapshot'],
                                req['context_digest'], result['actions']])
    return result
