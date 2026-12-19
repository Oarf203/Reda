"""Recheck a saved H-05 receipt and optionally export a new proposal for H-05."""
import argparse
import json
from pathlib import Path
import sqlite3
import sys

from reda import skills
from reda.core import security
from reda.core.jsonio import load_json
from reda.references.catalog import fingerprint
from reda.requirements.spec import _quote
from reda.skills.registry import require
from . import verify, recheck


LABELS = dict(design='工程基线',pins='PCB 与网表逐脚比对',drc='所附 DRC 报告',format='PCB 格式',erc='ERC',
              simulation='ngspice 周期仿真')


def render(report):
    lines = ['# 候选副本复验 · '+report['status'], '', '仅核对当前版本，不授权修改、制造或实物验收。', '',
             '候选：'+_quote(report['candidate']['source']), '', '快照：'+report['candidate']['snapshot'], '', '## 工程检查', '']
    for key,row in report['checks'].items():
        lines.append(f"- {LABELS[key]}：{row['status']}")
        for note in [row.get('reason'),row.get('scope'),*row.get('failures',[]),*row.get('unknown',[])]:
            if note:
                lines.append('  - '+_quote(note))
        for d in row.get('differences',[]):
            lines.append('  - '+_quote(f"{d['pin']}：PCB {d['pcb']}，网表 {d['enet']}"))
        for d in row.get('material_conflicts',[]):
            lines.append('  - '+_quote(f"{d['ref']} {d['field']}：PCB {d['pcb']}，网表 {d['enet']}"))
        if key=='drc' and 'count' in row:
            lines.append(f"  - 违规 {row['count']} 项")
        if key=='simulation' and row.get('period_s') is not None:
            lines.append(f"  - 模型 {_quote(row['model']['name'])}，供电 {row['vcc']} V，仿真周期 {row['period_s']:.4g} s，"
                         f"公式值 {row['ideal_s']:.4g} s")
            if row.get('range_s'):
                lines.append(f"  - 容差范围 {row['range_s'][0]:.4g} 到 {row['range_s'][1]:.4g} s")
            lines.append('  - '+_quote(row['assumption']+'。'+row['note']))
    lines += ['', '## 验收证据', '']
    for row in report['criteria']:
        tag = '本次复验' if row['affected'] else '其他验收项'
        lines.append(f"- {row['label']}（{tag}）：{row['status']}。需提供{_quote(row['required'])}。")
        if 'nominal_s' in row:
            lines.append(f"  - 估算 {row['nominal_s']:.3f} s，不是实测值。")
        if 'simulated_s' in row:
            lines.append(f"  - 仿真 {row['simulated_s']:.3f} s，是模型结果，不是实测值。")
    lines += ['', '需重新取得的证据：'+'、'.join(report['invalidated'])+'。']
    if report['repair']:
        repair = report['repair']
        lines += ['', '## 受限修复', '', _quote(repair.get('reason','没有已识别的可修复错误。'))]
        if repair.get('added'):
            label = '本轮追加同步' if 'previous_operation' in repair else '建议追加同步'
            lines += ['', label+'：'+_quote('、'.join(repair['added']))+'。']
        if 'previous_operation' in repair:
            lines += ['', '原操作：'+repair['previous_operation'],'本轮操作：'+repair['operation'],
                      '复核参考快照：'+repair['selected']['snapshot'],'剩余自动修复次数：0']
    return '\n'.join(lines)+'\n'


def encode(value):
    return json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False)+'\n'


