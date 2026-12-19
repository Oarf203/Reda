"""L-04. Bounded, deterministic assembly. Only publish a revalidated logical candidate."""
from pathlib import Path
from tempfile import TemporaryDirectory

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
                                records=m['records']) for a,m in selected.items()})


def plan(project,slots,fixed=None,budget=24,max_fen=None):
    if type(budget)!=int or not 1<=budget<=100:
        raise ValueError('尝试次数范围为 1 至 100')
    if max_fen is not None and (type(max_fen)!=int or max_fen<0):
        raise ValueError('物料预算单位为分，需为非负整数')
    options = matching.choices(project,slots)
    table,digest = parts.catalog(project)
    models,attempts,issues = {},[],{}
    best,rank = None,None
    for row,selected,design in matching.enumerate_matches(project,options,{} if fixed is None else fixed,models):
        row['iteration'] = len(attempts)+1
        attempts.append(row)
        if design:
            try:
                candidate = evaluate(row,selected,design,models,table,max_fen)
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
    missing = [a for a,keys in options.items() if not keys]
    status = min((r['status'] for r in attempts),key=matching.ORDER.index,default='BLOCKED')
    report = dict(schema='reda.synthesis.v1',status=status,attempts=attempts,candidate=best,
                  missing=missing,authorized=False,catalog=digest,budget=budget,max_fen=max_fen,
                  budget_reached=len(attempts)==budget,scope='逻辑组合与网表回读，不含 PCB、原生 ERC/DRC 或实测')
    return dict(report,plan_id=fingerprint(report))


def _check_files(folder,files):
    if {p.name for p in folder.iterdir()}!=files.keys():
        raise ValueError('候选文件清单变化')
    for name,expected in files.items():
        path = folder/name
        if path.resolve()!=path or fingerprint(load_json(path))!=fingerprint(expected):
            raise ValueError('候选文件内容变化 '+name)


def publish(project,plan_id,**params):
    with writer(project):
        result = plan(project,**params)
        if not result['candidate'] or result['plan_id']!=plan_id:
            raise ValueError('组合方案未通过或来源、报价、证据发生变化，请重新预览')
        best = result['candidate']
        choice = best['choice']
        folder = security.safe_path(project,'candidates')
        dest = folder/('design-'+result['plan_id'])
        if folder!=project/'candidates' or dest.resolve()!=dest:
            raise ValueError('无效候选目录')
        folder.mkdir(exist_ok=True)
        files = {'design.enet.json':best['netlist'],'design.topology.json':best['profile'],
                 'bom.json':best['bom'],'review.json':result}
        with TemporaryDirectory(dir=folder) as tmp:
            stage = Path(tmp)/'candidate'
            stage.mkdir()
            for name,obj in files.items():
                store(stage/name,obj)
            _check_files(stage,files)
            selected = {a:modules.load(project,k) for a,k in choice['instances'].items()}
            check = netlist.verify(load_json(stage/'design.enet.json'),load_json(stage/'design.topology.json'),
                                   best['refs'],selected,choice['connections'])
            ir = read(project,(stage/'design.enet.json').relative_to(project).as_posix())
            if ir['baseline']['failures'] or check!=best['verification']:
                raise ValueError('候选独立回读失败')
            if plan(project,**params)['plan_id']!=plan_id:
                raise ValueError('发布期间证据变化')
            security.checkpoint()
            if dest.exists():
                _check_files(dest,files)
                if read(project,(dest/'design.enet.json').relative_to(project).as_posix())['snapshot']!=ir['snapshot']:
                    raise ValueError('候选文件字节变化')
            else:
                stage.rename(dest)
        return dict(status='PASS',scope=result['scope'],source=(dest/'design.enet.json').relative_to(project).as_posix(),
                    snapshot=ir['snapshot'],baseline=ir['baseline'],verification=check,authorized=False)
