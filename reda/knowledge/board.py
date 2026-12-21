"""Read only an imported design at the requested revision. Never use the result cache."""
from pathlib import Path

from reda.hardware_ir import read


def inspect(project, target, snapshot):
    if project is None or not isinstance(target,dict) or target.keys()!={'source','snapshot'}:
        raise ValueError('已有工程需要 project、board.source 与 board.snapshot')
    source = target['source']
    if (not isinstance(source,str) or not source.startswith(('engineering/','candidates/'))
            or not source.lower().endswith('.eprj3') or '\\' in source or ':' in source
            or any(p in ('','.','..') for p in source.split('/'))):
        raise ValueError('仅可预审已导入的工程副本或候选副本')
    model = read(project,source)
    if target['snapshot']!=model['snapshot']:
        raise ValueError('工程快照已变化，请重新读取并预审')
    if snapshot is not None:
        for name,digest in model['files'].items():
            snapshot.pin_input((Path(source).parent/name).as_posix(),digest)
    rows = []
    for group, status in (('failures','conflict'),('unknown','unknown')):
        issues = model['baseline'][group]
        if issues:
            rows.append(dict(id='board.'+group, title='同版工程一致性' if group=='failures' else '同版证据缺口',
                             rules=[3,52,55], level='verification', status=status, risk='high',
                             cost=1, subjects=['board'], source=source,
                             reason=f'共 {len(issues)} 项：'+'；'.join(x[:160] for x in issues[:5]),
                             next='按位号交叉复核原理图、PCB、独立网表和采购表，不用派生数据自证。'))
    for idx,check in enumerate(model['constraints'][:24]):
        status = {'pass':'conditional','fail':'refuted'}.get(check['status'],'unknown')
        rows.append(dict(id=f'board.supply.{idx}', title=check['ref']+' 工作条件', rules=[3,33,52],
                         status=status, level='conditional', risk='high', cost=1,
                         subjects=[check['ref']], source=check.get('source') or source,
                         action='inspect_part_fit', reason=check['reason'],
                         next='核对本版完整料号、供电拓扑、手册与工况范围。'))
    if len(model['constraints'])>24:
        rows.append(dict(id='board.overflow',title='工作条件明细未完全展开',rules=[55,66],
                         status='unknown', level='verification',risk='high',cost=1,subjects=['board'],
                         reason='仅展示前 24 项，同版一致性总计仍包含所有错误。',
                         next='分组核对全部器件的供电条件。'))
    rows.append(dict(id='board.coverage', title='整板验收范围',rules=[55,56,66],
                     status='unknown',level='verification',risk='high',cost=3,subjects=['board'],
                     reason='工程结构复核不包含原生规则、整板回流、热、安规或实测签认。',
                     next='逐项确认适用要求，核对同版回执并保留待测清单。'))
    # Electrical dependencies only. No claim to have extracted thermal or
    # functional relationships from shared net names.
    edges = []
    truncated = False
    for ref, part in sorted(model['components'].items()):
        nets = sorted({n for n in part['pins'].values() if n})
        for net in nets:
            if len(edges)>=512 or len(ref)>128 or len(net)>128:
                truncated = True
                break
            edges.append({'from':ref, 'to':'net:'+net,'kind':'electrical'})
        if truncated:
            break
    summary = dict(source=source,snapshot=model['snapshot'],components=len(model['components']),
                   nets=len(model['nets']),electrical_edges=len(edges),truncated=truncated,
                   baseline=model['baseline']['status'])
    return rows, summary, dict(edges=edges,complete=False)
