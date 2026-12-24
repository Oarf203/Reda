"""Draw editable LCEDA Pro drafts with local logical symbols, never a fabricated ENET."""
from collections import Counter
from datetime import datetime
import json
from pathlib import Path
import re
import time
from uuid import uuid4

from reda.checks import schematic
from reda.core.jsonio import load_json, parse_json, store
from reda.core.locks import writer
from reda.core import security
from reda.ops import driver
from reda.integrations import lceda


def ident():
    return uuid4().hex[:16]


def parse(parts, wiring):
    if not isinstance(parts,list) or not 1 <= len(parts) <= 200:
        raise ValueError('需要 1–200 个逻辑器件')
    specs = {}
    for row in parts:
        if not isinstance(row,list) or len(row)!=6:
            raise ValueError('器件格式应为 [位号,符号,标注,x,y,引脚名]')
        ref,shape,title,x,y,pins=row
        if (not isinstance(ref,str) or not re.fullmatch('[A-Z]{1,5}[1-9][0-9]{0,4}',ref)
                or ref in specs or shape not in ('R','RV','L','F','C','Q','IC')
                or not isinstance(title,str) or not re.fullmatch(r'[\w .+/%()-]{1,48}',title)
                or not all(type(v) is int and 0<v<10000 for v in (x,y))
                or not isinstance(pins,str)):
            raise ValueError('无效或重复器件')
        labels=pins.split()
        if (not 2<=len(labels)<=32 or any(not re.fullmatch(r'[A-Za-z0-9_+-]{1,12}',s) for s in labels)
                or (shape!='IC' and len(labels)!=(3 if shape=='Q' else 2))):
            raise ValueError('引脚定义无效 '+ref)
        specs[ref]=(shape,title,x,y,labels)
    wires={}
    if not isinstance(wiring,str) or len(wiring)>32000:
        raise ValueError('连线过长')
    for line in wiring.splitlines():
        if not line.strip():
            continue
        ref,*nets=line.split()
        if (ref in wires or ref not in specs or len(nets)!=len(specs[ref][-1])
                or any(not re.fullmatch('[A-Z][A-Z0-9_]{0,23}',n) for n in nets)):
            raise ValueError('重复位号、未知网络或引脚数错误 '+ref[:12])
        wires[ref]=nets
    if set(specs)!=set(wires):
        raise ValueError('缺少器件连线 '+','.join(sorted(set(specs)-set(wires))))
    single=[n for n,count in Counter(n for row in wires.values() for n in row).items() if count<2]
    if single:
        raise ValueError('悬空网络 '+','.join(single))
    return specs,wires


