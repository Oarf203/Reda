"""Emit new board geometry into a private copy of a synchronized LCEDA project."""
from functools import lru_cache

from reda import hardware_ir
from reda.core.digest import fingerprint
from reda.hardware_ir.document import Document, encode, require
from reda.ops import workspace
from reda.pcb.coordinates import MM
from .design import DRILL, VIA, collides, rect
from .placement import pads_at, verify
from .artwork import normalize


def mil(value):
    return round(value/MM,4)


def polygon(box):
    a,b,c,d=map(mil,box)
    return [a,b,'L',c,b,c,d,a,d,a,b]


def _add(doc,tag,body,key=None):
    doc.ticket+=1
    key=key or fingerprint([tag,doc.ticket,body])[:16]
    require((tag,key) not in doc.records,'图元标识冲突')
    head=dict(type=tag,ticket=doc.ticket,id=key)
    doc.added.append(encode(head)+'||'+encode(body)+'|\n')


def _stack(doc):
    for i in (15,16):
        item=doc.get('LAYER',encode(['LAYER',i]))
        require(item['layerType']=='SIGNAL' and not item['use'],'内层已启用')
        item.update(use=True,show=True)
    # Physical thickness includes both outer copper foils and solder masks.
    other=sum(b['thickness'] for k,b in doc.all('LAYER_PHYS') if k!=encode(['LAYER_PHYS',361]))
    core=round(mil(1.60)-other-2*(6.2992+.7087),4)
    require(42<=core<=48,'不支持的外层或阻焊厚度')
    for z,(layer,t) in enumerate(((361,6.2992),(15,.7087),(362,core),(16,.7087),(363,6.2992)),1001):
        fr4=layer>=361
        body=dict(thickness=t,material='FR4' if fr4 else None,permittivity=4.3 if fr4 else None,
                  lossTangent=.02 if fr4 else None,isKeepIsland=True,zIndex=z)
        key=encode(['LAYER_PHYS',layer])
        if layer==361:
            doc.get('LAYER_PHYS',key).update(body)
        else:
            _add(doc,'LAYER_PHYS',body,key)


def _text(doc,layer,x,y,text,size):
    _add(doc,'STRING',dict(partitionId='',groupId=0,locked=False,zIndex=-1,layerId=layer,
                           x=mil(x),y=mil(y),text=text,fontSize=mil(size),strokeWidth=mil(size*.155),
                           origin='CENTER_MIDDLE',fontFamily='default',angle=0,bold=0,italic=0,
                           reverse=False,expansion=0,mirror=layer==4,specialColor=None))


@lru_cache(maxsize=1)
def _offsets():
    return sorted(((i,j) for i in range(-12,13) for j in range(-12,13)),
                  key=lambda p:p[0]**2+p[1]**2)


def _legend(doc,d,layout,blocks,taken):
    def write(layer,text,size,trials,occupied):
        dx=size*(len(text)*.48+.4)
        dy=size*.72
        for x,y in trials:
            if not (dx+.28<x<d.w-dx-.28 and dy+.28<y<d.h-dy-.28):continue
            region=(x-dx,y-dy,x+dx,y+dy)
            if any(collides(region,other,.18) for other in occupied):continue
            _text(doc,layer,x,y,text,size)
            occupied.append(region)
            return True
        return False

    for r in sorted(d.legends):
        l,b,h,t=blocks[r]
        u,v=(l+h)/2,(b+t)/2
        msg=d.legends[r]
        def around():
            for k in (1.25,2.5,3.25,4.,5.,6.,7.):
                for move in (0,-.6,.6,-1.2,1.2):
                    yield u+move,b-k
                    yield u+move,t+k
                    yield l-len(msg)*.53-k,v+move
                    yield h+len(msg)*.53+k,v+move
        require(write(3,msg,1.,around(),taken),'功能丝印缺少空间 '+r)
    if d.title:
        spots=((d.w*x/20,d.h*y/20) for y in (3,17,2,18,4,16,6,14,10)
               for x in (10,9,11,8,12,7,13,6,14,5,15))
        require(write(3,d.title,1.65,spots,taken),'顶面缺少标题空间')
    bottom=[p.bounds for p in pads_at(d,layout['poses']).values() if p.through]
    bottom.extend((x-r/2,y-r/2,x+r/2,y+r/2) for x,y,r in layout['holes'])
    for msg,size in [('REDA  /  4L  /  EVT',1.10),('4L',.95)]:
        if write(4,msg,size,((d.w/2,y/2) for y in range(5,int(2*d.h))),bottom):break
    else:raise ValueError('底面缺少标识空间')


