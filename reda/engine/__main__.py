"""Reda engine command-line entry point."""
import argparse
import json

from reda.checks import drc, netlist as netlist_check


def main():
    parser = argparse.ArgumentParser(prog='reda.engine')
    parser.add_argument('--ping', action='store_true')
    commands = parser.add_subparsers(dest='command')
    from reda.engine import archify
    archify.arguments(commands)
    checks = commands.add_parser('check').add_subparsers(dest='checker', required=True)
    from reda.checks import engineering
    checks_by_name = {fn.__name__: key for key,fn in engineering.REGISTRY.items()}
    for name in checks_by_name:
        checks.add_parser(name).add_argument('--project',required=True)
    sheet = checks.add_parser('schematic', help='read-only LCEDA schematic page structure check')
    sheet.add_argument('--source', required=True, help='path to .esch2')
    sheet.add_argument('--page', help='expected SCH_PAGE UUID; mandatory for multi-page sources')
    netlist = checks.add_parser('P4-netlist')
    netlist.add_argument('--netlist', required=True)
    netlist.add_argument('--intent', required=True)
    manual = checks.add_parser('datasheet', help='extract local PDF evidence for review')
    manual.add_argument('--pdf',required=True)
    manual.add_argument('--query',default='')
    manual.add_argument('--page',type=int,action='append')
    manual.add_argument('--ocr',choices=['auto','off','tesseract','windows'],default='auto')
    manual.add_argument('--review',help='explicit verification of supply and pins')
    topology = checks.add_parser('topology', help='read-only ENET branch and connectivity analysis')
    topology.add_argument('--netlist', required=True)
    topology.add_argument('--query', default='', help='ref, pin, net or "U1.2 -> GND"')
    topology.add_argument('--profile', help='JSON with sourced rail ranges, component values and IC limits')
    topology.add_argument('--strict', action='store_true', help='exit by supply constraint status')
    pcb = checks.add_parser('P8-drc')
    pcb.add_argument('--report', required=True, help='saved pcb_Drc.checkDetailed() result')
    inspect = commands.add_parser('inspect')
    inspect.add_argument('--project', required=True)
    move = commands.add_parser('move-copy', help='move one PCB component in a new temporary copy')
    move.add_argument('--project', required=True)
    move.add_argument('--ref', required=True)
    for axis in ('--x', '--y'):
        move.add_argument(axis, type=float, required=True, help='absolute PCB coordinate in mil')
    from pathlib import Path
    from reda.pipeline import stages
    from reda.references.service import FIELDS
    refs = commands.add_parser('reference').add_subparsers(dest='operation',required=True)
    for name,fields in FIELDS.items():
        sub = refs.add_parser(name.removeprefix('reference_'))
        sub.add_argument('--project',type=Path,required=True)
        for field in fields.split():
            sub.add_argument('--'+field.rstrip('?'),required=not field.endswith('?'),default=argparse.SUPPRESS)
    operations = {'doctor':'doctor', 'evaluate':'evaluate', 'timeline':'timeline',
                  'project-index':'project_index', 'resume-checks':'resume_checks', 'import-board':'import_board'}
    for name in operations:
        command = commands.add_parser(name)
        command.add_argument('--project', type=Path, required=name!='evaluate')
        if name == 'timeline':
            command.add_argument('--stage', default='project')
        if name == 'project-index':
            command.add_argument('--query', default='')
            command.add_argument('--board-file', default='', help='索引返回的板文件相对路径')
        if name == 'import-board':
            command.add_argument('--source', required=True)
    for name in ('init', 'run', 'status', 'decision'):
        command = commands.add_parser(name)
        command.add_argument('--project', type=Path, required=True)
        if name == 'init':
            command.add_argument('--skip', nargs='*', choices=stages.IDS, default=[])
        if name in ('run', 'decision'):
            command.add_argument('stage')
        if name == 'decision':
            command.add_argument('kind', choices=['selection', 'waiver', 'revision'])
            command.add_argument('--owner', required=True)
            command.add_argument('--reason', required=True)
            command.add_argument('--rule')
    args = parser.parse_args()
    if args.ping and not args.command:
        print(json.dumps({'ok': True}))
        return 0
    if args.ping or not args.command:
        parser.error('choose either --ping or check')
    try:
        from reda.core import security
        if args.command=='archify':
            return archify.execute(args)
        if args.command=='reference':
            from reda.engine.operations import perform
            root = args.project.resolve()
            name = 'reference_'+args.operation
            params = {k:v for k,v in vars(args).items() if k in {s.rstrip('?') for s in FIELDS[name].split()}}
            with security.guard(root,'project',security.classify(name),name,params):
                result = perform(root,'project',name,params)
            print(json.dumps(result))
            return 0
        if args.command in operations:
            from reda.engine.operations import evaluate, perform
            root = (args.project or Path.cwd()).resolve()
            stage = getattr(args, 'stage', 'project')
            action = operations[args.command]
            arg = getattr(args, 'query', '') or getattr(args, 'source', '')
            if action == 'project_index':
                arg = dict(query=args.query, board_file=args.board_file)
            resource = action + ': ' + Path(arg).name if action == 'import_board' else action
            with security.guard(root, stage, security.classify(action), resource, [stage, arg]):
                result = perform(root, stage, action, arg) if args.project else evaluate()
            print(json.dumps(result))
            if result.get('blocked'):
                return 1 if result['results'][result['blocked']]['status'] == 'fail' else 2
            return int(result.get('ok') is False)
        if args.command!='move-copy':
            root = Path(getattr(args,'project',None) or Path.cwd()).resolve()
            if root.is_file():root=root.parent
            op={'init':'project','decision':'project','run':'check','status':'read','inspect':'read','check':'analysis'}[args.command]
            security.authorize(root,getattr(args,'stage','project'),op,args.command,vars(args) | {'project':str(root)})
        return execute(args, stages, engineering, checks_by_name)
    except (OSError,ValueError) as error:
        print(json.dumps({'status':'unverified','error':str(error)}));return 2


