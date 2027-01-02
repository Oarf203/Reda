"""O-02/O-03. Only open fresh Reda-owned workspaces. No model-provided JS or session IDs."""
from collections import Counter
from contextlib import contextmanager
from pathlib import Path
import json
import re
from subprocess import TimeoutExpired
import tempfile
from time import monotonic
from reda.core.arguments import reject_if, require
from reda.core import security
from reda.core.jsonio import store, load_json, parse_json
from reda.integrations import lceda
from reda.ops import driver
from reda.ops.schematic_generation import Document, ident
from reda.references.keywords import public_term


def seed(folder, count=1):
    """Minimal empty documents. All device, wire and PCB changes go through LCEDA."""
    board, sch, pcb = ident(), ident(), ident()
    sheets={}
    for index in range(count):
        name='P5' if not index else f'P5_{index+1}'
        uid=ident()
        doc=Document()
        doc.begin('SCH_PAGE',uid,dict(title=name,schematic=sch,source='',zIndex=index+1))
        path=folder/'sch'/'Schematic1'/f'{name}.esch2'
        path.parent.mkdir(parents=True,exist_ok=True)
        path.write_text('\n'.join(doc.lines)+'\n',encoding='utf8')
        common=dict(source='',version=str(doc.now),updateTime=doc.now)
        sheets[uid]=dict(uuid=uid,title=name,schematic_uuid=sch,zIndex=index+1,**common)
    doc=Document()
    doc.begin('SCH',sch,dict(title='Schematic1',source='',board=board,zIndex=None))
    (folder/'sch/Schematic1/Schematic1.ecfg').write_text('\n'.join(doc.lines)+'\n',encoding='utf8')
    doc=Document()
    doc.begin('PCB',pcb,dict(title='PCB1',parent='',source='',board=board,zIndex=None))
    (folder/'pcb').mkdir()
    (folder/'pcb/PCB1.epcb2').write_text('\n'.join(doc.lines)+'\n',encoding='utf8')
    profile=dict(boards={board:dict(uuid=board,title='Board1',zIndex=1)},
        schematics={sch:dict(uuid=sch,name='Schematic1',board=board,**common)},sheets=sheets,
        pcbs={pcb:dict(uuid=pcb,title='PCB1',board=board,parent_uuid='',**common)},
        panels={},blockSymbols={},simSchematics={},simulations={})
    default=next(iter(sheets))
    config=dict(defaultSheet=default,settings={'UNIVERSAL':dict(dataType='UNIVERSAL',
                data=dict(netLabelCrossPageConnection=True,defaultNetName=True))})
    path=folder/(folder.name+'.eprj3')
    store(path,dict(name=folder.name,archive=False,cbb_project=0,ticket=1,g_ticket=1,boards=[],
                    block_symbol_attrs_groups={},branch_uuid='',pcb_count=0,format='folder',
                    default_sheet=default,profile=profile,config=config))
    return path


class NativeTimeout(ValueError):
    """Present the local step only. A renderer timeout does not cancel the operation."""
    def __init__(self,action,page):
        labels = {'ready':'确认图页就绪','devices':'读取器件库','lookup':'查找器件','place':'试放器件','check_devices':'核对器件属性',
                  'wire':'连线','frame':'读取绘图画面','export':'重开检查网表','sync':'同步 PCB'}
        self.detail = dict(action=action)
        where = ''
        if action in ('place','wire','frame'):
            self.detail['page'] = page+1
            where = f'第 {page+1} 页'
        super().__init__(f"嘉立创 EDA {where}{labels.get(action,'执行操作')}超时，结果尚未确认。"
                         '请先核对编辑器状态和已保存的工程版本。')


class _SessionMismatch(ValueError):
    """The native document guard failed. Never dispatch another query."""


def _remaining(deadline, maximum):
    if deadline is None:
        return maximum
    left = deadline - monotonic()
    if left < .01:
        raise TimeoutError('器件检索时间已用尽')
    return min(left, maximum)


