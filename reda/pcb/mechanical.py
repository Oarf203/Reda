"""Compatibility entry point for the passive FreeCAD exchange."""
from reda.integrations.freecad import MM, accept, payload as _payload
from .coordinates import pose


def payload(board, r, snapshot):
    """机械交换沿用毫米制板坐标，模型位姿只使用适配后的角度。"""
    data = _payload(board, r, snapshot)
    for row in data['parts']:
        loc = board.placements.get(row['ref'])
        if loc is not None:
            placement = pose(loc, board.coordinate_profile)
            placement.pop('origin')  # 保留机械导出已有的精度和原点
            row.update(placement, native_angle_deg=loc['angle'])
    return dict(data, coordinate_profile=board.coordinate_profile, limits=sorted(board.unknown))
