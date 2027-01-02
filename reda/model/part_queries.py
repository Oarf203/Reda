"""Reuse only validated device rows from this turn. Never start or retry a query here."""
import json
from collections import Counter

from reda.core import security
from reda.core.pagination import json_size
from reda.core.arguments import InvalidArguments
from reda.schematic import native


def device_index(history):
    """Quarantine disagreements even when the caller names only the earlier batch."""
    known,conflicts = {},set()
    for batch in history.values():
        conflicts.update(batch['conflicts'])
        for code,device in batch['devices'].items():
            if known.setdefault(code,device)!=device:
                conflicts.add(code)
    return known,conflicts


def detail(pages,steps,args,allowed):
    """Called inside the normal read guard. Never treat an isolated last page as complete."""
    key,code,offset = args['query_id'],args.get('code','').strip().upper(),args.get('offset',0)
    history = pages.device_history() if code else {}
    batch = history.get(key)
    if not batch:
        return pages.detail(**args),None
    _,conflicts = device_index(history)
    if code in conflicts:
        raise InvalidArguments('本轮器件库记录冲突，请核实 '+code)
    device = batch['devices'].get(code)
    if not device:
        raise InvalidArguments('此批次没有这个器件')
    read,verified = {},set()
    for i,step in enumerate(steps,1):
        if (step['tool']=='query_detail' and step['status']=='completed' and not step.get('reused')
                and not step.get('replayed') and not step.get('truncated') and (row:=step['result']).get('query_id')==key
                and row.get('code') in batch['devices'] and 'offset' in row and 'next_offset' in row and 'sha256' in row):
            item = row['code']
            if (item,row['sha256']) not in verified:
                if not pages.matches_detail(batch['devices'][item],row['sha256']):
                    raise InvalidArguments('本轮查料详情已变化，请核对料号和来源')
                verified.add((item,row['sha256']))
            read[item,row['offset']] = i,row
    source,previous = read.get((code,offset),(None,None))
    if source:
        row = {k:previous[k] for k in ('query_id','code','offset','next_offset','sha256')}
        row.update(untrusted=True,authorized=False,reused_from=source)
    else:
        row = dict(pages.detail(key,code,offset),offset=offset)
        read[code,offset] = (None,row)
    if batch['partial'] or batch['devices'].keys() & conflicts:
        return row,source
    complete,missing = [],{}
    for item,part in batch['devices'].items():
        pos = 0
        while (item,pos) in read:
            end = read[item,pos][1]['next_offset']
            if end is None:
                fields = ('code','pins','source','mpn','package','device','symbol','footprint','library','box')
                if gaps:=[k for k in fields if not part.get(k)]:
                    missing[item] = gaps
                else:
                    complete.append(item)
                break
            if type(end) is not int or end<=pos:
                break
            pos = end
    row.update(read_count=len(complete),candidate_count=len(batch['devices']))
    if len(complete)+len(missing)==len(batch['devices']):
        if not missing and 'prepare_design' in allowed and 'find_devices' in allowed:
            row['next_action'] = 'prepare_design'
        # The query index still names every code. Keep the detail page and its offset intact.
        for field,values in (('missing_fields',missing),('candidates',complete)):
            if values and json_size(dict(row,**{field:values}))<=2100:
                row[field] = values
    return row,source


