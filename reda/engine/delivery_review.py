"""On-demand, local verification of a selected turn's delivery. Never accepts a file path."""
from pathlib import Path
import re
import sqlite3

from reda.core.digest import fingerprint, sha
from reda.core.jsonio import parse_json
from reda.model import turn_evidence, turn_history
from reda.pipeline import shared_drafts
from reda.references.catalog import Index
from .files import deliverable_index


class Unavailable(ValueError):
    pass


def require(condition, status='inconsistent'):
    if not condition:
        raise Unavailable(status)


def read(project, path, expected, limit=16*1024**2):
    file = shared_drafts.checked_path(project,path)
    require(file.is_file(),'missing')
    with file.open('rb') as stream:
        raw = stream.read(limit+1)
    require(len(raw)<=limit,'too_large')
    require(sha(raw)==expected,'changed')
    return raw


def document(raw):
    data = parse_json(raw.decode('utf-8-sig'))
    require(isinstance(data,dict))
    return data


def preview(path, raw, digest):
    return dict(path=path, sha256=digest, bytes=len(raw), truncated=len(raw)>32768,
                text=raw[:32768].decode('utf-8-sig',errors='replace'))


def draft(project, stage, item, part):
    require(part in (None,'draft'))
    path, digest = item['path'], item['sha256']
    require(path in shared_drafts.targets(stage))
    raw = read(project,path,digest)
    current = next((d for d in deliverable_index(project) if d['path']==path and d['stage']==stage),None)
    require(current and current['sha256']==digest,'changed')
    require(current['status']=='draft' and current['versions'].get(item['key'])==item['version']
            and shared_drafts.managed_bytes(project,stage,path)==raw,'inputs_changed')
    result = dict(status='current',files=['draft'],verification=current['verification'],signed=current['signed'])
    if part:
        result['preview'] = preview(path,raw,digest)
    return result


def board(project, item, result, part):
    from reda.hardware_ir import inventory
    require(part in (None,'board','review','drc','cam'))
    require(item.get('sha256') and turn_evidence.digest(result.get('receipt_sha256')),'unbound')
    record = Index.peek(project,'autoboard',item['plan'])
    require(record,'unbound')
    require(record['engine']=='autoboard' and record['status']==record['write_status']=='PASS'
            and record['production']=='blocked' and record['authorized'] is False
            and turn_evidence.board_pin(record)==result['receipt_sha256']
            and record['plan']==item['plan'] and record['snapshot']==item['snapshot']
            and record['source']==result['source'] and record['board_file']==item['path'])
    source = Path(record['source'])
    root = source.parent.parent
    require(re.fullmatch('candidates/[0-9a-f]{32}',root.as_posix()) and source.suffix=='.eprj3'
            and source.parent.name==source.stem and source.name in record['files'])
    relative = Path(item['path']).relative_to(source.parent).as_posix()
    require(record['files'][relative]==item['sha256'] and '..' not in Path(relative).parts)
    require(shared_drafts.checked_path(project,source).is_file(),'missing')
    require(shared_drafts.checked_path(project,item['path']).is_file(),'missing')
    files = inventory((project/source).parent)
    require(files==record['files'] and fingerprint(files)==item['snapshot'],'changed')
    names = ('review.json','native-drc.json','cam.json','plan.json','constraints.json',
             'solution.json','review-Gerber.zip','review.356a')
    refs = {name:(root/'review'/name).as_posix() for name in names}
    require(set(record['evidence'])==set(refs.values()) and result['review']==refs['review.json'])
    digests = {name:record['evidence'][path] for name,path in refs.items()}
    content = {}
    for name,path in refs.items():
        raw = read(project,path,digests[name])
        if name in names[:4]:
            content[name] = raw
    report, drc, cam, plan = (document(content[name]) for name in names[:4])
    checks = report['checks']
    require(report['schema']=='reda.autoboard.review.v1' and plan['schema']=='reda.autoboard.plan.v1'
            and report['plan']==plan['id']==item['plan'] and plan['pcb']==relative
            and report['authorized'] is False and report['production']=='blocked'
            and report['snapshot']==drc['snapshot']==item['snapshot']
            and report['input']==plan['snapshot']==fingerprint(plan['files'])
            and checks['drc']==item['native_drc']==record['native_drc']=='PASS'
            and drc['state']=='passed' and drc['totalCount']==drc['failedItems']==checks['violations']==0
            and drc['violations']==[] and checks['cam']==cam==record['cam']
            and cam['status']==item['cam']=='PASS' and cam['production']=='blocked'
            and cam['opens']==cam['shorts']==cam['unassigned_copper']==0
            and drc['pcb_sha256']==cam['pcb_sha256']==item['sha256']
            and cam['gerber_sha256']==digests['review-Gerber.zip'] and cam['ipc_sha256']==digests['review.356a'])
    # A byte-identical board does not imply that the original source or constraints are current.
    require(plan['inputs']==record['inputs'] and set(plan['inputs'])<= {'board-constraints.json'})
    try:
        original = shared_drafts.checked_path(project,plan['source'])
        require(original.suffix=='.eprj3' and original.name in plan['files']
                and original.parent!=project and original.is_file())
        require(inventory(original.parent)==plan['files'])
        for path,digest in plan['inputs'].items():
            read(project,path,digest,65536)
    except (ValueError,OSError):
        return dict(status='inputs_changed',files=[],snapshot=item['snapshot'])
    view = dict(status='current',files=['board','review','drc','cam'],snapshot=item['snapshot'],
                sha256=item['sha256'],input=report['input'],native_drc=checks['drc'],cam=cam['status'],
                opens=cam['opens'],shorts=cam['shorts'],production='blocked',authorized=False)
    if part=='board':
        view['preview'] = preview(item['path'],read(project,item['path'],item['sha256'],100*1024**2),item['sha256'])
    elif part:
        name = dict(review='review.json',drc='native-drc.json',cam='cam.json')[part]
        view['preview'] = preview(refs[name],content[name],digests[name])
    return view


def check(project, stage, args):
    if (not isinstance(args,dict) or set(args)-{'turn_id','number','step','history_id','part'}
            or not all(turn_history.positive(args.get(k)) for k in ('turn_id','number','step'))
            or not turn_evidence.digest(args.get('history_id'))):
        raise ValueError('请选择有效的交付记录')
    tid = args['turn_id']
    with turn_history.reader(project,stage,args) as (db, identity):
        schema = turn_history.tables(db)
        if 'turns' not in schema or turn_history.segment_for(db,schema,stage,tid)!=args['number']:
            raise ValueError('交付记录已变化，请重新打开')
        rows = turn_history.load(db,schema,stage,tid,tid)
        item = next((v for v in rows[0].get('deliveries',[]) if v['step']==args['step']),None) if rows else None
        if not item or item['kind']=='preview':
            raise ValueError('未找到这一步的正式交付记录')
        result = rows[0]['steps'][item['step']-1]['result']
    try:
        if item['kind']=='draft':
            checked = draft(project,stage,item,args.get('part'))
        else:
            checked = board(project,item,result,args.get('part'))
    except Unavailable as error:
        checked = dict(status=str(error),files=[])
    except (KeyError,TypeError,ValueError,OSError,sqlite3.Error,RecursionError):
        checked = dict(status='inconsistent',files=[])
    if identity!=turn_history.history_id(project):
        raise ValueError('会话已变化，请重新打开')
    return dict(checked, history_id=identity, stage=stage, turn_id=tid, step=item['step'])
