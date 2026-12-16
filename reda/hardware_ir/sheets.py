"""Layout and rewire existing symbol instances using their embedded pin definitions."""
from collections import defaultdict
import json
from pathlib import Path

from reda.checks.schematic import on_segment
from reda.core.digest import fingerprint
from . import read,inventory,edit
from .edit import require,number


def units(path,doc,page):
    pins=defaultdict(dict)
    numbers={}
    for line in path.read_text(encoding='utf-8-sig').splitlines():
        if not line.strip() or line.endswith('|||'):continue
        header,raw=line.strip().removesuffix('|').split('||',1)
        h=json.loads(header)
        kind=h['type']
        if kind=='DOCHEAD':
            meta=json.loads(raw)
            symbol=meta.get('uuid') if meta['docType']=='SYMBOL' else None
        elif symbol and kind=='PIN':
            pin=json.loads(raw)
            pins[symbol,pin['partId']][h['id']]=pin
        elif symbol and kind=='ATTR':
            attr=json.loads(raw)
            if attr['key']=='Pin Number':
                numbers[symbol,attr['parentId']]=str(attr['value'])
    symbols={a['parentId']:a['value'] for _,a in doc.all('ATTR') if a['key']=='Symbol'}
    for part in page['parts']:
        key=part['object']
        body=doc.get('COMPONENT',key)
        symbol=symbols.get(key)
        local=pins[symbol,body['partId']]
        require(local and not body.get('isMirror') and body.get('rotation',0)%90==0,
                part['ref']+' 缺少可用符号或方向未支持')
        rows=[]
        for ident,p in local.items():
            angle=p.get('rotation',0)
            require(angle%90==0,'非正交引脚')
            dx,dy=((-1,0),(0,-1),(1,0),(0,1))[int(angle//90)%4]
            x,y=number(p['x']),number(p['y'])
            for _ in range(int(body.get('rotation',0)//90)%4):
                x,y,dx,dy=-y,x,-dy,dx
            rows.append((part['ref']+'.'+numbers[symbol,ident],x,y,dx,dy))
        yield part,key,body,rows


def check(folder,model):
    expected=model['intent']['pins']
    found={}
    problems=[]
    missing=[]
    pages=defaultdict(set)
    for page in model['pages']:
        path=folder/page['file']
        doc=edit.Document(path.read_bytes(),'SCH_PAGE')
        labels={a['parentId']:a['value'] for _,a in doc.all('ATTR') if a['key']=='NET'}
        segments=[((b['startX'],b['startY']),(b['endX'],b['endY']),labels.get(b['lineGroup']))
                  for _,b in doc.all('LINE')]
        require(len(segments)<=5000,'原理图过大')
        for part,key,body,rows in units(path,doc,page):
            for pin,x,y,_,_ in rows:
                nets={n for a,b,n in segments if on_segment((x+body['x'],y+body['y']),a,b)}
                if None in nets:missing.append(pin+' 导线无明确网络')
                if pin in found or len(nets)>1:problems.append(pin+' 引脚重复或多网')
                net=next(iter(nets),'')
                found[pin]=net
                if net:pages[net].add(page['page'])
                if pin not in expected or expected[pin]!=net:problems.append(pin+' 分网不符')
    missing.extend(sorted(expected.keys()-found.keys()))
    if not found:missing.append('缺少原理图引脚')
    return dict(status='FAIL' if problems else 'UNVERIFIED' if missing else 'PASS',issues=problems,
                unknown=missing,pins=len(found),cross_page={k:sorted(v) for k,v in pages.items() if len(v)>1},
                scope='符号引脚与直接相连的网络标签',authorized=False)


def generate(rev,groups):
    model=rev.model
    require(model['pages'] and all(link['status']=='matched' for link in model['links']),
            '需要已匹配原理图和 PCB 实例')
    require(isinstance(groups,list) and all(isinstance(g,list) and g for g in groups),'分组格式错误')
    order=[ref for group in groups for ref in group]
    require(len(set(order))==len(order) and set(order)<=model['components'].keys(),'位号未知或重复')
    order.extend(sorted(model['components'].keys()-set(order)))
    placed=[]
    seen=set()
    for page in model['pages']:
        name=page['file']
        doc=rev.doc(name)
        symbols=list(units(rev.root/name,doc,page))
        wires={k for k,_ in doc.all('WIRE')}
        for tag,key in list(doc.records):
            if tag in ('LINE','WIRE') or (tag=='ATTR' and doc.records[tag,key][2].get('parentId') in wires):
                doc.remove(tag,key)
        rev.geometry[name]={}
        labels={}
        symbols.sort(key=lambda t:order.index(t[0]['ref']))
        top=790
        for i,(part,key,body,rows) in enumerate(symbols):
            if i%6==0:
                ys=[b for *_,pins in symbols[i:i+6] for _,a,b,_,_ in pins]
                y=top-max(25,max(ys))-20
                top=y+min(-25,min(ys))-25
            x=120+(i%6)*180
            require(top>=20 and all(abs(a)<=65 for _,a,b,_,_ in rows),
                    part['ref']+' 超出图页网格')
            for ident,a in doc.all('ATTR'):
                if a.get('parentId')==key and a.get('x') is not None and a.get('y') is not None:
                    doc.get('ATTR',ident)
                    a['x']+=x-body['x']
                    a['y']+=y-body['y']
            body.update(x=x,y=y)
            placed.append(dict(ref=part['ref'],unit=part.get('unit'),page=page['page'],x=x,y=y))
            for pin,a,b,dx,dy in rows:
                require(pin not in seen,'重复引脚 '+pin)
                seen.add(pin)
                net=model['intent']['pins'][pin]
                if not net:continue
                u,v=x+a,y+b
                end=(u+dx*15,v+dy*10)
                require(end not in labels,'标签重叠 '+pin)
                labels[end]=net
                wire=doc.append('WIRE',dict(groupId='',locked=False,zIndex=doc.ticket+1))
                line=dict(lineGroup=wire,startX=u,startY=v,endX=end[0],endY=end[1],
                          strokeColor=None,strokeStyle=None,fillColor=None,strokeWidth=None,fillStyle=None,yAxisDirection='up')
                rev.geometry[name][doc.append('LINE',line)]=line
                doc.append('ATTR',dict(parentId=wire,key='NET',value=net,x=end[0],y=end[1],
                            valueVisible=True,keyVisible=False,rotation=0,align='RIGHT_BOTTOM' if dx<0 else 'LEFT_BOTTOM',
                            groupId='',locked=False,zIndex=doc.ticket+1,yAxisDirection='up'))
    require(seen==model['intent']['pins'].keys(),'器件库引脚与意图不完整')
    return placed


def run(project,source,snapshot,groups,plan_id=None):
    model=read(project,source)
    require(model['snapshot']==snapshot and Path(source).parts[0] in ('engineering','candidates'),
            '原理图快照不符')
    folder=(project/source).parent
    rev=edit.Revision(folder,model)
    placed=generate(rev,groups)
    require(inventory(folder)==model['files'],'排版期间源文件变化')
    digest=fingerprint(['sheet.v1',source,snapshot,groups,placed])
    if plan_id is None:
        return dict(status='PASS',scope='排版计划',id=digest,placements=placed,authorized=False)
    require(plan_id==digest,'排版计划已过期')
    def verify(root,after):
        report=check(root,after)
        require(report['status']=='PASS' and model['nets']==after['nets'],'原理图回读失败 '+str(report)[:400])
    receipt=edit._apply(project,source,snapshot,[dict(op='generate_sheets',groups=groups)],(1,2),verify,
                        sheet_plan=True)
    return dict(receipt,board_file=(Path(receipt['source']).parent/model['pcb']).as_posix())
