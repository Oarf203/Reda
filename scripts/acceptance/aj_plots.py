"""Optional offline presentation of a verified AJ review bundle. Pillow required."""
from pathlib import Path
import json
import os
import sys
from tempfile import TemporaryDirectory

from PIL import Image, ImageDraw, ImageOps
from shapely import get_parts

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from reda.pcb.autoboard.cam import read_data,group_pins,ipc_points,COPPER
from reda.pcb.autoboard.plot_reader import capsule,union
from reda.core.jsonio import load_json
from scripts.acceptance.aj_acceptance import prepare,verify


def review_page(bundle):
    path=bundle/'review'
    plan=load_json(path/'plan.json')
    solution=load_json(path/'solution.json')
    report=load_json(path/'review.json')
    data=dict(cam=report['checks']['cam'],quality=solution['quality'],pads=plan['geometry']['pads'],
              routes=solution['routing']['routes'],variant=plan['selected'],total=len(plan['versions']),
              passed=sum(v['status']=='PASS' for v in plan['versions']),repairs=len(report['repairs']),
              versions=[{k:v[k] for k in ('variant','status','length_mm','vias','cost','unresolved','error')
                         if k in v} for v in plan['versions']],
              rounds=plan['iterations'],snapshot=report['snapshot'],plan=report['plan'])
    raw=json.dumps(data,separators=(',',':'),ensure_ascii=False,allow_nan=False).replace('<','\\u003c')
    template=Path(__file__).with_name('aj_review.html').read_text('utf8')
    (bundle/'index.html').write_text(template.replace('/*AJ_DATA*/',raw),encoding='utf8')


def draw(bundle,scale=36):
    review=bundle/'review'
    plots,plated,vias,holes=read_data(review/'review-Gerber.zip',apertures=(apertures:={}))
    intent=json.loads((ROOT/'projects/MP4-FM-R1/engineering-intent.json').read_bytes())
    points=list(ipc_points((review/'review.356a').read_text('utf8'),intent))
    islands,names,_=group_pins(plots,points,plated,vias,apertures)
    size=json.loads((review/'cam.json').read_bytes())['board_mm']
    out=bundle/'images'
    out.mkdir(exist_ok=True)
    w,h=[round(s*scale) for s in size]
    def xy(coords):
        return [(round(x*scale),round(h-y*scale)) for x,y in coords]
    def mask(shapes):
        result=Image.new('L',(w,h))
        painter=ImageDraw.Draw(result)
        for poly in sorted(shapes,key=lambda s:s.area,reverse=True):
            painter.polygon(xy(poly.exterior.coords),fill=255)
            for ring in poly.interiors:painter.polygon(xy(ring.coords),fill=0)
        return result
    bores=mask([capsule(*d) for d in plated+holes])
    for k in COPPER:
        outside=k in ('GTL','GBL')
        image=Image.new('RGB',(w,h),'#0a302e' if outside else '#142535')
        def ink(color,a):
            image.paste(color,mask=a)
        ink('#176048' if outside else '#327574',mask(islands[k]))
        if k=='G2':
            for n,color in [('V30','#b67243'),('V33','#36778e')]:
                ink(color,mask([poly for poly,name in zip(islands[k],names[k]) if name==n]))
        if outside:
            mask_key,silk=('GTS','GTO') if k=='GTL' else ('GBS','GBO')
            ink('#34946a',mask(plots[k]['Track']))
            ink('#69af84',mask(plots[k]['Via']))
            ink('#e2bd72',mask(get_parts(union(plots[mask_key]))))
            ink('#f8f5e6',mask(get_parts(union(plots[silk]))))
        else:
            ink('#c3cbd1',mask(plots[k].get('Pad',[])))
            ink('#a9b7c2',mask(plots[k].get('Via',[])))
        ink('#05111c',bores)
        image=image.resize((w//2,h//2),Image.Resampling.LANCZOS)
        image.save(out/(k+'.png'),optimize=True)
        if k=='GBL':ImageOps.mirror(image).save(out/'rear.png',optimize=True)


if __name__=='__main__':
    bundle=Path(sys.argv[1]).resolve(strict=True)
    with TemporaryDirectory(prefix='reda-aj-plots-') as temp:
        os.environ['REDA_CONFIG_HOME']=str(Path(temp)/'config')
        os.environ['REDA_PROJECTS']=temp
        project=Path(temp).resolve()/'MP4-FM-AJ'
        print(verify(project,prepare(project),bundle))
    draw(bundle)
    review_page(bundle)
