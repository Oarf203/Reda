import argparse
import json
import sqlite3
import sys
from zipfile import BadZipFile
from . import capture,find,inspect


def main(argv=None):
    cli = argparse.ArgumentParser(description='H-08 本项目经验，仅作复核提示，不签认、不跨项目共享。')
    cli.add_argument('--project',required=True)
    cli.add_argument('--check-format',action='store_true',help='允许重跑原交付使用的嘉立创格式检查')
    commands = cli.add_subparsers(dest='cmd',required=True)
    for op in ('inspect','capture'):
        parser = commands.add_parser(op,help='只读预览' if op=='inspect' else '登记来源供本项目复用')
        parser.add_argument('folder',help='H-07 交付目录')
        parser.add_argument('--prior',help='仅用于网表漏同步修复前后的交付对照')
    search = commands.add_parser('find',help='重验最近 20 个来源并按工序及关键词检索')
    search.add_argument('--query',default='')
    search.add_argument('--stage',help='永久工序键，如 P4')
    options = vars(cli.parse_args(argv))
    command = options.pop('cmd')
    try:
        result = {'inspect':inspect,'capture':capture,'find':find}[command](**options)
        code = 0
    except (ValueError,OSError,KeyError,TypeError,IndexError,AttributeError,RecursionError,OverflowError,sqlite3.Error,BadZipFile) as exc:
        result,code = dict(status='BLOCKED',message=str(exc),authorized=False),2
    sys.stdout.buffer.write((json.dumps(result,ensure_ascii=False,allow_nan=False,indent=2)+'\n').encode())
    return code


if __name__=='__main__':
    raise SystemExit(main())
