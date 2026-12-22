"""Local diagnostic entry point. JSON on stdout; never adopts the project."""
import argparse
import json
from pathlib import Path
import sys

from reda.core import security
from .service import analyze


def main(argv=None):
    parser=argparse.ArgumentParser(description='Reda 多源工程理解（只读，不写入项目）')
    parser.add_argument('files',type=Path,nargs='*')
    parser.add_argument('--manual',type=Path,help='本机数据手册 PDF')
    parser.add_argument('--query',default='',help='手册检索词')
    parser.add_argument('--checks',type=Path,help='同版手册人工核对表 JSON')
    parser.add_argument('--colqwen',type=Path,help='可选本机权重目录，不自动下载')
    parser.add_argument('--mode',default='schematic',choices=('schematic','pcb'))
    parser.add_argument('--region',nargs=4,type=int,metavar=('X0','Y0','X1','Y1'))
    parser.add_argument('--ocr',action='store_true',help='启用栅格本地文字候选')
    parser.add_argument('--sina',type=Path,help='显式提供与图像摘要绑定的离线 SINA 候选 JSON')
    parser.add_argument('--budget',type=int,default=6,help='后续实验建议的成本上限')
    parser.add_argument('--summary',action='store_true')
    args=vars(parser.parse_args(argv))
    paths=args.pop('files')
    brief=args.pop('summary')
    weights=args.pop('colqwen')
    try:
        root=Path.cwd()
        payload={**args,'files':paths,'weights':weights}
        with security.session(root,'project'),security.guard(root,'project','analysis','understand',
                                                              json.loads(json.dumps(payload,default=str))):
            if weights:
                from .manual import colqwen
                args['visual']=colqwen(weights)
            report=analyze(paths,**args)
        if brief:
            report={k:report[k] for k in ('status','authorized','release','sources','snapshot','stats','issues')}
        print(json.dumps(report,allow_nan=False))
        return 0  # diagnostic completion, not a release status
    except (OSError,ValueError,ImportError,RuntimeError,RecursionError) as exc:
        print(json.dumps(dict(status='UNVERIFIED',authorized=False,error=str(exc))))
        return 2


if __name__=='__main__':
    sys.exit(main())
