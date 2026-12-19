"""Independent analysis, bounded variants and preview-bound candidate publication."""
from pathlib import Path

from reda import hardware_ir
from reda.core import security
from reda.core.digest import fingerprint, sha
from reda.core.locks import writer
from reda.core.jsonio import store,load_json,parse_json
from reda.hardware_ir import edit
from reda.hardware_ir.edit import require
from . import mechanical
from .audit import audit
from .geometry import extract, rectangle
from .router import placement,route,tune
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
    rules=validate(options,model)
    board=extract(folder/model['pcb'],model)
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
    return dict(outline=list(board.outline.exterior.coords) if board.outline is not None else [],
                parts=board.parts,locked=sorted(board.locked),pours=board.pours,rules=board.rules,
                cutouts=[list(ring.coords) for ring in board.outline.interiors] if board.outline is not None else [],
                keepouts=[list(zone.bounds) for zone in board.keepouts],
                pads=[dict(ref=p.ref,pin=p.pin,net=p.net,center=p.center,bounds=list(p.shape.bounds),
                           layers=p.layers) for p in board.pads()],
                traces=[dict(net=c.net,layer=c.layers[0],points=c.path,width=c.width)
                        for c in board.copper if c.kind=='trace'],
                vias=[dict(net=c.net,center=c.center,diameter=c.width)
                      for c in board.copper if c.kind=='via'])


def rank(report):
    # A shorter route cannot buy its way past an electrical failure.
    return (len(report['failures']),len(report['open']),len(report['unknown']),
            report['vias'],report['length_mil'],report['hpwl'])


def summary(report):
    return {k:report[k] for k in ('status','score','failures','unknown','open','vias','length_mil','hpwl')}


def optimize(board,r,targets,baseline):
    trials=[]
    best=baseline
    selected=0
    steps=[]
    seen=set()
    budget=[r['budget']]
    for trial in range(r['iterations']):
        security.checkpoint()
        copy=board.clone()
        clear=[]
        for net in r['reroute']:
            require(net not in board.locked_nets,'网络存在锁定铜线')
            require(any(c.net==net and c.kind!='pad' for c in board.copper),'网络没有可拆走线')
            copy.copper=[c for c in copy.copper if c.net!=net or c.kind=='pad']
            clear.append(dict(op='remove_routes',net=net))
        moves=placement(copy,r,trial,targets)
        routes,misses=route(copy,r,trial,budget)
        tune(copy,routes,r)
        candidate=clear+moves+routes
        digest=fingerprint(candidate)
        if digest in seen:
            if trial>=2 or not candidate:break
            continue
        seen.add(digest)
        check=audit(copy,r)
        eligible=(0<len(candidate)<=64 and not check['failures'] and not check['open'] and not misses)
        trials.append(dict(version=trial+1,engine=r['engine'],operations=len(candidate),issues=misses,eligible=eligible,
                           **summary(check)))
        if eligible and (rank(check)<rank(best) or ((targets or clear or r['zones']) and not selected)):
            selected=trial+1
            best,steps=check,candidate
        if not candidate or budget[0]<=0:break
    return dict(versions=trials,selected=selected,steps=steps,result=best,spent=r['budget']-budget[0])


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


def review(project,source,snapshot,options):
    ir,board,r,targets=load(project,source,snapshot,options)
    initial=audit(board,r)
    blockers=sorted(board.unknown)+list(ir['baseline']['failures'])
    if not r['signal_layers']:blockers.append('没有可用信号层')
    if len(board.parts)>500 or len(board.pads())>2500 or len(r['movable'])>64:
        blockers.append('超过单轮布局布线容量')
    if any(c.kind=='pad' and len(c.layers)>1 and (c.ref in r['movable'] or c.ref in targets) for c in board.copper):
        blockers.append('通孔器件需固定')
    report=dict(schema='reda.pcb.plan.v1',source=source,pcb=ir['pcb'],snapshot=snapshot,unit='mil',
                baseline=initial,ir_baseline=ir['baseline'],geometry=preview(board),
                signal_layers=r['signal_layers'],pairs=hints(ir['nets']),stackup=stackup(board,r),blockers=blockers,
                native_drc='UNVERIFIED',authorized=False)
    if blockers:
        report.update(selected=0,steps=[],versions=[],result=initial,spent=0,selected_engine=None,engines={})
    else:
        report.update(compete(board,r,targets,initial))
    report['status']='BLOCKED' if blockers else report['result']['status']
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
        ir,board,_,_=load(project,source,snapshot,{})
        if action=='pcb_ibom':
            return ibom.build(board,ir,source,snapshot)
        report=dfm.check((project/source).parent/ir['pcb'],ir,board,options)
        return dict(report,source=source,pcb=ir['pcb'],snapshot=snapshot)
    if action in ('pcb_plan','pcb_apply'):
        report=review(project,source,snapshot,options)
        if action=='pcb_plan':
            return report
        require(plan_id==report['id'] and report['selected'] and report['steps'],'计划过期或没有可写入的合格候选')
        security.checkpoint()
        def verify_candidate(folder,model):
            follow=dict(options)
            if follow.get('mechanical'):
                follow['mechanical']=dict(follow['mechanical'],snapshot=model['snapshot'],moves={})
            after,r,_=read_board(folder,model,follow)
            require(audit(after,r)==report['result'],'候选回读结果不同，已阻止发布')
        receipt=edit._apply(project,source,snapshot,report['steps'],tuple(report['signal_layers']),
                            verify_candidate)
        board_file=(Path(receipt['source']).parent/report['pcb']).as_posix()
        return dict(receipt,board_file=board_file,plan=plan_id,engine=report['selected_engine'],
                    quality=report['result'],native_drc='UNVERIFIED',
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
