"""Build immutable attempts, accepting a revision only after independent disk readback."""
import re
import time
import shutil
from pathlib import Path
from uuid import uuid4
from reda.core import security
from reda.core.digest import fingerprint,sha
from reda.core.jsonio import parse_json,load_json,store
from reda.core.locks import writer
from reda.pipeline.prerequisites import upstream
from reda.ops import driver
from reda.hardware_ir import checked,inventory
from .semantics import port_index
from .preflight import POINTER, assess, load_inputs
from . import review
from . import native,layout,audit,reflow,draft,device_check


def progress(root,phase,**data):
    path=root/'.pipeline/drawing.json'
    if path.resolve()!=path:
        raise ValueError('绘图状态路径无效')
    store(path,dict(phase=phase,updated=int(time.time()),**data))


def render(root,folder,ir,intent,live,retry):
    frozen=review.freeze(ir,intent)
    pages=layout.groups(ir,12 if retry else 20)
    ports=port_index(ir,pages)
    placement, trace, affected = ir, None, set()
    order = list(range(len(pages)))
    if 'reflow' in ir:
        placement, trace = reflow.prepare(ir, pages, root/POINTER, retry)
        if trace['mode']=='local':
            affected = set(trace['affected'])
        order.sort(key=lambda i: affected.isdisjoint(pages[i]))
    planned=[None]*len(pages)
    manifest=native.seed(folder,len(pages))
    devices={}
    unavailable=[]
    deferred=[]
    codes=sorted({v['chosen']['code'] for v in ir['components'].values()})
    with native.editor(manifest,live) as go:
        for i in range(0,len(codes),16):
            result=go('devices',codes=codes[i:i+16])
            for k in ('library','source',*(['canvas'] if live else [])):
                if result['missing'][k]!=[]:
                    raise ValueError('缺少原生接口 '+str(result['missing'][k]))
            for k in ('export','pcb'):
                if result['missing'].get(k)!=[]:
                    unavailable.append(k+' '+str(result['missing'].get(k)))
            if result.get('board') is not True:
                unavailable.append('工程板卡')
            devices.update(result['devices'])
        missing=sorted(set(codes)-devices.keys())
        if missing:
            raise ValueError('器件库缺少真实料号 '+','.join(missing[:8]))
        device_check.catalogue(ir,devices)
        staged, wiring = {}, {}
        def update(index,phase,**kw):
            progress(root,phase,page=index+1,total=len(pages),refs=pages[index],**kw)

        # All placements belong to this isolated attempt. Do not issue a single
        # wire until every page and the editor's attribute check have succeeded.
        for index in order:
            refs=pages[index]
            update(index,'placement')
            local = not affected.isdisjoint(refs)
            parts,boxes=layout.place(placement,refs,devices,220 if retry else 120,local=local)
            geometry=go('place',page=index,parts=parts)['geometry']
            device_check.placed(ir,geometry,refs)
            staged[index]=(geometry,boxes,local)
        progress(root,'checking_devices',count=len(ir['components']))
        checked_devices=device_check.check_rules(ir,go('check_devices').get('drc'))
        for index in order:
            security.checkpoint()
            geometry,boxes,local=staged[index]
            routes,nc=layout.route(ir,geometry,boxes,retry,prefer_short=local,native_labels=not live)
            planned[index]=review.planned(ir,intent,geometry,boxes,routes,nc,ports)
            wiring[index]=(routes,nc)
        for index in order:
            routes,nc=wiring[index]
            labels=[[net,line[1]] for net,line,visible in routes if visible]
            if live and (nc or labels):
                deferred.append((index,nc,labels))
                nc=[]
            update(index,'wiring',**(go('frame',page=index) if live else {}))
            for j in range(0,max(len(routes),len(nc)),50):
                go('wire',page=index,routes=routes[j:j+50],nc=nc[j:j+50])
                if live:
                    update(index,'wiring',**go('frame',page=index))
    if deferred:
        with native.editor(manifest) as go:
            for index,nc,labels in deferred:
                for j in range(0,max(len(nc),len(labels)),50):
                    go('wire',page=index,nc=nc[j:j+50],labels=labels[j:j+50])
    # Keep a closed candidate independently diagnosable even if the next session
    # cannot open. Never synthesize an export or default an absent DRC to [].
    report=dict(devices=devices,pages=pages,live=live,planned=planned,device_check=checked_devices)
    if trace is not None:
        report['reflow']=trace
    store(folder/'physical-ir.json',ir)
    store(folder/'report.json',report)
    if unavailable:
        raise ValueError('缺少原生检查接口 '+'、'.join(unavailable))
    progress(root,'reopen')
    with native.editor(manifest) as go:
        result=go('export')
        if not isinstance(result.get('enet'),str) or not result['enet'].strip():
            raise ValueError('重开后缺少导出网表 ENET')
        raw=result['enet'].encode('utf8')
        (folder/'actual.json').write_bytes(raw)
        if not isinstance(result.get('drc'),list):
            raise ValueError('重开后缺少原理图 DRC 结果')
        report.update(drc=result['drc'],reopen=dict(enet_sha256=sha(raw),
                      intent_sha256=frozen['intent_sha256']))
        store(folder/'report.json',report)
        enet=parse_json(result['enet'])
        actual=audit.verify_net(ir,enet,intent,result['drc'],devices,folder=folder)
        progress(root,'pcb',count=len(actual))
        if sorted(go('sync')['refs'])!=sorted(actual):
            raise ValueError('PCB 导入位号不全')
    for path in (folder/'sch').rglob('*.esch2'):
        driver.validate(path)
    report['drawing']=review.review(folder,ir,intent,report)
    if report['drawing']['frozen']!=frozen:
        raise ValueError('独立引脚意图发生变化')
    store(folder/'report.json',report)
    (folder/'parts.csv').write_bytes(audit.manifest_csv(actual))
    check=audit.audit(folder,ir,intent)
    check['device_check']=checked_devices
    return check


