"""Pin geometry and deterministic layout. Caller owns revision and publication."""
from .document import require
from .symbol_units import units


def generate(rev,groups):
    if isinstance(groups,dict):
        from .sheet_reflow import generate_local
        return generate_local(rev,groups)
    model=rev.model
    require(model['pages'] and all(link['status']=='matched' for link in model['links']),
            '需要已匹配原理图和 PCB 实例')
    require(isinstance(groups,list) and all(isinstance(g,list) and g for g in groups),'分组格式错误')
    order=[ref for group in groups for ref in group]
    require(len(set(order))==len(order) and set(order)<=model['components'].keys(),'位号未知或重复')
    order.extend(sorted(model['components'].keys()-set(order)))
    priority = {ref: i for i, ref in enumerate(order)}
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
        symbols.sort(key=lambda t:priority[t[0]['ref']])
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
