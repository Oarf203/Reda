"""Read-only witnesses for T's drill-clipped traces, in mil."""
from pathlib import Path

from shapely.errors import GEOSException

from reda import hardware_ir
from reda.core.digest import fingerprint
from reda.hardware_ir.document import require
from . import copper
from .copper_graph import _cases, _report


def assist(params, result, *, project=None):
    """Explain current T findings only. Never change the input or its verdict."""
    report = _report()
    gaps = report['gaps']
    try:
        require(result.get('schema') == 'reda.pcb.copper.v1' and result['status'] != 'BLOCKED'
                and result['units'] == 'mil' and result['authorized'] is False, '缺少有效 T 铜审查')
        require(copper._validate(params) <= 160000 and params.get('units', 'mil') == 'mil',
                '铜审查输入无效')
        if 'input_digest' in result:
            require(result['input_digest'] == fingerprint(dict(params, mode='copper')), '铜审查输入已变化')
        require(result['source'] == params.get('source', 'json')
                and result['snapshot'] == params.get('snapshot'), '铜审查来源或快照不匹配')
        findings = [f for f in result['findings'] if f['code'] in ('trace_cut', 'empty_copper')]
        report.update(source=result['source'], snapshot=result['snapshot'], pcb_sha256=result['pcb_sha256'],
                      finding_count=len(findings))
        if result['truncated']:
            gaps.append('t_report_truncated')
        if not findings:
            gaps.append('no_visible_trace_findings')
            return report
        data = copper.native(params, project) if 'source' in params else params
        require(result['pcb_sha256'] == data.get('_sha'), 'PCB 摘要不匹配')
        review = copper.Review(data)
        review.shapes()
        review.hole_checks()
        require(findings == [f for f in review.findings if f['code'] in ('trace_cut', 'empty_copper')]
                and len(review.items) == result['counts']['nodes']
                and len(review.holes) == result['counts']['holes'], '局部回读与 T 图元不匹配')
        cases = _cases(review, findings, report)
        if '_pcb' in data:
            folder = (Path(project).resolve() / data['source']).parent
            require(hardware_ir.inventory(folder) == data['_files'], '局部复核期间工程已变化')
        report['cases'] = cases
    except (ValueError, KeyError, TypeError, AttributeError, IndexError, OSError, ArithmeticError,
            GEOSException) as exc:
        report.update(status='BLOCKED', reason=str(exc)[:240])
        gaps.append('invalid_readback')
    return report
