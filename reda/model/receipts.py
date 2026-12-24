"""Evidence formatting, history compaction and snapshot invalidation."""
import json

from reda.core.contracts import ToolResult


def summarize(name,result) -> ToolResult:
    if name in ('hardware_engineering_check','hardware_engineering_native') and 'checks' in result:
        checks = result['checks']
        return dict(status=result['status'],snapshot=result['snapshot'],authorized=False,
                    layers={k:v['status'] for k,v in checks.items()},
                    revision=checks.get('inverter',{}).get('revision'),
                    failures={k:v.get('failures',[])[:5] for k,v in checks.items() if v['status']=='FAIL'})
    if name=='hardware_pcb_plan' and 'engines' in result:
        return dict(status=result['status'],snapshot=result['snapshot'],id=result['id'],
                    selected=result['selected'],selected_engine=result['selected_engine'],
                    engines=result['engines'],blockers=result['blockers'][:5],authorized=False,
                    native_drc=result['native_drc'],failures=result['result']['failures'][:5])
    if name=='hardware_module_plan':
        return {k:v for k,v in result.items() if k not in ('inputs','parameters')}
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
    if name in ('engineering_sweep','engineering_compare'):
        return {k:v for k,v in result.items() if k!='inputs'}
    if name=='engineering_decide':
        if result.get('mode')=='knowledge' and 'findings' in result:
            brief={key:result[key] for key in ('mode','status','scope','authorized','production',
                   'snapshot','input_digest','summary','selected','questions','stop') if key in result}
            primary=next((r for r in result['findings'] if r['id']==result.get('selected')),None)
            if 'scheduling' in result:
                brief['scheduling']={k:result['scheduling'][k] for k in
                                     ('goal','policy','reason','stats','next_offset')}
            if primary:
                brief['priority']={k:primary[k] for k in ('title','status','risk','reason','next','rules')}
            return _compact(brief)
        keys = ('mode','status','revision','snapshot','input_digest','stop','next_check','scope',
                'authorized','production','example','questions','unknown','actions','issues','findings',
                'queries','candidates','blockers','failures','cost','coverage','cards','gaps',
                'plan','proposals','rejected')
        return _compact({k:result[k][:3] if isinstance(result.get(k),list) else result[k]
                         for k in keys if k in result})
    if name=='engineering_progress':
        return {**{k:v for k,v in result.items() if k!='stages'},
                'issues':[{k:r[k] for k in ('number','verification','evidence','missing','changed')}
                          for r in result['stages'] if r['ready'] or r['verification'] in ('BLOCKED','FAIL')][:4]}
    if name in ('workflow_plan','workflow_propose'):
        criteria = result['acceptance']
        return dict(criteria=[c['id'] for c in criteria['criteria']],ready=result['execution_plan']['ready'],
                    power_budget=result.get('power_budget'),questions=criteria['questions'],
                    next_questions=result.get('suggestions',{}).get('questions',[]),
                    review=result.get('review'),authorized=False)
    if name=='workflow_inverter':
        return {**result,'checks':{k:v['status'] for k,v in result['checks'].items()}}
    keys = ('status','snapshot','revision','plan_id','request','digest','scope','reason','authorized')
    return {**{k:result[k] for k in keys if k in result},**result}


def _compact(value):
    raw = json.dumps(value,ensure_ascii=False)
    if len(raw)<=2200:
        return value
    summary = dict(truncated=True)
    for key in ('query_id','evidence_id','status','authorized','snapshot','revision','sha256','scope','request','plan_id','id','state','next_offset','batch','partial','timed_out','reason','level','file','untrusted','next_check','production','release','next'):
        if not isinstance(value,dict) or key not in value or len(json.dumps(value[key],ensure_ascii=False))>105:
            continue
        if len(json.dumps({**summary,key:value[key]},ensure_ascii=False))<=1700:
            summary[key] = value[key]
    if isinstance(value,dict):
        counts = {k:len(value[k]) for k in ('failures','issues','missing','changed','blockers','candidates','results') if isinstance(value.get(k),list)}
        if counts:
            summary['counts'] = counts
    summary['excerpt'] = raw[:1850]
    while len(json.dumps(summary,ensure_ascii=False))>2200:
        summary['excerpt'] = summary['excerpt'][:len(summary['excerpt'])*9//10]
    return summary


def _brief(step):
    value = step['result']
    if isinstance(value,dict) and value.get('query_id') and len(json.dumps(value,ensure_ascii=False))>700:
        if step['tool']=='find_devices' and 'results' in value:
            from .part_queries import preview
            return preview(value,value['query_id'],700)
        return dict(abridged=True,**{k:value[k] for k in ('query_id','status','partial','reason','untrusted',
                    'snapshot','revision','sha256','next_offset','authorized','unique','timed_out','external_status',
                    'external_attempted','counts','release','production','unresolved','detail_limited') if k in value})
    if isinstance(value,dict) and value.get('evidence_id') and len(json.dumps(value,ensure_ascii=False))>700:
        keys = ('evidence_id','status','state','snapshot','revision','sha256','request','authorized','next_offset',
                'batch','next_check','trial_review','production','sample','counts','release','reason','untrusted')
        return dict(abridged=True,**{k:value[k] for k in keys if k in value})
    if (step['tool'] not in ('read_input','board_query') or step['status']!='completed'
            or 'fragment' in value or len(json.dumps(value,ensure_ascii=False))<800):
        return value
    summary = {k:value[k] for k in ('file','sha256','start_byte','end_byte','total_bytes','page','totals','next') if k in value}
    summary['abridged'] = True
    if 'excerpt' in value:
        text = value['excerpt']
        summary['preview'] = text[:80]+'…'+text[-80:]
    if value.get('boards'):
        row = value['boards'][0]
        board = {k:row[k] for k in ('file','snapshot','link_counts','match_count','link_count','topology_limited') if k in row}
        if row.get('matches'):
            board['matches'] = row['matches'][:2]
        if row.get('links'):
            board['links'] = [{k:r[k] for k in ('ref','status')} for r in row['links'][:3]]
        if row.get('warnings'):
            board['warnings'] = row['warnings']
        summary['boards'] = [board]
    if len(json.dumps(summary,ensure_ascii=False))>=len(json.dumps(value,ensure_ascii=False)):
        return value
    return summary


def _model_wire(wire,steps):
    # Retain both recent batches intact; never drop a call or orphan its result.
    output = list(wire)
    batches = 0
    index = len(steps)
    for i in range(len(wire)-1,-1,-1):
        message = wire[i]
        if 'tool_calls' in message:
            batches += 1
        else:
            index -= 1
            if batches>=2:
                brief = _brief(steps[index])
                if brief is not steps[index]['result']:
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
    if name=='board_query' and status=='completed' and args.get('query','').strip():
        boards = receipt['boards']
        if receipt.get('select'):
            status = 'select_board'
        elif not receipt.get('page'):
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
    compact = _compact(receipt)
    step = dict(tool=name,result=compact,**metadata)
    targets = [args[k] for k in ('file','key','path') if isinstance(args.get(k),str)]
    if isinstance(receipt,dict):
        for target in (receipt.get('file'),(receipt.get('draft') or {}).get('path')
                       if isinstance(receipt.get('draft'),dict) else None):
            if isinstance(target,str) and target not in targets:
                targets.append(target)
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
            if (step['tool'] in ('board_query','read_input','lookup_record','pcb_quality','delegate','file_read','file_search',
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
        record(project,stage,'snapshot',dict(status='stale',boards=len(snapshot.boards)))
        return False
