"""Question-scoped context for a persistent project or stage thread."""
import json
import re

from reda.pipeline import shared


def terms(text):
    text = text.casefold()
    words = set(re.findall(r'[a-z0-9][a-z0-9_.-]*', text))
    for run in re.findall(r'[\u3400-\u9fff]+', text):
        words.update(run[i:i+2] for i in range(max(1, len(run)-1)))
    return words


def ranked(rows, query):
    wanted = terms(query)
    def score(row):
        key = str(row.get('key', '')).casefold()
        exact = bool(key and key in query.casefold())
        return exact, len(wanted & terms(json.dumps(row, ensure_ascii=False)))
    return sorted(rows, key=score, reverse=True)


def brief(view, question):
    records = ranked(view['records'], question)
    changes = ranked([c for c in view['changes'] if c['status'] in ('proposed','review')], question)
    return {'record_count':len(records), 'open_change_count':len(changes),
            'records':[{'key':r['key'],'version':r['version'],'owner':r['owner'],'value':r['value'][:180]} for r in records[:6]],
            'changes':[{'id':c['id'],'key':c['key'],'status':c['status'],'proposed_value':c['value'][:120],
                        'pending':c['pending'][:4]} for c in changes[:4]]}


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


def encode_context(context, limit=10000):
    packed = {}
    def encode(value):
        return json.dumps(value, ensure_ascii=False, separators=(',', ':'))
    priority = ('id','project','status','progress','requires','handoff','late_receipts','checkpoint','capabilities','stage_directory','stages','shared','receipts','evidence')
    for key in priority:
        if key not in context:
            continue
        value = context[key]
        if len(encode({**packed, key:value})) > limit:
            room = max(0, limit - len(encode(packed)) - 100)
            raw = encode(value)
            value = {'excerpt':raw[:room//2], 'truncated':True}
        candidate = {**packed, key:value}
        if len(encode(candidate)) <= limit:
            packed = candidate
    return encode(packed)


def retrieve(project, stage, args):
    from reda.model.conversations import connection
    from contextlib import closing
    query=args.get('query','');kind=args.get('kind','records');offset=args.get('offset',0)
    if not isinstance(query,str) or type(offset) is not int or offset<0:
        raise ValueError('需要查询词和非负偏移量')
    if kind in ('turns','notes'):
        with closing(connection(project)) as db:
            if kind=='turns':
                rows=[dict(r) for r in db.execute('SELECT id,question,answer FROM turns WHERE stage=? ORDER BY id DESC',(stage,))]
            else:
                row=db.execute('SELECT body FROM notes WHERE stage=?',(stage,)).fetchone()
                rows=[{'text':line[i:i+400]} for line in (row[0] if row else '').splitlines() for i in range(0,len(line),400)]
    elif kind in ('records','changes'):
        view=shared.operate(project,stage);rows=view[kind]
    else:raise ValueError('未知记忆类型')
    # Match against original content, then return excerpts around the match.
    hits=ranked(rows,query)
    if query.strip(): hits=[r for r in hits if terms(query)&terms(json.dumps(r,ensure_ascii=False)) or query.casefold() in json.dumps(r,ensure_ascii=False).casefold()]
    page=[]
    for row in hits[offset:offset+3]:
        raw=json.dumps(row,ensure_ascii=False); pos=raw.casefold().find(query.casefold())
        start=max(0,pos-90);page.append({'ref':row.get('key') or row.get('id'), 'excerpt':raw[start:start+540]})
    return {'matches':len(hits),'results':page,'next_offset':offset+3 if offset+3<len(hits) else None}
