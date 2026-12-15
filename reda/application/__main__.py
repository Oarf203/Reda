import argparse
import json
from pathlib import Path

from reda.application import run
from reda.core.jsonio import unique_object


def main():
    cli = argparse.ArgumentParser(description='Reda 本地工程工作流')
    cli.add_argument('--project',type=Path,required=True)
    cli.add_argument('operation')
    cli.add_argument('--json',default='{}')
    args = cli.parse_args()
    try:
        params = json.loads(args.json,object_pairs_hook=unique_object)
        print(json.dumps(run(args.project,args.operation,params),ensure_ascii=False,allow_nan=False))
    except (ValueError,OSError) as exc:
        print(json.dumps(dict(status='BLOCKED',reason=str(exc),authorized=False),ensure_ascii=False))
        return 2
    return 0


if __name__=='__main__':
    raise SystemExit(main())
