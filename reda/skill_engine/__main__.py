"""Local user controls for Reda's SKILL.md packages."""
import argparse
import json
from pathlib import Path
import sqlite3
import sys

from . import metrics, packages, runtime


def summary(pack):
    m = pack.meta
    return dict(digest=pack.digest,**{k:m[k] for k in (
        'name','title','description','version','license','manual','deps','stages','source','blocked')})


def command(args):
    packages.user_only()
    if args.op in ('scan','import'):
        items = packages.scan(args.root)
        if args.op=='import':
            by_name = {item.meta['name']:item for item in items}
            if args.names:
                missing = set(args.names)-by_name.keys()
                if missing:
                    raise ValueError('目录没有这些技能 '+'、'.join(sorted(missing)))
                items = [item for name,item in by_name.items() if name in args.names]
            packages.install(items,args.root.resolve())
        return dict(count=len(items),manual=sum(item.meta['manual'] for item in items),
                    blocked=sum(len(item.meta['blocked']) for item in items),
                    items=[summary(item) for item in items])
    if args.op=='list':
        return [dict(summary(pack),builtin=name in packages.builtin())
                for name,pack in packages.catalog().items()]
    if args.op=='activate':
        return packages.activate(args.digest)
    if args.op=='deactivate':
        return packages.deactivate(args.name)
    if args.op=='versions':
        return packages.versions(args.name)
    if args.op=='rollback':
        return packages.rollback(args.name)
    if args.op=='inspect':
        pool = packages.catalog()
        order = packages.chain(pool,args.name)
        data = packages.full(pool[args.name])
        if args.file not in data.text:
            raise ValueError('未收录该文本')
        return dict(summary(data),chain=order,files=sorted(data.text),text=data.text[args.file])
    if args.op=='calc':
        pack = packages.builtin().get(args.name)
        if (not pack or not args.file.startswith('scripts/') or not args.file.endswith('.calc')
                or args.file not in pack.text):
            raise ValueError('离线计算仅支持内置技能的数值脚本')
        params = sys.stdin.read(4097) if args.params=='-' else args.params
        if len(params)>4096:
            raise ValueError('参数过长')
        return dict(skill=args.name,digest=pack.digest,file=args.file,scope='仅公式计算',
                    **runtime.numeric(pack.text[args.file],params))
    if args.op=='feedback':
        metrics.feedback(args.project,args.actor,args.run,args.outcome,args.note)
        return dict(id=args.run,feedback=args.outcome)
    return metrics.report(args.project,args.actor)


def main():
    parser = argparse.ArgumentParser(description='Reda 本地技能包管理')
    subs = parser.add_subparsers(dest='op',required=True)
    subs.add_parser('list',help='列出内置与已激活技能')
    for op,help_text in [('scan','只读预览'),('import','保存快照，默认全部，不激活')]:
        sub = subs.add_parser(op,help=help_text)
        sub.add_argument('root',type=Path)
        if op=='import':
            sub.add_argument('names',nargs='*')
    subs.add_parser('activate',help='激活指定版本').add_argument('digest')
    for op in ('deactivate','rollback','versions','inspect','calc'):
        sub = subs.add_parser(op)
        sub.add_argument('name')
        if op=='inspect':
            sub.add_argument('--file',default='SKILL.md')
        if op=='calc':
            sub.add_argument('file')
            sub.add_argument('params',help='数值参数 JSON，传 - 从标准输入读取')
    for op in ('report','feedback'):
        sub = subs.add_parser(op)
        sub.add_argument('project',type=Path)
        sub.add_argument('--actor',default='project',help='主代理 project 或工序内部键')
        if op=='feedback':
            sub.add_argument('run')
            sub.add_argument('outcome',choices=('useful','needs_work','incorrect'))
            sub.add_argument('note')
    try:
        print(json.dumps(command(parser.parse_args()),ensure_ascii=False,indent=2))
    except (ValueError,OSError,sqlite3.Error) as exc:
        parser.error(str(exc))


if __name__=='__main__':
    main()
