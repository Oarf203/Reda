"""python -B -m reda.acceptance requirements.json [--out NEW_DIRECTORY]"""
import argparse
import json
from pathlib import Path
import sys

from reda.core.jsonio import load_json
from reda.requirements.spec import _quote, _value
from . import build


def render(plan):
    questions = {q['field']:i for i,q in enumerate(plan['questions'],1)}
    rows = plan['criteria']
    blocked = sum(r['status']=='blocked' for r in rows)
    lines = ['# 验收清单 · 待复核', '', '> '+_quote(plan['source']['text']), '',
             f'共 {len(rows)} 项，其中 {blocked} 项需先补齐条件，{len(rows)-blocked} 项尚未验证。',
             '本清单只定义验收方法，不代表已完成设计检查或实物测试。']
    if plan['conflicts'] or plan['unparsed']:
        lines += ['', '## 暂不能制定标准的需求', '']
        for conflict in plan['conflicts']:
            quotes = dict.fromkeys(x['evidence']['quote'] for x in conflict['items'])
            lines.append('- '+conflict['reason']+'：'+'；'.join(map(_quote,quotes)))
        lines.extend('- 未解析：'+_quote(x['quote']) for x in plan['unparsed'])
    if questions:
        lines += ['', '## 待确认问题', '']
        lines.extend(f"{i}. {q['question']}" for i,q in enumerate(plan['questions'],1))
    lines += ['', '## 逐项验收', '']
    for row in rows:
        title = row['label']+'：'+_value(row['target'])
        if row['priority']=='preference': title+='（偏好，不作为硬性门槛）'
        refs = sorted(questions[k] for k in row['blocked_by'])
        state = '先确认问题 '+'、'.join(map(str,refs)) if refs else '尚未验证'
        lines += ['### '+title, '', '- 状态：'+state, '- 方法：'+row['method'],
                  '- 所需证据：'+row['evidence_required'], '']
    lines.append('需求版本（规范化 SHA-256）：`'+plan['requirements_sha256']+'`')
    return '\n'.join(lines)+'\n'


def main(argv=None):
    cli = argparse.ArgumentParser(description='从 H-01 需求生成验收清单。生成成功不代表工程通过验收。')
    cli.add_argument('requirements',type=Path,help='H-01 导出的 requirements.json')
    cli.add_argument('--out',type=Path,help='新建输出目录，写入 acceptance.json 和 acceptance.md')
    args = cli.parse_args(argv)
    try:
        plan = build(load_json(args.requirements))
        payload = json.dumps(plan,ensure_ascii=False,indent=2)+'\n'
        if args.out:
            report = render(plan)
            args.out.mkdir()
            for filename,text in [('acceptance.json',payload),('acceptance.md',report)]:
                with (args.out/filename).open('x',encoding='utf8',newline='\n') as stream:
                    stream.write(text)
            print(f"{plan['status']} · {len(plan['criteria'])} 项标准，{len(plan['questions'])} 项待确认 · {args.out}")
        else:
            sys.stdout.buffer.write(payload.encode('utf8'))
    except (OSError,ValueError,RecursionError) as exc:
        cli.error(str(exc))
    return 1 if plan['conflicts'] or plan['unparsed'] else 0


if __name__=='__main__':
    raise SystemExit(main())
