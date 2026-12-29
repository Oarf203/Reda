"""Publish one complete revision with a recoverable source and bound inspection files."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from reda import hardware_ir
from reda.core import security
from reda.core.digest import fingerprint, sha
from reda.core.jsonio import store
from reda.core.locks import writer
from reda.hardware_ir.document import require
from reda.ops import driver, edit_journal
from reda.references.catalog import Index
from . import native_review
from .planning import plan, repair, unchanged
from .render import materialize
from .verify import preflight


def backup(d,index):
    src=d.model['source']
    folder=(d.project/src).parent
    for name,digest in d.model['files'].items():
        security.checkpoint()
        require(index.put(hardware_ir.checked(folder,name).read_bytes())==digest,'备份期间输入文件变动')
    receipt=dict(files=d.model['files'],manifest=Path(src).name,source=src,snapshot=d.model['snapshot'])
    key=fingerprint(receipt)
    index.save('recovery',key,receipt)
    return key


def _check(d,report,receipt):
    unchanged(d,report['inputs'])
    require(receipt['plan']==report['id'] and receipt['engine']=='autoboard','候选记录与本次请求不一致')
    latest=hardware_ir.read(d.project,receipt['source'])
    require(latest['snapshot']==receipt['snapshot'],'已发布的候选发生变化，请先核对')
    for rel,digest in receipt['evidence'].items():
        require(driver.sha(hardware_ir.checked(d.project,rel))==digest,'候选的证据文件发生变化 '+rel)
    unchanged(d,report['inputs'])


def _review(d,report,chosen,tmp):
    history=[]
    for attempt in range(d.rework+1):
        unchanged(d,report['inputs'])
        work=tmp/str(attempt)
        work.mkdir()
        source=report['source']
        path=materialize(d,source,work/Path(source).stem,**chosen)
        if attempt==0:
            require(fingerprint(hardware_ir.inventory(path.parent))==report['preview_snapshot'],
                    '生成的工程与预览不符')
        out=work/'review'
        try:
            model,proof=native_review.run(d,path,output=out,**chosen)
        except native_review.Violations as exc:
            if attempt>=d.rework:raise
            chosen,log=repair(d,chosen,exc.report['violations'],attempt+1,pcb=path.parent/report['pcb'])
            history.append(dict(attempt=attempt+1,report=exc.report,repair=log))
            continue
        quality=preflight(d,**chosen)
        store(out/'plan.json',report)
        store(out/'constraints.json',d.spec)
        store(out/'solution.json',dict(**chosen,quality=quality))
        store(out/'review.json',dict(schema='reda.autoboard.review.v1',plan=report['id'],
                                      input=report['snapshot'],snapshot=model['snapshot'],checks=proof,
                                      repairs=history,production='blocked',authorized=False,
                                      scope='设计与光绘复核，尚无实板、射频、音频、时序及装配验证'))
        return work,model,proof,quality,history
    raise ValueError('原生复验未完成')


def _freeze(work,dest,manifest,model):
    # Windows can retain a directory handle after the editor confirms close.
    # Publish a fresh, allowlisted tree, never the editor's working directory.
    review=work/'review'
    expected={'review-Gerber.zip','review.356a','native-drc.json','cam.json','plan.json',
              'constraints.json','solution.json','review.json'}
    require({p.name for p in review.iterdir()}==expected,'复核材料清单不一致')
    digests={'review/'+name:driver.sha(hardware_ir.checked(review,name)) for name in sorted(expected)}
    files={manifest+'/'+k:v for k,v in model['files'].items()}
    for rel,digest in {**files,**digests}.items():
        security.checkpoint()
        data=hardware_ir.checked(work,rel).read_bytes()
        require(sha(data)==digest,'发布期间材料变化 '+rel)
        target=security.safe_path(dest,rel)
        target.parent.mkdir(exist_ok=True,parents=True)
        with target.open('xb') as f:f.write(data)
        require(driver.sha(target)==digest,'暂存材料回读失败 '+rel)
    return digests


def _commit(d,report,chosen,index,recovery,dest,intent):
    project=d.project
    with TemporaryDirectory(dir=project/'.pipeline',prefix='four-layer-') as tmp:
        work,model,proof,quality,history=_review(d,report,chosen,Path(tmp))
        unchanged(d,report['inputs'])
        target=dest/uuid4().hex
        require(not target.exists() and target.resolve()==target,'候选路径冲突')
        manifest=Path(report['source']).name
        source=(target/Path(manifest).stem/manifest).relative_to(project).as_posix()
        ready=Path(tmp)/'publish'
        digests=_freeze(work,ready,Path(manifest).stem,model)
        evidence={(target/k).relative_to(project).as_posix():v for k,v in digests.items()}
        receipt=dict(status='PASS',write_status='PASS',engine='autoboard',plan=report['id'],
                     source=source,snapshot=model['snapshot'],recovery=recovery,files=model['files'],
                     inputs=report['inputs'],
                     board_file=(Path(source).parent/report['pcb']).as_posix(),quality=quality,
                     native_drc=proof['drc'],erc=proof['erc'],cam=proof['cam'],evidence=evidence,
                     repairs=[h['repair'] for h in history],authorized=False,production='blocked',
                     scope='副本回读、原生 DRC 与导出几何，不含功能、射频、时序或制造签认')
        require(hardware_ir.inventory(work/Path(manifest).stem)==model['files'],'候选发布前发生变化')
        unchanged(d,report['inputs'])
        os.rename(ready,target)
        intent.update(candidate=source,after=model['snapshot'])
        _check(d,report,receipt)
        index.save('autoboard',report['id'],receipt)
        return receipt


def run(action,project,source,snapshot,options,plan_id):
    d,report,chosen=plan(project,source,snapshot,options)
    if action=='pcb_plan':return report
    require(action=='pcb_apply' and plan_id==report['id'] and chosen,
            '预览过期、约束已改动或没有通过预检的候选')
    project=d.project
    with writer(project):
        unchanged(d,report['inputs'])
        index=Index(project)
        previous=index.get('autoboard',plan_id,{})
        if previous:
            _check(d,report,previous)
            return dict(previous,replayed=True)
        dest=security.safe_path(project,'candidates')
        require(dest==project/'candidates' and not dest.is_relative_to((project/source).parent),
                '候选目录含链接或与源目录冲突')
        dest.mkdir(exist_ok=True)
        recovery=backup(d,index)
        with edit_journal.publishing(project,source,snapshot,['autoboard'],recovery) as intent:
            return _commit(d,report,chosen,index,recovery,dest,intent)
