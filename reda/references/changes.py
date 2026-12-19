"""Compile a proposed F-06 change list for the independent H-04 reader."""
import argparse
import json
from pathlib import Path

from reda import planning, review
from reda.core import security
from reda.core.jsonio import load_json
from reda.core.locks import writer
from reda.requirements.spec import render
from . import handoff
from .catalog import fingerprint, sha
from .service import parse_voltage


def _items(ref, criteria):
    ids = {row['field']:row['id'] for row in criteria['criteria']}
    branches = ref['row']['branches']
    changes = ref['differences']
    tests = ('input_v','output_v','period_s','breathing','blink','color','charge_ma','runtime_h',
             'battery_v','capacity_mah','low_power','board_mm')
    procurement = ('cost_cny','color','usb_c','cells','lithium','capacity_mah')
    topology = []
    if 'timer_rc' in branches:
        topology.append('period_s')
    if 'ramp_led' in branches:
        topology.append('breathing')
    if 'charge_program' in branches:
        topology.append('charge_ma')
    descriptions = {
        handoff.SAMPLE_RECORD: ('首件测试计划','未附具名实测记录','按 H2 逐项复验，记录适用的电压、波形和板框尺寸',
                                '撤销本轮测试计划草案，保留原始测量数据',tests),
        handoff.SUPPLY_RECORD: ('BOM 采购核对表','未附具名采购核对记录','料号、封装、替代关系和成本',
                                '撤销本轮采购核对表草案，恢复原 BOM 版本',procurement),
        handoff.EXCLUDE_SOURCE: ('参考文件复用范围','候选包含研究用资料','来源台账与交付文件范围',
                                 '撤回候选，保持源文件隔离',('reuse',)),
        handoff.DIMMING: ('LED 驱动支路','仅识别到开关驱动','驱动网络、反馈、供电与光强曲线',
                          '弃用改动副本，恢复原驱动网络并重新核对网表',('breathing','period_s')),
    }
    for action in ('keep','add','remove','replace'):
        for basis,line in enumerate(changes[action]):
            if action=='keep' and line==handoff.KEEP_BRANCHES+'、'.join(branches):
                obj = '参考板已识别支路'
                before = after = '、'.join(branches)
                impact = '核对支路器件及网络是否与参考快照一致'
                rollback = '发现意外连线变化时弃用副本并复查原始网表'
                fields = topology
            elif line in descriptions:
                obj,before,impact,rollback,fields = descriptions[line]
                after = line
            else:
                # H-04 rejects uncovered differences. Never invent an unrelated check.
                continue
            yield dict(action=action,basis=basis,object=obj,before=before,after=after,
                       impact=impact,rollback=rollback,verify=[ids[k] for k in fields if k in ids])


def prepare(project, requirements, criteria, plan=None, *, execution=None):
    """Use H-03 in plan-only mode and bind proposals to the exact F-06 attachments."""
    project = Path(project).resolve()
    if plan is None:
        plan = planning.build(requirements,criteria,project=project)
    else:
        planning.validate(plan,requirements,criteria,project=project)
    refs = security.safe_path(project,'refs')
    if refs != project/'refs':
        raise ValueError('参考交接目录不能是链接')
    ref = review.handoff.read(refs,requirements)
    spec_hash = sha(render(requirements).encode())
    if handoff.specification(project)['sha256'] != spec_hash:
        raise ValueError('项目 spec.md 已变化，请重新对比并拟选参考')
    search = requirements['reference_search']
    if not search or search['query']!=ref['query'] or parse_voltage(search.get('voltage'))!=ref['voltage']:
        raise ValueError('拟选参考未使用当前 H1 检索条件')
    binding = dict(requirements_sha256=plan['requirements_sha256'],acceptance_sha256=plan['acceptance_sha256'],
                   plan_sha256=fingerprint(plan),candidate=ref['id'],comparison=ref['comparison'],
                   refs_sha256=fingerprint(ref['digests']))
    changes = dict(schema='reda.changes.v1',scope='candidate_copy',binding=binding,
                   items=list(_items(ref,criteria)))
    if execution is not None:
        changes.update(schema='reda.changes.v2',execution=execution)
    report = review.build(requirements,criteria,plan,project=project,refs=refs,changes=changes)
    if report['binding']!=binding or handoff.specification(project)['sha256']!=spec_hash:
        raise ValueError('交接证据发生变化，需重新生成清单')
    return plan,changes,report


def main(argv=None):
    cli = argparse.ArgumentParser(description='从 F-06 生成候选副本修改草案并调用 H-04 只读审查。')
    cli.add_argument('requirements',type=Path)
    cli.add_argument('acceptance',type=Path)
    cli.add_argument('--project',required=True,type=Path)
    cli.add_argument('--plan',type=Path,help='可选的 H-03 只读计划，缺省按项目目录生成')
    cli.add_argument('--execution',type=Path,help='可选的具体副本操作清单，交由 H-04 审查，不执行')
    cli.add_argument('--out',required=True,help='项目内新目录，如 proposals/rev1')
    args = cli.parse_args(argv)
    project = args.project.resolve()
    try:
        out = security.safe_path(project,args.out)
        if out==project or out.is_relative_to(project/'refs') or out!=project/args.out:
            raise ValueError('请选择 refs 以外的项目内新目录，路径不得含链接')
        with security.guard(project,'project','project','S6 修改草案',args.out), \
                security.session(project,'project'),writer(project):
            inputs = [p for p in (args.requirements,args.acceptance,args.plan,args.execution) if p]
            records = [load_json(p) for p in inputs]
            execution = records[-1] if args.execution else None
            if args.execution and not isinstance(execution,dict):
                raise ValueError('执行清单必须为 JSON 对象')
            plan,changes,report = prepare(project,*records[:2],records[2] if args.plan else None,
                                          execution=execution)
            if any(fingerprint(load_json(p))!=fingerprint(r) for p,r in zip(inputs,records)):
                raise ValueError('生成期间输入文件已变化，请重试')
            payload = {name:json.dumps(obj,ensure_ascii=False,allow_nan=False,indent=2)+'\n'
                       for name,obj in [('requirements.json',records[0]),('acceptance.json',records[1]),
                                        ('execution_plan.json',plan),('changes.json',changes),('review.json',report)]}
            security.checkpoint()
            out.mkdir(parents=True,exist_ok=False)
            for name,text in payload.items():
                with (out/name).open('x',encoding='utf-8',newline='\n') as f:
                    f.write(text)
        print(json.dumps(dict(status=report['status'],authorized=report['authorized'],out=str(out),
                              items=len(changes['items']),findings=[r['code'] for r in report['findings']])))
        return int(report['status']=='blocked')
    except (OSError,ValueError,KeyError,IndexError,AttributeError,TypeError,RecursionError) as exc:
        cli.error(str(exc))


if __name__=='__main__':
    raise SystemExit(main())
