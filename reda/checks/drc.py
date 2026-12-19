"""Validate the saved result of pcb_Drc.checkDetailed()."""
from reda.core.jsonio import load_json, mapping


def check(path):
    return inspect_report(load_json(path))


def inspect_report(report):
    data = mapping(report, 'PCB DRC report')
    state = data.get('state')
    count = data.get('totalCount')
    failed_items = data.get('failedItems')
    violations = data.get('violations')
    if type(count) is not int or count < 0 or type(failed_items) is not int or failed_items < 0:
        raise ValueError('expected nonnegative integer totalCount and failedItems')
    if not isinstance(violations, list) or len(violations) != count:
        raise ValueError('violations list missing or inconsistent with totalCount')
    for item in violations:
        if not isinstance(item, dict) or not isinstance(item.get('errorType'), str) or not item['errorType'].strip():
            raise ValueError('violation missing errorType')
    if failed_items:
        raise ValueError(f'DRC reports {failed_items} failed items; check coverage before using result')
    if state != ('failed' if count else 'passed'):
        raise ValueError('DRC state incomplete or inconsistent with violation count')
    return {'check': 'P8-drc', 'status': 'fail' if count else 'pass',
            'totalCount': count, 'violations': violations}
