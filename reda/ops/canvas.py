"""Read-only drawing projections. One board, its verified pages and one snapshot per view."""
import math
from pathlib import Path

from reda.checks import schematic
from reda.core import security
from reda.ops import driver, evidence, workspace


def _line(body):
    points = [body.get(key) for key in ('startX','startY','endX','endY')]
    if all(type(n) in (float,int) and math.isfinite(n) for n in points):
        return points


def _page(project, page):
    records = schematic.read_pages((project/page['file']).read_bytes())[page['page']]
    positions, lines = {}, []
    for ident,(kind,body,_) in records.items():
        if kind=='COMPONENT':
            xy = [body.get(k) for k in ('x','y')]
            if all(type(n) in (float,int) and math.isfinite(n) for n in xy):
                positions[ident] = xy
        if kind=='LINE' and (line:=_line(body)):
            lines.append(line)
    return positions, lines


def drawing(project, board_file='', snapshot='', document=''):
    index = workspace.EngineeringSnapshot(project)
    files = index.board_files()
    if not files and not board_file:
        return dict(files=[],documents=[],parts=[],lines=[],pads=[],native=False)
    marker=project/'native-schematic.json'
    if not board_file and marker.is_file() and marker.resolve()==marker and marker.stat().st_size<=1024**2:
        from reda.core.jsonio import load_json
        import re
        record=load_json(marker)
        name=record.get('name') if isinstance(record,dict) else None
        if isinstance(name,str) and re.fullmatch(r'G-[0-9a-f]{16}',name):
            current=f'engineering/{name}/pcb/PCB1.epcb2'
            if current in files:
                board_file=current
    key = board_file or next((k for k in files if k.startswith('engineering/')),files[0])
    info,board,pages,links = index.drawing(key)
    if snapshot and snapshot!=info['snapshot']:
        raise workspace.SnapshotChanged()
    documents = [dict(id=board.get('pcb_id',''),kind='pcb',file=key,title=Path(key).stem)]
    documents += [dict(id=p['page'],kind='sch',file=p['file'],title=p['title'] or Path(p['file']).stem)
                  for p in pages if p['page']]
    ids = [d['id'] for d in documents]
    if len(ids)!=len(set(ids)) or (document and document not in ids):
        raise ValueError('文档未绑定到当前板或标识重复')
    active = documents[ids.index(document)] if document else documents[0]
    parts = []
    if active['kind']=='pcb':
        geometry = {}
        evidence.parse(project/key,geometry=geometry)
        lines = [line for body in geometry.values() if (line:=_line(body))]
        for link in links:
            ref = link['ref']
            other = link.get('schematic',{})
            part = dict(link['pcb'],**board['components'][ref],status=link['status'])
            if link['status']=='matched':
                part.update(peer=other['page'],peerObject=other['object'])
                for field in ('value','mpn','package','supplier_part'):
                    if other.get(field):
                        part.setdefault(field,other[field])
            parts.append(part)
    else:
        page = next(p for p in pages if p['page']==active['id'])
        positions,lines = _page(project,page)
        by_object = {row['schematic']['object']:row for row in links
                     if row.get('schematic',{}).get('page')==active['id']}
        for item in page['parts']:
            link = by_object.get(item['object'],{})
            part = dict(item,status=link.get('status','missing'))
            if item['object'] in positions:
                part['x'],part['y'] = positions[item['object']]
            if part['status']=='matched':
                part.update(peer=documents[0]['id'],peerObject=link['pcb']['object'])
            parts.append(part)
    if len(parts)>10000 or len(board['pads'])>100000:
        raise ValueError('超出交互视图容量，请使用工程索引分页查询')
    index.validate()
    native = bool(info['manifest'] and Path(info['manifest']).parts[0] in ('engineering','candidates')
                  and all(ids) and driver.cli_path())
    return dict(files=files,board=info,documents=documents,document=active,parts=parts,pads=board['pads'],
                lines=lines[:30000],truncated=len(lines)>30000,native=native,authorized=False)


def handle(project, actor, action, args):
    if not isinstance(args,dict) or not all(isinstance(s,str) and len(s)<=1024 for s in args.values()):
        raise ValueError('视图参数无效')
    if not (project/'.pipeline/P0.json').is_file() or (project/'.pipeline').resolve()!=project/'.pipeline':
        raise ValueError('请选择已初始化项目')
    active = security.ACTIVE.get()
    if active and (security.key(active[0])!=security.key(project) or active[1]!=actor):
        raise security.AccessDenied('视图不可跨项目或工序')
    with security.session(project,actor) as epoch:
        if action=='canvas_progress' and not args:
            import time
            from reda.core.jsonio import load_json
            path=project/'.pipeline/drawing.json'
            if path.resolve()!=path or not path.is_file() or path.stat().st_size>3000000:
                return {}
            info=load_json(path)
            if not isinstance(info,dict) or time.time()-path.stat().st_mtime>180:
                return {}
            return {k:info[k] for k in ('phase','page','total','updated','png','board') if k in info}
        if action=='canvas_view':
            if set(args)-{'board_file','snapshot','document'}:
                raise ValueError('未知工程视图参数')
            return drawing(project,**args)
        from reda.ops import canvas_bridge
        return canvas_bridge.run(project,actor,epoch,action,args)
