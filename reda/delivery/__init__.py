"""H-07: reproducible local review materials, not a manufacturing release."""
from contextlib import contextmanager
import json
from pathlib import Path
import tempfile

from reda import acceptance, planning, skills, verification
from reda.checks.engineering import fabrication
from reda.core import security
from reda.core.jsonio import _unique_object
from reda.core.locks import writer
from reda.hardware_ir import checked, service, read_scope
from reda.references.catalog import fingerprint, sha
from reda.skills.registry import require, text


@contextmanager
def scope(project, action, resource, payload=None):
    project = Path(project).resolve(strict=True)
    active = security.ACTIVE.get()
    if active and Path(active[0]).resolve()!=project:
        raise security.AccessDenied('不能跨项目操作')
    actor = active[1] if active else 'project'
    require((project/'.pipeline').resolve()==project/'.pipeline' and (project/'.pipeline/P0.json').is_file(),
            '请选择已初始化项目')
    with security.guard(project,actor,action,resource,payload),security.session(project,actor):
        yield project
        security.checkpoint()


def _bytes(project,name,limit=16*1024**2):
    path = checked(project,name)
    require(path.stat().st_size<=limit,'附件过大：'+name)
    data = path.read_bytes()
    require(0<len(data)<=limit,'附件为空或过大：'+name)
    return data


def _json(project,name):
    value = json.loads(_bytes(project,name).decode('utf-8-sig'),object_pairs_hook=_unique_object)
    require(isinstance(value,dict),'需要 JSON 对象：'+name)
    fingerprint(value)
    return value


def _attachment(project,item,extensions):
    require(isinstance(item,dict) and set(item)=={'file','sha256'},'附件需要 file 和 sha256')
    name = item['file']
    require(text(name) and Path(name).suffix.lower() in extensions,'附件类型不支持')
    data = _bytes(project,name,64*1024**2)
    require(sha(data)==item['sha256'],'附件摘要不符：'+name)
    return name


def _fab(project,name,snapshot):
    if not name:
        return dict(status='UNVERIFIED',files=[])
    data = _json(project,name)
    require(set(data)=={'snapshot','gerber','bom','pnp'} and data['snapshot']==snapshot,'制造资料与候选版本不符')
    paths = {k:_attachment(project,data[k],{'.zip'} if k=='gerber' else {'.csv','.tsv','.xlsx'})
             for k in ('gerber','bom','pnp')}
    rows = list(fabrication(project,paths))
    for row in rows:
        k = row['kind']
        require(row['sha256']==data[k]['sha256'],'制造资料检查期间发生变化')
        row['file'] = paths[k]
    return dict(status='PENDING_REVIEW' if all(r['ok'] for r in rows) else 'FAIL',files=rows)


def _sample(project,name,binding,criteria):
    if not name:
        return dict(status='UNVERIFIED',readings=[])
    data = _json(project,name)
    require(set(data)=={'schema','binding','sample','operator','conditions','readings'} and
            data['schema']=='reda.sample.v1' and data['binding']==binding,'首件记录版本不符')
    require(all(text(data[k]) for k in ('sample','operator','conditions')),'需填写首件编号、记录人和测试条件')
    ids = {c['id']:c for c in criteria}
    rows = data['readings']
    require(isinstance(rows,list) and 0<len(rows)<=len(ids),'首件读数数量无效')
    seen = set()
    for row in rows:
        require(isinstance(row,dict) and set(row)=={'id','actual','unit','evidence'} and
                row['id'] in ids and row['id'] not in seen,'验收项缺失、重复或未知')
        key = row['id']
        seen.add(key)
        criterion = ids[key]
        _attachment(project,row['evidence'],{'.txt','.csv','.json','.pdf','.png','.jpg'})
        if criterion['check']=='review':
            require(text(row['actual']) and row['unit']==criterion['target']['unit'],'人工项需填写观察结果和对应单位')
            row['comparison'] = 'manual'
        else:
            row['comparison'] = acceptance.compare(criterion,row['actual'],row['unit'])
            require(row['comparison'] in ('within','outside'),'读数、单位或容差无效：'+key)
    data['missing'] = [k for k,c in ids.items() if c['priority']=='required' and k not in seen]
    data['status'] = 'FAIL' if any(r['comparison']=='outside' and ids[r['id']]['priority']=='required' for r in rows) else 'PENDING_REVIEW'
    return data