def execute(args, stages, engineering, checks_by_name):
    try:
        if args.command in ('init', 'status', 'decision', 'run'):
            if args.command == 'init':
                result = stages.init(args.project, args.skip)
            elif args.command == 'status':
                result = [stages.read_stage(args.project, stage) for stage in stages.catalog.ids(args.project)]
            elif args.command == 'decision':
                result = stages.decision(args.project, args.stage, args.kind, args.owner, args.reason, args.rule)
            else:
                result = stages.run(args.project, args.stage)
            print(json.dumps(result))
            return int(args.command == 'run' and result['status'] in ('blocked', 'failed'))
        if args.command == 'move-copy':
            from reda.ops.driver import move_copy
            print(json.dumps(move_copy(args.project, args.ref, args.x, args.y)))
            return 0
        if args.command == 'inspect':
            from reda.ops.parse_eprj3 import inspect_project
            print(json.dumps(inspect_project(args.project)))
            return 0
        if args.checker == 'datasheet':
            from reda.checks import datasheet
            report = datasheet.check(args.pdf,args.query,args.ocr,args.page,args.review)
        elif args.checker == 'topology':
            from reda.checks import topology
            report = topology.check(args.netlist, args.query, args.profile, args.strict)
        elif args.checker == 'schematic':
            from reda.checks import schematic
            report = schematic.check(args.source, args.page)
        elif args.checker in checks_by_name:
            report = engineering.check(args.project, checks_by_name[args.checker])
        elif args.checker == 'P8-drc':
            report = drc.check(args.report)
        else:
            report = netlist_check.check(args.netlist, args.intent)
    except (OSError, ValueError) as error:
        print(json.dumps({'check': getattr(args, 'checker', args.command), 'status': 'unverified', 'error': str(error)}))
        return 2
    print(json.dumps(report))
    return {'pass':0, 'fail':1, 'unverified':2}[report['status']]


if __name__ == '__main__':
    raise SystemExit(main())
