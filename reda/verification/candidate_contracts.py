"""Host verification policy. A proposal can name a subject, never a verifier."""

VERSION = 'reda.candidate.verification.v1'

# Each supported executor has its own read-back requirements. Actions with no
# trusted receipt adapter still have obligations and can only remain pending.
_POLICY = {
    'ask_requirement': (None, ('requirement_source', 'user_confirmation')),
    'derive_constraints': (None, ('requirement_trace', 'units', 'bounds', 'consistency')),
    'search_reference': (None, ('original_source', 'revision', 'applicability')),
    'select_topology': (None, ('operating_envelope', 'topology_constraints', 'alternatives')),
    'inspect_part_fit': ('parts', ('full_mpn', 'manual', 'project_binding', 'supply',
                                   'footprint', 'assembly_process')),
    'plan_schematic': (None, ('pin_mapping', 'netlist', 'erc', 'bom_consistency')),
    'choose_process': (None, ('process_source', 'stackup', 'fabrication_limits', 'dfm')),
    'place_near': ('pcb_apply', ('readback', 'quality', 'compare', 'locked_unchanged',
                                 'placement_scope', 'distance', 'invalidated', 'native_drc')),
    'plan_route': ('pcb_apply', ('readback', 'quality', 'compare', 'locked_unchanged',
                                 'route_scope', 'connectivity', 'invalidated', 'native_drc')),
    'inspect_local_copper': ('copper', ('copper_geometry', 'net_domain', 'pad_connectivity',
                                       'annular_ring', 'adjacent_traces', 'same_net_vias',
                                       'interlayer_connectivity')),
    'check_assembly': ('assembly', ('model_coverage', 'assembly_clearance', 'tolerance',
                                    'insertion')),
    'run_study': ('study', ('model_inputs', 'exact_samples', 'grid_coverage', 'grid_limit')),
    'repair_claim': (None, ('bound_counterexample', 'repair_scope', 'recheck', 'regression')),
    'combine_candidates': (None, ('common_baseline', 'compatibility', 'combined_recheck')),
}


def build(proposal):
    """Return detached JSON for one normalized action, ignoring plugin advice."""
    actions = proposal.get('actions') if isinstance(proposal, dict) else None
    if not isinstance(actions, list) or len(actions) != 1 or not isinstance(actions[0], dict):
        raise ValueError('验证契约需要单个动作')
    action = actions[0]
    kind = action.get('type')
    if not isinstance(kind, str) or kind not in _POLICY:
        raise ValueError('没有该动作的验证契约')
    params = action.get('params', {})
    ids = proposal.get('claim_ids', [])
    if (not isinstance(params, dict) or params.keys() - {
            'ref', 'choice', 'target', 'reference', 'net', 'constraint_ref'}
            or not all(isinstance(x, str) and x.strip() for x in params.values())
            or not isinstance(ids, list)
            or not all(isinstance(x, str) and x.strip() for x in ids)):
        raise ValueError('验证对象或判据编号无效')
    tool, checks = _POLICY[kind]
    return dict(version=VERSION, kind=kind, tool=tool, required=list(checks),
                claim_ids=list(ids), params=dict(params), missing_policy='unknown',
                pass_policy='all')
