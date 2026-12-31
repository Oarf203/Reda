"""Run with python -B -m scripts.acceptance.rvp02. Writes only JSON to stdout."""
import argparse
import json
from pathlib import Path
import sys

if __package__ in (None, ''):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from reda.acceptance import rvp02


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument('--fixture', choices=['A', 'B'], help='emit the synthetic input')
    group.add_argument('--revision', choices=['A', 'B'], help='review a single revision')
    group.add_argument('--case', choices=['E01', *rvp02.EXPERIMENTS], help='E01 pair or supplementary fault')
    parser.add_argument('--pretty', action='store_true')
    args = parser.parse_args(argv)
    if args.fixture:
        result = rvp02.build_fixture(args.fixture)
    elif args.revision:
        result = rvp02.evaluate(rvp02.build_fixture(args.revision))
    elif args.case == 'E01':
        result = rvp02.run_e01()
    elif args.case:
        result = rvp02.evaluate(rvp02.inject(args.case))
    else:
        result = rvp02.run()
    print(json.dumps(result, sort_keys=True, allow_nan=False, indent=2 if args.pretty else None))
    return 1 if result.get('regression_ok') is False else 0


if __name__ == '__main__':
    raise SystemExit(main())
