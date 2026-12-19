"""python -B -m reda.review requirements.json acceptance.json execution_plan.json --refs PROJECT/refs"""
import argparse
import json
from pathlib import Path
import sys

from reda.core.jsonio import load_json
from reda.requirements.spec import _quote, _value
from . import build


def render(report):
    ref = report['reference']
    state = '受阻' if report['findings'] else '待人工复核'
    lines = [f'# 修改计划独立审查 · {state}', '', '仅核对交接记录，不代表修改授权、工程签认或实物验收。', '']
    if ref:
        lines += ['## 拟选参考', '', f"- {_quote(ref['title'])}（{ref['id']}）",
                  '- 来源：'+_quote(ref['origin']), '- 版本：'+_quote(ref['revision']),
                  '- 许可标记：'+_quote(ref['license']), '']
    if report['diagnostic']:
        diag = report['diagnostic']
        lines += ['## 未拟选参考 · 仅作诊断', '', '未核定来源或复用许可，不得代替 S6 交接。',
                  '- 分析编号：'+_quote(diag['id'])]
        for board in diag['boards']:
            lines.append('- '+_quote(board['file'])+' · SHA-256：'+_quote(board['sha256']))
        lines.append('')
    if report['estimates']:
        lines += ['## 参考电路的周期估算', '']
        for estimate in report['estimates']:
            lines.append(f"- 标称 {estimate['nominal_s']:.3f} s，需求 {_value(estimate['target'])}。这是参考设计的估算，不是改版后的实测值。")
    lines += ['', '## 需处理的问题', '']
    lines.extend('- '+_quote(f['message']) for f in report['findings'] if f['code']!='missing_verification')
    if any(f['code']=='missing_verification' for f in report['findings']):
        lines.append('部分必需标准未关联有效复验条目，详见下方对应关系。')
    if not report['findings']:
        lines.append('未发现规则覆盖范围内的阻塞项，仍须人工复核。')
    if report['questions']:
        lines += ['', '## 需求待确认', '']
        lines.extend('- '+_quote(q['question']) for q in report['questions'])
    lines += ['', '## 修改条目与复验标准的对应关系', '']
    for row in report['coverage']:
        status = '已关联，尚未验证' if row['linked'] else '未关联'
        if row['priority']=='preference': status+='（偏好）'
        lines.append(f"- {row['label']}：{status}")
    if 'execution' in report:
        execution = report['execution']
        lines += ['', '## 拟执行的副本操作', '', _quote(execution['source'])+' · '+execution['snapshot'], '']
        for stage,op in zip(report['stages'],execution['operations']):
            lines += [f"- {stage}："+_quote(json.dumps(op['step'],ensure_ascii=False,sort_keys=True)),
                      '  - 影响：'+_quote(op['impact']), '  - 回退：'+_quote(op['rollback']),
                      '  - 复验：'+_quote('、'.join(op['verify']))]
    lines += ['', '## 人工复核', '', *('- '+s for s in report['manual_checks'])]
    return '\n'.join(lines)+'\n'


def main(argv=None):
    cli = argparse.ArgumentParser(description='H-04 只读审查。退出码 0 待人工复核，1 受阻，2 输入无效。')
    for name in ('requirements','acceptance','execution_plan'):
        cli.add_argument(name,type=Path)
    cli.add_argument('--project',type=Path,help='H-03 使用的项目，用于检查工序顺序')
    source = cli.add_mutually_exclusive_group()
    source.add_argument('--refs',type=Path,help='F-06 发布的 refs 目录，未提供则报告证据缺失')
    source.add_argument('--analysis',type=Path,help='只诊断 reference_analyze 原始输出，不作为 F-06 交接，始终受阻')
    cli.add_argument('--changes',type=Path,help='待审查的 reda.changes.v1 清单')
    cli.add_argument('--out',type=Path,help='新建报告目录，不覆盖已有文件')
    cli.add_argument('--check',type=Path,help='用当前输入复核已有 review.json 是否仍然一致')
    args = cli.parse_args(argv)
    try:
        paths = [args.requirements,args.acceptance,args.execution_plan]
        options = {k:v for k,v in [('changes',args.changes),('analysis',args.analysis)] if v is not None}
        paths.extend(options.values())
        inputs = [load_json(p) for p in paths]
        extra = dict(zip(options,inputs[3:]))
        if any(not isinstance(v,dict) for v in extra.values()):
            raise ValueError('分析记录和修改清单必须为 JSON 对象')
        report = build(*inputs[:3],project=args.project,refs=args.refs,**extra)
        def encode(value):
            return json.dumps(value,ensure_ascii=False,indent=2,sort_keys=True,allow_nan=False)+'\n'
        payload = encode(report)
        if any(encode(load_json(p))!=encode(old) for p,old in zip(paths,inputs)):
            raise ValueError('审查期间输入文件变化，请重试')
        if args.check and encode(load_json(args.check))!=payload:
            raise ValueError('旧报告与当前输入不一致，请重新审查')
        if args.out:
            markdown = render(report)
            args.out.mkdir()
            for name,content in [('review.json',payload),('review.md',markdown)]:
                with (args.out/name).open('x',encoding='utf-8',newline='\n') as stream:
                    stream.write(content)
            print(f"{report['status']} · {len(report['findings'])} 项发现 · 未授权执行 · {args.out}")
        else:
            sys.stdout.buffer.write(payload.encode('utf8'))
    except (OSError,ValueError,RecursionError) as exc:
        cli.error(str(exc))
    return int(report['status']=='blocked')


if __name__=='__main__':
    raise SystemExit(main())
