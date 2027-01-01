"""Layout and rewire existing symbol instances using their embedded pin definitions."""
from collections import defaultdict
import json
from pathlib import Path

from reda.core.contracts import check_status
from reda.checks.schematic import on_segment
from reda.core.digest import fingerprint, sha
from . import read,inventory,edit
from .document import require, number
from .layout import generate, units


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
    return dict(status=check_status(problems, missing),issues=problems,
                unknown=missing,pins=len(found),cross_page={k:sorted(v) for k,v in pages.items() if len(v)>1},
                scope='符号引脚与直接相连的网络标签',authorized=False)


def run(project,source,snapshot,groups,plan_id=None):
    model=read(project,source)
    require(model['snapshot']==snapshot and Path(source).parts[0] in ('engineering','candidates'),
            '原理图快照不符')
    folder=(project/source).parent
    rev=edit.Revision(folder,model)
    placed=generate(rev,groups)
    local=isinstance(groups,dict)
    if local:
        from .sheet_reflow import verify as review_local
        details=review_local(folder,model,groups,rev.docs)
        expected=dict(model['files'])
        expected.update({name:sha(doc.render()) for name,doc in rev.docs.items()})
        require(expected!=model['files'],'局部重排没有有效改动')
        digest=fingerprint(['sheet.local.v1',source,snapshot,groups,placed,expected])
    else:
        digest=fingerprint(['sheet.v1',source,snapshot,groups,placed])
    require(inventory(folder)==model['files'],'排版期间源文件变化')
    if plan_id is None:
        if local:
            return dict(status='PASS',scope='局部排版计划',id=digest,authorized=False,**placed,**details)
        return dict(status='PASS',scope='排版计划',id=digest,placements=placed,authorized=False)
    require(plan_id==digest,'排版计划已过期')
    def verify(root,after):
        if local:
            require(after['intent']==model['intent'] and after['nets']==model['nets'],'局部重排改变网表')
            require(review_local(root,after,groups)==details,'局部重排引脚或跨页端口回读不符')
            require(after['files']==expected,'局部重排副本与预览不符')
            return
        report=check(root,after)
        require(report['status']=='PASS' and model['nets']==after['nets'],'原理图回读失败 '+str(report)[:400])
    receipt=edit._apply(project,source,snapshot,[dict(op='generate_sheets',groups=groups)],(1,2),verify,
                        sheet_plan=True)
    if local:
        receipt=dict(receipt,**placed,**details)
    return dict(receipt,board_file=(Path(receipt['source']).parent/model['pcb']).as_posix())