class Document:
    def __init__(self):
        self.lines=[]
        self.ticket=0
        self.client=ident()
        self.now=int(time.time()*1000)

    def put(self,kind,body,key=None):
        self.ticket+=1
        head=dict(type=kind,ticket=self.ticket)
        if kind!='DOCHEAD':
            head['id']=key or ident()
        def enc(obj):
            return json.dumps(obj,ensure_ascii=False,separators=(',',':'))
        self.lines.append(enc(head)+'||'+enc(body)+'|')
        return head.get('id')

    def begin(self,kind,uid,meta):
        self.put('DOCHEAD',dict(docType=kind,client=self.client,uuid=uid,updateTime=self.now,
                                version=str(self.now),editVersion='4.1.128',user={}))
        self.put('META',meta,'META')

    def attr(self,parent,key,value,x=None,y=None,align='LEFT_BOTTOM',part=None,size=None):
        data=dict(groupId='',locked=False,zIndex=self.ticket,parentId=parent,key=key,value=value,
                  keyVisible=False,valueVisible=x is not None,x=x,y=y,rotation=0,color=None,
                  fillColor=None,fontFamily=None,fontSize=size,strikeout=False,underline=False,
                  italic=False,fontWeight=False,align=align,yAxisDirection='up')
        if part:
            data.update(partId=part,version='2.0')
        self.put('ATTR',data)

    def symbol(self,ref,shape,title,labels):
        sym,device=ident(),ident()
        name='REDA_'+ref
        part=name+'.1'
        self.begin('SYMBOL',sym,dict(title=name,description='Logical draft',tags=[],docType=2,source=''))
        self.put('CANVAS',dict(originX=0,originY=0,yAxisDirection='up'),'CANVAS')
        half=(len(labels)+1)//2
        w,h={'Q':(20,20),'R':(10,4),'F':(10,4),'RV':(4,10),'C':(10,10),'L':(20,6)}.get(shape,(70,half*10+10))
        self.put('PART',dict(BBOX=[-w,-h,w,h],title=part),part)
        self.attr('','Symbol',name,part=part)
        self.attr('','Designator',re.sub('[0-9]+','?',ref),part=part)
        def poly(*points):
            self.put('POLY',dict(partId=part,groupId='',locked=False,zIndex=self.ticket,
                     points=[dict(x=a,y=b) for a,b in points],closed=False,strokeColor=None,
                     strokeStyle=None,fillColor=None,strokeWidth=None,fillStyle=None,
                     startShape=None,endShape=None,yAxisDirection='up'))
        pins=[(-20,0,10,0),(20,0,10,180)]
        if shape in ('IC','R','RV','F'):
            poly((-w,-h),(w,-h),(w,h),(-w,h),(-w,-h))
        if shape=='IC':
            pins=[(-90 if i<half else 90,(half-1)*10-20*(i%half),20,0 if i<half else 180)
                  for i in range(len(labels))]
        elif shape=='F':
            poly((-10,0),(10,0))
        elif shape=='L':
            pins=[(-30,0,10,0),(30,0,10,180)]
            for a in range(-20,20,10):
                poly((a,0),(a+1,4),(a+5,6),(a+9,4),(a+10,0))
        elif shape in ('C','RV'):
            pins=[(0,20,10,270),(0,-20,10,90)]
            if shape=='C':
                for s in (-1,1):
                    poly((0,s*10),(0,s*2))
                    poly((-10,s*2),(10,s*2))
        elif shape=='Q':
            pins=[(-30,0,10,0),(0,30,10,270),(0,-30,10,90)]
            poly((-20,0),(-13,0))
            poly((-13,-12),(-13,12))
            for a in (-10,0,10):
                poly((-9,a-3),(-9,a+3))
            poly((-9,10),(0,10),(0,20))
            poly((-9,-10),(0,-10),(0,-20))
            poly((-9,0),(0,0),(0,-10))
            poly((-4,3),(-9,0),(-4,-3))
            poly((0,14),(12,14),(12,4))
            poly((0,-14),(12,-14),(12,-4))
            poly((7,-4),(17,-4),(12,4),(7,-4))
            poly((7,4),(17,4))
        for n,((x,y,length,rotation),label) in enumerate(zip(pins,labels),1):
            pid=self.put('PIN',dict(partId=part,groupId='',locked=False,zIndex=self.ticket,display=True,
                     x=x,y=y,length=length,rotation=rotation,color=None,pinShape='NONE',yAxisDirection='up'))
            visible=shape=='IC'
            self.attr(pid,'Pin Name',label,((w-4) if x>0 else (4-w)) if visible else None,
                      y-4 if visible else None,'RIGHT_BOTTOM' if x>0 else 'LEFT_BOTTOM',part,8)
            self.attr(pid,'Pin Number',str(n),(w+4 if x>0 else -w-4) if visible else None,
                      y+1 if visible else None,'LEFT_BOTTOM' if x>0 else 'RIGHT_BOTTOM',part,7)
            self.attr(pid,'Pin Type','Undefined',part=part)
        attrs={'Add into BOM':'yes','Convert to PCB':'yes','Symbol':sym,'Designator':re.sub('[0-9]+','?',ref),
               'Name':'={Value}','Value':title,'SymbolName':name,'Description':'Logical draft. Package unassigned.'}
        self.begin('DEVICE',device,dict(title=name,tags=[],source='',images=[],attributes=attrs))
        return part,sym,device,pins,w,h


