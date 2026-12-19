"""python -B -m reda.skills --help"""
import argparse
import json
from pathlib import Path
import sqlite3
import sys

from reda.core import security
from reda.core.jsonio import load_json
from reda.ops.edit_journal import PendingEdit
from . import catalog, gate, run


def main(argv=None):
    cli = argparse.ArgumentParser(description='H-05 只对审查过的工程副本调度硬件技能。')
    commands = cli.add_subparsers(dest='cmd',required=True)
    commands.add_parser('list',help='列出技能与工序')
    check = commands.add_parser('check',help='只查看 H-04 阻塞项，不授权')
    check.add_argument('review',type=Path)
    for cmd,title in [('preview','只读预览'),('apply','按预览编号申请单次审批并执行')]:
        parser = commands.add_parser(cmd,help=title)
        parser.add_argument('--project',type=Path,required=True)
        parser.add_argument('--folder',required=True,help='项目内含 requirements、acceptance、execution_plan、changes 和 review 五份 JSON 的目录')
        if cmd=='apply':
            parser.add_argument('--request',required=True,help='预览给出的完整 request 摘要')
    args = cli.parse_args(argv)
    try:
        if args.cmd=='list':
            result = dict(skills=catalog(),authorized=False)
        elif args.cmd=='check':
            result = gate(load_json(args.review))
        else:
            result = run(args.project,args.folder,request=getattr(args,'request',None))
        code = int(result.get('status')=='blocked')
    except security.ApprovalRequired as exc:
        result,code = dict(status='approval_required',message=str(exc),authorized=False),1
    except PendingEdit as exc:
        result,code = dict(status='reconcile_pending',operation_id=exc.operation_id,message=str(exc),authorized=False),1
    except (ValueError,OSError,KeyError,TypeError,AttributeError,IndexError,RecursionError,sqlite3.Error) as exc:
        result,code = dict(status='blocked',message=str(exc),authorized=False),2
    sys.stdout.buffer.write((json.dumps(result,ensure_ascii=False,allow_nan=False,indent=2)+'\n').encode())
    return code


if __name__=='__main__':
    raise SystemExit(main())
