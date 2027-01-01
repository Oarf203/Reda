"""Deterministic comparison and bounded, explicitly scoped repair."""
from pathlib import Path
from tempfile import TemporaryDirectory

from reda import hardware_ir
from reda.core import security
from reda.core.digest import file_sha, fingerprint, sha
from reda.core.jsonio import parse_json
from reda.hardware_ir.document import Document, require
from .design import Design, LAYERS, rect
from .native_review import readback
from .placement import variants, pads_at
from .render import materialize
from .routing import route
from .verify import preflight

CONFIG='board-constraints.json'


def constraints(project,options):
    require(type(options) is dict and set(options)=={'autoboard'},'自动四层板不可混用其他 PCB 策略')
    value=options['autoboard']
    if isinstance(value,dict):
        return value,{}
    require(value==CONFIG,'请选择项目根目录的 board-constraints.json 或输入内联约束')
    file=hardware_ir.checked(project,CONFIG)
    require(file.stat().st_size<=65536,'四层板约束文件过大')
    raw=file.read_bytes()
    return parse_json(raw.decode('utf-8-sig')),{CONFIG:sha(raw)}


def unchanged(d,inputs):
    security.checkpoint()
    require(hardware_ir.inventory((d.project/d.model['source']).parent)==d.model['files'],'生成期间输入工程变化')
    for k,digest in inputs.items():
        require(file_sha(hardware_ir.checked(d.project,k))==digest,'生成期间约束文件变化')


def geometry(d,layout,routing):
    poses=layout['poses']
    return dict(size_mm=[d.w,d.h],layers=list(LAYERS),unit='mm',parts=poses,
                bounds={r:rect(d.bounds[r],pose) for r,pose in poses.items()},
                pads=[dict(key=k,net=p.net,bounds=p.bounds,through=p.through) for k,p in pads_at(d,poses).items()],
                holes=layout['holes'],module=d.module,fields=routing['fields'],ground=d.ground,
                routes=routing['routes'],classes=d.kinds,decoupling=layout['decoupling'])


def plan(project,source,snapshot,options):
    spec,inputs=constraints(project,options)
    d=Design(project,source,snapshot,spec)
    report=dict(schema='reda.autoboard.plan.v1',source=source,snapshot=snapshot,files=d.model['files'],
                inputs=inputs,pcb=d.model['pcb'],selected=0,selected_engine=None,authorized=False,
                native_drc='UNVERIFIED',cam='UNVERIFIED',production='blocked',
                native_rework=d.rework,blockers=[],status='BLOCKED',versions=[],result=None)
    layouts,bad=variants(d)
    report['versions'].extend(dict(v,status='FAIL',stage='placement') for v in bad)
    accepted=[]
    for row in layouts:
        security.checkpoint()
        attempt=dict(variant=row['variant'],status='FAIL',stage='routing',
                     weighted_hpwl_mm=row['weighted_hpwl_mm'])
        report['versions'].append(attempt)
        try:
            paths=route(d,row)
            attempt.update(iterations=paths['iterations'],unresolved=paths['errors'],
                           completed=len(paths['routes']),lines=paths['lines'],vias=paths['vias'],
                           length_mm=paths['length_mm'])
            if paths['errors']:continue
            attempt['stage']='preflight'
            result=preflight(d,row,paths)
            attempt.update(status='PASS',cost=result['cost'],classes=result['classes'])
            accepted.append((result['cost'],row['variant'],row,paths,result))
        except ValueError as exc:
            security.checkpoint()
            attempt['error']=str(exc)
    report['versions'].sort(key=lambda t:t['variant'])
    chosen=None
    if accepted:
        _,variant,row,paths,result=min(accepted)
        chosen=dict(layout=row,routing=paths)
        artwork={}
        with TemporaryDirectory(prefix='reda-four-layer-') as tmp:
            path=materialize(d,source,Path(tmp)/Path(source).stem,**chosen,artwork=artwork)
            preview,detail=readback(d,path,row,poured=False)
        report.update(status='UNVERIFIED',selected=variant+1,variant=variant,selected_engine='autoboard',
                      result=result,geometry=geometry(d,row,paths),preview_snapshot=preview['snapshot'],
                      readback=detail,artwork=artwork,iterations=paths['iterations'],
                      scope='同步空板四层候选预览，待原生重铺、DRC 和独立光绘复核')
    else:
        report['blockers']=['未找到通过矢量预检的全连通候选，请查看各方案的未通网络和约束错误']
    unchanged(d,inputs)
    report['id']=fingerprint([d.digest,inputs,report])
    return d,report,chosen


def affected(violations,net_names,pcb=None):
    """Resolve structured net names or object IDs on the exact board checked by DRC."""
    objects={}
    if pcb is not None:
        doc=Document(pcb.read_bytes(),'PCB')
        for tag,kind in (('LINE','Track'),('VIA','Via')):
            for key,body in doc.all(tag):
                objects[kind,key]=body['netName']
    def visit(value,found,depth=0):
        if depth>6:return
        if isinstance(value,list):
            for item in value:visit(item,found,depth+1)
        if isinstance(value,dict):
            for key,v in value.items():
                if key in ('net','netName','net1','net2') and isinstance(v,str) and v:
                    require(v in net_names,'原生错误含未知网络')
                    found.add(v)
                elif key=='nets' and isinstance(v,list):
                    require(all(isinstance(n,str) and n in net_names for n in v),'原生错误含未知网络')
                    found.update(v)
                else:visit(v,found,depth+1)
    names=set()
    for row in violations:
        found=set()
        visit(row,found)
        for key in ('obj1','obj2'):
            kind=row.get(key+'Type')
            if kind in ('Track','Via'):
                obj=row.get(key)
                net=objects.get((kind,obj)) if isinstance(obj,str) else None
                require(net in net_names,'原生错误的走线或过孔与当前 PCB 不一致')
                found.add(net)
        require(found,'无法将原生错误限定到已知网络')
        names.update(found)
    return sorted(names)


def repair(d,chosen,violations,attempt,*,pcb=None):
    """Keep the entire placement, stack and every unrelated routed tree."""
    original=chosen['routing']
    names=affected(violations,d.by_net,pcb)
    require(0<len(names)<=min(8,len(d.by_net)-1),'无法将原生错误限定到少量已知网络，停止局部返工')
    keep={n:v for n,v in original['routes'].items() if n not in names}
    paths=route(d,chosen['layout'],priority=names,keep=keep,extra_clearance=.04*attempt)
    require(not paths['errors'],'原生局部返工仍有未连通网络 '+str(paths['errors']))
    if d.ground in keep:paths['stitching']=original['stitching']
    require(all(fingerprint(paths['routes'][n])==fingerprint(v) for n,v in keep.items()),
            '局部返工改变了受保护网络')
    require(fingerprint(paths['routes'])!=fingerprint(original['routes']),'局部返工未产生新走线')
    candidate=dict(layout=chosen['layout'],routing=paths)
    result=preflight(d,**candidate)
    return candidate,dict(nets=names,retained=len(keep),cost=result['cost'],iterations=paths['iterations'])
