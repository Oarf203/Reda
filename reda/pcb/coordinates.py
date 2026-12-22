"""封装局部 → 顶视板坐标。只在入口换单位，禁止按碰撞数猜测镜像轴。

transform 接收 unit（mil/mm）、placement（x/y/angle/layerId）、局部 points，
以及可选 coordinate_profile。bottom_flip 指取反的局部分量；先镜像，再逆时针
旋转，最后加器件原点。polygon_frame=footprint 时路径已含锚点平移。
输出 pose 可直接并入装配零件。装配固定翻转局部 X 和 Z，Y 取反等价于多转
180°。贴片表应比较 native_angle_deg，不应比较适配后的 rotation_deg。
"""
import math

from reda.hardware_ir.document import require, number

MM = .0254


def point(p):
    require(isinstance(p, (list, tuple)) and len(p)==2, '坐标必须是 [x,y]')
    return tuple(map(number,p))


def polyline(path):
    require(isinstance(path,(list,tuple)),'轮廓需要坐标数组')
    if len(path)==1 and isinstance(path[0],list):path=path[0]
    require(4<=len(path)<=60000,'轮廓点数量无效')
    pts=[point(path[:2])]
    i=2
    while i<len(path):
        angle=0
        if path[i]=='L':i+=1
        elif path[i]=='ARC':
            require(i+3<len(path),'圆弧数据不完整')
            angle=number(path[i+1])
            require(0<abs(angle)<360,'圆弧角度无效')
            i+=2
        x,y=point(path[i:i+2])
        i+=2
        if angle:
            a,b=pts[-1]
            theta=math.radians(angle)
            factor=.5/math.tan(theta/2)
            u,v=(x+a)/2-(y-b)*factor,(y+b)/2+(x-a)*factor
            radius=math.hypot(a-u,b-v)
            require(0<radius<=1e10,'退化或超限圆弧')
            start=math.atan2(b-v,a-u)
            count=max(2,math.ceil(abs(theta)*math.sqrt(radius/.008)))
            require(count<=4096 and len(pts)+count<=80000,'弧段过密')
            for j in range(1,count):
                t=start+theta*j/count
                pts.append((u+radius*math.cos(t),v+radius*math.sin(t)))
        pts.append((x,y))
    return pts


def profile(value):
    if value is None:
        return None
    require(type(value) is dict and set(value) == {'source', 'bottom_flip', 'polygon_frame'}
            and type(value['source']) is str and 0 < len(value['source']) <= 160
            and value['source'].strip() and value['source'].isprintable()
            and value['bottom_flip'] in ('x', 'y') and value['polygon_frame'] in ('pad', 'footprint'),
            '坐标约定需要来源 source、bottom_flip (x/y) 和 polygon_frame (pad/footprint)')
    return value.copy()


def _bottom(loc):
    require(type(loc) is dict and type(loc.get('layerId')) is int and loc['layerId'] in (1, 2),
            '安装面必须为顶层 1 或底层 2')
    return loc['layerId'] == 2


def layer(layer_id, loc):
    require(type(layer_id) is int, '图元层号无效')
    if _bottom(loc):
        if layer_id in (1, 2):
            return 3 - layer_id
        if layer_id in (3, 4):
            return 7 - layer_id
    return layer_id


def pose(loc, coordinate_profile=None, scale=MM):
    bottom = _bottom(loc)
    spec = profile(coordinate_profile)
    angle = number(loc.get('angle'))
    if bottom and spec and spec['bottom_flip'] == 'y':
        angle += 180
    return dict(origin=[number(loc.get(k))*scale for k in ('x', 'y')],
                rotation_deg=angle % 360, side='bottom' if bottom else 'top', mirror=bottom)


def _matrix(p):
    angle = math.radians(p['rotation_deg'])
    c, s = math.cos(angle), math.sin(angle)
    c, s = (0 if abs(t) < 1e-15 else t for t in (c, s))
    sign = -1 if p['mirror'] else 1
    return (sign*c, -s, sign*s, c, *p['origin'])


def place(shape, loc, coordinate_profile=None):
    """内部几何保留输入单位。孔、丝印、焊盘与装配共用同一位姿。"""
    from shapely import affinity
    return affinity.affine_transform(shape, _matrix(pose(loc, coordinate_profile, 1)))


def transform(params: dict) -> dict:
    require(type(params) is dict and params.keys() <= {'unit', 'placement', 'points', 'coordinate_profile'}
            and params.get('unit') in ('mm', 'mil'), '需要明确 mm 或 mil，禁止混合单位')
    points = params.get('points', [])
    require(type(points) is list and len(points) <= 40000, '局部坐标数量超限')
    loc = params.get('placement')
    scale = MM if params['unit'] == 'mil' else 1
    spec = profile(params.get('coordinate_profile'))
    p = pose(loc, spec, scale)
    a, b, c, d, x, y = _matrix(p)
    out = []
    for point in points:
        require(type(point) is list and len(point) == 2, '局部坐标应为 [x,y]')
        u, v = [number(i)*scale for i in point]
        out.append([x+a*u+b*v, y+c*u+d*v])
    return dict(unit='mm', view='top', pose=p, points=out, native_angle_deg=loc['angle'],
                coordinate_profile=spec, status='UNVERIFIED', authorized=False,
                limits=['底面沿用旧版局部 X 取反，未提供来源约定'] if p['mirror'] and not spec else [])
