"""Version-bound desktop evidence, cross-project comparison and reuse planning."""
from pathlib import Path
import re
from reda.core.arguments import reject_if
from reda.core.database import session as db_session

from reda import hardware_ir
from reda.core import security
from reda.core.contracts.operations import REUSE_ACTIONS
from reda.core.digest import fingerprint
from reda.core.jsonio import json_snapshot, load_json, store
from reda.core.locks import writer
from reda.hardware_ir import modules, synthesis
from reda.ops import module_library, module_references
from reda.ops.workspace import EngineeringSnapshot, SnapshotChanged


def citation(index, item):
    reject_if(not isinstance(item,dict) or set(item)!={'file','snapshot','document','object','ref'}
              or not all(isinstance(v,str) and 0<len(v)<=1024 for v in item.values()), '器件引用无效')
    info,board,pages,links = index.drawing(item['file'])
    if item['snapshot']!=info['snapshot']:
        raise SnapshotChanged()
    docs = [(board.get('pcb_id'),board['parts'])]+[(page['page'],page['parts']) for page in pages]
    matches = [p for doc,parts in docs if doc==item['document'] for p in parts
               if p['object']==item['object'] and p['ref']==item['ref']]
    reject_if(len(matches)!=1, '器件不属于此图页')
    linked = item['document']==board.get('pcb_id') or any(
        row['status']=='matched' and row['ref']==item['ref'] and
        row['schematic']['object']==item['object'] and row['schematic']['page']==item['document']
        for row in links)
    part = matches[0]
    pins = [p for p in board['pads'] if p['ref']==item['ref']] if linked else []
    return dict(item,part={k:part[k] for k in ('mpn','value','package') if k in part},
                pins=pins[:64],pin_count=len(pins),linked=linked)


def _model(project, spec):
    reject_if(not isinstance(spec,dict) or set(spec)!={'file','snapshot'}
              or not all(isinstance(v,str) and v for v in spec.values()), '必须绑定板文件和快照')
    index = EngineeringSnapshot(project)
    info,*_ = index.drawing(spec['file'])
    if info['snapshot']!=spec['snapshot']:
        raise SnapshotChanged()
    manifest = info['manifest']
    reject_if(not manifest or Path(manifest).parts[0] not in ('engineering','candidates'), '请先导入独立的文件夹式工程')
    ir = hardware_ir.read(project,manifest)
    reject_if(not ir['pcb'] or Path(manifest).parent/ir['pcb']!=Path(info['file']), '板文件与工程模型不匹配')
    index.validate()
    return ir,index


def _status(project):
    from reda.engine.operations import timeline
    from reda.model.jobs import manage
    path = project/'.pipeline'/'conversations.sqlite3'
    jobs,agents = [],{}
    if path.is_file() and path.resolve()==path:
        with db_session(path, readonly=True) as db:
            tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if 'agents' in tables:
                from reda.model.profiles import binding_names, settings
                names = binding_names(settings())
                agents = {scope:names.get(ref, '') for scope,ref in db.execute('SELECT scope,profile FROM agents')}
        if 'jobs' in tables:
            jobs = [{k:j.get(k) for k in ('id','state','target','provider','task','updated')}
                    for j in manage(project,'jobs')]
    data = timeline(project)
    return dict(jobs=jobs,agents=agents,totals=data['totals'])


def _selection(project, ir, declaration, name):
    reject_if(not isinstance(declaration,dict) or set(declaration)-{'refs','ports','license','records'}, '模块声明无效')
    refs = declaration.get('refs')
    if not isinstance(refs,list) or len(refs)>500 or not all(isinstance(r,str) for r in refs):
        raise ValueError('请选择至多 500 个器件')
    if 'records' in declaration:
        declaration = dict(declaration,records=modules.report_records(project,declaration['records']))
    return modules.extract(ir,name=name,**declaration)


