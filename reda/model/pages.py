"""Bounded model evidence; continuation handles live for one respond() only."""
import codecs
import hashlib
import json
import secrets
from threading import Lock

from reda.core.arguments import InvalidArguments, invalid_if
from reda.core.pagination import json_prefix, json_rows, json_size, page
from reda.ops.workspace import SnapshotChanged


LIMIT = 2100
QUERY_BYTES = 1024**2
ENTRY_BYTES = QUERY_BYTES - 72  # JSON object framing and 64-character query id


def _json(value):
    return json.dumps(value,ensure_ascii=False)


def _prefix(text,room):
    prefix = json_prefix(text,room)
    if text and not prefix:
        raise ValueError('标识过长，无法返回有效证据页')
    return prefix


class Pages:
    def __init__(self,queries=None):
        self.entries = {}
        self.record_versions = {}
        self.lock = Lock()
        self.queries = dict(queries or {})

    def checkpoint(self):
        """Keep only the most recent bounded lookups through a user approval."""
        remaining = QUERY_BYTES
        saved = {}
        with self.lock:
            for key,data in reversed(self.queries.items()):
                size = len(_json({key:data}).encode())
                if size<=remaining:
                    saved[key] = data
                    remaining -= size
        return dict(reversed(saved.items()))

    def device_history(self):
        """Only complete batch bodies; never reuse another tool's or turn's evidence."""
        # Match the exact approval checkpoint so the pending subset is stable on resume.
        return {k:v for k,v in self.checkpoint().items() if 'unique' in v and 'devices' in v
                and 'results' in v and 'conflicts' in v and not v.get('detail_limited')}

    def cache(self,name,data):
        """Bounded per-turn results. Detailed pin geometry is read by code, not re-queried."""
        raw = _json(data)
        if name!='find_devices' and len(raw)<=1900:
            return data
        body = raw.encode()
        if name=='find_devices' and len(body)>ENTRY_BYTES:
            from .part_queries import manifest
            data = manifest(data)
            raw = _json(data)
            body = raw.encode()
        if len(body)>ENTRY_BYTES:
            return dict(truncated=True,reason='结果超过缓存上限，请缩小查询范围',authorized=False)
        if name=='find_devices' and 'timings_ms' in data:
            body = _json({k:v for k,v in data.items() if k!='timings_ms'}).encode()
        key = hashlib.sha256(name.encode()+b'\0'+body).hexdigest()
        with self.lock:
            self.queries.pop(key,None)
            if len(self.queries)>=6:
                self.queries.pop(next(iter(self.queries)))
            self.queries[key] = data
        if name=='find_devices':
            from .part_queries import preview
            if len(raw)<=1900 and not data.get('detail_limited'):
                return dict(data,query_id=key,untrusted=True,authorized=False)
            return preview(data,key,LIMIT)
        result = dict(query_id=key,truncated=True,untrusted=True,authorized=False,
                      detail='用 query_detail 按 query_id 续读，可指定 code')
        result.update({k:data[k] for k in ('status','reason','mpn','limited','partial',
                                           'external_status','external_attempted','external_source','attempts','skipped',
                                           'search','candidate_ids') if k in data})
        if data.get('external_status') and data.get('warnings'):
            result['warnings'] = [str(w)[:140] for w in data['warnings'][:3]]
        result['excerpt']=_prefix(raw,LIMIT-len(_json(result))-24)
        return result

    def detail(self,query_id,code='',offset=0):
        with self.lock:
            data = self.queries.get(query_id)
        invalid_if(not data, '查询不在本轮缓存内，已释放或过期')
        if code:
            data = data.get('devices',{}).get(code)
            invalid_if(not data, '此批次没有这个器件')
        raw = _json(data)
        invalid_if(offset>=len(raw), '偏移超出结果范围')
        return dict(query_id=query_id,code=code,untrusted=True,authorized=False,
                    **page(raw,hashlib.sha256(raw.encode()).hexdigest(),offset))

    @staticmethod
    def matches_detail(device,digest):
        return hashlib.sha256(_json(device).encode()).hexdigest()==digest

    def note_record(self,snapshot,stage,page):
        if page.get('truncated') and type(page.get('next_offset')) is int:
            key = (snapshot,stage,page['key'],page['next_offset'])
            with self.lock:
                self.record_versions.setdefault(key,set()).add(page['version'])

    @staticmethod
    def resume_hint(steps):
        """Describe the actual next request. Never turn a prior receipt into a live binding."""
        pages = {}
        for step in steps:
            if step['tool']=='lookup_record' and step['status']=='completed':
                row = step['result']
                if isinstance(row.get('key'),str) and type(row.get('version')) is int:
                    pages[row['key'],row['version']] = row.get('next_offset')
        pending = [dict(key=k,version=v,offset=n) for (k,v),n in pages.items() if type(n) is int and n>0]
        if pending:
            return '\n恢复后续读须显式传入对应的 lookup_record 参数，旧游标无效。'+json.dumps(
                pending[-3:],ensure_ascii=False,separators=(',',':'))
        return ''

    def complete(self,snapshot,stage,name,args):
        """Use only live page bindings. Leave all other arguments for strict validation."""
        if (name=='lookup_record' and set(args)=={'key','offset'} and isinstance(args['key'],str)
                and type(args['offset']) is int and args['offset']>0):
            key = (snapshot,stage,args['key'],args['offset'])
            with self.lock:
                versions = self.record_versions.get(key,())
                if len(versions)==1:
                    return dict(args,version=next(iter(versions)))
        if name in ('read_input','board_query') and isinstance(args.get('cursor'),str):
            with self.lock:
                entry = self.entries.get(args['cursor'])
            if entry and entry[0][:3]==(snapshot,stage,name):
                params = entry[0][3]
                provided = {k:v for k,v in args.items() if k!='cursor'}
                if provided.keys()<params.keys() and all(params[k]==v for k,v in provided.items()):
                    return dict(params,cursor=args['cursor'])
        return args

    def issue(self,source,*state):
        key = secrets.token_hex(8)
        with self.lock:
            self.entries[key] = (source,state)
        return key

    def resolve(self,source,cursor):
        with self.lock:
            entry = self.entries.get(cursor)
        invalid_if(not entry or entry[0]!=source, '续读位置无效，请保持本轮原始查询、板文件或输入文件不变')
        return entry[1]


