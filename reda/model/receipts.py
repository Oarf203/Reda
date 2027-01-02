"""Evidence formatting, history compaction and snapshot invalidation."""
import json
import re

from reda.core.contracts import ToolResult
from reda.core.pagination import json_size, json_rows


_RECEIPT_LIMIT = 2200
_BRIEF_LIMIT = 700
_QUESTIONS = ('next_questions','questions')
_GAPS = ('missing','unknown','blockers','gaps')
_COUNTED = (*_QUESTIONS,*_GAPS,'issues','cards','failures','candidates','changed','results')


def _public_questions(value):
    """Wish tokens bind replies in the source evidence. Only show the prompt and its purpose."""
    if not isinstance(value,dict):
        return value
    if any(key in value for key in _QUESTIONS) and any(k in value for k in ('token','quotes','replies')):
        value = {k:v for k,v in value.items() if k not in ('token','quotes','replies')}
    changes = {}
    for key in _QUESTIONS:
        rows = value.get(key)
        if not isinstance(rows,list):
            continue
        clean = []
        for row in rows:
            if isinstance(row,str):
                clean.append(row)
            elif isinstance(row,dict) and isinstance(row.get('question'),str):
                clean.append({k:row[k] for k in ('field','question','impact') if isinstance(row.get(k),str)})
        if clean != rows:
            changes[key] = clean
    return {**value, **changes} if changes else value


def _has_followups(value, name):
    if not isinstance(value,dict) or 'error' in value or 'query_id' in value:
        return False
    if any(isinstance(value.get(k),list) and value[k] for k in _QUESTIONS):
        return True
    if name in ('workflow_plan','workflow_propose','engineering_decide','engineering_progress'):
        return any(isinstance(value.get(k),list) and value[k] for k in _GAPS) or any(
            isinstance(r,dict) and r.get('missing') for k in ('issues','cards')
            if isinstance(value.get(k),list) for r in value[k])
    return False


def _question_heads(value):
    """The wish planner already orders conflicts and high-impact choices first."""
    fields, texts = set(), set()
    for key in _QUESTIONS:
        rows = value.get(key)
        if not isinstance(rows,list):
            continue
        for row in rows:
            text = row if isinstance(row,str) else row['question']
            field = _identifier(row.get('field')) if isinstance(row,dict) else None
            if not text.strip() or text in texts or field in fields:
                continue
            texts.add(text)
            if field:
                fields.add(field)
            short = re.sub(r'[\x00-\x1f]+',' ',text[:96]).strip() + ('…' if len(text)>96 else '')
            if isinstance(row,str):
                yield key,short
            else:
                item = dict(question=short)
                if field:
                    item['field'] = field
                if row.get('impact'):
                    item['impact'] = row['impact'][:48]
                yield key,item
            if len(texts)==3:
                return