@read_scope()
def _assemble(project,inputs,check_format):
    require(set(inputs)=={'receipt','verification','folder','drc','fabrication','sample'},'交付输入缺失')
    receipt = _json(project,inputs['receipt'])
    saved = _json(project,inputs['verification'])
    require(check_format or saved['checks']['format']['status']=='UNVERIFIED','复验原先使用了格式校验，需显式指定 --check-format')
    require('simulation' not in saved['checks'],'H6 报告含仿真检查，H7 尚不能重算仿真，请使用不含仿真的复验报告')
    report = verification.verify(project,inputs['folder'],receipt,drc_file=inputs['drc'],
                                 check_format=check_format,propose=saved.get('repair') is not None)
    require(fingerprint(report)==fingerprint(saved),'H6 报告与当前复验不一致')
    req,criteria,plan,changes,review = skills.read_proposal(project,inputs['folder'])
    require(fingerprint(review)==report['review_sha256'] and fingerprint(changes)==review['changes_sha256'] and
            planning.plan_digest(acceptance.build(req))==planning.plan_digest(criteria)==review['binding']['acceptance_sha256'] and
            fingerprint(plan)==review['binding']['plan_sha256'],'交付时审查材料已变化')
    target = report['candidate']
    model = service.execute(project,'inspect_hardware',dict(source=target['source']))
    require(model['snapshot']==target['snapshot'],'交付时工程已换版')
    binding = dict(snapshot=target['snapshot'],operation=report['operation_id'],acceptance=plan['acceptance_sha256'],
                   verification=fingerprint(report),original=changes['execution']['snapshot'],
                   source=changes['execution']['source'])
    fab = _fab(project,inputs['fabrication'],binding['snapshot'])
    sample = _sample(project,inputs['sample'],binding,criteria['criteria'])
    missing = [k for k,v in report['checks'].items() if v['status']!='PASS']
    if fab['status']!='PENDING_REVIEW': missing.append('fabrication')
    if sample['status']=='UNVERIFIED' or sample.get('missing'): missing.append('sample')
    failed = 'FAIL' in (report['status'],fab['status'],sample['status'])
    tests = [{k:c[k] for k in ('id','label','priority','target','check','method','evidence_required','blocked_by')}
             for c in criteria['criteria']]
    return dict(schema='reda.delivery.v1',project=fingerprint(security.key(project)),inputs=inputs,
                status='FAIL' if failed else 'UNVERIFIED' if missing else 'PENDING_REVIEW',authorized=False,
                binding=binding,candidate=target,files=model['files'],bom=model['bom'],reference=review['reference'],
                operations=changes['execution']['operations'],requirements=req['source']['text'],
                checks=report['checks'],failures=report['failures'],missing=missing,tests=tests,
                fabrication=fab,sample=sample,invalidated=report['invalidated'])


def build(project,folder,receipt,verification_file,*,drc=None,fabrication_file=None,sample=None,check_format=False):
    inputs = dict(folder=folder,receipt=receipt,verification=verification_file,drc=drc,fabrication=fabrication_file,sample=sample)
    with scope(project,'analysis','H7 交付复核') as project:
        return _assemble(project,inputs,check_format)


def _payload(report):
    from .render import summary,plan
    template = dict(schema='reda.sample.v1',binding=report['binding'],sample='',operator='',conditions='',
                    readings=[dict(id=t['id'],actual=None,unit=t['target']['unit'],evidence=dict(file='',sha256=''))
                              for t in report['tests']])
    files = {'delivery.md':summary(report).encode(),'test_plan.md':plan(report).encode()}
    for name,obj in [('delivery',report),('sample_template',template),('bom',report['bom'])]:
        files[name+'.json']=(json.dumps(obj,ensure_ascii=False,sort_keys=True,indent=2,allow_nan=False)+'\n').encode()
    files['manifest.json']=(json.dumps({k:sha(v) for k,v in files.items()},indent=2)+'\n').encode()
    return files


def check(project,folder,*,check_format=False):
    with scope(project,'analysis','H7 复核交付目录') as project:
        saved = _json(project,folder+'/delivery.json')
        require(saved['project']==fingerprint(security.key(project)),'交付记录属于其他项目')
        current = _assemble(project,saved['inputs'],check_format)
        for name,data in _payload(current).items():
            require(_bytes(project,folder+'/'+name)==data,'交付附件不一致：'+name)
        return current


def export(project,out,report,*,check_format=False):
    with scope(project,'project','H7 导出交付草案',dict(out=out,digest=fingerprint(report))) as project,writer(project):
        dest = security.safe_path(project,out)
        require(dest==project/out and dest.parent==project and not Path(out).anchor and not dest.name.startswith('.')
                and dest.name.casefold() not in ('refs','engineering','candidates') and not dest.exists(),'需要项目内未使用的一级目录')
        with tempfile.TemporaryDirectory(dir=project/'.pipeline') as tmp:
            root = Path(tmp)/'draft'
            root.mkdir()
            for name,data in _payload(report).items():
                (root/name).write_bytes(data)
            with security.guard(project,security.ACTIVE.get()[1],'analysis','H7 导出前复核'):
                require(fingerprint(_assemble(project,report['inputs'],check_format))==fingerprint(report),'导出时材料已变化')
            security.checkpoint()
            require(not dest.exists(),'输出目录已存在')
            root.rename(dest)
