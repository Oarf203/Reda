"""Local user controls for Reda's SKILL.md packages."""
import argparse
import json
import sqlite3
import sys
from pathlib import Path

from reda.core.arguments import reject_if, require
from . import metrics, packages, runtime


def summary(pack):
    m = pack.meta
    return dict(digest=pack.digest,**{k:m.get(k) for k in (
        'name','title','description','version','license','manual','deps','stages','source','blocked')})


def command(args):
    packages.user_only()
    if args.op in ('scan','import'):
        report = (packages.import_directory(args.root,args.names or None) if args.op=='import'
                  else packages.scan_report(args.root))
        items = report['items']
        return dict(count=len(items),manual=sum(item.meta['manual'] for item in items),
                    blocked=sum(len(item.meta['blocked']) for item in items),
                    items=[summary(item) for item in items],errors=report['errors'])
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
        return packages.rollback(args.name,getattr(args,'digest',None))
    if args.op=='uninstall':
        return packages.uninstall(args.name,args.digest)
    if args.op=='diff':
        return packages.diff(args.name,args.old,args.new)
    if args.op=='test':
        return packages.test_version(args.name,args.digest)
    if args.op=='updates':
        return packages.updates(args.root)
    if args.op=='audit':
        return packages.recent_audit(args.limit)
    if args.op=='inspect':
        if args.digest:
            data = packages.by_digest(args.digest)
            order = [data.meta['name']]
        else:
            pool = packages.catalog()
            require(args.name in pool, '未找到该技能')
            order = packages.chain(pool,args.name)
            data = packages.full(pool[args.name])
        require(args.file in data.text, '未收录该文本')
        return dict(summary(data),chain=order,files=sorted(data.text),text=data.text[args.file],
                    risk=packages.review(data))
    if args.op=='calc':
        pack = packages.catalog().get(args.name)
        require(pack and args.file.startswith('scripts/') and args.file.endswith('.calc'), '离线计算仅支持已启用技能的数值脚本')
        pack = packages.full(pack)
        require(args.file in pack.text, '未收录该数值脚本')
        params = sys.stdin.read(4097) if args.params=='-' else args.params
        reject_if(len(params)>4096, '参数过长')
        return dict(skill=args.name,digest=pack.digest,file=args.file,scope='仅公式计算',
                    **runtime.numeric(pack.text[args.file],params))
    if args.op=='feedback':
        metrics.feedback(args.project,args.actor,args.run,args.outcome,args.note)
        return dict(id=args.run,feedback=args.outcome)
    if args.op=='summary':
        return metrics.summary(getattr(args,'project',None),getattr(args,'actor',None))
    if args.op=='export':
        rows = metrics.export_rows(getattr(args,'project',None),getattr(args,'actor',None))
        if getattr(args,'csv',False):
            text = metrics.csv_text(rows)
            if getattr(args,'out',None):
                Path(args.out).write_text(text,encoding='utf8',newline='')
                return dict(rows=len(rows),out=args.out)
            return dict(rows=len(rows),csv=text)
        return dict(rows=len(rows),items=rows)
    if args.op=='prune':
        return metrics.prune(getattr(args,'days',90),getattr(args,'keep',5000))
    return metrics.report(args.project,args.actor)


def main():
    parser = argparse.ArgumentParser(description='Reda 本地技能包管理')
    subs = parser.add_subparsers(dest='op',required=True)
    subs.add_parser('list',help='列出内置与已激活技能')
    for op,help_text in [('scan','只读预览，逐项报告问题'),('import','保存快照，默认全部，不激活')]:
        sub = subs.add_parser(op,help=help_text)
        sub.add_argument('root',type=Path)
        if op=='import':
            sub.add_argument('names',nargs='*')
    for op,title,fields in (
        ('activate','激活指定版本','digest'),
        ('deactivate',None,'name'),
        ('versions',None,'name'),
        ('rollback','回退到上一激活版本或指定版本','name --digest'),
        ('uninstall','卸载未激活且未被依赖的版本','name digest'),
        ('diff','比较同一技能的两个版本','name old new'),
        ('test','运行 tests/cases.json 自测','name --digest')):
        sub = subs.add_parser(op,**({'help':title} if title else {}))
        for field in fields.split():
            sub.add_argument(field)
    subs.add_parser('updates',help='检查目录中的更新').add_argument('root',type=Path)
    audit = subs.add_parser('audit',help='查看全局管理变更记录')
    audit.add_argument('--limit',type=int,default=100)
    inspect = subs.add_parser('inspect')
    inspect.add_argument('name')
    inspect.add_argument('--file',default='SKILL.md')
    inspect.add_argument('--digest')
    calc = subs.add_parser('calc')
    calc.add_argument('name')
    calc.add_argument('file')
    calc.add_argument('params',help='数值参数 JSON，传 - 从标准输入读取')
    for op in ('report','feedback'):
        sub = subs.add_parser(op)
        sub.add_argument('project',type=Path)
        sub.add_argument('--actor',default='project',help='主代理 project 或工序内部键')
        if op=='feedback':
            sub.add_argument('run')
            sub.add_argument('outcome',choices=('useful','needs_work','incorrect'))
            sub.add_argument('note')
    for op,title in [('summary','跨项目汇总调用与反馈'),('export','导出调用记录')]:
        sub = subs.add_parser(op,help=title)
        sub.add_argument('project',type=Path,nargs='?')
        sub.add_argument('--actor')
        if op=='export':
            sub.add_argument('--csv',action='store_true')
            sub.add_argument('--out')
    prune = subs.add_parser('prune',help='清理过旧或超量的调用记录')
    prune.add_argument('--days',type=int,default=90)
    prune.add_argument('--keep',type=int,default=5000)
    try:
        print(json.dumps(command(parser.parse_args()),ensure_ascii=False,indent=2))
    except (ValueError,OSError,sqlite3.Error) as exc:
        parser.error(str(exc))


if __name__=='__main__':
    main()
