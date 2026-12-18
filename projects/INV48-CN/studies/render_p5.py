"""Render the local draft's persisted LCEDA geometry. Windows preview, Pillow."""
from pathlib import Path
from collections import defaultdict
import json
from PIL import Image, ImageDraw, ImageFont
from functools import lru_cache

root=Path(__file__).resolve().parents[1]
meta=json.loads((root/'schematic-source.json').read_text('utf8'))
documents={}
for line in (root/meta['page']).read_text('utf-8-sig').splitlines():
    h,b=map(json.loads,line.removesuffix('|').split('||',1))
    if h['type']=='DOCHEAD':
        doc=documents[b['uuid']]=[]
    doc.append((h,b))
page=doc
s=3
img=Image.new('RGB',(2090*s,1430*s),'#f0f4f8')
d=ImageDraw.Draw(img)
ink='#122e4b'
blue='#224e95'
teal='#00765f'
muted='#465e79'
@lru_cache(None)
def font(size,bold):
    return ImageFont.truetype('C:/Windows/Fonts/msyh'+('bd' if bold else '')+'.ttc',round(size*s))
def text(x,y,t,size=10,col=ink,bold=False,anchor='lm'):
    d.text((x*s,y*s),t,font=font(size,bold),fill=col,anchor=anchor)
def line(points,color,width=1):
    d.line([(s*x,s*y) for x,y in points],fill=color,width=round(s*width),joint='curve')
def rect(x,y,w,h,col):
    d.rounded_rectangle((x*s,y*s,(x+w)*s,(y+h)*s),radius=10*s,fill=col)
rect(26,22,2038,92,ink)
text(58,65,'INV48-CN   /   48 W 离网逆变器',29,'white',True)
text(650,66,'P5     逻辑原理图     ·     20–30 V DC    /    220 V AC    /    50 Hz',18,'#c7e4f9')
text(2028,66,'预研草案    ·    禁止投板或上电',18,'#ffd09a',True,'rm')
for x,y,w,h,title in [(26,132,2038,230,'01     直流输入与隔离升压'),(26,375,2038,400,'02     低压辅助、数字控制、硬件联锁与隔离采样'),(26,788,792,522,'03     全桥 A 臂与隔离驱动'),(831,788,798,522,'04     全桥 B 臂与隔离驱动'),(1642,788,422,522,'05     LC 滤波与交流输出')]:
    rect(x,y,w,h+20 if y==788 else h,'white')
    line([(x+22,y+22),(x+22,y+42)],teal,4)
    text(x+37,y+31,title,15,ink,True)
dy=1430
attrs=defaultdict(dict)
wire_coords={b['lineGroup']:b for h,b in page if h['type']=='LINE'}
for h,b in page:
    if h['type']=='ATTR':attrs[b['parentId']][b['key']]=b
for h,b in page:
    if h['type']=='LINE':
        line([(b['startX'],dy-b['startY']),(b['endX'],dy-b['endY'])],teal,1.4)
    if h['type']=='COMPONENT':
        a=attrs[h['id']]
        x,y=b['x'],dy-b['y']
        for k,p in documents[a['Symbol']['value']]:
            if k['type']=='POLY':
                line([(x+pt['x'],y-pt['y']) for pt in p['points']],ink,1.5)
            if k['type']=='PIN':
                xx,yy=x+p['x'],y-p['y']
                vx,vy={0:(1,0),180:(-1,0),90:(0,-1),270:(0,1)}[p['rotation']]
                line([(xx,yy),(xx+p['length']*vx,yy+p['length']*vy)],blue,1.25)
                d.ellipse((xx*s-4,yy*s-4,xx*s+4,yy*s+4),fill=teal)
            if k['type']=='ATTR' and p.get('valueVisible'):
                text(x+p['x'],y-p['y']-3,p['value'],8,blue,False,'rm' if p['align'].startswith('RIGHT') else 'lm')
    if h['type']=='ATTR' and b.get('valueVisible'):
        key=b['key']
        x,y=b['x'],dy-b['y']
        if key=='NET':
            wire=wire_coords[b['parentId']]
            vertical=wire['startX']==wire['endX']
            text(x+4 if vertical else x,y-6,b['value'],9,teal,True,'rm' if b['align'].startswith('RIGHT') else 'lm')
        else:
            text(x,y-5,b['value'],10,blue if key=='Designator' else muted,key=='Designator')
text(52,1346,'34 个逻辑器件   /   35 个网络   /   128 个引脚     ·     同名网络互连，RTN 与 HVRET 保持隔离。控制器暂归低压侧，跨域接口需要独立复核。',15,ink,True)
text(52,1381,'TBD 表示待选，SIM 表示仿真假设。隔离升压、驱动、采样和联锁为功能符号。封装、母线储能及保护参数未定。',14,muted)
text(2026,1381,'REDA     /     INV48.SCH2',14,muted,True,'rm')
img.resize((4180,2860),Image.Resampling.LANCZOS).save(root/'P5.png')