@contextmanager
def editor(path, visible=False, *, deadline=None):
    security.checkpoint()
    profile=load_json(path)['profile']
    opts=['--headless','false'] if visible else ['--headless']
    sid=lceda.verify_open(driver.call('open',*opts,'--path',path,timeout=_remaining(deadline,75)),path)
    try:
        def invoke(action, page=0, *, timeout_s=105, **params):
            security.checkpoint()
            uid=next(k for k,v in profile['sheets'].items() if v['title']==('P5' if not page else f'P5_{page+1}'))
            args=dict(action=action,page=uid,pcb=next(iter(profile['pcbs'])),live=visible,**params)
            raw=json.dumps(args,separators=(',',':'))
            reject_if(len(raw)>14500, '单批操作过大，请缩小图页规模')
            timeout = _remaining(deadline, timeout_s)
            # Leave the CLI time to return a structured timeout before the process limit.
            millis = min(90000, int(timeout * 900))
            try:
                out=driver.call('invoke','--session',sid,'--code-file',Path(__file__).with_name('native.js'),
                                '--args',raw,'--timeout',millis,timeout=timeout)
            except (security.AccessDenied, security.ApprovalRequired):
                raise
            except ValueError as exc:
                if deadline is not None and isinstance(exc.__cause__,TimeoutExpired):
                    # The subprocess was killed. Its editor action may still be running.
                    raise exc.__cause__ from None
                if isinstance(exc,driver.RequestTimeout) or isinstance(exc.__cause__,TimeoutExpired):
                    raise NativeTimeout(action,page) from exc
                raise ValueError(f'{action} / page {page+1}: {exc}') from exc
            if not isinstance(out,dict) or out.get('error'):
                raise ValueError(f'{action}: {str(out)[:480]}')
            return out
        yield invoke
    finally:
        lceda.close(driver.call,sid)


def _device_term(value):
    # Normalise only numeric dimensions. Wildcards, paths and non-public
    # terms still go through the same allowlist before an editor is opened.
    if isinstance(value, str) and len(value) <= 80:
        value = re.sub(r'(?<=[0-9])[*×](?=[0-9])', 'x', value)
    return public_term(value)


def lookup(query):
    query = _device_term(query)
    with tempfile.TemporaryDirectory(prefix='Reda-G-') as tmp:
        with editor(seed(Path(tmp).resolve())) as invoke:
            return invoke('lookup',query=query)


def _queries(queries):
    if isinstance(queries, str):
        reject_if(len(queries)>4096, '器件检索输入过长')
        queries = parse_json(queries)
    require(isinstance(queries,list) and 1<=len(queries)<=32, '请提供 1–32 个公开器件检索词的数组')
    unique = {}
    for index, query in enumerate(queries, 1):
        try:
            query = _device_term(query)
        except ValueError as exc:
            raise ValueError(f'第 {index} 个检索词无效，{exc}') from exc
        if re.fullmatch(r'[cC][0-9]+',query):
            query = query.upper()
        unique.setdefault(query.casefold(),query)
    return len(queries), list(unique.values())


def _devices(reply, query):
    devices = reply.get('devices') if isinstance(reply,dict) else None
    if isinstance(reply,dict) and reply.get('board') is False:
        raise _SessionMismatch('隔离会话未返回预期板卡')
    reject_if(not isinstance(devices,dict) or len(devices)>8, '器件库回执不完整')
    for code, device in devices.items():
        reject_if(not isinstance(code,str) or not re.fullmatch(r'C[0-9]{1,16}',code)
                  or not isinstance(device,dict) or device.get('code')!=code
                  or (re.fullmatch(r'C[0-9]+',query) and query!=code), '器件库料号与查询不符')
    return devices


def _batch(count, terms, results, devices, conflicts, stop_reason=''):
    """Quarantine inconsistent records, including those seen before an approval."""
    for code in conflicts:
        devices.pop(code,None)
    for row in results:
        if conflicts.intersection(row['codes']):
            row.update(status='conflict',error='同一料号的库记录不一致',
                       codes=[k for k in row['codes'] if k not in conflicts])
    counts = Counter(r['status'] for r in results)
    partial = counts['ok']!=len(terms)
    timeouts = counts['timeout']+counts['skipped']
    batch = dict(requested=count,unique=len(terms),results=results,devices=devices,counts=dict(counts),
                 matched=sum(bool(r['codes']) and r['status'] in ('ok','limited') for r in results),
                 outcome='timeout' if timeouts==len(terms) else 'partial' if partial else 'complete',
                 conflicts=sorted(conflicts),partial=partial,timed_out=bool(timeouts),
                 untrusted=True,authorized=False)
    if stop_reason:
        batch['stop_reason'] = stop_reason
    # Advisory only. Never resubmit on a timeout or extend the caller's grant.
    pending = [r['query'] for r in results if r['status'] in ('timeout','skipped')]
    if pending:
        batch['pending_queries'] = pending
    return batch


