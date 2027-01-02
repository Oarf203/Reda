"""L-04. Bounded, deterministic assembly. Only publish a revalidated logical candidate."""
from pathlib import Path
from tempfile import TemporaryDirectory

from reda.core.arguments import reject_if
from reda.core import security
from reda.core.digest import fingerprint
from reda.core.jsonio import load_json,store
from reda.core.locks import writer
from . import matching, modules, netlist, parts, read


def evaluate(row,selected,design,models,table,max_fen):
    checks = {alias+'.'+c['ref']:c for alias,m in selected.items() for c in m['checks']}
    materials = parts.audit(design['components'],checks,table)
    cost = row['total_fen'] = materials['total_fen']
    row['procurement'] = materials['status']
    row['failures'].extend(materials['failures'])
    if max_fen is not None:
        if cost is None:
            row['unknown'].append('成本上限已指定，缺少报价')
        elif cost>max_fen:
            row['failures'].append('超出物料预算')
    if row['failures'] or row['unknown']:
        row['status'] = 'FAIL' if row['failures'] else 'UNVERIFIED'
        return
    document,profile,refs = netlist.generate(design,selected,models)
    check = netlist.verify(document,profile,refs,selected,row['connections'])
    capacities = {a+'.'+n:p['ma'] for a,m in selected.items() for n,p in m['ports'].items()}
    margin = min((1-load/capacities[k] for k,load in row['loads_ma'].items() if capacities[k]),default=0)
    row['points'] = dict(verified=60,headroom=round(20*margin),
                         procurement=20 if materials['status']=='PASS' else 0)
    row['score'] = sum(row['points'].values())
    return dict(netlist=document,profile=profile,refs=refs,verification=check,materials=materials,
                bom={refs[k]:v for k,v in design['bom'].items()},
                sources={a:dict(source=m['source'],snapshot=m['snapshot'],id=m['id'],license=m['license'],
                                records=m['records'],**({'origin':m['origin']} if 'origin' in m else {}))
                         for a,m in selected.items()})


def plan(project,slots,fixed=None,budget=24,max_fen=None):
    reject_if(type(budget)!=int or not 1<=budget<=100, '尝试次数范围为 1 至 100')
    reject_if(max_fen is not None and (type(max_fen)!=int or max_fen<0), '物料预算单位为分，需为非负整数')
    truncated = []
    options = matching.choices(project,slots,truncated)
    table,digest = parts.catalog(project)
    models,attempts,issues = {},[],{}
    best,rank = None,None
    for row,selected,design in matching.enumerate_matches(project,options,{} if fixed is None else fixed,models):
        row['iteration'] = len(attempts)+1
        attempts.append(row)
        if design:
            try:
                by_alias = {alias:models[m['source']] for alias,m in selected.items()}
                candidate = evaluate(row,selected,design,by_alias,table,max_fen)
                if candidate:
                    cost = row['total_fen']
                    score = (-row['score'],cost is None,cost or 0,row['iteration'])
                    if rank is None or score<rank:
                        rank,best = score,dict(candidate,choice=row)
            except ValueError as exc:
                row['status'] = 'FAIL'
                row['failures'].append(str(exc))
        cause = tuple(row['failures']+row['blocked']+row['unknown'])
        if cause:
            row['repeat_of'] = issues.get(cause)
            issues.setdefault(cause,row['iteration'])
        if len(attempts)>=budget:
            break
    status = min((r['status'] for r in attempts),key=matching.ORDER.index,default='BLOCKED')
    report = dict(schema='reda.synthesis.v1',status=status,attempts=attempts,candidate=best,
                  **matching.diagnostics(options,attempts,budget,truncated),
                  authorized=False,catalog=digest,budget=budget,max_fen=max_fen,
                  scope='逻辑组合与网表回读，不含 PCB、原生 ERC/DRC 或实测')
    return dict(report,plan_id=fingerprint(report))


def from_reuse(project, report, by_alias, file_digest):
    """Use the two projects' own evidence roots even when both manifests have the same path."""
    selected = {alias:report[alias] for alias in ('source','target')}
    table,digest = parts.catalog(project)
    row = dict(report['check'], connections=report['inputs']['connections'], iteration=1,
               instances={alias:item['id'] for alias,item in selected.items()})
    design = row.pop('design',None)
    candidate = None
    if design and row['status']=='PASS':
        try:
            candidate = evaluate(row,selected,design,by_alias,table,None)
        except ValueError as exc:
            row['status'] = 'FAIL'
            row['failures'].append(str(exc))
        if candidate:
            candidate['choice'] = row
            candidate['sources']['source']['project'] = report['inputs']['project']
            candidate['sources']['target']['project'] = project.name
    result = dict(schema='reda.synthesis.v1',reuse_id=report['id'],reuse_sha256=file_digest,
                  catalog=digest,status=row['status'],attempts=[row],candidate=candidate,
                  scope='仅复用两个选区的逻辑网表与物料，未合并整板或进行原生验证',authorized=False)
    return dict(result,plan_id=fingerprint(result)), selected


def _check_files(folder,files):
    reject_if({p.name for p in folder.iterdir()}!=files.keys(), '候选文件清单变化')
    for name,expected in files.items():
        path = folder/name
        if path.resolve()!=path or fingerprint(load_json(path))!=fingerprint(expected):
            raise ValueError('候选文件内容变化 '+name)


def publish(project,plan_id,**params):
    def rebuild():
        result = plan(project,**params)
        best = result['candidate']
        selected = {a:modules.load(project,k) for a,k in best['choice']['instances'].items()} if best else {}
        return result, selected
    return publish_checked(project,plan_id,rebuild)


def publish_checked(project,plan_id,rebuild):
    with writer(project):
        result,selected = rebuild()
        reject_if(not result['candidate'] or result['plan_id']!=plan_id, '组合方案未通过或来源、报价、证据发生变化，请重新预览')
        best = result['candidate']
        choice = best['choice']
        folder = security.safe_path(project,'candidates')
        dest = folder/('design-'+result['plan_id'])
        reject_if(folder!=project/'candidates' or dest.resolve()!=dest, '无效候选目录')
        folder.mkdir(exist_ok=True)
        files = {'design.enet.json':best['netlist'],'design.topology.json':best['profile'],
                 'bom.json':best['bom'],'review.json':result}
        with TemporaryDirectory(dir=folder) as tmp:
            stage = Path(tmp)/'candidate'
            stage.mkdir()
            for name,obj in files.items():
                store(stage/name,obj)
            _check_files(stage,files)
            check = netlist.verify(load_json(stage/'design.enet.json'),load_json(stage/'design.topology.json'),
                                   best['refs'],selected,choice['connections'])
            ir = read(project,(stage/'design.enet.json').relative_to(project).as_posix())
            reject_if(ir['baseline']['failures'] or check!=best['verification'], '候选独立回读失败')
            reject_if(rebuild()[0]['plan_id']!=plan_id, '发布期间证据变化')
            security.checkpoint()
            if dest.exists():
                _check_files(dest,files)
                if read(project,(dest/'design.enet.json').relative_to(project).as_posix())['snapshot']!=ir['snapshot']:
                    raise ValueError('候选文件字节变化')
            else:
                stage.rename(dest)
        return dict(status='PASS',scope=result['scope'],source=(dest/'design.enet.json').relative_to(project).as_posix(),
                    snapshot=ir['snapshot'],baseline=ir['baseline'],verification=check,authorized=False)
