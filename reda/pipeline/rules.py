"""Evaluate the current template rule against project artifacts."""
import hashlib
import math

from reda.checks import drc, netlist
from reda.core.jsonio import load_json
from reda.pipeline.evidence import SAMPLE_HOLD, sample_on_hold


def evaluate(rule, paths):
    if rule['kind'] == 'netlist':
        return netlist.check(*paths)
    if rule['kind'] == 'drc':
        return drc.check(*paths)
    if rule['kind'] != 'review':
        raise ValueError('unknown rule kind')
    artifact, signoff = paths
    raw = artifact.read_bytes()
    if sample_on_hold(artifact.name,raw):
        raise ValueError(SAMPLE_HOLD)
    review = load_json(signoff)
    fingerprint = hashlib.sha256(raw).hexdigest()
    if not (isinstance(review, dict) and isinstance(review.get('reviewer'), str)
            and review['reviewer'].strip() and review.get('artifact_sha256') == fingerprint
            and artifact.stat().st_size and review.get('approved') is True):
        raise ValueError('review requires reviewer, approval and matching nonempty artifact hash')
    if 'max_decoupling_mm' in rule:
        placement = load_json(artifact)
        value = placement.get('max_decoupling_mm') if isinstance(placement, dict) else None
        if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
            raise ValueError('expected measured max_decoupling_mm')
        if value > rule['max_decoupling_mm']:
            return {'status': 'fail', 'measured_mm': value, 'limit_mm': rule['max_decoupling_mm']}
    return {'status': 'pass', 'reviewer': review['reviewer']}