def export(project,args,report):
    out = security.safe_path(project,args.out)
    require(out==project/args.out and not args.out.anchor and out.parent==project and
            out.name.casefold() not in ('refs','engineering','candidates') and not out.name.startswith('.'),
            '请使用项目下新的独立报告目录名')
    files = {'verification.json':encode(report),'verification.md':render(report)}
    if (report['repair'] or {}).get('status')=='pending_approval':
        req,criteria,plan,changes,review = skills._read(project,args.folder)
        require(fingerprint(review)==report['review_sha256'] and fingerprint(changes)==review['changes_sha256']
                and fingerprint(skills._check(project,args.folder)[0])==report['review_sha256'],'导出时材料变化')
        proposal = dict(requirements=req,acceptance=criteria,execution_plan=plan,
                        changes=report['repair']['changes'],review=report['repair']['review'])
        files.update({'repair/'+k+'.json':encode(v) for k,v in proposal.items()})
    security.checkpoint()
    out.mkdir()
    for name,content in files.items():
        path = out/name
        path.parent.mkdir(exist_ok=True)
        with path.open('x',encoding='utf8',newline='\n') as stream:
            stream.write(content)


def main(argv=None):
    cli = argparse.ArgumentParser(description='H-06 只读复验。1 已知失败，2 证据不足或受阻；不代表已验收。')
    cli.add_argument('receipt',type=Path,help='H-05 apply 的完整 JSON 回执')
    cli.add_argument('--project',type=Path,required=True)
    cli.add_argument('--folder',required=True,help='H-05 使用的项目内审查材料目录')
    cli.add_argument('--drc',help='项目内 DRC JSON，须附 snapshot 和 pcb_sha256')
    cli.add_argument('--check-format',action='store_true',help='调用嘉立创 CLI 检查候选 PCB 文件格式')
    cli.add_argument('--propose',action='store_true',help='仅提出受限修复清单，需另行审批')
    cli.add_argument('--previous',type=Path,help='修复前的 H-05 回执，与 --previous-folder 配对')
    cli.add_argument('--previous-folder',help='修复前的审查材料目录')
    cli.add_argument('--sim-model',type=Path,help='555 的 SPICE 模型文件，须为单个普通子电路库；用 ngspice 仿真定时周期')
    cli.add_argument('--vcc',type=float,help='仿真供电电压 V，使用 --sim-model 时必填')
    cli.add_argument('--tol-r',type=float,default=0,help='电阻容差比例，如 0.01')
    cli.add_argument('--tol-c',type=float,default=0,help='电容容差比例，如 0.2')
    cli.add_argument('--out',type=Path,help='项目内新建报告目录，若有修复清单则同时导出 repair 子目录')
    args = cli.parse_args(argv)
    try:
        project = args.project.resolve(strict=True)
        receipt = load_json(args.receipt)
        require((args.sim_model is None)==(args.vcc is None),'--sim-model 与 --vcc 须同时给出')
        simulate = None if args.sim_model is None else dict(
            model=str(args.sim_model),vcc=args.vcc,tolerance=dict(r=args.tol_r,c=args.tol_c))
        require((args.previous is None)==(args.previous_folder is None) and not (args.previous and args.propose),
                '修复复验需同时提供原回执和目录，不得再次提案')
        options = dict(drc_file=args.drc,check_format=args.check_format,simulate=simulate)
        if args.previous:
            report = recheck(project,args.folder,receipt,args.previous_folder,load_json(args.previous),**options)
        else:
            report = verify(project,args.folder,receipt,propose=args.propose,**options)
        require(fingerprint(load_json(args.receipt))==report['receipt_sha256'],'复验期间回执变化')
        if args.out:
            with security.guard(project,'project','project','H6 导出报告',str(args.out)),security.session(project,'project'):
                export(project,args,report)
        payload = encode(report).encode()
    except (ValueError,OSError,sqlite3.Error,KeyError,AttributeError,TypeError,IndexError,OverflowError,RecursionError) as exc:
        report = dict(status='BLOCKED',authorized=False,message=str(exc))
        payload = encode(report).encode(errors='replace')
    sys.stdout.buffer.write(payload)
    return {'PASS':0,'FAIL':1,'BLOCKED':2,'UNVERIFIED':2}[report['status']]


if __name__=='__main__':
    raise SystemExit(main())
