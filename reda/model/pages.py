"""Bounded model evidence; continuation handles live for one respond() only."""
import codecs
import hashlib
import json
import secrets
from threading import Lock

from reda.model.tool_registry import InvalidArguments
from reda.ops.workspace import SnapshotChanged


LIMIT = 2100


def _json(value):
    return json.dumps(value,ensure_ascii=False)


def _prefix(text,room):
    lo,hi = 0,min(len(text),room)
    while lo < hi:
        mid = (lo+hi+1)//2
        if len(_json(text[:mid]))-2 <= room:
            lo = mid
        else:
            hi = mid-1
    if text and not lo:
        raise ValueError('标识过长，无法返回有效证据页')
    return text[:lo]


class Pages:
    def __init__(self):
        self.entries = {}
        self.lock = Lock()

    def issue(self,source,*state):
        key = secrets.token_hex(8)
        with self.lock:
            self.entries[key] = (source,state)
        return key

    def resolve(self,source,cursor):
        with self.lock:
            entry = self.entries.get(cursor)
        if not entry or entry[0]!=source:
            raise InvalidArguments('续读位置无效，请保持本轮原始查询、板文件或输入文件不变')
        return entry[1]


def input_page(path,file,start=0,expected=None):
    with path.open('rb') as stream:
        digest = hashlib.file_digest(stream,'sha256').hexdigest()
        if expected and digest!=expected:
            raise SnapshotChanged()
        total = stream.seek(0,2)
        stream.seek(start)
        raw = stream.read(LIMIT*4+3)
    if not start and raw.startswith(codecs.BOM_UTF8):
        start = len(codecs.BOM_UTF8)
        raw = raw[start:]
    decoder = codecs.getincrementaldecoder('utf-8')()
    try:
        text = decoder.decode(raw,final=start+len(raw)==total)
    except UnicodeDecodeError as exc:
        raise ValueError('输入不是有效的 UTF-8 文本') from exc
    result = dict(file=file,sha256=digest,start_byte=start,end_byte=total,total_bytes=total,
                  truncated=False,excerpt='')
    # Reserve the continuation before measuring escaped JSON, not the source bytes.
    room = LIMIT-len(_json(dict(result,next={'excerpt':'0'*16})))
    excerpt = _prefix(text,room)
    end = start+len(excerpt.encode('utf-8'))
    return dict(result,excerpt=excerpt,end_byte=end,truncated=end<total)


def _overview(boards):
    if len(boards)>1:
        rows = [{k:b[k] for k in ('file','board_id','link_count','match_count')} for b in boards]
        return dict(board_count=len(boards),select='query again with board_file'),{'boards':rows}
    b, = boards
    row = {k:b[k] for k in ('file','manifest','sha256','snapshot','cached','board_id','components','nets','pins',
                             'link_counts','link_count','match_count')}
    pages = [dict(page=p['page'],structure=p['audit']['status'],net_labels=p['net_labels']) for p in b['pages']]
    fields = dict(matches=b['matches'],links=b['links'],warnings=b['warnings'],placements=b['placements'],
                  pages=pages,related=b['related'])
    topology = b.get('topology',{})
    if topology.get('constraints'):
        fields['constraints'] = topology['constraints']
        row['constraint_status'] = topology['constraint_status']
    if topology.get('profile_source'):
        row['profile_source'] = topology['profile_source']
    if topology.get('message'):
        fields = dict(topology=[topology],**fields)
        row['topology_status'] = topology['status']
    elif topology.get('branches'):
        fields = dict(topology=topology['branches'],**fields)
        row['branch_count'] = topology['branch_count']
    connections = topology.get('connections',[])
    if connections:
        fields['connections'] = connections
    if (topology.get('branch_count',0)>len(topology.get('branches',[])) or
            topology.get('pin_count',0)>len(connections) or
            any(c['peer_count']>len(c['peers']) for c in connections)):
        row['topology_limited'] = True
    row['truncated'] = bool(row.get('topology_limited') or len(b['links'])<b['link_count'] or
                            len(b['matches'])<b['match_count'])
    return row,fields


def board_receipt(result,issue=None):
    boards = result['boards']
    if not boards:
        return result
    row,fields = _overview(boards)
    compact = row if len(boards)>1 else dict(boards=[row])
    row.setdefault('truncated',False)
    # Try without cursor overhead first, stopping at the page boundary even on large boards.
    row.update(fields)
    size = 0
    for chunk in json.JSONEncoder(ensure_ascii=False).iterencode(compact):
        size += len(chunk)
        if size>LIMIT:
            break
    else:
        return compact
    row.update({k:[] for k in fields})
    if issue:
        compact['next'] = {k:'0'*16 for k,v in fields.items() if v}
        compact['totals'] = {k:len(v) for k,v in fields.items() if v}
    if len(_json(compact))>LIMIT:
        return dict(error='板文件标识过长，请在工程索引中查看',truncated=True)
    active = list(fields)
    while active:
        for key in active.copy():
            i = len(row[key])
            if i<len(fields[key]):
                row[key].append(fields[key][i])
                if len(_json(compact))<=LIMIT:
                    continue
                row[key].pop()
                row['truncated'] = True
            active.remove(key)
    if issue:
        pending = {k:issue(row,k,v,len(row[k]),0) for k,v in fields.items() if len(row[k])<len(v)}
        if pending:
            compact['next'] = pending
        else:
            del compact['next'],compact['totals']
    return compact


def board_page(issue,row,key,values,start,offset):
    if key=='boards':
        result = dict(select=row['select'],board_count=len(values),boards=[])
        output = result
    else:
        output = {k:row[k] for k in ('file','snapshot','link_counts','topology_limited') if k in row}
        output[key] = []
        result = dict(boards=[output])
    page = dict(field=key,start=start,end=len(values),total=len(values))
    result.update(page=page,next={key:'0'*16},truncated=False)
    end = start
    if not offset:
        while end<len(values):
            output[key].append(values[end])
            if len(_json(result))>LIMIT:
                output[key].pop()
                break
            end += 1
    if end==start:
        raw = _json(values[start])
        fragment = dict(offset=offset,total=len(raw),text='')
        result['fragment'] = fragment
        text = _prefix(raw[offset:offset+LIMIT],LIMIT-len(_json(result)))
        fragment['text'] = text
        offset += len(text)
        if offset==len(raw):
            offset = 0
            end += 1
    page['end'] = end
    if end<len(values):
        result.update(next={key:issue(row,key,values,end,offset)},truncated=True)
    else:
        del result['next']
    return result
