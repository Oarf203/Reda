"""Independent analysis, bounded variants and preview-bound candidate publication."""
from pathlib import Path

from reda import hardware_ir
from reda.core.contracts import reasons_for
from reda.core import security
from reda.core.digest import fingerprint, sha
from reda.core.locks import writer
from reda.core.jsonio import store,load_json,parse_json
from reda.hardware_ir import edit
from reda.core.arguments import require
from . import mechanical
from .audit import audit
from .geometry import extract, rectangle
from .strategy_trials import optimize,rank,summary
from .rules import stackup,hints,validate


def load(project,source,snapshot,options):
    require(isinstance(source,str) and Path(source).parts and Path(source).parts[0] in ('engineering','candidates')
            and source.lower().endswith('.eprj3'),'只允许已导入工程与候选工程')
    model=hardware_ir.read(project,source)
    require(model['pcb'] and model['snapshot']==snapshot,'工程快照已变化，请重新读取')
    folder=(project/source).parent
    board,rules,targets=read_board(folder,model,options)
    return model,board,rules,targets


def read_board(folder,model,options):
    require(isinstance(options,dict),'需要 PCB 选项字典')
    options=dict(options)
    spec=options.pop('coordinate_profile',None)
    spacing=options.pop('spacing_profile',None)
    rules=validate(options,model)
    board=extract(folder/model['pcb'],model,coordinate_profile=spec,spacing_profile=spacing)
    if 'clearance' in options:
        rules['_explicit_clearance']=True
    if 'clearance' not in options and 'clearance' in board.rules:
        rules['clearance']=board.rules['clearance']
        rules['trace_gap']=board.rules['trace_gap']
    require(hardware_ir.inventory(folder)==model['files'],'几何读取期间工程已变化')
    require(set(rules['signal_layers'])<=set(board.routable),'未启用、锁定或非信号层')
    rules['signal_layers']=rules['signal_layers'] or [k for k in board.routable if k in (1,2)]
    require(all(int(k) in board.layers for k in rules['planes']),'参考区域对应未知走线层')
    board.keepouts.extend(rectangle(area) for area in rules['keepouts'])
    board.keepouts.extend(rectangle(row['area']) for row in rules['electrical'] if row['kind']=='isolation')
    targets=mechanical.accept(board,rules,model['snapshot'])
    return board,rules,targets


def preview(board):
    from .ibom import physical
    return dict(unit='mil',outline=list(board.outline.exterior.coords) if board.outline is not None else [],
                physical=physical(board),
                fill_evidence=board.fill_evidence,coordinate_profile=board.coordinate_profile,
                parts=board.parts,locked=sorted(board.locked),pours=board.pours,rules=board.rules,
                cutouts=[list(ring.coords) for ring in board.outline.interiors] if board.outline is not None else [],
                keepouts=[list(zone.bounds) for zone in board.keepouts],
                pads=[dict(ref=p.ref,pin=p.pin,net=p.net,center=p.center,anchor=p.anchor,pad_id=p.pad_id,bounds=list(p.shape.bounds),
                           layers=p.layers) for p in board.pads()],
                traces=[dict(net=c.net,layer=c.layers[0],points=c.path,width=c.width)
                        for c in board.copper if c.kind=='trace'],
                vias=[dict(net=c.net,center=c.center,diameter=c.width)
                      for c in board.copper if c.kind=='via'])


def compete(board,r,targets,baseline):
    """Compare independent clones. Equal search allowances, one shared total cap."""
    allowance=r['budget']//len(r['engines'])
    runs={}
    for engine in r['engines']:
        security.checkpoint()
        runs[engine]=optimize(board,dict(r,engine=engine,budget=allowance),targets,baseline)
    eligible=[k for k,v in runs.items() if v['selected']]
    winner=min(eligible,key=lambda k:rank(runs[k]['result'])) if eligible else None
    chosen=runs[winner or r['engines'][0]]
    return dict(selected=chosen['selected'],steps=chosen['steps'],result=chosen['result'],
                selected_engine=winner,spent=sum(v['spent'] for v in runs.values()),
                versions=[row for v in runs.values() for row in v['versions']],
                engines={k:dict(selected=v['selected'],budget=allowance,spent=v['spent'],
                                candidate=fingerprint(v['steps']) if v['selected'] else None,
                                quality=summary(v['result']) if v['selected'] else None,
                                native_drc='UNVERIFIED') for k,v in runs.items()})