def _labels(d,doc,layout):
    poses=layout['poses']
    blocks={r:rect(d.bounds[r],pose) for r,pose in poses.items()}
    taken=list(blocks.values())+[(x-a/2,y-a/2,x+a/2,y+a/2) for x,y,a in layout['holes']]
    by_id={part['object']:r for r,part in d.model['components'].items()}
    labels={}
    for k,attr in doc.all('ATTR'):
        if attr['parentId'] not in by_id:continue
        r=by_id[attr['parentId']]
        if attr['key']=='Designator':
            require(attr['value']==r and r not in labels,'位号属性重复或不一致')
            labels[r]=doc.get('ATTR',k)
        else:
            require(not attr.get('valueVisible') and not attr.get('keyVisible'),'额外的可见属性需人工安排')
    require(labels.keys()==poses.keys(),'缺少位号属性')
    for r in sorted(labels,key=lambda r:(-len(d.by_ref[r]),r)):
        attr=labels[r]
        x,y,_=poses[r]
        l,b,h,t=blocks[r]
        u,v=(l+h)/2,(b+t)/2
        w=.42*len(r)+.15
        where=[]
        for k in (0,.45,.9,1.35,1.8,2.25,2.7):
            where.extend(((u+k,t+.86),(u-k,b-.86),(u-k,t+.86),(u+k,b-.86),
                          (l-w-.28,v+k),(h+w+.28,v-k),(l-w-.28,v-k),(h+w+.28,v+k)))
        where.extend((u+i*.5,v+j*.5) for i,j in _offsets())
        for a,c in where:
            region=(a-w,c-.59,a+w,c+.59)
            if not (w+.25<a<d.w-w-.25 and .84<c<d.h-.84):continue
            if not any(collides(region,other,.12) for other in taken):
                taken.append(region)
                attr.update(x=mil(a),y=mil(c),origin='CENTER_MIDDLE',fontSize=mil(.82),strokeWidth=mil(.14),
                            angle=0,mirror=False,keyVisible=False,valueVisible=True,layerId=3)
                break
        else:
            attr.update(x=mil(x),y=mil(y),angle=0,keyVisible=False,valueVisible=False)
    _legend(doc,d,layout,blocks,taken)


def render(data,d,layout,routing):
    require(not routing['errors'] and routing['routes'].keys()==d.by_net.keys(),'存在未完成网络')
    verify(d,layout['poses'])
    doc=Document(data,'PCB',extra_tags=('LAYER','LAYER_PHYS'))
    doc.normalize_display()
    _stack(doc)
    for r,(x,y,a) in layout['poses'].items():
        comp=doc.get('COMPONENT',d.model['components'][r]['object'])
        comp.update(x=mil(x),y=mil(y),angle=a)
    _labels(d,doc,layout)
    common=dict(partitionId='',groupId=0,locked=False)
    shape=dict(common,zIndex=-1)
    frame=dict(shape,netName='',locked=True,specialColor=None)
    _add(doc,'POLY',dict(frame,layerId=11,width=4,path=polygon((0,0,d.w,d.h)),polyType='NORMAL'))
    for x,y,dia in d.mounts:
        _add(doc,'FILL',dict(frame,layerId=12,width=.2,fillStyle='SOLID',isBridgingCopper=False,
                             path=['CIRCLE',mil(x),mil(y),mil(dia/2)],networkList=[],refs=[]))
    for name,row in sorted(routing['routes'].items()):
        for layer,x,y,u,v in row['lines']:
            _add(doc,'LINE',dict(shape,netName=name,layerId=layer,width=mil(row['width']),
                                 startX=mil(x),startY=mil(y),endX=mil(u),endY=mil(v)))
        for x,y in row['vias']:
            _add(doc,'VIA',dict(common,netName=name,centerX=mil(x),centerY=mil(y),viaDiameter=mil(VIA),
                                holeDiameter=mil(DRILL),viaType='NORMAL',ruleName='',topSolderExpansion=None,
                                bottomSolderExpansion=None,unusedInnerLayers=[],propagationDelay=0))
    for layer,name in [(1,d.ground),(15,d.ground),(2,d.ground),*((16,n) for n in d.planes)]:
        _add(doc,'POUR',dict(shape,netName=name,layerId=layer,width=.2,name=f'{name} L{layer}',order=1,
                             path=[polygon(routing['fields'][name])],pourType=dict(pourType='SOLID',fineness=8),
                             keepIsland=False))
    return doc.render()


def materialize(d,source,folder,layout,routing, *, artwork=None):
    """The caller owns a fresh destination. No inherited DRC or release reports."""
    path=workspace.copy_for_view(d.project,source,folder)
    files=hardware_ir.inventory(folder)
    require(files.get(d.model['pcb'])==d.model['files'][d.model['pcb']] and
            all(d.model['files'].get(k)==v for k,v in files.items()),'新副本和原始文件摘要不一致')
    target=folder/d.model['pcb']
    target.write_bytes(render(target.read_bytes(),d,layout,routing))
    counts=normalize(folder,d,layout['poses'])
    if artwork is not None:artwork.update(counts)
    return path
