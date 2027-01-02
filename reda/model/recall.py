"""Question-scoped context for a persistent project or stage thread."""
import json
import re

from reda.core.arguments import reject_if, require
from reda.core.pagination import json_prefix, json_rows
from reda.core.text import terms
from reda.pipeline import shared


FACT_BUDGET = 2200
_CRITICAL = re.compile(
    r'禁止|不得|必须|严禁|安全|保护|待确认|不可超|绝对最大|'
    r'\b(?:must|never|shall|safety|critical)\b', re.I)
_CONSTRAINT = re.compile(
    _CRITICAL.pattern + r'|至少|不超过|上限|下限|限流|[≤≥]|\blimit\b|'
    r'\d\s*(?:[mkµμu]?[vaw]|[kmg]?hz|mah|mm|°c|℃|%|伏|安|瓦|毫安)(?![a-z])', re.I)


def _encode(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'))


def _exact(key, wanted, question):
    return bool(key and (key in wanted or re.search(
        r'(?<![a-z0-9_.-])' + re.escape(key) + r'(?![a-z0-9_.-])', question.casefold())))


def _excerpt(text, wanted, limit):
    if len(text) <= limit:
        return text
    # Keep the matching clause even when the important value is late in a note.
    folded = text.casefold()
    hit = max(wanted & terms(text), key=lambda t: (len(t), t), default='')
    constraint = _CRITICAL.search(text) or _CONSTRAINT.search(text)
    pos = folded.find(hit) if hit else constraint.start() if constraint else 0
    start = min(max(0, pos - limit // 3), len(text) - limit)
    if start:
        return '…' + text[start:start+limit] + ('…' if start+limit < len(text) else '')
    return text[:limit*2//3] + '…' + text[-(limit//3):]


def _fit_facts(facts, budget):
    """Remove entire rows, never a JSON prefix without its version and state."""
    result = dict(facts, items=[], omitted=facts['total'])
    for item in facts['items']:
        trial = dict(result, items=[*result['items'], item], omitted=result['omitted'] - 1)
        if len(_encode(trial)) > budget:
            if result['items']:
                break
            # A small window or escaped control characters can expand a
            # single row. Preserve its locator and status before the text.
            short = dict(item, truncated=True)
            for width in (120, 60, 24):
                short['value'] = _excerpt(item['value'], set(), width)
                short['evidence'] = _excerpt(item['evidence'], set(), width // 2)
                trial['items'] = [short]
                if len(_encode(trial)) <= budget:
                    break
            else:
                break
        result = trial
    return result


def fact_context(view, question='', versions=None):
    """Rank live requirements against an optional handoff {record key: version}."""
    rows = view.get('facts', [])
    wanted = terms(question)

    def changed(row):
        return versions is not None and versions.get(row['key']) != row['version']

    def priority(row):
        key = row['key'].casefold()
        body = row['value'] + ' ' + row['evidence']
        content = key + ' ' + row['value']
        return (_exact(key, wanted, question), bool(row.get('review_required')), changed(row),
                len(wanted & terms(body)), bool(_CRITICAL.search(content)),
                bool(_CONSTRAINT.search(content)), row['version'])

    def compact(row):
        item = dict(row)
        if changed(row):
            item['previous_version'] = versions.get(row['key'])
        for name, limit in (('value', 240), ('evidence', 80)):
            if len(row[name]) > limit:
                item[name] = _excerpt(row[name], wanted, limit)
                item['truncated'] = True
        return item

    ordered = sorted(reversed(rows), key=priority, reverse=True)
    # Keep a safety constraint alongside a large batch of routine revisions.
    critical = next((r for r in ordered if _CRITICAL.search(r['key'] + ' ' + r['value'])), None)
    if critical and critical not in ordered[:2]:
        ordered.remove(critical)
        ordered.insert(1, critical)
    facts = dict(total=len(rows), items=(compact(row) for row in ordered))
    if versions is not None:
        facts['updated_count'] = sum(map(changed, rows))
    return _fit_facts(facts, FACT_BUDGET)


def ranked(rows, query):
    wanted = terms(query)
    def score(row):
        key = str(row.get('key', '')).casefold()
        exact = _exact(key, wanted, query)
        return exact, len(wanted & terms(json.dumps(row, ensure_ascii=False)))
    return sorted(rows, key=score, reverse=True)


def brief(view, question, versions=None, *, snapshot=None):
    records = ranked(reversed(view['records']), question)
    changes = ranked(reversed(view['changes']), question)
    active = [c for c in changes if c['status'] in ('proposed','review')]
    chosen = changes[:1] + [c for c in active if c not in changes[:1]][:2]
    index = {}
    # Include the master's own overflow too; its detailed brief stops at five rows.
    extra = [*view.get('discoverable',[]), *records[5:]]
    if extra:
        heads = ranked(extra, question)
        index['record_index'] = dict(heads=[[r['key'],r['version'],r['owner']] for r in heads[:24]],
                                     omitted=max(0,len(heads)-24), lookup='lookup_record(key)')
    facts = fact_context(view, question, versions) if view.get('facts') else None
    if snapshot is not None:
        # Only the records whose contents enter this turn. Locator-only rows remain unpinned.
        for row in records[:5]:
            snapshot.pin_record(row['key'],row['version'])
        if facts:
            for row in facts['items']:
                snapshot.pin_record(row['key'],row['version'])
    return {**index, **({'facts':facts} if facts else {}),
            'record_count':len(records), 'open_change_count':len(active),
            'records':[{'key':r['key'],'version':r['version'],'owner':r['owner'],
                        'value':r['value'][:180],'evidence':r.get('evidence','')[:80]} for r in records[:5]],
            'changes':[{'id':c['id'],'key':c['key'],'status':c['status'],'base':c['base'],
                        'proposed_value':c['value'][:100], 'reason':c['reason'][:140],
                        'decision_reason':(c.get('decision_reason') or '')[:140],
                        'pending':c['pending'][:3]} for c in chosen]}


def notes(text, question, limit=1400):
    if len(text)<=limit:
        return text
    rows=[]
    heading=''
    for line in text.splitlines():
        if line.startswith('## '):
            heading=line[3:].strip()
        elif line.strip():
            # Split long free-form notes as well as Markdown bullet lists.
            for start in range(0,len(line),240):
                rows.append({'section':heading,'text':line[start:start+240]})
    lines=[]
    for row in ranked(rows,question):
        lines.append((row['section']+' '+row['text']).strip())
        if sum(map(len,lines))>=limit:break
    return '\n'.join(lines)[:limit]


def history_hits(db, stage, question, through):
    from .action_claims import history_text
    wanted = terms(question)
    if not wanted:
        return []
    matches = []
    for turn_id, prompt, answer in db.execute(
            'SELECT id,question,answer FROM turns WHERE stage=? AND id<=? ORDER BY id DESC',
            (stage, through)):
        raw = prompt + '\n' + history_text(answer)
        common = wanted & terms(raw)
        if not common:
            continue
        token = max(common, key=lambda t: (len(t), t))
        start = max(0, raw.casefold().find(token) - 55)
        matches.append((len(common), turn_id, {'id':turn_id, 'offset':start,
                                               'excerpt':raw[start:start+160]}))
    return [item for _, _, item in sorted(matches, reverse=True)[:2]]


def _part_rows(steps):
    """An approval stop isn't a search result. Keep successful rows, not a reusable capability."""
    if not isinstance(steps,list):
        return
    for step in reversed(steps):
        if (not isinstance(step,dict) or step.get('tool')!='find_devices' or
                step.get('status')!='completed' or not isinstance(step.get('result'),dict)):
            continue
        data = step['result']
        if not isinstance(data.get('results'),list):
            continue
        for row in data['results']:
            if not isinstance(row,dict) or row.get('status') not in ('ok','limited'):
                continue
            if not isinstance(row.get('codes'),list):
                continue
            codes = [c for c in row['codes'] if isinstance(c,str) and re.fullmatch(r'C[0-9]{1,18}',c)]
            if not codes:
                continue
            item = dict(query=str(row.get('query',''))[:100], codes=codes[:3],status=row['status'])
            devices = data.get('devices')
            detail = devices.get(codes[0],row) if isinstance(devices,dict) else row
            if isinstance(detail,dict):
                for key in ('mpn','package'):
                    value = detail.get(key)
                    if isinstance(value,str) and len(value)<=80 and value.isprintable():
                        item[key] = value
            yield item


def part_history(db,stage,question):
    if not re.search(r'查料|元器件|器件|型号|零件|查到|封装|料号|选型|BOM|C[0-9]{3,}',question,re.I):
        return None
    rows = db.execute("""SELECT t.id,s.data FROM turns t JOIN turn_tools s ON t.id=s.turn_id
        WHERE t.stage=? AND instr(s.data,'find_devices')>0 ORDER BY t.id DESC LIMIT 40""",(stage,))
    candidates = {}
    for turn,data in rows:
        for item in _part_rows(json.loads(data)):
            # An approval continuation carries prior receipts again. Show each hit once.
            candidates.setdefault(_encode(item),dict(turn=turn,**item))
    if candidates:
        result = dict(historical=True,untrusted=True,authorized=False,items=[],
                      note='本代理历史查料候选，非当前库存或已核实选型。按 turns 消息 id 续读，勿凭历史断定没有结果。')
        for item in ranked(candidates.values(),question):
            if len(_encode(result))+len(_encode(item))>880:
                result['more'] = True
                break
            result['items'].append(item)
        return result


def _turn(row,seen):
    from .action_claims import history_text
    data = dict(row)
    data['answer'] = history_text(data['answer'])
    steps = json.loads(data.pop('steps') or '[]')
    parts = []
    for item in _part_rows(steps):
        key = _encode(item)
        if key not in seen:
            parts.append(item)
            seen.add(key)
    if parts:
        data['historical_find_devices'] = parts
    return data


def _fit_operations(rows, budget):
    """Keep whole actions. Share field names when a long turn fills the window."""
    if len(_encode(rows)) <= budget:
        return rows
    keys = ('number','tool','status','target','version','id','reused_from')
    essential = ('number','tool','status','reused_from')

    def cell(row, key, width):
        value = row.get(key)
        if width and isinstance(value,str) and len(value)>width:
            if key=='target':
                return '…'+value[-width:]
            if key=='version':
                return value[:width]+'…'
        return value

    # Degrade locators before dropping any steps. Never cut a proposal id.
    for fields,width in ((keys,None),(keys,12),(keys,6),((*essential,'version','id'),6),
                         ((*essential,'id'),None),(essential,None)):
        columns = [k for k in fields if any(k in row for row in rows)]
        table = dict(columns=columns, rows=[[cell(row,k,width) for k in columns] for row in rows])
        if len(_encode(table)) <= budget:
            return table
    # A very small custom window may only fit the most recent complete rows.
    recent = []
    for row in reversed(rows):
        marker = dict(omitted_steps=len(rows)-len(recent)-1)
        if len(_encode([marker,row,*recent])) > budget:
            row = {k:row[k] for k in essential if k in row}
        if len(_encode([marker,row,*recent])) > budget:
            break
        recent.insert(0,row)
    return [dict(omitted_steps=len(rows)-len(recent)),*recent]


def _fit_receipts(steps, budget):
    """Keep the newest page intact and reserve one earlier clarification if needed."""
    from .receipts import _brief, _has_followups, model_result

    def priority(step):
        if (not isinstance(step,dict) or not step.get('tool') or
                str(step.get('status')).lower() in ('error','stale','denied','access_denied','approval_required') or
                step.get('code') in ('access_denied','approval_required') or
                not _has_followups(step.get('result'),step['tool'])):
            return 0
        value = step['result']
        return 2 if value.get('next_questions') or value.get('questions') else 1

    def focused(step):
        head = {k:step[k] for k in ('tool','status','reused','reused_from') if k in step}
        return dict(head,result=_brief(step))

    def page(rows):
        omitted = len(steps)-len(rows)
        return [*rows,dict(omitted_steps=omitted)] if omitted else rows

    if steps and steps[0].get('tool')=='lookup_record':
        # Text mode has no persistent native wire. Preserve the cited pages as
        # one unit or tell the caller explicitly that raw fields are needed.
        result = steps[0]['result']
        sources = result.get('body_source_steps')
        if sources and all(type(n) is int and 0<n<len(steps) for n in sources):
            group = [steps[0]]
            for n in sources:
                row = steps[-n]['result']
                if 'excerpt' not in row or row.get('sha256')!=result.get('sha256'):
                    break
                group.append(dict(tool='read_input',number=n,result=dict(excerpt=row['excerpt'],file=row['file'])))
            if len(group)==len(sources)+1 and len(_encode(page(group)))<=budget:
                return page(group)
            hint = '当前窗口未包含完整原文。如需正文，显式传 key、version 及 offset=0 重新读取。'
            steps = [dict(steps[0],result=dict(result,hint=hint)),*steps[1:]]
    recent = []
    for i,step in enumerate(steps):
        if i and priority(step):
            step = focused(step)
        elif isinstance(step,dict) and 'result' in step:
            step = dict(step,result=model_result(step))
        if len(_encode(page([*recent,step])))>budget:
            if not i and len(_encode([step]))<=budget:
                return [step]
            break
        recent.append(step)
    if recent and len(recent)<len(steps):
        # An intervening large lookup must not hide the plan after a failed decision.
        index = max(range(len(recent),len(steps)),key=lambda i:priority(steps[i]))
        if priority(steps[index])>max(map(priority,recent)):
            focus = dict(focused(steps[index]),number=len(steps)-index)
            for n in range(len(recent),0,-1):
                candidate = page([*recent[:n],focus])
                if len(_encode(candidate))<=budget:
                    return candidate
    return page(recent)


def encode_context(context, limit=10000):
    reject_if(limit < 2, 'JSON context needs at least two characters')
    packed = {}
    encode = _encode
    def fit(value, budget):
        raw = encode(value)
        if len(raw) <= budget:
            return value
        excerpt = dict(excerpt='',truncated=True)
        excerpt['excerpt'] = json_prefix(raw,budget-len(encode(excerpt)))
        return excerpt

    def latest_answers(rows, room):
        # A prefix could discard the user's most recent correction.
        return list(json_rows(reversed(rows),room-2,compact=True))[::-1]

    budgets = {'id':32,'project':120,'status':36,'tool_error':160,'review_documents':1200,'inbox':1350,'active_jobs':520,'user_inputs':3500,'research_report':2000,'operation_index':4000,'facts':FACT_BUDGET,
               'receipts':1350,'current_draft':560,'requires':150,'progress':350,
               'evidence':1050,'handoff':1100,'shared':1900,
               'record_index':850,'part_history':910,
               'capabilities':950,'stage_directory':600,'stages':360,'late_receipts':1200,
               'checkpoint':550,'history_hits':420,'suggested_skills':480}
    values = dict(context)
    capabilities = values.get('capabilities')
    if isinstance(capabilities,dict) and '_allowed' in values and capabilities.get('tools') == values['_allowed']:
        # Native tool definitions already carry the complete list; keep the input contract.
        values['capabilities'] = {k:v for k,v in capabilities.items() if k!='tools'}
        if not values['capabilities']:
            values.pop('capabilities')
    if isinstance(values.get('shared'),dict):
        shared = values['shared'] = dict(values['shared'])
        if 'record_index' in shared:
            values['record_index'] = shared.pop('record_index')
        if 'facts' in shared:
            values.setdefault('facts',shared.pop('facts'))
        facts = values.get('facts')
        if isinstance(facts,dict) and facts.get('items') and isinstance(shared.get('records'),list):
            # Budget live facts once even when the same version also appears in the brief.
            shown = {(r['key'],r['version']) for r in facts['items']}
            shared['records'] = [r for r in shared['records'] if (r.get('key'),r.get('version')) not in shown]
    for field, first in [('handoff', ('next','updated_since','source','through')),
                         ('shared', ('changes','records'))]:
        if isinstance(values.get(field),dict):
            value = values[field]
            values[field] = {**{k:value[k] for k in first if k in value}, **value}
    # Reserve each section before redistributing spare room to the largest evidence.
    remaining = limit - 2  # braces; the compact encoder uses one colon and one comma
    for key, budget in budgets.items():
        if key in values:
            room = remaining - len(encode(key)) - 1 - bool(packed)
            if key == 'shared' and isinstance(values[key], dict):
                # Even with a whole receipt page, keep active change status
                # and counts alongside the independently budgeted facts.
                value = values[key]
                available = min(budget, room)
                if len(encode(value)) > available:
                    summary = {k:value.get(k) for k in ('record_count', 'open_change_count')}
                    summary.update(changes=[], records=[])
                    space = available - len(encode(summary))
                    summary['changes'] = fit(value.get('changes', []), min(850, max(0, space-120)))
                    summary['records'] = fit(value.get('records', []), max(0, available-len(encode(summary))))
                    values[key] = summary
            if key == 'operation_index':
                section = _fit_operations(values[key], min(room, budget))
            elif key=='user_inputs':
                section = latest_answers(values[key],min(room,budget))
            elif (key=='receipts' and isinstance(values[key],list) and values[key]
                  and isinstance(values[key][0],dict)):
                # An escaped JSON prefix may cut off the continuation.
                section = _fit_receipts(values[key], min(room, 3400))
                values[key] = section
            elif key == 'record_index':
                # Never send half a version or a broken key, even in a crowded window.
                section = dict(values[key],heads=list(values[key]['heads']))
                while section['heads'] and len(encode(section))>min(room,budget):
                    section['heads'].pop()
                    section['omitted'] += 1
                values[key] = section
            elif key == 'facts' and isinstance(values[key], dict) and 'total' in values[key]:
                section = _fit_facts(values[key], min(room, budget))
            else:
                section = fit(values[key],budget)
            size = len(encode(section))
            if size <= room:
                packed[key] = section
                remaining = room - size
    for key in packed:
        if key in ('facts','operation_index'):
            continue
        room = remaining + len(encode(packed[key]))
        packed[key] = latest_answers(values[key],room) if key=='user_inputs' else fit(values[key],room)
        remaining = room - len(encode(packed[key]))
    return encode(packed)


def retrieve(project, stage, args):
    from reda.model.thread_store import connection
    from contextlib import closing
    query=args.get('query','');kind=args.get('kind','records');offset=args.get('offset',0)
    reject_if(not isinstance(query,str) or type(offset) is not int or offset<0, '需要查询词和非负偏移量')
    if kind in ('turns','notes'):
        with closing(connection(project)) as db:
            if kind=='turns':
                if 'id' in args:
                    turn_id = args['id']
                    require(type(turn_id) is int, '需要消息编号')
                    row = db.execute('''SELECT question,answer,s.data AS steps FROM turns t
                                     LEFT JOIN turn_tools s ON t.id=s.turn_id WHERE stage=? AND id=?''',
                                     (stage,turn_id)).fetchone()
                    require(row, '当前对话没有此消息')
                    turn = _turn(row,set())
                    raw = row['question'] + '\n' + turn['answer']
                    parts = turn.get('historical_find_devices')
                    if parts:
                        raw += '\n历史查料候选（未验证）find_devices: '+_encode(parts)
                    return {'id':turn_id, 'excerpt':raw[offset:offset+1000],
                            'next_offset':offset+1000 if offset+1000<len(raw) else None}
                seen = set()
                rows=[_turn(r,seen) for r in db.execute('''SELECT id,question,answer,s.data AS steps
                     FROM turns t LEFT JOIN turn_tools s ON t.id=s.turn_id WHERE stage=? ORDER BY id DESC''',(stage,))]
            else:
                row=db.execute('SELECT body FROM notes WHERE stage=?',(stage,)).fetchone()
                rows=[{'text':line[i:i+400]} for line in (row[0] if row else '').splitlines() for i in range(0,len(line),400)]
    elif kind in ('records','changes'):
        # Search the same effective project heads lookup_record can open. Changes,
        # turns and notes remain local to the caller's visibility.
        view=shared.operate(project,'project' if kind=='records' else stage);rows=view[kind]
    else:raise ValueError('未知记忆类型')
    # Match against original content, then return excerpts around the match.
    hits=ranked(rows,query)
    if query.strip(): hits=[r for r in hits if terms(query)&terms(json.dumps(r,ensure_ascii=False)) or query.casefold() in json.dumps(r,ensure_ascii=False).casefold()]
    page=[]
    for row in hits[offset:offset+3]:
        raw=json.dumps(row,ensure_ascii=False); pos=raw.casefold().find(query.casefold())
        start=max(0,pos-90);page.append({'ref':row.get('key') or row.get('id'), 'excerpt':raw[start:start+540]})
    return {'matches':len(hits),'results':page,'next_offset':offset+3 if offset+3<len(hits) else None}