def _planning_options(options):
    # Keep scheduling out of geometric rules, but include the original options
    # in the preview digest. Applying a candidate always reruns the same plan.
    if not isinstance(options,dict) or 'adaptive' not in options:
        return options,None
    from reda.caba.adaptive import parse
    rules=dict(options)
    schedule=parse(rules.pop('adaptive'),'strategy')
    require(isinstance(rules.setdefault('strategy',{}),dict),'按需试布需要 strategy 规则')
    return rules,schedule


def review(project,source,snapshot,options):
    rules,schedule=_planning_options(options)
    ir,board,r,targets=load(project,source,snapshot,rules)
    initial=audit(board,r)
    blockers=sorted(board.unknown)+list(ir['baseline']['failures'])
    blockers.extend(reasons_for(
        (not r['signal_layers'], '没有可用信号层'),
        (len(board.parts)>500 or len(board.pads())>2500 or len(r['movable'])>64, '超过单轮布局布线容量'),
        (any(c.kind=='pad' and len(c.layers)>1 and (c.ref in r['movable'] or c.ref in targets) for c in board.copper), '通孔器件需固定'),
    ))
    report=dict(schema='reda.pcb.plan.v1',source=source,pcb=ir['pcb'],snapshot=snapshot,unit='mil',
                baseline=initial,ir_baseline=ir['baseline'],geometry=preview(board),
                signal_layers=r['signal_layers'],pairs=hints(ir['nets']),stackup=stackup(board,r),blockers=blockers,
                native_drc='UNVERIFIED',authorized=False)
    if r['strategy'] is not None:
        from .strategy import plan
        if 'solver' in r:
            r['_aa_parts']=ir['components']
        report.update(plan(board,r,targets,initial,blockers,adaptive=schedule))
        if 'solver' in report:
            report['solver']['snapshot']=snapshot
        if schedule is not None:
            from reda.caba.adaptive import receipt
            receipt(report,schedule)
        report['strategy']['baseline_snapshot']=snapshot
    elif blockers:
        report.update(selected=0,steps=[],versions=[],result=initial,spent=0,selected_engine=None,engines={})
    else:
        report.update(compete(board,r,targets,initial))
    report['status']='BLOCKED' if blockers else report['result']['status']
    if r['strategy'] is not None and not blockers:
        status=report['strategy']['status']
        if status!='UNVERIFIED' or report['status']=='PASS':report['status']=status
    report['id']=fingerprint([source,snapshot,options,report['selected_engine'],report['steps'],report['result'],blockers])
    report['files']=ir['files']
    return report


def save_exchange(project,ir,board,r):
    data=mechanical.payload(board,r,ir['snapshot'])
    key=fingerprint(data)
    folder=security.safe_path(project,'mechanical')
    require(folder==project/'mechanical','机械目录含链接')
    with writer(project):
        folder.mkdir(exist_ok=True)
        path=folder/(key+'.json')
        require(path.resolve()==path,'机械文件含链接')
        security.checkpoint()
        if not path.exists():
            store(path,data)
        require(load_json(path)==data,'机械文件被更改')
    return dict(status='UNVERIFIED',file=path.relative_to(project).as_posix(),snapshot=ir['snapshot'],
                note=data['note'],authorized=False)


def saved_drc(project,name,model,inputs):
    """Only match complete saved reports to the exact board revision being compared."""
    import re
    from reda.checks.drc import inspect_report
    require(isinstance(name,str) and re.fullmatch(r'pcb-reports/[0-9a-f]{64}\.json',name),
            '需要指定项目内原生 DRC 回执')
    path=hardware_ir.checked(project,name)
    require(path.stat().st_size<=16*1024**2,'DRC 报告过大')
    raw=path.read_bytes()
    data=parse_json(raw.decode('utf-8-sig'))
    require(isinstance(data,dict) and name=='pcb-reports/'+fingerprint(data)+'.json'
            and data.get('snapshot')==model['snapshot'] and data.get('pcb_sha256')==model['files'][model['pcb']]
            and model['pcb_id'] and data.get('document')==model['pcb_id'],'DRC 回执与工程或板版本不符')
    result=inspect_report(data)
    inputs[name]=sha(raw)
    return dict(file=name,status=result['status'].upper(),count=result['totalCount'])


