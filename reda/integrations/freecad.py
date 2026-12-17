"""P10. Passive, snapshot-bound mm exchange. No project-supplied code is executed."""
from shapely import Point
from reda.hardware_ir.document import number,require
from reda.pcb.geometry import point,rectangle

MM=.0254


def payload(board,r,snapshot):
    require(board.outline is not None and not board.outline.interiors,'机械导出需要完整外框')
    def mm(v):return round(v*MM,8)
    def xy(p):return [mm(n) for n in p]
    dims=board.bounds()
    require(all(ref in dims for ref in board.parts),'机械导出缺少器件边界')
    parts=[]
    for ref,origin in sorted(board.parts.items()):
        left,bottom,right,top=dims[ref].bounds
        parts.append(dict(ref=ref,origin=xy(origin),box=list(map(mm,(left,bottom,right,top))),
                          height=r['heights_mm'].get(ref),fixed=ref in board.locked or ref in r['fixed']))
    for x,y,d in r['mounts_mm']:
        hole=Point(x/MM,y/MM).buffer(d/(2*MM))
        require(board.outline.contains(hole) and not any(c.shape.intersects(hole) for c in board.copper),
                '安装孔越界或碰到已解析的铜箔')
    return dict(schema='reda.mechanical.v1',snapshot=snapshot,unit='mm',
                outline=[xy(p) for p in board.outline.exterior.coords],
                thickness=r['thickness_mm'],margin=r['case_margin_mm'],mounts=r['mounts_mm'],parts=parts,
                status='UNVERIFIED',note='占位体采用焊盘外包框，缺失高度用 1 mm 显示；机械尺寸需实测')


def accept(board,r,snapshot):
    # Reserve the enclosing square on every layer, including candidate routes.
    for x,y,d in r['mounts_mm']:
        board.keepouts.append(rectangle([(x-d/2)/MM,(y-d/2)/MM,(x+d/2)/MM,(y+d/2)/MM]))
    change=r['mechanical']
    if change is None:return {}
    require(isinstance(change,dict) and set(change)=={'schema','unit','snapshot','moves','keepouts'}
            and change['schema']=='reda.mechanical.changes.v1' and change['unit']=='mm'
            and change['snapshot']==snapshot,'机械约束格式或快照不符')
    moves,keepouts=change['moves'],change['keepouts']
    require(isinstance(moves,dict) and set(moves)<=board.parts.keys() and len(moves)<=64
            and isinstance(keepouts,list) and len(keepouts)<=100,'机械位号或禁布区无效')
    require(all(isinstance(zone,list) for zone in keepouts),"机械禁布区需要矩形列表")
    board.keepouts.extend(rectangle([number(v)/MM for v in zone]) for zone in keepouts)
    return {k:tuple(round(n/MM,5) for n in point(p)) for k,p in moves.items()}
