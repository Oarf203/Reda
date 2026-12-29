"""Trim silkscreen strokes and explicit stencil polygons in shared local footprints.

Only the footprint artwork is adjusted, never the pads, holes, symbol, wiring or
library IDs. Apply the same transformation to each embedded instance of a library.
"""
import io
import json

from shapely import get_parts
from shapely.geometry import box, LineString, Polygon
from shapely.ops import unary_union

from reda.hardware_ir.document import require, encode
from reda.pcb.coordinates import MM, polyline
from .design import rect, rotate


def _path(coords):
    first,*rest=[(round(x/MM,4),round(y/MM,4)) for x,y in coords]
    return [*first,'L',*(q for p in rest for q in p)]


def _windows(d,poses):
    windows={}
    for ref,(x,y,angle) in poses.items():
        uid=d.model['components'][ref]['footprint']
        inverse=(360-angle)%360
        window=box(*rect((0,0,d.w,d.h),(*rotate((-x,-y),inverse),inverse)))
        if uid not in windows:
            pads=unary_union([box(*p.bounds) for p in d.by_ref[ref]])
            windows[uid]=window,pads
        else:
            old,pads=windows[uid]
            windows[uid]=old.intersection(window),pads
    return windows


def _trim(tag,item,window,pads):
    path=item['path']
    if tag=='POLY':
        # Keep pin-one circles intact. The final CAM check includes them.
        if path[0]=='CIRCLE':return path
        width=item['width']*MM
        line=LineString([(x*MM,y*MM) for x,y in polyline(path)])
        safe=window.buffer(-.18-width/2).difference(pads.buffer(.18+width/2))
        if safe.covers(line):return path
        # Preserve the primitive identity and the longest visible stroke.
        segments=[g for g in get_parts(line.intersection(safe))
                  if g.geom_type=='LineString' and g.length>=.12]
        return _path(max(segments,key=lambda g:g.length).coords) if segments else None
    require(len(path)==1,'不支持复合钢网开口')
    poly=Polygon([(x*MM,y*MM) for x,y in polyline(path)])
    require(poly.is_valid and poly.area>0,'钢网多边形无效')
    if pads.buffer(.025).covers(poly):return path
    clipped=poly.intersection(pads.buffer(-.005))
    require(clipped.geom_type=='Polygon' and not clipped.interiors and clipped.area>=.72*poly.area,
            '钢网开口偏移过大，需人工核对封装')
    return [_path(clipped.exterior.coords)]


def normalize(folder,d,poses):
    windows=_windows(d,poses)
    counts={'silk':0,'paste':0,'omitted_strokes':0}
    for name in [d.model['pcb'],*(p['file'] for p in d.model['pages'])]:
        path=folder/name
        raw=path.read_bytes()
        prefix=b'\xef\xbb\xbf' if raw.startswith(b'\xef\xbb\xbf') else b''
        lines=list(io.StringIO(raw.decode('utf-8-sig')))
        uid=None
        for i,line in enumerate(lines):
            if not line.strip():continue
            header,body=line.strip().split('||',1)
            tag=json.loads(header)['type']
            if tag=='DOCHEAD':
                b=json.loads(body.removesuffix('|'))
                uid=b['uuid'] if b['docType']=='FOOTPRINT' else None
            if uid not in windows or tag not in ('POLY','FILL'):continue
            item=json.loads(body.removesuffix('|'))
            if item.get('layerId')!=(3 if tag=='POLY' else 7):continue
            mod=_trim(tag,item,*windows[uid])
            if mod==item['path']:continue
            require(not item.get('locked'),'封装图形锁定')
            if name==d.model['pcb']:
                counts['silk' if tag=='POLY' else 'paste']+=1
                counts['omitted_strokes']+=int(mod is None)
            if mod is None:
                lines[i]=''
            else:
                item['path']=mod
                suffix=line[line.rfind('}')+1:]
                lines[i]=header+'||'+encode(item)+suffix
        result=prefix+''.join(lines).encode()
        if raw!=result:path.write_bytes(result)
    return counts
