"""Run with python -B -m reda.requirements '需求原文' [--out NEW_DIRECTORY]."""
import argparse
from pathlib import Path

from reda.core.jsonio import emit_report, pretty_json
from . import parse
from .spec import render


def main(argv=None):
    cli = argparse.ArgumentParser(description='离线生成待复核需求草案，不自动签认或调用检索。')
    cli.add_argument('text',help='需求原文')
    cli.add_argument('--out',type=Path,help='新建草案目录，写入 requirements.json 与 spec.md，不覆盖已有目录')
    args = cli.parse_args(argv)
    try:
        draft = parse(args.text)
        emit_report(args.out,'requirements',pretty_json(draft,allow_nan=True),render(draft),
                    f"{draft['status']} · {len(draft['fields'])} 项需求，{len(draft['conflicts'])} 项冲突，"
                   f"{len(draft['pending'])} 项待确认",document='spec.md')
    except (ValueError,OSError) as exc:
        cli.error(str(exc))
    return 1 if draft['conflicts'] else 0


if __name__=='__main__':
    raise SystemExit(main())
