"""Closed semantic action vocabulary shared by goals and proposals."""
import re


KINDS = (
    'ask_requirement', 'derive_constraints', 'search_reference', 'select_topology',
    'inspect_part_fit', 'plan_schematic', 'choose_process', 'place_near',
    'plan_route', 'inspect_local_copper', 'check_assembly', 'run_study',
    'repair_claim', 'combine_candidates',
)

# Z actions run against host-bound objects only. They are not W design actions:
# accepting a design proposal must not confer file, OCR or model access.
OBSERVATIONS = {
    'inspect_source_format': 'source', 'parse_vector_region': 'primitives',
    'parse_schematic_image': 'primitives', 'detect_symbol': 'symbol_candidates',
    'zoom_and_reocr': 'text_candidates', 'resolve_junction': 'junction_candidates',
    'trace_net_path': 'path_candidates', 'reconstruct_net_graph': 'topology',
    'infer_functional_block': 'modules', 'retrieve_datasheet_figure': 'locators',
    'verify_pin_mapping': 'pin_diff', 'compare_design_sources': 'comparison',
    'verify_physical_connectivity': 'physical_witnesses', 'request_visual_review': 'review',
}


def observation(kind, target):
    if not isinstance(kind, str) or kind not in OBSERVATIONS:
        raise ValueError('未知只读实验')
    return dict(kind=kind, target=identifier(target), output=OBSERVATIONS[kind],
                post_check='same_snapshot_and_scope', authorized=False)
_OPTIONAL = frozenset(('ref', 'net', 'constraint_ref', 'choice'))
_PLACEMENT = frozenset(('target', 'reference', 'constraint_ref'))
_IDENTIFIER = re.compile(r'[\w+\-][\w.+\-]{0,127}')


def identifier(value):
    if (type(value) is not str or not _IDENTIFIER.fullmatch(value)
            or '..' in value or value.endswith('.')):
        raise ValueError('invalid_identifier')
    return value


# Advice is not an executable design action. The host binds every referenced
# part/net before a solver can use it for ordering or soft placement costs.
ADVICE = {
    'propose_functional_grouping': ('groups','refs',2,32),
    'suggest_relative_placement_constraint': ('near','refs',2,2),
    'suggest_routing_strategy': ('priority','nets',1,32),
}


def design_advice(proposal, parts, nets):
    if (type(proposal) is not dict or type(proposal.get('kind')) is not str
            or proposal['kind'] not in ADVICE):
        raise ValueError('未知工程建议')
    effect, key, lo, hi = ADVICE[proposal['kind']]
    values = proposal.get(key)
    scope = parts if key=='refs' else nets
    if (set(proposal)!={'kind',key} or type(values) is not list or not lo<=len(values)<=hi
            or not all(identifier(v) in scope for v in values) or len(set(values))!=len(values)):
        raise ValueError('建议仅限已知器件分组、相对靠近或网络优先级')
    return dict(kind=proposal['kind'],effect=effect,**{key:list(values)},
                proof_level='llm_suggestion_unverified',authorized=False)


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
