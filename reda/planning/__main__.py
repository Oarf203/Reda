"""python -B -m reda.planning requirements.json acceptance.json [--out NEW_DIRECTORY]"""
import argparse
import json
from pathlib import Path
import sys

from reda.core.jsonio import load_json
from reda.requirements.spec import _quote, _value
from . import build, validate


def render(plan):
    tasks = plan['tasks']
    numbers = {t['id']:i for i,t in enumerate(tasks,1)}
    gates = {key:f'条件 {i}' for i,key in enumerate(plan['gates'],1)}
    lines = ['# 执行计划 · 仅供复核', '', '> '+_quote(plan['source']['text']), '',
             f"共 {len(tasks)} 项任务，分 {len(plan['layers'])} 层。下列任务尚未派发，计划不代表审批或验收通过。", '',
             '## 当前可做', '']
    for t in tasks:
        if t['status']=='ready':
            lines.append(f"- {t['owner']['number']} · {_quote(t['title'])}")
            if t['kind']=='research':
                params = t['params']
                lines.append('  - 仅本地检索：'+_quote(params['query'])+
                             ('，输入 '+params['voltage']+' V' if 'voltage' in params else '，不预设输入电压'))
    if not plan['ready']:
        lines.append('暂无可开始的任务，请先处理以下条件。')
    lines += ['', '## 需要解除的限制', '']
    for key,reason in plan['gates'].items():
        lines.append(f'- {gates[key]}：{_quote(reason)}')
    for conflict in plan['conflicts']:
        quotes = dict.fromkeys(item['evidence']['quote'] for item in conflict['items'])
        lines.append('- 冲突：'+'；'.join(map(_quote,quotes)))
    lines.extend('- 待解释：'+_quote(item['quote']) for item in plan['unparsed'])
    lines += ['', '## 任务顺序与交付物', '', '同层任务没有相互依赖。是否可以开始，还要看前置任务和限制条件。']
    for i,t in enumerate(tasks,1):
        owner = t['owner']
        state = {'ready':'可开始','waiting':'等待前序','blocked':'受阻'}[t['status']]
        title = _quote(t['title'])
        if t['kind']=='verify':
            title += '：'+_value(t['target'])
            if t['priority']=='preference': title += '（偏好）'
        lines += ['', f"### {i}. {title}", '',
                  f"- 第 {t['layer']} 层 · {owner['number']} {_quote(owner['name'])} · {state}"]
        if t['requires']:
            lines.append('- 前置任务：'+'、'.join(str(numbers[d]) for d in t['requires']))
        if t['blocked_by']:
            lines.append('- 受限于：'+'、'.join(gates[k] for k in t['blocked_by']))
        if t['kind']=='verify':
            lines.append('- 验收依据：'+t['criterion']+' · '+t['method'])
        lines.append('- 交付：'+'、'.join(map(_quote,t['outputs'])))
    return '\n'.join(lines)+'\n'


def main(argv=None):
    cli = argparse.ArgumentParser(description='根据 H-01、H-02 生成只读计划，不派工，不改板。')
    cli.add_argument('requirements',type=Path)
    cli.add_argument('acceptance',type=Path)
    cli.add_argument('--project',type=Path,help='按已初始化项目的实际工序顺序规划')
    mode = cli.add_mutually_exclusive_group()
    mode.add_argument('--out',type=Path,help='新建目录，导出 execution_plan.json 和 execution_plan.md')
    mode.add_argument('--check',type=Path,help='检查旧计划与当前输入是否一致，不代表允许执行')
    args = cli.parse_args(argv)
    try:
        req,criteria = load_json(args.requirements),load_json(args.acceptance)
        if args.check:
            validate(load_json(args.check),req,criteria,project=args.project)
            print('计划与当前输入一致，未执行任何任务。')
            return 0
        plan = build(req,criteria,project=args.project)
        payload = json.dumps(plan,ensure_ascii=False,indent=2)+'\n'
        if args.out:
            report = render(plan)
            args.out.mkdir()
            for name,text in [('execution_plan.json',payload),('execution_plan.md',report)]:
                with (args.out/name).open('x',encoding='utf8',newline='\n') as stream:
                    stream.write(text)
            print(f"仅规划 · {len(plan['tasks'])} 项任务，{len(plan['ready'])} 项可开始 · {args.out}")
        else:
            sys.stdout.buffer.write(payload.encode('utf-8'))
    except (ValueError,OSError,RecursionError) as exc:
        cli.error(str(exc))
    return 1 if plan['conflicts'] or plan['unparsed'] else 0


if __name__=='__main__':
    raise SystemExit(main())