def _reuse(project,actor,args,save,*,prepare=False):
    fields = {'target','source','project','left','right','connections','versions'}
    reject_if(set(args)!=(fields|{'id'} if save else fields), '复用计划字段无效')
    name = args['project']
    source = module_library.sibling(project,name)
    reject_if(project==source and args['source']==args['target'], '请选择另一块板或另一个版本')
    with security.guard(source,'project','read','reuse_read',args['source']), \
         security.guard(source,'project','analysis','reuse_source',args['source']):
        a,first = _model(project,args['target'])
        b,second = _model(source,args['source'])
        if args['versions']!=[a['snapshot'],b['snapshot']]:
            raise SnapshotChanged()
        target = _selection(project,a,args['left'],'target')
        reference = _selection(source,b,args['right'],'source')
        by_alias = {'target':(project,target),'source':(source,reference)}
        links = args['connections']
        reject_if(not isinstance(links,list) or len(links)>500 or not all(isinstance(pair,list)
                  and all(isinstance(s,str) for s in pair) for pair in links), '接口连接无效')
        check = modules.evaluate({key:key for key in by_alias},links,by_alias.__getitem__)
        # Preserve the v1 saved-plan format. Search diagnostics belong to the matching result.
        check.pop('gaps',None)
        check.pop('inputs_ready',None)
        if 'design' in check:
            check['design']['instances'] = {alias:m['id'] for alias,(_,m) in by_alias.items()}
        report = dict(schema='reda.reuse.v1',project=project.name,actor=actor,
                      inputs={k:args[k] for k in fields},target=target,source=reference,
                      check=check,authorized=False,
                      tasks=['复核许可、外部端口与来源证据','在候选副本分配位号和网络','回读网表并执行电气及布局验证'],
                      rollback='停用候选并保留原项目两个快照')
        report['id'] = fingerprint(report)
        first.validate()
        second.validate()
        if any(hardware_ir.inventory(root/Path(model['source']).parent)!=model['files']
               for root,model in ((project,a),(source,b))):
            raise SnapshotChanged()
        if save:
            reject_if(args['id']!=report['id'], '计划已变化，请重新检查')
            folder = security.safe_path(project,'reuse')
            reject_if(folder!=project/'reuse', '无效计划目录')
            folder.mkdir(exist_ok=True)
            plan = folder/(report['id']+'.json')
            reject_if(plan.resolve()!=plan, '无效计划文件')
            security.checkpoint()
            if not plan.exists():
                store(plan,report)
            else:
                reject_if(load_json(plan)!=report, '已有同名文件发生变化')
            return dict(file=plan.relative_to(project).as_posix(),status=check['status'],authorized=False)
        if prepare:
            return report, dict(target=a, source=b)
        return report


def _saved(project, actor, key):
    reject_if(not isinstance(key,str) or not re.fullmatch('[0-9a-f]{64}',key), '复用计划编号无效')
    path = hardware_ir.checked(project,'reuse/'+key+'.json')
    reject_if(path.stat().st_size>16*1024**2, '复用计划超出 16 MiB')
    report,digest = json_snapshot(path)
    reject_if(not isinstance(report,dict) or report.get('schema')!='reda.reuse.v1'
              or report.get('project')!=project.name or report.get('actor')!=actor
              or report.get('id')!=key or fingerprint({k:v for k,v in report.items() if k!='id'})!=key
              or not isinstance(report.get('inputs'),dict), '复用计划已变化或不属于当前工序')
    return report,digest


def _plans(project,actor):
    folder = security.safe_path(project,'reuse')
    reject_if(folder!=project/'reuse', '无效计划目录')
    rows = []
    for path in sorted(folder.glob('*.json')):
        security.checkpoint()
        try:
            report,_ = _saved(project,actor,path.stem)
            rows.append(dict(id=path.stem,project=report['inputs']['project'],status=report['check']['status'],
                             versions=report['inputs']['versions'],file='reuse/'+path.name))
        except (ValueError,OSError,KeyError,TypeError,RecursionError):
            continue
        if len(rows)>=100:
            break
    return rows


def _replay(project,actor,key):
    saved,digest = _saved(project,actor,key)
    report,models = _reuse(project,actor,saved['inputs'],False,prepare=True)
    reject_if(report['id']!=key, '来源、声明或验证报告已变化，请重新对比')
    return synthesis.from_reuse(project,report,models,digest)


