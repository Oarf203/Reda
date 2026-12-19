import argparse
import json
import sqlite3
import sys
from zipfile import BadZipFile
from . import build,check,export


def main(argv=None):
    cli = argparse.ArgumentParser(description='H-07 本地交付草案；0 表示命令完成，不代表放行。')
    cli.add_argument('--project',required=True)
    cli.add_argument('--check-format',action='store_true',help='显式复跑 H-06 使用的嘉立创格式检查')
    cmds = cli.add_subparsers(dest='cmd',required=True)
    draft = cmds.add_parser('build',help='项目内使用相对路径，输出到未使用的一级目录')
    for field in ('folder','receipt','verification','out'):
        draft.add_argument('--'+field,required=True)
    for field in ('sample','fabrication','drc'):
        draft.add_argument('--'+field)
    cmds.add_parser('check').add_argument('folder')
    args = cli.parse_args(argv)
    try:
        if args.cmd=='build':
            result = build(args.project,args.folder,args.receipt,args.verification,drc=args.drc,
                           fabrication_file=args.fabrication,sample=args.sample,check_format=args.check_format)
            export(args.project,args.out,result,check_format=args.check_format)
        else:
            result = check(args.project,args.folder,check_format=args.check_format)
        code = int(result['status']=='FAIL')
    except (ValueError,OSError,KeyError,TypeError,IndexError,AttributeError,RecursionError,OverflowError,sqlite3.Error,BadZipFile) as exc:
        result,code = dict(status='BLOCKED',authorized=False,message=str(exc)),2
    sys.stdout.buffer.write((json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False)+'\n').encode())
    return code


if __name__=='__main__':
    raise SystemExit(main())
