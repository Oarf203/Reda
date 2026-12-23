"""Explicit local-file CLI, not registered as a model tool or a dashboard action."""
from contextlib import ExitStack
import json
from pathlib import Path
import subprocess

from reda.core import security


def arguments(commands):
    parser = commands.add_parser('archify', help='本地制图、检查与源码依赖分析（仅限可信输入）')
    ops = parser.add_subparsers(dest='operation', required=True)
    for op, help_text in [('render', '导出新文件：HTML、SVG、Excalidraw'), ('validate', '试编译图解'),
                          ('check', '复核图解 HTML'), ('analyze', '分析源码目录，报告请放在目录外')]:
        sub = ops.add_parser(op, help=help_text)
        sub.add_argument('source', type=Path)
        if op in ('analyze', 'render'):
            sub.add_argument('output', type=Path)
            choices = ('py','ts','java','kotlin','go','rust','c','cpp') if op == 'analyze' else ('light','dark')
            sub.add_argument('option', choices=choices, nargs='?', metavar='language' if op == 'analyze' else 'theme',
                             help=' / '.join(choices))


def _scope(path):
    folder = path if path.is_dir() else path.parent
    project = next((p for p in (folder, *folder.parents) if (p / '.pipeline/P0.json').is_file()), folder)
    security.safe_path(project, path.relative_to(project))
    return project


def execute(args):
    from reda.integrations import archify
    source = args.source.resolve(strict=True)
    analysis = args.operation == 'analyze'
    if not (source.is_dir() if analysis else source.is_file()):
        raise ValueError('需要源码目录' if analysis else '需要本地图解文件')
    command = [archify.node(), archify.CORE / 'cli.mjs', args.operation, source]
    output = getattr(args, 'output', None)
    if output is not None:
        if output.is_symlink() or output.exists():
            raise ValueError('目标已存在，请使用新文件名')
        output = output.resolve()
        if analysis and output.is_relative_to(source):
            raise ValueError('分析报告必须放在被分析目录外')
        command.append(output)
        if args.option:
            command.append(args.option)
    name = 'archify_' + args.operation
    payload = list(map(str, command[2:]))
    with ExitStack() as guards:
        guards.enter_context(security.guard(_scope(source), 'project', 'analysis', name, payload))
        if output:
            guards.enter_context(security.guard(_scope(output), 'project', 'project', name, payload))
        try:
            result = subprocess.run(command, cwd=archify.CORE, env=archify.environment(analysis=analysis),
                                    stdin=subprocess.DEVNULL, capture_output=True, timeout=300 if analysis else 60)
        except subprocess.TimeoutExpired as exc:
            raise ValueError('Archify 超时，请缩小处理范围') from exc
        if result.returncode and not result.stdout:
            raise ValueError(result.stderr.decode('utf8', 'replace').strip()[:1500] or 'Archify 运行失败')
    raw = result.stdout or result.stderr
    try:
        receipt = json.loads(raw)
    except ValueError as exc:
        raise ValueError('Archify 无有效回执，请检查 Node.js 与语言依赖：' +
                         raw.decode('utf8', 'replace')[:360]) from exc
    print(json.dumps(receipt))
    if result.returncode:
        return 1 if args.operation == 'check' else 2
    return 1 if receipt.get('status') == 'partial' else 0