def draw(folder,parts,wiring):
    specs,wires=parse(parts,wiring)
    doc=Document()
    board,sch,page=ident(),ident(),ident()
    symbols={ref:doc.symbol(ref,v[0],v[1],v[-1]) for ref,v in specs.items()}
    doc.begin('SCH_PAGE',page,dict(title='P5',schematic=sch,source='',zIndex=1))
    terminals=[]
    for i,(ref,(shape,title,x,y,labels)) in enumerate(specs.items(),1):
        part,sym,device,pins,w,h=symbols[ref]
        cid=doc.put('COMPONENT',dict(partId=part,x=x,y=y,rotation=0,isMirror=False,zIndex=doc.ticket,
                attrs=dict(Devices='[]',Footprints='[]',DeviceName=None,FootprintName=None,
                           pinClass={},differentialPairClass={},Symbols='[]'),yAxisDirection='up'))
        doc.attr(cid,'Symbol',sym)
        doc.attr(cid,'Device',device)
        doc.attr(cid,'Unique ID','gge'+str(i))
        vertical=shape in ('Q','C','RV')
        tx,ty=(x+w+9,y+2) if vertical else (x-w,y+h+17)
        doc.attr(cid,'Designator',ref,tx,ty,size=10)
        doc.attr(cid,'Value',title,tx,ty-13,size=9)
        for (dx,dy,length,rot),net in zip(pins,wires[ref]):
            ax,ay=x+dx,y+dy
            vx,vy={0:(-20,0),180:(20,0),270:(0,20),90:(0,-20)}[rot]
            terminals.append((ax,ay,vx,vy,net))
    # Direct wires between adjacent, opposed terminals. Other nets use local labelled stubs.
    occupied=set()
    for i,(ax,ay,vx,vy,net) in enumerate(terminals):
        if i in occupied:
            continue
        bx,by=ax+vx,ay+vy
        lx,ly=bx,by
        neighbours=[(abs(u-ax)+abs(v-ay),j) for j,(u,v,_,_,_) in enumerate(terminals)
                    if (u-ax)*vx+(v-ay)*vy>0 and (u-ax)*vy==(v-ay)*vx]
        if neighbours:
            length,j=min(neighbours)
            u,v,rx,ry,label=terminals[j]
            if 40<=length<=260 and j not in occupied and (rx,ry,label)==(-vx,-vy,net):
                bx,by=u,v
                occupied.add(j)
                lx,ly=(ax+bx)/2,(ay+by)/2
        wire=doc.put('WIRE',dict(groupId='',locked=False,zIndex=doc.ticket))
        doc.put('LINE',dict(lineGroup=wire,startX=ax,startY=ay,endX=bx,endY=by,
                strokeColor=None,strokeStyle=None,fillColor=None,strokeWidth=None,fillStyle=None,yAxisDirection='up'))
        doc.attr(wire,'NET',net,lx,ly,'RIGHT_BOTTOM' if vx<0 else 'LEFT_BOTTOM',size=9)
    path=folder/'sch'/'Schematic1'/'P5.esch2'
    path.parent.mkdir(parents=True,exist_ok=False)
    path.write_text('\n'.join(doc.lines)+'\n',encoding='utf8')
    common=dict(source='',version=str(doc.now),updateTime=doc.now)
    profile=dict(boards={board:dict(uuid=board,title='Board1',zIndex=1)},
                 schematics={sch:dict(uuid=sch,name='Schematic1',board=board,**common)},
                 sheets={page:dict(uuid=page,title='P5',schematic_uuid=sch,zIndex=1,**common)},
                 pcbs={},panels={},blockSymbols={},simSchematics={},simulations={})
    date=datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    manifest=dict(name=folder.name,created_at=date,updated_at=date,content='Research draft - NOT FOR FABRICATION',
                  archive=False,cbb_project=0,thumb='',ticket=1,g_ticket=1,boards=[],block_symbol_attrs_groups={},
                  default_sheet='',branch_uuid='',pcb_count=0,format='folder',profile=profile,config=dict(defaultSheet='',settings={}))
    project=folder/(folder.name+'.eprj3')
    project.write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding='utf8')
    return project


