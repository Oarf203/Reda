"""python -B -m reda.hardware_ir inspect_hardware --project ... --source ..."""
import argparse
import json
from pathlib import Path
import sys

from reda.core.jsonio import _unique_object,load_json
from .service import execute,TOOLS


def main():
    cli = argparse.ArgumentParser(description='Reda G-01–G-13 硬件工程工具')
    cli.add_argument('operation',choices=TOOLS)
    cli.add_argument('--project',type=Path,required=True)
    cli.add_argument('--source',help='项目内工程清单或网表的相对路径')
    group = cli.add_mutually_exclusive_group()
    group.add_argument('--params',type=Path,help='参数 JSON 文件')
    group.add_argument('--json',default='{}',help='参数 JSON 对象')
    args = cli.parse_args()
    try:
        params = load_json(args.params) if args.params else json.loads(args.json,object_pairs_hook=_unique_object)
        if not isinstance(params,dict):
            raise ValueError('参数必须是 JSON 对象')
        if args.source:
            if 'source' in params:
                raise ValueError('工程路径重复')
            params['source'] = args.source
        result = execute(args.project,args.operation,params)
        print(json.dumps(result,allow_nan=False))
        status = result.get('status') if isinstance(result,dict) else None
        return 1 if status=='FAIL' else 2 if status in ('UNVERIFIED','BLOCKED') else 0
    except (OSError,ValueError,RecursionError) as exc:
        print(json.dumps(dict(status='BLOCKED',error=str(exc))))
        return 2


if __name__=='__main__':
    sys.exit(main())