def _register(project,board,version,selection,name):
    from reda.hardware_ir import service
    ir,_ = _model(project,board)
    if version!=ir['snapshot']:
        raise SnapshotChanged()
    item = _selection(project,ir,selection,name)
    return service.save_module(project,source=ir['source'],snapshot=version,name=name,
                               **dict(selection,records=item['records']))


def run(project,actor,action,args):
    reject_if(not isinstance(args,dict) or (project/'.pipeline').resolve()!=project/'.pipeline'
              or not (project/'.pipeline/P0.json').is_file(), '请选择已初始化项目')
    if action in REUSE_ACTIONS:
        security.deny_if(security.ACTIVE.get() is not None,'模块写入与跨项目复用仅限桌面用户')
    with security.session(project,actor):
        # The desktop guard already consumed the user's decision. Keep the session for
        # cancellation without treating that same click as a second, model-initiated edit.
        handler = module_library.HANDLERS.get(action) or module_references.HANDLERS.get(action)
        if action=='module_register':
            handler = _register
        elif action=='synthesis_publish':
            handler = synthesis.publish
        if handler:
            try:
                return handler(project,**args)
            except (TypeError,KeyError,AttributeError,IndexError,OverflowError) as exc:
                raise ValueError('模块参数或记录不完整') from exc
        if action in ('module_list','parts_review','synthesis_plan'):
            from reda.hardware_ir import service
            if action=='parts_review':
                board = args.get('board')
                ir,_ = _model(project,board)
                if args.get('version')!=ir['snapshot']:
                    raise SnapshotChanged()
                params = dict(source=ir['source'],snapshot=ir['snapshot'])
                return service.execute(project,'inspect_parts',params,actor=actor)
            name = 'search_modules' if action=='module_list' else action
            return service.execute(project,name,args,actor=actor)
        if action in ('engineering_check','engineering_native','schematic_plan','schematic_apply'):
            from reda.hardware_ir import service
            fields={'groups'} if action.startswith('schematic') else {'options','simulation'}
            if action=='schematic_apply':fields.add('plan_id')
            if set(args)!=fields|{'board'}:raise ValueError('工程验证参数不符')
            ir,_=_model(project,args['board'])
            return service.execute(project,action,dict(source=ir['source'],snapshot=ir['snapshot'],
                                   **{k:args[k] for k in fields}),actor=actor)
        if action=='pcb_drc' and set(args)=={'board'}:
            from reda.pcb.native import check
            ir,_=_model(project,args['board'])
            return check(project,ir['source'],ir['snapshot'])
        if action in ('pcb_plan','pcb_apply','pcb_compare','pcb_export','pcb_ibom','pcb_dfm'):
            from reda.pcb import run as pcb_run
            allowed={'board','options'} | {'pcb_compare':{'other'},'pcb_apply':{'plan_id'}}.get(action,set())
            reject_if(set(args)!=allowed, 'PCB 操作参数无效')
            def resolve(spec):
                ir,_ = _model(project,spec)
                return dict(source=ir['source'],snapshot=ir['snapshot'])
            params=resolve(args['board'])
            if action=='pcb_compare':
                params['other']=resolve(args['other'])
            if action=='pcb_apply':
                params['plan_id']=args['plan_id']
            return pcb_run(action,project,options=args['options'],**params)
        if action=='workbench_status' and not args:
            return _status(project)
        if action=='design_model':
            ir,_ = _model(project,args)
            return {k:ir[k] for k in ('snapshot','bom','rails','nets','constraints','baseline','branches','components')}
        if action=='reuse_plan':
            return _reuse(project,actor,args,False)
        if action=='reuse_save':
            with writer(project):
                return _reuse(project,actor,args,True)
        if action=='reuse_list' and not args:
            return _plans(project,actor)
        if action=='reuse_preview' and set(args)=={'id'}:
            return _replay(project,actor,args['id'])[0]
        if action=='reuse_apply' and set(args)=={'id','plan_id'}:
            return synthesis.publish_checked(project,args['plan_id'],lambda: _replay(project,actor,args['id']))
        raise ValueError('未知工作区操作')