def run(action,project,source,snapshot,options=None,plan_id=None,other=None,drc_reports=None):
    options={} if options is None else options
    if action in ('pcb_ibom','pcb_dfm'):
        from . import dfm,ibom
        require(isinstance(options,dict),'需要 PCB 选项字典')
        options=dict(options)
        common={k:options.pop(k) for k in ('coordinate_profile','spacing_profile') if k in options}
        ir,board,_,_=load(project,source,snapshot,common)
        if action=='pcb_ibom':
            return ibom.build(board,ir,source,snapshot)
        report=dfm.check((project/source).parent/ir['pcb'],ir,board,options)
        return dict(report,source=source,pcb=ir['pcb'],snapshot=snapshot)
    if action in ('pcb_plan','pcb_apply'):
        if isinstance(options,dict) and 'autoboard' in options:
            from .autoboard.publish import run as build
            return build(action,project,source,snapshot,options,plan_id)
        report=review(project,source,snapshot,options)
        if action=='pcb_plan':
            return report
        require(plan_id==report['id'] and report['selected'] and report['steps'],'计划过期或没有可写入的合格候选')
        security.checkpoint()
        if 'solver' in report:
            from .assurance import verify
            _,original,original_rules,_=load(project,source,snapshot,_planning_options(options)[0])
        def verify_candidate(folder,model):
            follow=dict(_planning_options(options)[0])
            if follow.get('mechanical'):
                follow['mechanical']=dict(follow['mechanical'],snapshot=model['snapshot'],moves={})
            after,r,_=read_board(folder,model,follow)
            require(audit(after,r)==report['result'],'候选回读结果不同，已阻止发布')
            if 'solver' in report:
                proof=verify(original,after,original_rules,report['steps'])
                require(proof['status']!='FAIL' and proof['audit']==report['result'],
                        '候选回读与保护对象不符，已阻止发布')
        receipt=edit._apply(project,source,snapshot,report['steps'],tuple(report['signal_layers']),
                            verify_candidate)
        board_file=(Path(receipt['source']).parent/report['pcb']).as_posix()
        return dict(receipt,board_file=board_file,plan=plan_id,engine=report['selected_engine'],
                    quality=report['result'],native_drc='UNVERIFIED',spent=report['spent'],
                    status=report['result']['status'],write_status=receipt['status'],authorized=False)
    ir,board,r,_=load(project,source,snapshot,options)
    if action=='pcb_export':
        return save_exchange(project,ir,board,r)
    require(action=='pcb_compare' and isinstance(other,dict) and set(other)=={'source','snapshot'}
            and not r['mechanical'],'比较需要两个快照和统一规则')
    other_ir,other_board,other_rules,_=load(project,other['source'],other['snapshot'],options)
    a,b=audit(board,r),audit(other_board,other_rules)
    same=(ir['nets']==other_ir['nets'] and ir['bom']==other_ir['bom'] and
          sorted((p['ref'],p['pin'],p['net']) for p in ir['pads'])==
          sorted((p['ref'],p['pin'],p['net']) for p in other_ir['pads']) and
          board.layers==other_board.layers and board.rules==other_board.rules and r==other_rules
          and board.outline is not None and other_board.outline is not None
          and board.outline.equals(other_board.outline) and not board.unknown and not other_board.unknown
          and not ir['baseline']['failures'] and not other_ir['baseline']['failures'])
    inputs={}
    for model in (ir,other_ir):
        for file,digest in model['files'].items():
            key=(Path(model['source']).parent/file).as_posix()
            require(inputs.setdefault(key,digest)==digest,'比较期间工程文件变化')
    native={}
    if drc_reports is not None:
        require(isinstance(drc_reports,dict) and set(drc_reports)=={'before','after'},
                '需要两份对应的 DRC 回执')
        native={k:saved_drc(project,drc_reports[k],m,inputs) for k,m in [('before',ir),('after',other_ir)]}
    valid=[(rank(check),name) for side,name,check in [('before',source,a),('after',other['source'],b)]
           if not check['failures'] and not check['open'] and
           (not native or native[side]['status']=='PASS')]
    preferred=min(valid)[1] if same and valid and (len(valid)==1 or rank(a)!=rank(b)) else None
    from .diff import changes
    return dict(before=summary(a),after=summary(b),comparable=same,preferred=preferred,inputs=inputs,
                drc_reports=native,scope='几何复核与已提供的同版 DRC 报告，不代表制造放行',
                status='UNVERIFIED',authorized=False,delta=hardware_ir.diff(ir,other_ir),
                changes=changes(ir,board,other_ir,other_board))