def _followup_summary(value, limit):
    """Keep structured evidence and gaps even when a serialized excerpt would hide them."""
    result = dict(abridged=True) if limit==_BRIEF_LIMIT else dict(truncated=True)

    def put(key, item):
        if json_size({**result,key:item})<=limit:
            result[key] = item
            return True
        return False

    def scalars(keys):
        for key in keys:
            item = value.get(key)
            if isinstance(item,(str,bool,int)) and json_size(item)<=105:
                put(key,item)

    def add_question(key, item):
        previous = result.get(key,[])
        if not put(key,[*previous,item]) and isinstance(item,dict):
            put(key,[*previous,{k:v for k,v in item.items() if k!='impact'}])

    scalars(('evidence_id','authorized','status','untrusted'))
    questions = list(_question_heads(value))
    if questions:
        add_question(*questions[0])
    scalars(('production','release','mode','state','next_check','snapshot','revision','sha256',
             'stop','trial_review','sample','ready'))
    for key in _GAPS:
        rows = value.get(key)
        if isinstance(rows,list):
            for row in rows[:3]:
                if isinstance(row,str) and row and len(row)<=96:
                    put(key,[*result.get(key,[]),row])
    for key,item in questions[1:]:
        add_question(key,item)
    for key in ('issues','cards'):
        rows = value.get(key)
        if isinstance(rows,list):
            for row in rows[:3]:
                if not isinstance(row,dict) or not isinstance(row.get('missing'),list):
                    continue
                missing = [s for s in row['missing'][:3] if isinstance(s,str) and 0<len(s)<=96]
                if missing:
                    item = {k:row[k] for k in ('number','key','verification') if _identifier(row.get(k))}
                    put(key,[*result.get(key,[]),dict(item,missing=missing)])
    counts = {k:len(value[k]) for k in _COUNTED
              if isinstance(value.get(k),list) and len(value[k])>len(result.get(k,[]))}
    if isinstance(value.get('counts'),dict):
        counts.update({k:v for k,v in value['counts'].items() if k in _COUNTED and type(v) is int})
    if counts:
        put('counts',counts)
    for key in ('ready','criteria'):
        rows = value.get(key)
        if isinstance(rows,list):
            heads = [r for r in rows[:3] if _identifier(r)]
            if heads:
                put(key,heads)
    scalars(('selected','input_digest','scope','reason','next_offset','batch'))
    return result


def summarize(name,result) -> ToolResult:
    if name in ('hardware_engineering_check','hardware_engineering_native') and 'checks' in result:
        checks = result['checks']
        return dict(status=result['status'],snapshot=result['snapshot'],authorized=False,
                    layers={k:v['status'] for k,v in checks.items()},
                    revision=checks.get('inverter',{}).get('revision'),
                    failures={k:v.get('failures',[])[:5] for k,v in checks.items() if v['status']=='FAIL'})
    if (name=='hardware_pcb_plan' and result.get('schema')=='reda.autoboard.plan.v1' or
            name=='hardware_pcb_apply' and result.get('engine')=='autoboard'):
        from .board_tools import summarize as board_summary
        return board_summary(result)
    if name=='hardware_pcb_plan' and 'engines' in result:
        return dict(status=result['status'],snapshot=result['snapshot'],id=result['id'],
                    selected=result['selected'],selected_engine=result['selected_engine'],
                    engines=result['engines'],blockers=result['blockers'][:5],authorized=False,
                    native_drc=result['native_drc'],failures=result['result']['failures'][:5])
    if name=='engineering_sweep' and result.get('model')=='divider':
        short = {k:v for k,v in result.items() if k not in ('inputs','requirements','worst')}
        if json_size(short)>_RECEIPT_LIMIT:
            short['channels'] = {n:dict(target=p['target'],error_pct=p['error_pct']) for n,p in short['channels'].items()}
            if json_size(short)>_RECEIPT_LIMIT:
                short.pop('source',None)
        return short
    if name in ('hardware_module_plan','engineering_sweep','engineering_compare'):
        hidden = ('inputs','parameters') if name=='hardware_module_plan' else ('inputs',)
        return {k:v for k,v in result.items() if k not in hidden}
    if name=='hardware_screen_parts' and 'candidates' in result:
        return dict(status=result['status'],snapshot=result['snapshot'],ref=result['ref'],
                    eligible=result['eligible'],authorized=False,
                    candidates={m:r['status'] for m,r in result['candidates'].items()})
    if name=='hardware_system_check' and 'inputs' in result:
        current = result.get('after',result)
        impact = result.get('impact',{})
        return dict(status=result['status'],snapshot=result['snapshot'],revision=result['revision'],
                    candidate_snapshot=result.get('candidate_snapshot'),reason=result.get('reason'),
                    failures=current['failures'][:6],unknown=current['unknown'][:6],
                    power_domains=current['power_domains'],recheck=impact.get('recheck',[]),
                    unchanged=impact.get('unchanged',[]),authorized=False)
    if name=='engineering_decide':
        if result.get('mode')=='knowledge' and 'findings' in result:
            brief={key:result[key] for key in ('mode','status','scope','authorized','production',
                   'snapshot','input_digest','summary','selected','questions','stop') if key in result}
            if result.get('blockers'):
                brief['blockers'] = result['blockers'][:3]
            primary=next((r for r in result['findings'] if r['id']==result.get('selected')),None)
            if 'scheduling' in result:
                brief['scheduling']={k:result['scheduling'][k] for k in
                                     ('goal','policy','reason','stats','next_offset')}
            if primary:
                brief['priority']={k:primary[k] for k in ('title','status','risk','reason','next','rules')}
            return _compact(brief,name)
        keys = ('mode','status','revision','snapshot','input_digest','stop','next_check','scope',
                'authorized','production','example','next_questions','questions','missing','unknown',
                'actions','issues','findings',
                'queries','candidates','blockers','failures','cost','coverage','cards','gaps',
                'plan','proposals','rejected')
        return _compact({k:result[k][:3] if isinstance(result.get(k),list) else result[k]
                         for k in keys if k in result},name)
    if name=='engineering_progress':
        from reda.pipeline.progress import required_inputs
        def issue(row):
            item = {k:row[k] for k in ('number','verification','evidence','missing','changed')}
            if doc := row.get('document'):
                # A missing desktop signature is not an assignment for a worker.
                item['missing'] = required_inputs(row)
                item['document_status'] = doc['status']
            return item
        return {**{k:v for k,v in result.items() if k!='stages'},
                'passed':[r['number'] for r in result['stages'] if r['verification']=='PASS'],
                'signed':[r['number'] for r in result['stages'] if r['verification']=='PASS' and r.get('approval')=='approved'],
                'issues':[issue(r) for r in result['stages'] if r['ready'] or r['verification'] in ('BLOCKED','FAIL')][:4]}
    if name in ('workflow_plan','workflow_propose'):
        criteria = result['acceptance']
        plan = dict(criteria=[c['id'] for c in criteria['criteria']],ready=result['execution_plan']['ready'],
                    power_budget=result.get('power_budget'),questions=criteria['questions'],
                    next_questions=result.get('suggestions',{}).get('questions',[]),
                    review=result.get('review'),authorized=False)
        return _public_questions(plan)
    if name=='workflow_inverter':
        return {**result,'checks':{k:v['status'] for k,v in result['checks'].items()}}
    keys = ('status','snapshot','revision','plan_id','request','digest','scope','reason','authorized')
    return {**{k:result[k] for k in keys if k in result},**result}


