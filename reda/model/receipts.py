"""Evidence formatting, history compaction and snapshot invalidation."""
import json

from reda.core.contracts import ToolResult


def summarize(name,result) -> ToolResult:
    if name in ('workflow_plan','workflow_propose'):
        criteria = result['acceptance']
        return dict(criteria=[c['id'] for c in criteria['criteria']],ready=result['execution_plan']['ready'],
                    power_budget=result.get('power_budget'),questions=criteria['questions'],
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
    for key in ('evidence_id','status','authorized','snapshot','revision','request','plan_id','id','state','next_offset'):
        if isinstance(value,dict) and key in value and len(json.dumps(value[key],ensure_ascii=False))<=105:
            summary[key] = value[key]
    summary['excerpt'] = raw[:1850]
    while len(json.dumps(summary,ensure_ascii=False))>2200:
        summary['excerpt'] = summary['excerpt'][:len(summary['excerpt'])*9//10]
    return summary


def _brief(step):
    value = step['result']
    if isinstance(value,dict) and value.get('evidence_id') and len(json.dumps(value,ensure_ascii=False))>700:
        keys = ('evidence_id','status','state','snapshot','revision','sha256','request','authorized','next_offset')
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
                    output[i] = dict(message,content=json.dumps(brief,ensure_ascii=False))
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
            if (step['tool'] in ('board_query','read_input','pcb_quality','delegate','file_read','file_search',
                                 'hardware_inspect_hardware','hardware_verify_design','task_plan','task_resume')
                    and step['status'] != 'error'):
                step['status'] = 'stale'
                updates.emit(number,'finished',status='stale')
        result.pop('assistant',None)
        result.pop('call',None)
        result.pop('calls',None)
        result.update(answer=str(error),status='unverified',reason='snapshot_changed')
        record(project,stage,'snapshot',dict(status='stale',boards=len(snapshot.boards)))
        return False
