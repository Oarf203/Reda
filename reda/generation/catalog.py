"""Closed semantic action vocabulary shared by goals and proposals."""
import re


KINDS = (
    'ask_requirement', 'derive_constraints', 'search_reference', 'select_topology',
    'inspect_part_fit', 'plan_schematic', 'choose_process', 'place_near',
    'plan_route', 'inspect_local_copper', 'check_assembly', 'run_study',
    'repair_claim', 'combine_candidates',
)
_OPTIONAL = frozenset(('ref', 'net', 'constraint_ref', 'choice'))
_PLACEMENT = frozenset(('target', 'reference', 'constraint_ref'))
_IDENTIFIER = re.compile(r'[\w+\-][\w.+\-]{0,127}')


def identifier(value):
    if (type(value) is not str or not _IDENTIFIER.fullmatch(value)
            or '..' in value or value.endswith('.')):
        raise ValueError('invalid_identifier')
    return value


def parameters(kind, params):
    if kind not in KINDS:
        raise ValueError('unknown_kind')
    if type(params) is not dict:
        raise ValueError('invalid_params')
    if kind == 'place_near':
        if params.keys() != _PLACEMENT:
            raise ValueError('invalid_placement')
    elif not params.keys() <= _OPTIONAL:
        raise ValueError('invalid_params')
    return {key: identifier(value) for key, value in params.items()}