def record_page(record, offset=0):
    """Page only model-facing reads. Keep the desktop and DB values intact."""
    if not offset and len(_json(record)) <= LIMIT:
        return record
    text = _json({k:record[k] for k in ('value','evidence')})
    invalid_if(not 0 <= offset < len(text), '续读偏移超出共享记录范围，请使用 next_offset')
    meta = {k:record[k] for k in ('key','version','current_version','historical','owner')}
    result = dict(meta, offset=offset, next_offset=max(len(text),1000), truncated=False, excerpt='')
    part = _prefix(text[offset:], LIMIT-len(_json(result)))
    end = offset + len(part)
    return dict(result,excerpt=part,next_offset=end if end<len(text) else None,truncated=end<len(text))


def input_page(path,file,start=0,expected=None):
    with path.open('rb') as stream:
        # Count physical lines only when the entire text fits the review limit.
        # Hash the same bytes. Avoid allocating a large board or netlist here.
        source = stream.read(256*1024+1)
        if len(source)<=256*1024:
            digest = hashlib.sha256(source).hexdigest()
            total = len(source)
            raw = source[start:start+LIMIT*4+3]
            lines = len(source.removeprefix(codecs.BOM_UTF8).splitlines())
        else:
            stream.seek(0)
            digest = hashlib.file_digest(stream,'sha256').hexdigest()
            total = stream.seek(0,2)
            stream.seek(start)
            raw = stream.read(LIMIT*4+3)
            lines = None
        if expected and digest!=expected:
            raise SnapshotChanged()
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
    if lines is not None:
        result['total_lines'] = lines
    # Reserve the continuation before measuring escaped JSON, not the source bytes.
    room = LIMIT-len(_json(dict(result,page_chars=LIMIT,next={'excerpt':'0'*16})))
    excerpt = _prefix(text,room)
    end = start+len(excerpt.encode('utf-8'))
    return dict(result,excerpt=excerpt,page_chars=len(excerpt),end_byte=end,truncated=end<total)


def _overview(boards):
    if len(boards)>1:
        rows = [{k:b[k] for k in ('file','board_id','link_count','match_count')} for b in boards]
        return dict(board_count=len(boards),select='query again with board_file'),{'boards':rows}
    b, = boards
    row = {k:b[k] for k in ('file','manifest','sha256','snapshot','cached','board_id','components','nets','pins',
                             'link_counts','link_count','match_count')}
    if b.get('inventory'):
        row['inventory'] = b['inventory']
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
    if result.get('select'):
        row = dict(board_count=len(boards),select=result['select'])
        fields = dict(boards=boards)
    else:
        row,fields = _overview(boards)
    compact = row if len(boards)>1 or result.get('select') else dict(boards=[row])
    if result.get('selection'):
        compact['selection'] = result['selection']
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
    room = LIMIT-json_size(compact)
    if room<0:
        return dict(error='板文件标识过长，请在工程索引中查看',truncated=True)
    active = list(fields)
    while active:
        for key in active.copy():
            i = len(row[key])
            if i<len(fields[key]):
                item = fields[key][i]
                size = json_size(item) + (2 if i else 0)
                if size<=room:
                    row[key].append(item)
                    room -= size
                    continue
                if not row['truncated']:
                    row['truncated'] = True
                    room += 1  # JSON true uses one less character than false.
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
    if not offset:
        rows = (values[i] for i in range(start,len(values)))
        output[key].extend(json_rows(rows,LIMIT-json_size(result)))
    end = start+len(output[key])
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