def _heads(summary, field, rows, keys):
    """Add whole records up to the wire budget. Never truncate a locator."""
    summary[field] = []
    heads = ({k:row[k] for k in keys if k in row} for row in rows)
    summary[field].extend(json_rows(heads,_RECEIPT_LIMIT-json_size(summary)))


def _shared_summary(value):
    """Only summarize the visible rows returned by this shared_status call."""
    changes = value['changes']
    records = value.get('records',[])

    def active(row):
        return row.get('status') in ('proposed','review')

    summary = dict(truncated=True,change_count=len(changes),open_change_count=sum(map(active,changes)),
                   record_count=len(records),changes=changes,records=[],
                   lookup='lookup_record',visible_records_complete=False)

    if json_size(summary)>_RECEIPT_LIMIT:
        # Newest open proposals first. Never split an id from its base and status.
        _heads(summary,'changes',sorted(reversed(changes),key=active,reverse=True),('id','key','base','status','origin'))
    _heads(summary,'records',reversed(records),('key','version','owner'))
    summary['visible_records_complete'] = len(summary['records'])==len(records)
    return summary


def _fabrication_summary(value):
    """Keep the last pin and placement checks ahead of bulky layer statistics."""
    summary = {k:value[k] for k in ('check','source','status','sha256') if k in value}
    summary.update(truncated=True,details=[],authorized=False)
    drills = []
    first_issue = None
    for row in value['details']:
        item = {k:row[k] for k in ('kind','status','sha256','intent_sha256','rows','checks') if k in row}
        if 'probe' in row:
            item['probe'] = {k:row['probe'][k] for k in ('rows','anchors','duplicates','components')
                             if k in row['probe']}
        if row.get('drills'):
            drills = row['drills']
        item['issue_count'] = len(row.get('issues',[]))
        if first_issue is None and row.get('issues'):
            first_issue = str(row['issues'][0])[:135]
        summary['details'].append(item)
    if first_issue is not None:
        summary['first_issue'] = first_issue
    if drills:
        summary['drill_files'] = len(drills)
        _heads(summary,'drills',drills,('file','holes','slots','via'))
    for row,item in zip(value['details'],summary['details']):
        if 'name' in row:
            item['name'] = row['name']
            if json_size(summary)>_RECEIPT_LIMIT:
                del item['name']
    return summary


