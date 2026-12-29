"""Lossless LCEDA record edits, independent of project publication."""
from copy import deepcopy
import io
import json
import math
from uuid import uuid4

from reda.core.jsonio import unique_object as _unique_object
from reda.ops.parse_eprj3 import _deleted


def require(value,message):
    if not value:
        raise ValueError(message)


def number(value):
    require(type(value) in (int,float) and math.isfinite(value) and abs(value)<=1e7,'坐标或线宽无效')
    return value


def encode(obj):
    return json.dumps(obj,ensure_ascii=False,separators=(',',':'),allow_nan=False)


class Document:
    """Preserve unrelated documents and library records byte for byte."""
    def __init__(self,data,kind, *, extra_tags=()):
        self.bom = b'\xef\xbb\xbf' if data.startswith(b'\xef\xbb\xbf') else b''
        text = data.decode('utf-8-sig')
        self.lines = list(io.StringIO(text))
        removed = _deleted(io.StringIO(text)) if kind=='PCB' else {}
        document = 0
        self.records = {}
        self.last = self.ticket = 0
        self.added = []
        self.removed = False
        active = False
        count = 0
        for i,line in enumerate(self.lines):
            if not line.strip():
                continue
            header,body = line.strip().split('||',1)
            body=body.removesuffix('|')
            head = json.loads(header,object_pairs_hook=_unique_object)
            tag = head['type']
            if tag=='DOCHEAD':
                document = i+1
                active = json.loads(body)['docType']==kind
                count += int(active)
            if not active:
                continue
            self.last = i+1
            self.ticket = max(self.ticket,head.get('ticket',0))
            if tag not in ('COMPONENT','PAD_NET','ATTR','WIRE','LINE','NET','VIA','POLY','POUR',
                           'PREFERENCE','PRIMITIVE',*extra_tags):
                continue
            # Preserve tombstones and superseded objects byte for byte, scoped to this document.
            if i+1<=removed.get((document,tag,head['id']),0):
                continue
            require(body!='','含删除历史的文档请先在编辑器保存为干净副本')
            key = (tag,head['id'])
            require(key not in self.records,'图元标识重复')
            payload = json.loads(body,object_pairs_hook=_unique_object)
            self.records[key] = (i,head,payload,deepcopy(payload))
        require(count==1,'仅支持单 PCB 或单页文档')
        # Native 4.1 folder saves separate records with "|\n" but end on the
        # final JSON byte. A bare LF there can silently discard a POURED record.
        self.native_eof = active and text.rstrip('\r\n').endswith('}')

    def all(self,tag):
        for (kind,key),(_,_,body,_) in self.records.items():
            if kind==tag:
                yield key,body

    def get(self,tag,key):
        require((tag,key) in self.records,'未找到唯一图元')
        body = self.records[tag,key][2]
        require(not body.get('locked'),'对象已锁定')
        return body

    def remove(self,tag,key):
        self.get(tag,key)
        index=self.records.pop((tag,key))[0]
        self.lines[index]=''
        self.removed = True

    def append(self,tag,body):
        self.ticket += 1
        header = dict(type=tag,ticket=self.ticket,id=uuid4().hex[:16])
        self.added.append(encode(header)+'||'+encode(body)+'|\n')
        return header['id']

    def attribute(self,part,field,value):
        parent = part['object']
        component = self.get('COMPONENT',parent)
        attrs = [k for k,b in self.all('ATTR') if b.get('parentId')==parent and b.get('key')==field]
        require(len(attrs)<=1,'重复元件属性')
        local = component.get('attrs') or {}
        if field in local:
            local[field] = value
        if attrs:
            self.get('ATTR',attrs[0])['value'] = value
        elif field not in local:
            self.append('ATTR',dict(parentId=parent,key=field,value=value,keyVisible=False,
                                    valueVisible=False,x=None,y=None))

    def normalize_display(self):
        """Fill optional omissions emitted by native folder saves."""
        count = 0
        for _,body in self.all('PREFERENCE'):
            if 'preferenceConfig' not in body:
                body['preferenceConfig'] = ''
                count += 1
        for key,body in self.all('PRIMITIVE'):
            if 'display' not in body and json.loads(key) in (
                    ['PRIMITIVE','DRC',0],['PRIMITIVE','PROHIBITEDREGION',0],['PRIMITIVE','PARTITION',0]):
                body['display'] = True
                count += 1
        return count

    def render(self):
        lines = self.lines.copy()
        changed = self.removed or bool(self.added)
        for i,head,body,old in self.records.values():
            if body!=old:
                lines[i] = encode(head)+'||'+encode(body)+'|\n'
                changed = True
        if not changed:
            return self.bom+''.join(lines).encode()
        prefix = ''.join(lines[:self.last])
        if self.added:
            prior = prefix.rstrip('\r\n')
            if not prior.endswith('|'):
                prefix = prior+'|\n'
            elif not prefix.endswith('\n'):
                prefix += '\n'
        output = prefix+''.join(self.added)+''.join(lines[self.last:])
        if self.native_eof:
            output = output.rstrip('\r\n')
            if output.endswith('}|'):
                output = output[:-1]
        return self.bom+output.encode()
