"""Version-bound desktop evidence, cross-project comparison and reuse planning."""
from pathlib import Path
from reda.core.database import session as db_session

from reda import hardware_ir
from reda.core import security
from reda.core.digest import fingerprint
from reda.core.jsonio import store
from reda.engine import recycle
from reda.hardware_ir import modules
from reda.ops.workspace import EngineeringSnapshot, SnapshotChanged


def citation(index, item):
    if (not isinstance(item,dict) or set(item)!={'file','snapshot','document','object','ref'}
            or not all(isinstance(v,str) and 0<len(v)<=1024 for v in item.values())):
        raise ValueError('器件引用无效')
    info,board,pages,links = index.drawing(item['file'])
    if item['snapshot']!=info['snapshot']:
        raise SnapshotChanged()
    docs = [(board.get('pcb_id'),board['parts'])]+[(page['page'],page['parts']) for page in pages]
    matches = [p for doc,parts in docs if doc==item['document'] for p in parts
               if p['object']==item['object'] and p['ref']==item['ref']]
    if len(matches)!=1:
        raise ValueError('器件不属于此图页')
    linked = item['document']==board.get('pcb_id') or any(
        row['status']=='matched' and row['ref']==item['ref'] and
        row['schematic']['object']==item['object'] and row['schematic']['page']==item['document']
        for row in links)
    part = matches[0]
    pins = [p for p in board['pads'] if p['ref']==item['ref']] if linked else []
    return dict(item,part={k:part[k] for k in ('mpn','value','package') if k in part},
                pins=pins[:64],pin_count=len(pins),linked=linked)


def _model(project, spec):
    if (not isinstance(spec,dict) or set(spec)!={'file','snapshot'}
            or not all(isinstance(v,str) and v for v in spec.values())):
        raise ValueError('必须绑定板文件和快照')
    index = EngineeringSnapshot(project)
    info,*_ = index.drawing(spec['file'])
    if info['snapshot']!=spec['snapshot']:
        raise SnapshotChanged()
    manifest = info['manifest']
    if not manifest or Path(manifest).parts[0] not in ('engineering','candidates'):
        raise ValueError('请先导入独立的文件夹式工程')
    ir = hardware_ir.read(project,manifest)
    if not ir['pcb'] or Path(manifest).parent/ir['pcb']!=Path(info['file']):
        raise ValueError('板文件与工程模型不匹配')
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


def _selection(ir, declaration, name):
    if not isinstance(declaration,dict) or set(declaration)-{'refs','ports','license','records'}:
        raise ValueError('模块声明无效')
    refs = declaration.get('refs')
    if not isinstance(refs,list) or len(refs)>500 or not all(isinstance(r,str) for r in refs):
        raise ValueError('请选择至多 500 个器件')
    return modules.extract(ir,name=name,**declaration)


def _reuse(project,actor,args,save):
    fields = {'target','source','project','left','right','connections','versions'}
    if set(args)!=(fields|{'id'} if save else fields):
        raise ValueError('复用计划字段无效')
    name = args['project']
    if not isinstance(name,str) or not name or Path(name).name!=name or name in ('.','..') or ':' in name:
        raise ValueError('参考项目名无效')
    source = project.parent/name
    if (source.resolve()!=source or not (source/'.pipeline/P0.json').is_file() or
            (source/'.pipeline').resolve()!=source/'.pipeline' or recycle.hidden(source)):
        raise ValueError('参考项目不可用')
    if project==source and args['source']==args['target']:
        raise ValueError('请选择另一块板或另一个版本')
    with security.guard(source,'project','analysis','reuse_source',args['source']):
        a,first = _model(project,args['target'])
        b,second = _model(source,args['source'])
        if args['versions']!=[a['snapshot'],b['snapshot']]:
            raise SnapshotChanged()
        target = _selection(a,args['left'],'target')
        reference = _selection(b,args['right'],'source')
        by_alias = {'target':(project,target),'source':(source,reference)}
        links = args['connections']
        if not isinstance(links,list) or len(links)>500 or not all(isinstance(pair,list)
                and all(isinstance(s,str) for s in pair) for pair in links):
            raise ValueError('接口连接无效')
        check = modules.evaluate({key:key for key in by_alias},links,by_alias.__getitem__)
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
            if args['id']!=report['id']:
                raise ValueError('计划已变化，请重新检查')
            folder = security.safe_path(project,'reuse')
            if folder!=project/'reuse':
                raise ValueError('无效计划目录')
            folder.mkdir(exist_ok=True)
            plan = folder/(report['id']+'.json')
            if plan.resolve()!=plan:
                raise ValueError('无效计划文件')
            security.checkpoint()
            if not plan.exists():
                store(plan,report)
            else:
                from reda.core.jsonio import load_json
                if load_json(plan)!=report:
                    raise ValueError('已有同名文件发生变化')
            return dict(file=plan.relative_to(project).as_posix(),status=check['status'],authorized=False)
        return report


def run(project,actor,action,args):
    if (not isinstance(args,dict) or (project/'.pipeline').resolve()!=project/'.pipeline'
            or not (project/'.pipeline/P0.json').is_file()):
        raise ValueError('请选择已初始化项目')
    with security.session(project,actor):
        if action in ('module_register','module_list','parts_review','synthesis_plan','synthesis_publish'):
            from reda.hardware_ir import service
            if action in ('module_register','parts_review'):
                board = args.get('board')
                ir,_ = _model(project,board)
                if args.get('version')!=ir['snapshot']:
                    raise SnapshotChanged()
                params = dict(source=ir['source'],snapshot=ir['snapshot'])
                if action=='parts_review':
                    return service.execute(project,'inspect_parts',params,actor=actor)
                _selection(ir,args['selection'],args['name'])
                return service.execute(project,'save_module',dict(params,name=args['name'],**args['selection']),actor=actor)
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
            if set(args)!=allowed:
                raise ValueError('PCB 操作参数无效')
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
        if action in ('reuse_plan','reuse_save'):
            return _reuse(project,actor,args,action=='reuse_save')
        raise ValueError('未知工作区操作')