def inspect(root,*,allow_candidate=False):
    """Stage checks require L3. Read-only views may also describe an intact L2."""
    root=Path(root).resolve()
    try:
        marker=checked(root,POINTER)
        start=driver.sha(marker)
        data=load_json(marker)
        name=data['name']
        if not re.fullmatch(r'G-[0-9a-f]{16}',name):
            raise ValueError('工程编号无效')
        rel='engineering/'+name+'/'
        folder=checked(root,rel+name+'.eprj3').parent
        files=inventory(folder)
        ir,intent,inputs=load_inputs(root)
        if data['files']!=files or data['inputs']!=inputs or data['upstream']!=upstream(root):
            raise ValueError('当前设计或上游版本已变化，需重新生成')
        try:
            check=audit.audit(folder,ir,intent)
        except (security.AccessDenied,security.ApprovalRequired):
            raise
        except draft.ERRORS as exc:
            if not allow_candidate or load_json(folder/'physical-ir.json')!=ir:
                raise
            parts=audit.native_parts(folder,ir,load_json(folder/'report.json'))
            reason=str(exc)[:320]
            check=dict(parts,status='BLOCKED',checks=['devices'],reason=reason,
                       missing=[reason,'重新生成并检查后才能登记工序'],**draft.GUARDS)
        if (files!=inventory(folder) or start!=driver.sha(marker) or inputs!=load_inputs(root)[2]
                or data['upstream']!=upstream(root)):
            raise ValueError('检查期间工程变化')
        artifacts={rel+k:v for k,v in files.items()}
        artifacts.update(inputs)
        artifacts[POINTER]=start
        if check['status']=='pass':
            check['bom']=rel+'parts.csv'
        return dict(check,artifacts=artifacts,manifest=rel+name+'.eprj3')
    except (KeyError,TypeError,AttributeError,IndexError,RecursionError,OverflowError) as exc:
        raise ValueError('原生工程证据不完整 '+str(exc)) from exc


def preflight(root):
    """Report missing prerequisites together, without opening an editor."""
    ready,plan=assess(root)
    return ready,plan['missing']


def candidate(root,name,ir):
    """Only a quarantined, still readable native drawing can support L2."""
    if not re.fullmatch(r'G-[0-9a-f]{16}',name):
        raise ValueError('候选编号无效')
    folder=root/'.pipeline/native-attempts'/name
    if not folder.exists():
        folder=root/'native-attempts'/name
    if folder.resolve()!=folder or not folder.is_dir():
        raise ValueError('候选目录无效')
    files=inventory(folder)
    if load_json(folder/'physical-ir.json')!=ir:
        raise ValueError('候选与当前设计不符')
    result=audit.native_parts(folder,ir,load_json(folder/'report.json'))
    if files!=inventory(folder):
        raise ValueError('检查期间候选变化')
    return dict(result,candidate=name,candidate_sha256=fingerprint(files),checks=['devices'])


def next_action(reason):
    if '独立引脚意图差异' in reason or reason.startswith('用 record_intent'):
        return 'record_intent'
    if 'prepare_design' in reason or '器件库' in reason:
        return 'prepare_design'
    if '上游' in reason:
        return 'engineering_progress'
    return 'draw_native'


def blocked(root,attempts,previous,gaps,native_copy=None,*,plan=None,**binding):
    security.checkpoint()
    view=native_copy or draft.preview(root)
    view.pop('svg',None)
    reason=gaps[0]
    info=dict(view,status='BLOCKED',requested='L3',reason=reason,
              missing=gaps+view.get('missing',[]),next=next_action(reason),
              attempts=attempts,previous=previous,**draft.GUARDS)
    if attempts and 'device_check' in attempts[-1] and reason==attempts[-1]['reason']:
        info.update(device_check=attempts[-1]['device_check'],next='prepare_design')
    if attempts and 'native_timeout' in attempts[-1]:
        info.update(native_timeout=attempts[-1]['native_timeout'],next='audit_native')
    if plan:
        info.update({k:v for k,v in plan.items() if k!='missing'})
    if (root/'.pipeline').is_dir():
        progress(root,'failed',**info,**binding)
    return info


