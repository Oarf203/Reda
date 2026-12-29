"""Rebuild in a private session, close, reopen, export and verify the saved revision."""
from base64 import b64decode
import json
import math
from pathlib import Path

from reda import hardware_ir
from reda.checks import drc, netlist
from reda.core import security
from reda.core.digest import fingerprint
from reda.core.jsonio import load_json, parse_json, store
from reda.hardware_ir.document import require
from reda.integrations import lceda
from reda.ops import driver
from reda.pcb.coordinates import MM
from reda.pcb.geometry import extract
from . import cam
from .design import LAYERS
from .placement import pads_at, verify


class Violations(ValueError):
    def __init__(self,report):
        super().__init__(f"原生 DRC 有 {report['totalCount']} 项")
        self.report=report


def identity(path,pcb,uuid):
    """Only generated fills, client and save times may differ on reopening."""
    files=hardware_ir.inventory(path.parent)
    manifest=load_json(path)
    board=manifest['profile']['pcbs'][uuid]
    for k in ('version','updateTime'):board.pop(k,None)
    records=[]
    active=False
    for line in (path.parent/pcb).read_text(encoding='utf-8-sig').splitlines():
        if not line.strip():continue
        h,b=line.split('||',1)
        h=parse_json(h)
        b=b.removesuffix('|')
        if h['type']=='DOCHEAD':
            doc=parse_json(b)
            active=doc.get('docType')=='PCB' and doc.get('uuid')==uuid
            if active:
                for k in ('version','updateTime','client'):doc.pop(k,None)
            b=doc
        elif active and h['type']=='POURED':
            continue
        elif b:
            b=parse_json(b)
        records.append((h['type'],h.get('id'),b))
    files[pcb]=fingerprint(records)
    files[path.name]=fingerprint(manifest)
    return files


def check_references(path,model):
    """Resolve the board reference that a standalone PCB validator cannot see."""
    profile=load_json(path)['profile']
    board,pcb=model['board_id'],model['pcb_id']
    pages=model['pages']
    sheets=profile.get('sheets',{})
    schematics=profile.get('schematics',{})
    pcbs=profile.get('pcbs',{})
    require(board and profile.get('boards',{}).get(board,{}).get('uuid')==board and
            pcbs.keys()=={pcb} and pcbs[pcb].get('uuid')==pcb and pcbs[pcb].get('board')==board,
            '工程清单与 PCB 的板标识不一致')
    require(len(schematics)==1 and len(sheets)==len(pages) and sheets.keys()=={p['page'] for p in pages},
            '工程清单的图页或原理图不一致')
    for p in pages:
        sheet=sheets[p['page']]
        sch=schematics.get(p['schematic'],{})
        require(sheet.get('uuid')==p['page'] and sheet.get('schematic_uuid')==p['schematic'] and
                sch.get('uuid')==p['schematic'] and sch.get('board')==board and p['audit']['status']=='pass',
                '原理图页与 PCB 的归属或结构不一致 '+p['page'])
    links=model['links']
    require(len(links)==len(model['components']) and {v['ref'] for v in links}==model['components'].keys()
            and all(v['status']=='matched' for v in links),'原理图实例与 PCB 未全部匹配')


def readback(d,path,layout, *, poured):
    """Re-parse geometry in the native coordinate system including pad transforms."""
    folder=path.parent
    model=hardware_ir.read(folder.parent,folder.name+'/'+path.name)
    before=d.model
    if before['pages']:
        require(model['board_id']==before['board_id'] and
                {p['page'] for p in model['pages']}=={p['page'] for p in before['pages']},'副本图页或板标识变化')
        check_references(path,model)
    require(model['pcb_id']==before['pcb_id'] and model['pcb']==before['pcb'] and
            model['intent']['pins']==before['intent']['pins'] and not model['baseline']['failures'] and
            model['components'].keys()==before['components'].keys(),'副本的工程、焊盘或网络变化')
    poses={}
    for r,part in model['components'].items():
        require(all(part.get(k)==before['components'][r].get(k) for k in
                    ('object','device','footprint','manufacturer','mpn','supplier_part','package','pins')),
                '元件身份或选型变化 '+r)
        loc=part['placement']
        actual=(loc['x']*MM,loc['y']*MM,loc['angle'])
        require(loc['layerId']==1 and math.dist(actual,layout['poses'][r])<.00001,'副本位姿变化 '+r)
        poses[r]=actual
    checks=verify(d,poses)
    board=extract(folder/model['pcb'],model)
    require(board.layers==LAYERS and board.routable==LAYERS and board.outline is not None and
            math.dist([n*MM for n in board.outline.bounds],(0,0,d.w,d.h))<.00001,
            '副本板框或铜层不符')
    thickness=sum(row['thickness'] for row in board.physical)*MM
    require(abs(thickness-1.60)<.00001,'叠层总厚度不符')
    pins=pads_at(d,poses)
    require(len(board.pads())==len(pins),'焊盘计数不符')
    for pad in board.pads():
        expected=pins[pad.ref+'.'+pad.pin]
        require(pad.net==expected.net and (len(pad.layers)>1)==expected.through and
                math.dist(expected.center,[v*MM for v in pad.center])<.00001 and
                math.dist(expected.bounds,[v*MM for v in pad.shape.bounds])<.00001,'原生焊盘不符 '+expected.key)
    if poured:
        actual={(v['net'],v['layer']) for v in board.fill_evidence if v['complete'] and v['used_for_screening']}
        expected={(d.ground,i) for i in (1,2,15)}|{(n,16) for n in d.planes}
        require(actual==expected and len(board.fill_evidence)==len(expected),'缺少完整的重铺铜证据')
    return model,dict(layers=list(board.layers),thickness_mm=round(thickness,5),
                      decoupling=checks,filled=len(board.fills))


