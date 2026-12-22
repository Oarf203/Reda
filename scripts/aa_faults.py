"""Run the AA proposal's E01-E12 as targeted offline checks. No board import."""
import json
from pathlib import Path
import subprocess
import sys


# These are test selectors, not evidence flags. E01 uses RVP-02 and the
# remaining cases isolate the behavior with dedicated synthetic fixtures.
CASES = {
    'E01': 'test_aa_rvp02.Rvp02.test_e01_adc_concrete_counterexample_and_repair',
    'E02': 'test_t_assembly.Assembly.test_bottom_turn_then_rotate',
    'E03': 'test_aa_hierarchical.Hierarchical.test_electrical_priority_over_feedback_and_near',
    'E04': 'test_aa_negotiation.Negotiation.test_reference_gap_and_fanout_use_real_width',
    'E05': 'test_t_assembly.Assembly.test_example_and_missing_models',
    'E06': 'test_aa_equivalence.Equivalence.test_locks_targets_roles_and_named_objectives',
    'E07': 'test_aa_negotiation.Negotiation.test_local_repair_and_history',
    'E08': 'test_aa_integration.PublicSolver.test_timeout_does_not_prove_infeasible',
    'E09': 'test_aa_assurance.Assurance.test_only_translation_of_entire_pad_is_allowed',
    'E10': 'test_verification.Verification.test_stale_candidate_and_source',
    'E11': 'test_verification.Verification.test_simulation_is_not_a_measurement',
    'E12': 'test_v_ledger.Ledger.test_crash_pause_manual_settlement_and_snapshot',
}


def run():
    root=Path(__file__).resolve().parents[1]
    proc=subprocess.run([sys.executable,'-B','-X','utf8','scripts/isolated_regression.py','-v',
                         *CASES.values()],cwd=root,capture_output=True,encoding='utf-8',errors='replace')
    outcomes={}
    for key,selector in CASES.items():
        method=selector.split('.')[-1]
        lines=[s for s in proc.stderr.splitlines() if s.startswith(method+' (')]
        outcomes[key]='pass' if len(lines)==1 and lines[0].endswith(' ... ok') else 'unverified'
    ok=proc.returncode==0 and all(x=='pass' for x in outcomes.values())
    if not ok:
        sys.stderr.write(proc.stderr)
    return dict(ok=ok,checks=outcomes,release=False,measured=False,
                scope='RVP-02 E01 and separate isolated control fixtures E02-E12')


if __name__=='__main__':
    report=run()
    print(json.dumps(report,ensure_ascii=False,indent=2))
    raise SystemExit(not report['ok'])
