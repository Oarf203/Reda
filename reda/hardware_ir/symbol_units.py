"""Read symbol geometry from an embedded library for both placement paths."""
from collections import defaultdict
import json

from reda.core.jsonio import unique_object
from .document import require, number


def units(path,doc,page):
    yield from _units(path.read_text(encoding='utf-8-sig').splitlines(),doc,page)


def _units(lines,doc,page,*,archive=None):
    """Read embedded definitions, including locked bystanders during local review."""
    strict=archive is not None
    pins=defaultdict(dict)
    numbers={}
    bounds={}
    drawn=set()
    seen=set()
    symbol=None
    sheet=False
    for line in lines:
        line=line.rstrip('\r\n')
        if strict and (sheet or symbol):
            require(not line.endswith('|||'),'含删除历史的符号或图页')
        if not line.strip() or line.endswith('|||'):continue
        header,raw=line.strip().removesuffix('|').split('||',1)
        h=json.loads(header)
        kind=h['type']
        if kind=='DOCHEAD':
            meta=json.loads(raw)
            symbol=meta.get('uuid') if meta['docType']=='SYMBOL' else None
            sheet=meta['docType']=='SCH_PAGE'
            if strict and symbol:
                require(symbol not in seen,'符号库标识重复')
                seen.add(symbol)
        elif strict and sheet:
            require(kind in ('META','CANVAS','PREFERENCE','COMPONENT','WIRE','LINE','ATTR'),
                    '局部重排不支持图元 '+kind)
        elif strict and symbol and kind=='PART':
            box=json.loads(raw,object_pairs_hook=unique_object).get('BBOX')
            require(isinstance(box,list) and len(box)==4 and (symbol,h['id']) not in bounds,
                    '缺少唯一符号边框')
            l,b,r,t=map(number,box)
            require(l<=r and b<=t,'符号边框无效')
            bounds[symbol,h['id']]=[(l,b),(r,t)]
        elif symbol and kind=='PIN':
            pin=json.loads(raw,object_pairs_hook=unique_object if strict else None)
            if strict:
                require(h['id'] not in pins[symbol,pin['partId']],'重复符号引脚')
            pins[symbol,pin['partId']][h['id']]=pin
        elif symbol and kind=='ATTR':
            attr=json.loads(raw,object_pairs_hook=unique_object if strict else None)
            if attr['key']=='Pin Number':
                if strict:
                    require((symbol,attr['parentId']) not in numbers,'重复引脚编号属性')
                numbers[symbol,attr['parentId']]=str(attr['value'])
        elif strict and symbol and kind not in ('META','CANVAS','PREFERENCE'):
            drawn.add(symbol)
    symbols={a['parentId']:a['value'] for _,a in doc.all('ATTR') if a['key']=='Symbol'}
    if strict:
        bodies=dict(doc.all('COMPONENT'))
        require(len(symbols)==sum(a['key']=='Symbol' for _,a in doc.all('ATTR'))
                and symbols.keys()==bodies.keys()=={p['object'] for p in page['parts']},
                '符号归属不完整或重复')
    for part in page['parts']:
        key=part['object']
        body=bodies[key] if strict else doc.get('COMPONENT',key)
        symbol=symbols.get(key)
        local=pins[symbol,body['partId']]
        require(local and not body.get('isMirror') and body.get('rotation',0)%90==0,
                part['ref']+' 缺少可用符号或方向未支持')
        turns=int(body.get('rotation',0)//90)%4
        if strict:
            box=bounds.get((symbol,body['partId']),[])
            require(box or symbol not in drawn,'符号图形缺少边框 '+part['ref'])
            for _ in range(turns):
                box=[(-y,x) for x,y in box]
            archive['boxes'][part['ref']]=box
        rows=[]
        for ident,p in local.items():
            angle=p.get('rotation',0)
            require(angle%90==0,'非正交引脚')
            dx,dy=((-1,0),(0,-1),(1,0),(0,1))[int(angle//90)%4]
            x,y=number(p['x']),number(p['y'])
            for _ in range(turns):
                x,y,dx,dy=-y,x,-dy,dx
            name=part['ref']+'.'+numbers[symbol,ident]
            if strict:
                archive['owners'][name]=key+'-'+ident
            rows.append((name,x,y,dx,dy))
        yield part,key,body,rows