def invoke(d,path,**action):
    security.checkpoint()
    args=dict(uuid=d.model['pcb_id'],count=len(d.by_ref),**action)
    timeout=440 if action.get('pages') else 300
    with lceda.headless(driver.call,path.resolve(strict=True)) as sid:
        security.checkpoint()
        reply=driver.call('invoke','--session',sid,'--code-file',Path(__file__).parents[1]/'native.js',
                          '--args',json.dumps(args),'--timeout',str(timeout*1000),timeout=timeout+15)
        require(isinstance(reply,dict) and reply.get('uuid')==args['uuid'],'未确认原生 PCB 身份')
    security.checkpoint()
    return reply


def run(d,path,layout,routing,output):
    folder=path.parent
    pcb=folder/d.model['pcb']
    doc=d.model['pcb_id']
    before=identity(path,d.model['pcb'],doc)
    readback(d,path,layout,poured=False)
    driver.validate(pcb)
    repour=dict(count=3+len(d.planes),refs=sorted(d.by_ref))
    saved=invoke(d,path,repour=repour)
    require(saved.get('saved') is True and saved.get('rebuilt')==repour['count'],'重铺保存不完整')
    require(before==identity(path,d.model['pcb'],doc),'原生重铺修改了设计记录，已拒绝发布')
    check=driver.validate(pcb)
    bound=hardware_ir.inventory(folder)
    pages=[p['page'] for p in d.model['pages']]
    result=invoke(d,path,pages=pages,plots=True)
    require(hardware_ir.inventory(folder)==bound,'原生检查期间副本变动')
    report=result['report']
    audit=drc.inspect_report(report)
    if audit['totalCount']:raise Violations(report)
    if pages:
        item=result['schematic']
        require(item['pages']==pages and item['erc']==[],'原理图页不符或原生 ERC 不为空')
        enet=parse_json(item['netlist'].lstrip('\ufeff'))
        comparison=netlist.compare(enet,d.model['intent']['pins'])
        require(comparison['status']=='pass','重开导出的原理图网表与输入不符')
        require(not (folder/'actual.json').exists(),'已有同名网表')
        store(folder/'actual.json',enet)
        bound['actual.json']=driver.sha(folder/'actual.json')
    output.mkdir()
    gerber,ipc=output/'review-Gerber.zip',output/'review.356a'
    for key,file in (('gerber',gerber),('ipc',ipc)):
        require(isinstance(result.get(key),str) and 0<len(result[key])<=16000000,'未返回完整光绘')
        file.write_bytes(b64decode(result[key],validate=True))
    model,detail=readback(d,path,layout,poured=True)
    require(model['files']==bound,'副本或网表核验期间变动')
    evidence=dict(report,pcb_sha256=bound[d.model['pcb']],snapshot=model['snapshot'],document=doc)
    store(output/'native-drc.json',evidence)
    proof=cam.analyze(d,pcb,gerber,ipc,layout,routing)
    store(output/'cam.json',proof)
    require(hardware_ir.inventory(folder)==bound,'光绘复核期间工程变动')
    return model,dict(format=check['summary'],drc='PASS',violations=0,cam=proof,
                      erc='PASS' if pages else 'UNVERIFIED',pages=len(pages),
                      netlist=comparison if pages else None,readback=detail)
