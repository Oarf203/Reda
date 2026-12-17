"""File-bound facts shared by design review, candidate receipts and verification."""
from reda.core.contracts import ChangeSet, Evidence, VerificationResult
from reda.core.digest import fingerprint


def diff(before,after):
    result = {}
    for key in ('components','nets','rails','bom','files','geometry'):
        a,b = before[key],after[key]
        result[key] = [dict(key=k,before=a.get(k),after=b.get(k))
                       for k in sorted(a.keys()|b.keys()) if a.get(k)!=b.get(k)]
    return result


def evidence_for(files) -> Evidence:
    return dict(snapshot=fingerprint(files), files=files)


def baseline(errors, missing):
    return dict(status='FAIL' if errors else 'UNVERIFIED' if missing else 'PASS',
                failures=errors, unknown=missing, scope='结构、实例、引脚、BOM 与已知供电条件')


def changes(before, after) -> ChangeSet:
    return dict(before=before['snapshot'], after=after['snapshot'], delta=diff(before, after))


def verify(model, snapshot) -> VerificationResult:
    if snapshot != model['snapshot']:
        return dict(status='BLOCKED', reason='工程版本变化', snapshot=model['snapshot'])
    return dict(model['baseline'], snapshot=snapshot, files=model['files'],
                constraints=model['constraints'], branches=model['branches'], authorized=False)