def lookup(project, stage, args, history, execute):
    """execute goes through the normal stage guard, with only the missing public terms."""
    try:
        count, terms = native._queries(args['queries'])
    except ValueError as exc:
        raise InvalidArguments(str(exc)) from exc
    if not history:
        return execute(args)

    # This is a local detail read, not an authorization for an editor session.
    rows = {}
    with security.guard(project,stage,'read','query_detail',list(history)):
        known,conflicts = device_index(history)
        for key, batch in history.items():
            for row in batch['results']:
                if row['status'] not in ('ok','limited') or not row['codes']:
                    continue
                if row['status']=='ok':
                    rows[row['query'].casefold()] = dict(row,from_query_id=key)
                for code in row['codes']:
                    rows[code.casefold()] = dict(status='ok',codes=[code],from_query_id=key)
    hits, pending = {}, []
    for term in terms:
        row = rows.get(term.casefold())
        if row and all(c in known and c not in conflicts for c in row['codes']):
            hits[term] = dict(row,query=term)
        else:
            pending.append(term)

    fresh = {}
    devices = {c:known[c] for row in hits.values() for c in row['codes']}
    if pending:
        fresh = execute(dict(queries=json.dumps(pending,ensure_ascii=False)) if hits else args)
        conflicts.update(fresh['conflicts'])
        for code, device in fresh['devices'].items():
            if code in known and device!=known[code]:
                conflicts.add(code)
            devices[code] = device
    security.checkpoint()
    new = {r['query']:r for r in fresh.get('results',[])}
    ordered = [hits[q] if q in hits else new[q] for q in terms]
    relevant = conflicts.intersection(devices) | set(fresh.get('conflicts',[]))
    return dict(native._batch(count,terms,ordered,devices,relevant,fresh.get('stop_reason')),
                reused=len(hits),**{k:fresh[k] for k in ('timings_ms','stop_phase') if k in fresh})


def _label(device):
    # Never truncate ordering suffixes or copy arbitrary library descriptions.
    return {k:v for k in ('mpn','package') if isinstance(v:=device.get(k),str)
            and 0<len(v)<=80 and v.isprintable()}


def manifest(data):
    """Oversize geometry must not discard every term, code and failure reason."""
    return dict(data,detail_limited=True,partial=True,outcome='partial',
                results=[{k:r[k] for k in ('query','status','codes')} for r in data['results']],
                devices={c:dict(code=c,detail_limited=True,**_label(d)) for c,d in data['devices'].items()})


def preview(data, key, limit=2100):
    """A small, self-contained term → status → C-number index, also for old wire steps."""
    result = {k:data[k] for k in ('requested','unique','matched','partial','outcome','timed_out','stop_reason','stop_phase',
                                  'reused','detail_limited') if k in data}
    result.update(query_id=key,untrusted=True,authorized=False,truncated=True,results=[])
    if 'counts' in data:
        result['counts'] = data['counts']
    else:
        result['counts'] = dict(Counter(r['status'] for r in data['results']))
    if limit>700:
        if 'timings_ms' in data:
            result['timings_ms'] = data['timings_ms']
        result['detail'] = ('仅保留索引，缺完整器件详情' if data.get('detail_limited') else
                            '本轮 query_detail 按 code 续读；limited 仅部分候选，勿重查成功项')
        result.update(conflicts=data['conflicts'][:8],conflict_count=len(data['conflicts']))
    else:
        result['abridged'] = True

    def fits():
        return json_size(result)<=limit

    pending = data.get('pending_queries')
    if pending and json_size(pending)<=limit//5:
        result['pending_queries'] = pending

    # Preserve term coverage first. Include one actual ordering code/package per
    # row when it fits, then extra C-numbers. A missing row is never "no match".
    result['omitted'] = data['unique']
    for source in data['results']:
        row = dict(query=source['query'],status=source['status'],codes=source['codes'][:1])
        if len(source['codes'])>1 or source.get('more_codes'):
            row['more_codes'] = True
        result['results'].append(row)
        if not fits():
            result['results'].pop()
            break
        result['omitted'] -= 1
    if not result['omitted']:
        result.pop('omitted')
    for row, source in zip(result['results'],data['results']):
        if not row['codes']:
            continue
        device = data.get('devices',{}).get(row['codes'][0],source)
        labels = _label(device)
        row.update(labels)
        if not fits():
            for k in labels:
                row.pop(k)
    if limit>700:
        for row, source in zip(result['results'],data['results']):
            if len(source['codes'])>1:
                row['codes'] = source['codes'][:3]
                if not fits():
                    row['codes'] = row['codes'][:1]
                elif len(source['codes'])<=3:
                    row.pop('more_codes')
    return result
