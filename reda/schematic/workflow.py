"""Build immutable attempts, accepting a revision only after independent disk readback."""
import time
import shutil
from pathlib import Path
from uuid import uuid4
from reda.core import security
from reda.core.jsonio import parse_json,load_json,store,mapping
from reda.core.locks import writer
from reda.pipeline.prerequisites import upstream
from reda.ops import driver
from reda.hardware_ir import checked,inventory
from .semantics import compile_design, port_index
from . import review
from . import native,layout,audit,reflow

POINTER='native-schematic.json'


def load_inputs(root):
    values,hashes=[],{}
    intent='engineering-intent.json' if (root/'engineering-intent.json').exists() else 'intent.json'
    for k in ('design.json',intent):
        path=checked(root,k)
        if path.stat().st_size>2**20:
            raise ValueError('输入超过 1 MiB')
        raw=path.read_bytes()
        from reda.core.digest import sha
        hashes[k]=sha(raw)
        values.append(mapping(parse_json(raw.decode('utf-8-sig')),k))
    return compile_design(values[0],root),values[1],hashes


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
    deferred=[]
    codes=sorted({v['chosen']['code'] for v in ir['components'].values()})
    with native.editor(manifest,live) as go:
        for i in range(0,len(codes),16):
            result=go('devices',codes=codes[i:i+16])
            for k in ('library','source','export','pcb',*(['canvas'] if live else [])):
                if result['missing'][k]:
                    raise ValueError('缺少原生接口 '+str(result['missing'][k]))
            if not result['board']:
                raise ValueError('未找到工程板卡')
            devices.update(result['devices'])
        for index in order:
            refs=pages[index]
            def update(phase,**kw):
                progress(root,phase,page=index+1,total=len(pages),refs=refs,**kw)
            update('placement')
            local = not affected.isdisjoint(refs)
            parts,boxes=layout.place(placement,refs,devices,220 if retry else 120,local=local)
            geometry=go('place',page=index,parts=parts)['geometry']
            routes,nc=layout.route(ir,geometry,boxes,retry,prefer_short=local)
            planned[index]=review.planned(ir,intent,geometry,boxes,routes,nc,ports)
            labels=[[net,line[1]] for net,line,visible in routes if visible]
            if live and (nc or labels):
                deferred.append((index,nc,labels))
                nc=[]
            update('wiring',**(go('frame',page=index) if live else {}))
            for j in range(0,max(len(routes),len(nc)),50):
                go('wire',page=index,routes=routes[j:j+50],nc=nc[j:j+50])
                if live:
                    update('wiring',**go('frame',page=index))
    if deferred:
        with native.editor(manifest) as go:
            for index,nc,labels in deferred:
                for j in range(0,max(len(nc),len(labels)),50):
                    go('wire',page=index,nc=nc[j:j+50],labels=labels[j:j+50])
    progress(root,'reopen')
    with native.editor(manifest) as go:
        result=go('export')
        enet=parse_json(result['enet'])
        actual=audit.verify_net(ir,enet,intent,result['drc'])
        progress(root,'pcb',count=len(actual))
        if sorted(go('sync')['refs'])!=sorted(actual):
            raise ValueError('PCB 导入位号不全')
    for path in (folder/'sch').rglob('*.esch2'):
        driver.validate(path)
    report=dict(drc=result['drc'],devices=devices,pages=pages,live=live,planned=planned)
    if trace is not None:
        report['reflow']=trace
    report['drawing']=review.review(folder,ir,intent,report)
    if report['drawing']['frozen']!=frozen:
        raise ValueError('独立引脚意图发生变化')
    store(folder/'report.json',report)
    (folder/'actual.json').write_bytes(result['enet'].encode('utf8'))
    (folder/'parts.csv').write_bytes(audit.manifest_csv(actual))
    store(folder/'physical-ir.json',ir)
    return audit.audit(folder,ir,intent)


def inspect(root):
    root=Path(root).resolve()
    try:
        marker=checked(root,POINTER)
        start=driver.sha(marker)
        data=load_json(marker)
        name=data['name']
        import re
        if not re.fullmatch(r'G-[0-9a-f]{16}',name):
            raise ValueError('工程编号无效')
        rel='engineering/'+name+'/'
        folder=checked(root,rel+name+'.eprj3').parent
        files=inventory(folder)
        ir,intent,inputs=load_inputs(root)
        if data['files']!=files or data['inputs']!=inputs or data['upstream']!=upstream(root):
            raise ValueError('当前设计或上游版本已变化，需重新生成')
        check=audit.audit(folder,ir,intent)
        if files!=inventory(folder) or start!=driver.sha(marker):
            raise ValueError('检查期间工程变化')
        artifacts={rel+k:v for k,v in files.items()}
        artifacts.update(inputs)
        artifacts[POINTER]=start
        return dict(check,artifacts=artifacts,bom=rel+'parts.csv',manifest=rel+name+'.eprj3')
    except (KeyError,TypeError,AttributeError,IndexError) as exc:
        raise ValueError('原生工程证据不完整 '+str(exc)) from exc


def build(root,mode='source',previous=''):
    root=Path(root).resolve()
    if mode not in ('source','canvas'):
        raise ValueError('需要 source 或 canvas')
    with writer(root):
        base=root/'engineering'
        pointer=root/POINTER
        sandbox=root/'native-attempts'
        if any(p.resolve()!=p for p in (pointer,base,sandbox)):
            raise ValueError('不允许链接路径')
        def current():
            return driver.sha(pointer) if pointer.exists() else ''
        if current()!=previous:
            raise ValueError('当前版本已变化，先检查并传入 previous 哈希 '+current())
        parents=upstream(root)
        ir,intent,inputs=load_inputs(root)
        attempts=[]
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
                if parents!=upstream(root) or inputs!=load_inputs(root)[2] or previous!=current():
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
            except security.AccessDenied:
                progress(root,'failed')
                raise
            except (ValueError,OSError,TypeError,KeyError,IndexError) as exc:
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
                retryable = ('图面冲突','网表差异','原理图结构异常')
                if 'reflow' in ir:
                    retryable += ('锁定器件坐标冲突',)
                if repeated or not reason.startswith(retryable):
                    break
        progress(root,'failed',attempts=attempts)
        return dict(status='BLOCKED',attempts=attempts,release='BLOCKED',previous=previous)