def export_native(manifest,page):
    with lceda.headless(driver.call,manifest) as sid:
        security.checkpoint()
        result=driver.call('invoke','--session',sid,'--code-file',Path(__file__).with_name('export_schematic.js'),
                           '--args',json.dumps(dict(page=page)),'--timeout','90000',timeout=100)
        if result.get('page')!=page or not result.get('enet'):
            raise ValueError('原生网表导出失败 '+str(result.get('phase',''))+' '+str(result.get('error',''))[:120])
        return result


def receipt(info,check):
    summary=dict(info)
    issues=summary.pop('native_drc')
    summary['drc_counts']=dict(Counter(row.get('rule','unknown') for row in issues if isinstance(row,dict))) if isinstance(issues,list) else None
    if check['status']!='pass':
        return dict(status='mismatch',differences=check['differences'][:8],**summary)
    return dict(status='generated',next='check_netlist',**summary)


def _blocked(root,missing):
    # Never reinterpret wiring as physical pins or spend a legacy copy grant on draw_native.
    from reda.schematic.draft import GUARDS
    from reda.schematic.preflight import assess, guide
    result=guide(dict(status='BLOCKED',scope='logical_draft',missing=missing,**GUARDS),assess(root)[1])
    result['reason']='旧工具仅生成逻辑草案，未执行绘图 · '+result['missing'][0]
    return result


def generate(project,wiring):
    from reda.checks import netlist
    from reda.pipeline.prerequisites import upstream
    root=Path(project).resolve(strict=True)
    with writer(root):
        plan=root/'schematic-parts.json'
        intent=root/'intent.json'
        dest=root/'schematic.net'
        evidence=root/'schematic-source.json'
        base=root/'engineering'
        for path in (base,plan,intent,dest,evidence):
            if security.safe_path(root,path)!=path:
                raise ValueError('禁止链接路径')
        missing=['旧逻辑草案缺 '+p.name for p in (plan,intent) if not p.is_file()]
        if missing:
            return _blocked(root,missing)
        try:
            parents=upstream(root)
        except (security.AccessDenied,security.ApprovalRequired):
            raise
        except (ValueError,OSError) as exc:
            return _blocked(root,['请先验收上游工序 · '+str(exc)[:160]])
        if dest.exists() or evidence.exists():
            raise ValueError('已存在网表或来源记录，请在新设计副本中绘制')
        initial={p.name:driver.sha(p) for p in (plan,intent)}
        parts=load_json(plan)
        folder=base/('P5-'+ident())
        manifest=draw(folder,parts,wiring)
        source=folder/'sch'/'Schematic1'/'P5.esch2'
        report=schematic.check(source)
        if report['status']!='pass':
            raise ValueError('原理图结构检查未通过')
        driver.validate(source)
        native=export_native(manifest,report['page'])
        security.checkpoint()
        if (parents!=upstream(root) or driver.sha(source)!=report['sha256']
                or any(driver.sha(root/f)!=digest for f,digest in initial.items())):
            raise ValueError('原理图或输入在导出期间改变，请复核副本')
        candidate=folder/'export.net'
        candidate.write_bytes(native['enet'].encode('utf8'))
        check=netlist.compare(parse_json(native['enet']),load_json(intent))
        paths={k:v.relative_to(root).as_posix() for k,v in dict(manifest=manifest,page=source,export=candidate).items()}
        info=dict(**paths,counts=report['counts'],pin_count=check['actual_pins'],
                  native_drc=native['drc'],scope='logical_draft',release='BLOCKED')
        store(folder/'generation.json',dict(**info,verification=check,wiring=wiring))
        if check['status']!='pass':
            return receipt(info,check)
        files={**initial,**{f:driver.sha(root/f) for f in paths.values()}}
        if evidence.exists() or dest.exists():
            raise ValueError('已有其他导出，保留候选')
        with evidence.open('x',encoding='utf8') as f:
            json.dump(dict(**info,files=files),f,indent=2)
        with dest.open('xb') as f:
            f.write(candidate.read_bytes())
        return receipt(info,check)