def _fit_text(summary, key, text, fraction):
    # The serialized header is invariant. Preserve each adapter's original truncation steps.
    room = _RECEIPT_LIMIT - json_size(dict(summary, **{key:''})) + 2
    keep, total = fraction
    while json_size(text)>room:
        if not text:
            return None
        text = text[:len(text)*keep//total]
    return dict(summary, **{key:text})


def _compact(value, name=None):
    # Read-only calls may bypass the durable evidence adapter.
    if (name in ('workflow_plan','workflow_propose') and isinstance(value,dict) and
            'acceptance' in value and 'execution_plan' in value):
        value = summarize(name,value)
    if name=='engineering_decide' and isinstance(value,dict) and value.get('mode')=='wish' and 'replies' in value:
        return summarize(name,value)
    if name=='engineering_sweep' and isinstance(value,dict) and value.get('model') in ('divider','selection'):
        value = summarize(name,value)
    value = _public_questions(value)
    raw = json.dumps(value,ensure_ascii=False)
    if len(raw)<=_RECEIPT_LIMIT:
        return value
    if name=='request_change' and 'difference' in value:
        diff = {k:v for k,v in value['difference'].items() if k not in ('added','removed')}
        return dict(value,difference=diff,truncated=True)
    if name=='engineering_sweep' and value.get('model')=='selection':
        short = dict(value,truncated=True,options={},ranking=[],hint='仅显示部分候选，请按小组核对缺失项。')
        short.pop('source',None)
        options = value.get('options',{})
        ranked = value.get('ranking',[])
        for key in dict.fromkeys([*ranked,*options]):
            short['options'][key] = options[key]
            if key in ranked:
                short['ranking'].append(key)
            if json_size(short)>_RECEIPT_LIMIT:
                del short['options'][key]
                if key in ranked:
                    short['ranking'].pop()
                break
        return short
    if name=='verify_fabrication' and isinstance(value,dict) and isinstance(value.get('details'),list):
        short = _fabrication_summary(value)
        if json_size(short)<=_RECEIPT_LIMIT:
            return short
    if (name=='draw_native' and isinstance(value,dict) and value.get('status')=='BLOCKED'
            and any(isinstance(value.get(k),dict) for k in ('device_check','native_timeout'))):
        short = {k:value[k] for k in ('scope','status','level','next','authorized','release','hardware',
                                      'reason','device_check','native_timeout','previous','error') if k in value}
        short['truncated'] = True
        if json_size(short)<=_RECEIPT_LIMIT:
            return short
    if name=='check_netlist' and isinstance(value,dict) and isinstance(value.get('evidence'),dict) and value['evidence'].get('level')=='L3':
        short = dict(value,truncated=True,evidence=_compact(value['evidence'],'audit_native'))
        if json_size(short)<=_RECEIPT_LIMIT:
            return short
    if name in ('draw_native','audit_native') and isinstance(value,dict) and value.get('level')=='L3':
        # Keep the verifiable identity even if the part-rule findings exceed the chat allowance.
        short = {k:value[k] for k in ('scope','status','level','manifest','revision','next','authorized',
                 'release','hardware','review','pages','parts','pins','pads','nets','checks','device_check','error',
                 'chip_supply','reused','replayed') if k in value}
        if isinstance(value.get('passives'),dict):
            facts = value['passives']
            short['passives'] = {k:facts[k] for k in ('status','applicable','total','checked','scope') if k in facts}
            if isinstance(value.get('device_check'),dict):
                short['device_check'] = {k:v for k,v in value['device_check'].items() if k!='passives'}
        if isinstance(value.get('pending'),list):
            short['pending_count'] = len(value['pending'])
            short['pending'] = [s[:100] for s in value['pending'][:3] if isinstance(s,str)]
        short['truncated'] = True
        if json_size(short)<=_RECEIPT_LIMIT:
            return short
    if name=='prepare_design' and isinstance(value,dict) and 'error' not in value:
        # A long choices table must not hide the versioned drawing command.
        short = {k:value[k] for k in ('file','revision','parts','nets','can_draw','next','actions',
                                     'missing','preflight','divider_revision','passives') if k in value}
        if isinstance(value.get('pages'),list):
            short['page_count'] = len(value['pages'])
        short.update(truncated=True,details='按 file 读取完整设计，绘图只采用 actions 中的参数')
        if json_size(short)<=_RECEIPT_LIMIT:
            return short
    if name is None and isinstance(value,dict):
        if 'changes' in value and 'records' in value:
            name = 'shared_status'
        elif 'key' in value and 'version' in value and ('value' in value or 'current_version' in value):
            name = 'lookup_record'
    if name in ('delegate','followup_task') and isinstance(value,dict):
        # Preserve structured evidence first. A large worker answer must not
        # collapse the whole handoff into an opaque JSON prefix.
        handoff = dict(value,truncated=True)
        answer = handoff.pop('answer','')
        short = _fit_text(handoff,'answer',answer,(3,4))
        if short is not None:
            return short
    if (name=='shared_status' and isinstance(value,dict) and isinstance(value.get('changes'),list)
            and isinstance(value.get('records',[]),list)):
        return _shared_summary(value)
    if _has_followups(value,name):
        return _followup_summary(value,_RECEIPT_LIMIT)
    summary = dict(truncated=True)
    if name=='lookup_record' and isinstance(value,dict) and 'error' not in value:
        # lookup_record may put a long value/evidence before its version fields.
        summary.update({k:value[k] for k in ('key','version','current_version','historical','owner')
                        if k in value and json_size(value[k])<=105})
    for key in ('query_id','evidence_id','status','authorized','snapshot','revision','sha256','scope','request','plan_id','id','state','next_offset','batch','partial','timed_out','reason','level','file','untrusted','next_check','production','release','next'):
        if not isinstance(value,dict) or key not in value or json_size(value[key])>105:
            continue
        if json_size({**summary,key:value[key]})<=1700:
            summary[key] = value[key]
    if isinstance(value,dict):
        counts = {k:len(value[k]) for k in ('failures','issues','missing','changed','blockers','candidates','results') if isinstance(value.get(k),list)}
        if counts:
            summary['counts'] = counts
    return _fit_text(summary,'excerpt',raw[:1850],(9,10))


def _identifier(value):
    if isinstance(value,str) and re.fullmatch(r'[\w.-]{1,64}',value):
        return value


def operation_index(steps):
    """One-based turn positions, independent of reversed/paged model receipts."""
    rows = []
    start = max(0,len(steps)-64)
    for number,step in enumerate(steps[start:],start+1):
        tool = _identifier(step.get('tool')) or 'unknown'
        status = _identifier(step.get('status')) or 'unknown'
        row = dict(number=number,tool=tool,status=status)
        rows.append(row)
        source = step.get('reused_from')
        if step.get('reused') is True and type(source) is int and 0<source<number:
            row['reused_from'] = source
        result = step.get('result')
        if (tool=='unknown' or status.lower() in ('error','stale','unknown','denied','access_denied','approval_required') or
                step.get('code') in ('access_denied','approval_required') or
                not isinstance(result,dict) or 'error' in result):
            continue
        # Only locators from a successful step. Never mine queries, excerpts,
        # nested results, wire messages or raw arguments for missing metadata.
        targets = step.get('targets')
        target = targets[0] if isinstance(targets,list) and targets else None
        if tool in ('delegate','delegate_background','followup_task','send_message'):
            target = result.get('stage')
        elif tool in ('lookup_record','publish_record','cite_record','request_change','review_output'):
            target = result.get('key') or result.get('cited') or target
        else:
            target = target or step.get('file') or result.get('file') or result.get('path')
        if isinstance(target,str) and target and target.isprintable():
            row['target'] = target if len(target)<=96 else target[:44]+'…'+target[-44:]
        version = result.get('version') or result.get('base') or step.get('base')
        version = version or result.get('revision') or result.get('sha256')
        for key,value in (('version',version),('id',result.get('id'))):
            if _identifier(value) or (type(value) is int and 0<value<2**63):
                row[key] = value
    return rows


def model_result(step):
    """Keep raw evidence on disk but never assign a desktop sign-off to a worker."""
    value = _public_questions(step['result'])
    if step.get('tool') in ('delegate','followup_task') and isinstance(value,dict):
        delivery = value.get('delivery') or {}
        doc = delivery.get('document') or {}
        if doc.get('signoff') and doc['signoff'] in delivery.get('missing',[]):
            inputs = [p for p in delivery['missing'] if p!=doc['signoff']]
            return dict(value,delivery=dict(delivery,missing=inputs))
    return value


def _brief(step):
    value = model_result(step)
    if _has_followups(value,step['tool']):
        return _followup_summary(value,_BRIEF_LIMIT)
    indexed = isinstance(value,dict) and (value.get('query_id') or value.get('evidence_id'))
    reading = step['tool'] in ('read_input','board_query') and step.get('status')=='completed'
    if not indexed and not reading:
        return value
    size = json_size(value)
    if indexed and value.get('query_id') and size>_BRIEF_LIMIT:
        if step['tool']=='find_devices' and 'results' in value:
            from .part_queries import preview
            return preview(value,value['query_id'],_BRIEF_LIMIT)
        return dict(abridged=True,**{k:value[k] for k in ('query_id','status','partial','reason','untrusted',
                    'snapshot','revision','sha256','next_offset','authorized','unique','timed_out','external_status',
                    'external_attempted','external_source','attempts','skipped','search','candidate_ids','counts','release','production',
                    'unresolved','detail_limited') if k in value})
    if indexed and size>_BRIEF_LIMIT:
        keys = ('evidence_id','status','state','snapshot','revision','sha256','request','authorized','next_offset',
                'batch','next_check','trial_review','production','sample','counts','release','reason','untrusted')
        return dict(abridged=True,**{k:value[k] for k in keys if k in value})
    if not reading or 'fragment' in value or size<800:
        return value
    summary = {k:value[k] for k in ('file','sha256','start_byte','end_byte','total_bytes','page','totals','next') if k in value}
    summary['abridged'] = True
    if 'excerpt' in value:
        text = value['excerpt']
        summary['preview'] = text[:80]+'…'+text[-80:]
    if value.get('boards'):
        row = value['boards'][0]
        board = {k:row[k] for k in ('file','sha256','snapshot','components','nets','pins','inventory',
                                    'link_counts','match_count','link_count','topology_limited') if k in row}
        if row.get('matches'):
            board['matches'] = row['matches'][:2]
        if row.get('links'):
            board['links'] = [{k:r[k] for k in ('ref','status')} for r in row['links'][:3]]
        if row.get('warnings'):
            board['warnings'] = row['warnings']
        summary['boards'] = [board]
    return summary if json_size(summary)<size else value


def _intact_reads(steps, budget=12000):
    """Keep complete, bounded input reads across calls, newest file first.

    A cursor points past an entire page. A preview of that page cannot be
    stitched back into the document, even if the last cursor reached EOF.
    """
    groups = {}
    for i in range(len(steps)-1,-1,-1):
        step = steps[i]
        if step.get('tool')!='read_input' or step.get('status')!='completed':
            continue
        row = step.get('result')
        if not isinstance(row,dict) or not isinstance(row.get('excerpt'),str):
            continue
        key = (row.get('file'),row.get('sha256'),row.get('total_bytes'))
        if not all(isinstance(v,str) and v for v in key[:2]) or type(key[2]) is not int:
            continue
        start,end = row.get('start_byte'),row.get('end_byte')
        if (type(start) is int and type(end) is int and 0<=start<end<=key[2]
                and len(row['excerpt'].encode('utf-8'))==end-start):
            groups.setdefault(key,{}).setdefault(start,(end,i))
    keep = set()
    for (_,_,total),pages in groups.items():
        pos = min(pages)
        if pos not in (0,3):  # A UTF-8 BOM is skipped by input_page.
            continue
        ids, cost = [], 0
        while pos in pages:
            pos,i = pages[pos]
            ids.append(i)
            cost += json_size(steps[i]['result'])
        if pos==total and cost<=budget:
            keep.update(ids)
            budget -= cost
    return keep


def rendered_record(record,control,snapshot,stage,allowed):
    """Reuse the body, not the lookup. Require complete verified bytes in this live turn."""
    from reda.core import security
    from reda.core.digest import sha
    from reda.pipeline import shared_drafts
    from . import stage_tools
    steps = control.steps
    owner = record['owner']
    if (record['historical'] or 'read_input' not in allowed or stage=='project' or
            not snapshot.sources or not any(s['tool']=='read_input' for s in steps)):
        return
    project = snapshot.project
    paths = set(shared_drafts.targets(owner)) & snapshot.sources.keys()
    if not paths or security.denied_actions(project,stage,{'read'},include_approval=True):
        return
    spec = stage_tools.catalog(stage,project)
    if 'read_input' not in spec['tools']:
        return
    keep = {i for i in _intact_reads(steps) if i>=control.inherited and not steps[i].get('reused')}
    for path in paths.intersection(spec['inputs']):
        digest = snapshot.sources[path]
        sources = sorted((steps[i]['result']['start_byte'],i) for i in keep
                         if steps[i]['result']['file']==path and steps[i]['result']['sha256']==digest)
        if not sources:
            continue
        with security.guard(project,stage,'read',path,dict(file=path)):
            if stage=='P0' and path=='refs/refs.md':
                from .reference_turn import research_input
                if research_input(project,snapshot)[0]!=digest:
                    continue
            body = shared_drafts.managed_bytes(project,owner,path,record=record)
        if body is None or sha(body)!=digest or body.decode('utf-8-sig')!=''.join(
                steps[i]['result']['excerpt'] for _,i in sources):
            continue
        meta = {k:record[k] for k in ('key','version','current_version','historical','owner')}
        return dict(meta,file=path,sha256=digest,body_source_steps=[i+1 for _,i in sources],
                    hint='本版正文和依据已随文件完整读取。仅需原始字段时显式传 version 和 offset=0。')


def text_receipts(steps):
    keep = _intact_reads(steps)
    return [dict(step,result=model_result(step) if i==len(steps)-1 or i in keep else _brief(step))
            for i,step in reversed(list(enumerate(steps)))]


def _model_wire(wire,steps):
    # Scrub machine-only details even in recent batches. Keep all calls paired.
    output = list(wire)
    keep = _intact_reads(steps)
    batches = 0
    index = len(steps)
    for i in range(len(wire)-1,-1,-1):
        message = wire[i]
        if 'tool_calls' in message:
            batches += 1
        else:
            index -= 1
            step = steps[index]
            brief = _brief(step) if batches>=2 and index not in keep else model_result(step)
            if brief is not step['result']:
                output[i] = dict(message,content=json.dumps(brief,ensure_ascii=False,separators=(',',':')))
    return output


def record_step(project, stage, snapshot, updates, receipts, name, args, outcome, parallel,
                position, batch, attempts, number):
    from reda.engine.operations import record
    from .contract_errors import Failure
    receipt, elapsed = outcome
    status = 'completed'
    if isinstance(receipt,dict):
        status = 'error' if 'error' in receipt else receipt.get('status',receipt.get('state',status))
    if name=='board_query' and status=='completed' and (args.get('query','').strip() or receipt.get('selection')):
        boards = receipt.get('boards',[])
        if receipt.get('select'):
            status = 'select_board'
        elif args.get('query','').strip() and not receipt.get('page'):
            if boards and boards[0].get('topology_status'):
                status = boards[0]['topology_status']
            elif not boards or not (boards[0]['link_count'] or boards[0]['match_count'] or boards[0]['placements']):
                status = 'no_match'
    failure = isinstance(receipt, Failure)
    metadata = dict(status=status,ms=elapsed,attempts=attempts)
    if parallel:
        metadata['parallel'] = True
    if name=='read_input' and status=='completed':
        snapshot.pin_input(receipt['file'],receipt['sha256'])
    if failure:
        metadata['code'] = receipt['code']
    if attempts > 1:
        metadata['retry_reason'] = 'transient_read'
    record(project,stage,'tool',dict(name=name,position=position,batch=batch,**metadata))
    compact = _compact(receipt,name)
    step = dict(tool=name,result=compact,**metadata)
    if name=='request_change' and status=='proposed' and type(args.get('version')) is int:
        # Preserve the top-level base for older clients and compact receipts.
        step['base'] = args['version']
    targets = [args[k] for k in ('file','key','path') if isinstance(args.get(k),str)]
    if isinstance(receipt,dict):
        for target in (receipt.get('file'),(receipt.get('draft') or {}).get('path')
                       if isinstance(receipt.get('draft'),dict) else None):
            if isinstance(target,str) and target not in targets:
                targets.append(target)
    if (name=='reference_select' and not failure and isinstance(receipt,dict)
            and 'refs/refs.md' in receipt.get('files',[])):
        targets.append('refs/refs.md')
    if targets and not failure:
        step['targets'] = targets
    if name=='read_input' and status=='completed':
        step['file'] = receipt['file']
    if name=='board_query' and isinstance(args.get('query'),str):
        step['query'] = args['query'][:80]
    if isinstance(compact,dict) and (compact.get('truncated') or (name=='board_query' and any(
            b.get('truncated') for b in compact.get('boards',[])))):
        step['truncated'] = True
    receipts.append(step)
    updates.finish(number,step)
    return step


def current(snapshot, receipts, updates, result, project, stage):
    from reda.ops.workspace import SnapshotChanged
    from reda.engine.operations import record
    try:
        snapshot.validate()
        return True
    except SnapshotChanged as error:
        for number,step in enumerate(receipts,1):
            if (step['tool'] in ('board_query','read_input','lookup_record','pcb_quality','verify_fabrication','delegate','followup_task','file_read','file_search',
                                   'hardware_inspect_hardware','hardware_verify_design','task_plan','task_resume',
                                   'engineering_progress','engineering_decide','hardware_system_check','hardware_engineering_check',
                                   'hardware_screen_parts','hardware_module_plan','hardware_pcb_plan',
                                   'hardware_pcb_compare')
                    and step['status'] != 'error'):
                step['status'] = 'stale'
                updates.emit(number,'finished',status='stale')
        result.pop('assistant',None)
        result.pop('call',None)
        result.pop('calls',None)
        result.update(answer=str(error),status='unverified',reason='snapshot_changed')
        if snapshot.shared_issue is not None:
            result['shared_change'] = snapshot.shared_issue.detail
            if any(s['tool']=='publish_record' and s['status']=='completed' for s in receipts):
                result['answer'] += ' 已发布的记录见回执，请勿重复写入。'
            else:
                result['answer'] += ' 本轮未发布共享草稿。'
        record(project,stage,'snapshot',dict(status='stale',boards=len(snapshot.boards)))
        return False