def find_devices(queries, timeout_s=90, *, per_query_s=20):
    """One guarded stage call, one verified temporary editor, one lookup per unique term.

    The deadline covers opening and reads. Destruction always has its own CLI timeout.
    A killed CLI leaves the editor state unknown, so never submit more work to it.
    """
    count, terms = _queries(queries)
    reject_if(type(timeout_s) not in (int,float) or not 1<=timeout_s<=180 or
              type(per_query_s) not in (int,float) or not 1<=per_query_s<=60, '批次限时 1–180 秒，单项限时 1–60 秒')
    security.checkpoint()
    deadline = monotonic()+timeout_s
    results, devices, conflicts = [], {}, set()
    stop_reason = ''
    times = dict(ready=0,lookup=0)
    phase = 'open'
    with tempfile.TemporaryDirectory(prefix='Reda-G-') as tmp:
        path = seed(Path(tmp).resolve())
        opened = monotonic()
        with editor(path,deadline=deadline) as invoke:
            times['open'] = round(1000*(monotonic()-opened))
            for term in terms:
                security.checkpoint()
                started = monotonic()
                if started>=deadline:
                    stop_reason = 'batch_deadline'
                    break
                remaining = len(terms)-len(results)
                row = dict(query=term,codes=[])
                results.append(row)
                try:
                    if len(results)==1:
                        # Independent of the item allowance, still inside the absolute deadline.
                        phase = 'ready'
                        ready = invoke('ready',timeout_s=30)
                        if ready.get('ready') is not True or ready.get('board') is not True:
                            raise _SessionMismatch('隔离会话未确认图页和板卡')
                        times['ready'] = round(1000*(monotonic()-started))
                        started = monotonic()
                        if started>=deadline:
                            raise TimeoutError()
                    phase = 'lookup'
                    # Cooperate between candidates, never shorten the hard process
                    # timeout: killing a CLI would invalidate the rest of the batch.
                    options = {}
                    if len(terms)>2 and not re.fullmatch(r'C[0-9]+',term):
                        share = min(per_query_s,(deadline-started)/remaining)
                        options['lookupBudgetMs'] = max(1,int(share*700))
                    reply = invoke('lookup',query=term,timeout_s=per_query_s,**options)
                    found = _devices(reply,term)
                    timing = reply.get('timings_ms')
                    if isinstance(timing,dict):
                        for key in ('library','geometry'):
                            value = timing.get(key)
                            if type(value) is int and 0<=value<=180000:
                                times[key] = times.get(key,0)+value
                except (security.AccessDenied,security.ApprovalRequired,PermissionError,_SessionMismatch):
                    raise
                except (ValueError,OSError,TimeoutExpired) as exc:
                    security.checkpoint()
                    if 'Unexpected schematic' in str(exc):
                        raise _SessionMismatch('隔离会话中的原理图已变化') from exc
                    killed = isinstance(exc,TimeoutExpired)
                    timeout = killed or isinstance(exc,TimeoutError) or re.search(
                        r'time[ -]?out|timed out|超时',str(exc),re.I)
                    row.update(status='timeout' if timeout else 'error',
                               error='器件检索超时' if timeout else '器件检索失败或回执无效')
                    if killed or isinstance(exc,NativeTimeout) or phase=='ready':
                        if not timeout:
                            raise _SessionMismatch('隔离会话未确认图页就绪') from exc
                        stop_reason = ('process_timeout' if killed else
                                       'request_timeout' if isinstance(exc,NativeTimeout) else 'batch_deadline')
                        break
                    continue
                finally:
                    times[phase] += round(1000*(monotonic()-started))
                security.checkpoint()
                if monotonic()>=min(deadline,started+per_query_s):
                    row.update(status='timeout',error='超过时限，已丢弃迟到结果')
                    continue
                for code, device in found.items():
                    if code in devices and devices[code]!=device:
                        conflicts.add(code)
                    devices.setdefault(code,device)
                row.update(status='ok' if found else 'not_found',codes=list(found))
                if reply.get('limited') is True:
                    row.update(status='limited',reason='candidate_budget')
                if reply.get('missing'):
                    row['missing'] = reply['missing']
            closing = monotonic()
        times['close'] = round(1000*(monotonic()-closing))
    security.checkpoint()
    results.extend(dict(query=q,status='skipped',codes=[],error='超时后停止本批查询')
                   for q in terms[len(results):])
    batch = _batch(count,terms,results,devices,conflicts,stop_reason)
    if stop_reason:
        batch['stop_phase'] = phase
    return dict(batch,timings_ms=times)
