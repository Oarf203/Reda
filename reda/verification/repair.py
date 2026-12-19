"""Propose a bounded re-run from the original snapshot, never patch the failed candidate."""
from copy import deepcopy

from reda import review
from reda.core import security
from reda.core.digest import fingerprint
from reda.hardware_ir import service
from reda.skills.registry import require, text


MAX_EXTRA_PINS = 4


def outcome(before,after,baseline):
    """Consume the sole repair attempt; select a reference, never promote or overwrite a copy."""
    proposal = before['repair']
    require(proposal['status']=='pending_approval' and
            fingerprint(proposal['review'])==after['review_sha256'] and
            before['candidate']['source']!=after['candidate']['source'],
            '新候选与原复验生成的修复清单不一致')
    old = before['checks']['pins']['differences']
    pins = after['checks']['pins']
    repeated = sorted({d['pin'] for d in old} & {d['pin'] for d in pins.get('differences',[])})
    new = sorted(set(after['failures'])-set(before['failures']))
    if any(d not in old for d in pins.get('differences',[])) or pins.get('material_conflicts'):
        new.append('pins')
    if set(after['checks']['design']['failures'])-set(before['checks']['design']['failures']):
        new.append('design')
    if new:
        status,reason = 'rollback','复验出现新违规，弃用修复副本并指回原快照'
    elif repeated:
        status,reason = 'stopped','同一引脚故障仍在，停止自动修复'
    elif after['failures'] or pins['status']!='PASS':
        status,reason = 'stopped','修复预算已用尽或缺少独立网表，需人工复核'
    else:
        status,reason = 'rechecked','漏同步引脚复验通过，其他证据仍需独立核对'
    return dict(status=status,reason=reason,authorized=False,remaining=0,
                cause='同一器件的部分引脚未同步',differences=old,added=proposal['added'],
                previous_operation=before['operation_id'],operation=after['operation_id'],
                repeated=repeated,new_failures=sorted(set(new)),baseline=baseline,
                selected=after['candidate'] if status=='rechecked' else baseline)


def propose_sync(project,docs,report,model,params):
    def stop(reason):
        return dict(status='manual',reason=reason,authorized=False)

    if not report['failures']:
        return dict(status='not_needed',authorized=False)
    if report['checks']['pins'].get('material_conflicts'):
        return stop('PCB 与网表的物料不一致，须先人工核对料号和标称值')
    steps = params['steps']
    if set(report['failures'])!={'design','pins'} or len(steps)!=1 or steps[0]['op']!='sync_pcb':
        return stop('仅支持单次引脚同步后仍有的网表差异，其他故障需人工处理')
    prior = steps[0]['pins']
    refs = {p.rsplit('.',1)[0] for p in prior}
    diffs = report['checks']['pins']['differences']
    if not 1<=len(diffs)<=MAX_EXTRA_PINS or len(prior)+len(diffs)>128:
        return stop('漏同步引脚超出单次修复预算')
    added = []
    for d in diffs:
        ref,pin = d['pin'].rsplit('.',1)
        if (ref not in refs or d['pin'] in prior or not text(d['pcb']) or not text(d['enet'])
                or d['enet'] not in model['nets'] or model['components'][ref]['pins'].get(pin)!=d['pcb']):
            return stop('引脚缺失、超出原位号范围或目标网络不明确')
        added.append(d['pin'])
    expected = {d['pin'].rsplit('.',1)[0]+' PCB 与 ENET 引脚不一致' for d in diffs}
    if set(model['baseline']['failures'])!=expected:
        return stop('存在其他工程冲突')
    req,criteria,plan,original,_ = docs
    changes = deepcopy(original)
    operation, = changes['execution']['operations']
    operation['step']['pins'] = prior+added
    operation['impact'] = '从原工程快照重新同步，追加 '+ '、'.join(added)+'，须复查网络、铜箔与 ERC/DRC'
    operation['rollback'] = '弃用本次新候选，保留原工程和上次候选，禁止覆盖'
    proposed = review.build(req,criteria,plan,project=project,refs=project/'refs',changes=changes)
    if proposed['status']!='pending_review':
        return stop('新清单未通过 H4 预审')
    try:
        preview = service.execute(project,'preview',dict(params,steps=[operation['step']]))
    except (security.ApprovalRequired,security.AccessDenied):
        raise
    except ValueError as exc:
        return stop('修复预览受阻：'+str(exc))
    if preview['changed_files']!=[model['pcb']]:
        return stop('预览变更超出单个 PCB')
    expected_parts = deepcopy(model['components'])
    for d in diffs:
        ref,pin = d['pin'].rsplit('.',1)
        expected_parts[ref]['pins'][pin] = d['enet']
    if preview['expected_components']!=expected_parts:
        return stop('修复预览包含额外器件变化')
    return dict(status='pending_approval',authorized=False,added=added,changes=changes,review=proposed,
                changed_files=preview['changed_files'],reason='仅生成修复清单，需重新走 H5 单次审批并复验新副本')