def build(root,mode='source',previous=''):
    root=Path(root).resolve()
    if mode not in ('source','canvas'):
        raise ValueError('需要 source 或 canvas')
    if (root/'.pipeline/locks/write.lock').resolve()!=root/'.pipeline/locks/write.lock':
        raise ValueError('绘图状态目录无效')
    with writer(root):
        base=root/'engineering'
        pointer=root/POINTER
        sandbox=root/'native-attempts'
        if any(p.resolve()!=p for p in (pointer,base,sandbox)):
            raise ValueError('不允许链接路径')
        def current():
            return driver.sha(pointer) if pointer.exists() else ''
        revision=current()
        if revision!=previous:
            if not revision:
                raise ValueError('尚无 native-schematic.json，请核对是否首次绘图，确认后省略 previous。不能填 design.json 的摘要')
            raise ValueError('当前版本已变化，先检查 native-schematic.json 并传入 previous 哈希 '+revision)
        ready,plan=assess(root)
        if not ready:
            return blocked(root,[],previous,plan['missing'],plan=plan)
        ir,intent,inputs,parents=ready
        attempts=[]
        native_copy=None
        started=time.monotonic()
        for i in range(2):
            if i and time.monotonic()-started>180:
                break
            security.checkpoint()
            name='G-'+uuid4().hex[:16]
            folder=sandbox/name
            folder.mkdir(parents=True,exist_ok=False)
            progress(root,'library',attempt=i+1)
            try:
                check=render(root,folder,ir,intent,mode=='canvas',bool(i))
                security.checkpoint()
                if check.get('status')!='pass':
                    raise ValueError('原生复核未通过')
                if ready!=assess(root)[0] or previous!=current():
                    raise ValueError('绘图期间输入变化')
                files=inventory(folder)
                if base.resolve()!=base:
                    raise ValueError('工程目录已变更')
                base.mkdir(exist_ok=True)
                destination=base/name
                if destination.exists() or destination.resolve()!=destination:
                    raise ValueError('候选目录冲突')
                try:
                    folder.rename(destination)
                except PermissionError:
                    # Windows can retain a handle briefly after the editor confirms closure.
                    shutil.copytree(folder,destination,symlinks=True)
                if inventory(destination)!=files:
                    raise ValueError('发布副本与已验收工程不一致')
                store(pointer,dict(name=name,files=files,inputs=inputs,upstream=parents,previous=previous))
                progress(root,'verified',board='engineering/'+name+'/pcb/PCB1.epcb2',**check)
                return dict(check,manifest='engineering/'+name+'/'+name+'.eprj3',
                            revision=current(),next='check_netlist',attempts=attempts)
            except (security.AccessDenied,security.ApprovalRequired):
                progress(root,'failed')
                raise
            except draft.ERRORS as exc:
                reason=str(exc)[:480]
                failed=root/'.pipeline/native-attempts'/name
                if folder.is_dir() and failed.resolve()==failed and not failed.exists():
                    try:
                        failed.parent.mkdir(parents=True,exist_ok=True)
                        folder.rename(failed)
                    except OSError:
                        pass  # The staging directory is already excluded from board discovery.
                repeated=any(a['reason']==reason for a in attempts)
                attempts.append(dict(name=name,reason=reason))
                if isinstance(exc,device_check.Mismatch):
                    attempts[-1]['device_check']=exc.detail
                if isinstance(exc,native.NativeTimeout):
                    attempts[-1]['native_timeout']=exc.detail
                    # Even if there are files on disk they may be incomplete.
                    # Do not rank this attempt or reuse a previous attempt as its result.
                    native_copy=None
                    break
                try:
                    native_copy=candidate(root,name,ir)
                except (security.AccessDenied,security.ApprovalRequired):
                    raise
                except draft.ERRORS:
                    pass  # Failed before the device identities could be read back.
                retryable = ('图面冲突','网表差异','原理图结构异常')
                if 'reflow' in ir:
                    retryable += ('锁定器件坐标冲突',)
                if repeated or not reason.startswith(retryable):
                    break
        latest,plan=assess(root)
        if not latest:
            return blocked(root,attempts,previous,plan['missing'],plan=plan)
        if latest!=ready or current()!=previous:
            return blocked(root,attempts,previous,['绘图期间输入变化，请核对版本后重试'])
        hint = ('本次尝试未发布，先核对已有版本，勿自动重画。' if 'native_timeout' in attempts[-1] else
                '修正后重新绘制并重开检查网表、DRC、图面和 PCB 焊盘')
        return blocked(root,attempts,previous,[attempts[-1]['reason'],hint],native_copy,
                       inputs=inputs,upstream=parents)
