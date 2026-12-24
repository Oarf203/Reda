"""Question-scoped context for a persistent project or stage thread."""
import json
import re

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


def brief(view, question, versions=None):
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
    return {**index, **({'facts':fact_context(view, question, versions)} if view.get('facts') else {}),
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
    wanted = terms(question)
    if not wanted:
        return []
    matches = []
    for turn_id, prompt, answer in db.execute(
            'SELECT id,question,answer FROM turns WHERE stage=? AND id<=? ORDER BY id DESC',
            (stage, through)):
        raw = prompt + '\n' + answer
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
    data = dict(row)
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


def encode_context(context, limit=10000):
    if limit < 2:
        raise ValueError('JSON context needs at least two characters')
    packed = {}
    encode = _encode
    def fit(value, budget):
        raw = encode(value)
        if len(raw) <= budget:
            return value
        lo, hi = 0, min(len(raw), budget)
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if len(encode({'excerpt':raw[:mid], 'truncated':True})) <= budget:
                lo = mid
            else:
                hi = mid - 1
        return {'excerpt':raw[:lo], 'truncated':True}

    budgets = {'id':32,'project':120,'status':36,'facts':FACT_BUDGET,'current_draft':560,'requires':150,'progress':350,
               'evidence':1050,'receipts':1350,'handoff':1100,'shared':1900,
               'record_index':850,'part_history':910,
               'capabilities':950,'stage_directory':600,'stages':360,'late_receipts':650,
               'checkpoint':550,'history_hits':420,'suggested_skills':480}
    values = dict(context)
    capabilities = values.get('capabilities')
    if isinstance(capabilities,dict) and '_allowed' in values and capabilities.get('tools') == values['_allowed']:
        # Native tool definitions already carry the complete list; keep the input contract.
        values['capabilities'] = {k:v for k,v in capabilities.items() if k!='tools'}
        if not values['capabilities']:
            values.pop('capabilities')
    if isinstance(values.get('shared'), dict) and 'record_index' in values['shared']:
        values['shared'] = dict(values['shared'])
        values['record_index'] = values['shared'].pop('record_index')
    if isinstance(values.get('shared'), dict) and 'facts' in values['shared']:
        # The regular brief (including tool refreshes) also works on its own.
        values['shared'] = dict(values['shared'])
        values.setdefault('facts', values['shared'].pop('facts'))
    if isinstance(values.get('facts'), dict) and values['facts'].get('items'):
        # Don't spend the shared budget repeating the same effective values.
        if isinstance(values.get('shared'), dict) and isinstance(values['shared'].get('records'), list):
            shown = {(r['key'], r['version']) for r in values['facts']['items']}
            values['shared'] = dict(values['shared'], records=[
                r for r in values['shared']['records'] if (r.get('key'), r.get('version')) not in shown])
    receipts = values.get('receipts')
    if isinstance(receipts,list) and receipts and isinstance(receipts[0],dict):
        # Keep whole tool pages. An escaped JSON prefix may cut off the continuation.
        budgets['receipts'] = 3400
        recent = []
        for step in receipts:
            if len(encode([*recent,step]))>budgets['receipts']:
                break
            recent.append(step)
        values['receipts'] = recent
        if len(recent)<len(receipts):
            recent.append({'omitted_steps':len(receipts)-len(recent)})
            budgets['receipts'] = len(encode(recent))
    for field, first in [('handoff', ('next','updated_since','source','through')),
                         ('shared', ('changes','records'))]:
        if isinstance(values.get(field),dict):
            value = values[field]
            values[field] = {**{k:value[k] for k in first if k in value}, **value}
    # Reserve each section before redistributing spare room to the largest evidence.
    for key, budget in budgets.items():
        if key in values:
            room = limit - len(encode({**packed, key:None})) + len('null')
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
            if key == 'record_index':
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
            candidate = {**packed, key:section}
            if len(encode(candidate)) <= limit:
                packed = candidate
    for key in packed:
        if key == 'facts':
            continue
        room = limit - len(encode(packed)) + len(encode(packed[key]))
        packed[key] = fit(values[key],room)
    return encode(packed)


def retrieve(project, stage, args):
    from reda.model.thread_store import connection
    from contextlib import closing
    query=args.get('query','');kind=args.get('kind','records');offset=args.get('offset',0)
    if not isinstance(query,str) or type(offset) is not int or offset<0:
        raise ValueError('需要查询词和非负偏移量')
    if kind in ('turns','notes'):
        with closing(connection(project)) as db:
            if kind=='turns':
                if 'id' in args:
                    turn_id = args['id']
                    if type(turn_id) is not int:
                        raise ValueError('需要消息编号')
                    row = db.execute('''SELECT question,answer,s.data AS steps FROM turns t
                                     LEFT JOIN turn_tools s ON t.id=s.turn_id WHERE stage=? AND id=?''',
                                     (stage,turn_id)).fetchone()
                    if not row:
                        raise ValueError('当前对话没有此消息')
                    raw = row['question'] + '\n' + row['answer']
                    parts = _turn(row,set()).get('historical_find_devices')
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
