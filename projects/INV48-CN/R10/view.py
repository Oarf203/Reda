"""Offline review sheet. No external scripts or resources."""
from pathlib import Path
from html import escape
from reda.core.jsonio import load_json
from ..R9.audit import digest,check

h=Path(__file__).resolve().parent
data=load_json(h/'route-06/ibom.json')
receipt=load_json(h/'receipts.json')
check(receipt['sha256']['route-06/ibom.json']==digest(h/'route-06/ibom.json'),'BOM version')
g=data['geometry']
def points(ps):
    return ' '.join(f'{x:.3f},{y:.3f}' for x,y in ps)

canvas=[]
for c in g['traces']:
    canvas.append(f'<polyline class="l{c["layer"]}" points="{points(c["points"])}" stroke-width="{c["width"]}"><title>{escape(c["net"])}</title></polyline>')
for p in g['pads']:
    canvas.append(f'<polygon data-ref="{escape(p["ref"])}" points="{points(p["poly"])}"><title>{escape(p["ref"]+"."+p["pin"]+" "+p["net"])}</title></polygon>')
for via in g['vias']:
    x,y=via['center']
    canvas.append(f'<circle cx="{x}" cy="{y}" r="10" stroke="#d9f3f2" stroke-width="5"/>')
for item in data['parts']:
    x,y=item['x'],item['y']
    canvas.append(f'<text x="{x}" y="{-y}" transform="scale(1,-1)">{item["ref"]}</text>')
buttons=[]
for row in receipt['same_layer_pairs']:
    (x,y),(a,b)=row['points_mil']
    buttons.append(f'<button data-gap="{x},{y},{a},{b}">{escape(row["pair"])}<b>{row["gap_mm"]:.3f} mm</b><small>铜层 {"/".join(map(str,row["layers"]))}</small></button>')
parts=[]
for row in data['groups']:
    refs=' '.join(row['refs'])
    parts.append(f'<button data-refs="{escape(refs)}">{escape(row["mpn"])}<b>× {row["qty"]}</b><small>{escape(refs)}</small></button>')
page="""<!DOCTYPE html><html lang="zh"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>INV48-CN · R10 走线审查</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#0d1724;color:#eef5ff;font:15px system-ui}
header,footer,nav{display:flex;align-items:center;gap:16px;padding:14px 22px;flex-wrap:wrap}
strong{font-size:20px}em{color:#ffcc82;font-style:normal}header{border-bottom:1px solid #30435a}
main{display:grid;grid-template-columns:1fr 330px;height:calc(100vh - 135px);min-height:440px}
aside{background:#152335;overflow:auto}section{display:flex;flex-direction:column;min-width:0}
button{cursor:pointer;background:#20344a;border:1px solid #354b66;color:inherit;padding:8px 12px;border-radius:6px}
button:hover,button.active{background:#34516e}aside button{display:block;width:100%;text-align:left;border-radius:0;border:0;border-bottom:1px solid #293e56;overflow-wrap:anywhere}
b{float:right;color:#ffcf81}small{display:block;color:#9eb6ca;margin-top:3px}
svg{display:block;width:100%;height:100%;min-height:0;flex:1}polyline{fill:none;stroke-linecap:round;stroke-linejoin:round}
.l1{stroke:#f78168}.l2{stroke:#5bafff}polygon{fill:#dcc080}.selected{fill:#acff5a;stroke:#d5ff89;stroke-width:15}
text{fill:white;text-anchor:middle;paint-order:stroke;stroke:#102030;stroke-width:6;font:42px monospace}
aside nav{position:sticky;top:0;background:#152335;padding:10px;gap:6px}
footer{font-size:13px;color:#aabbd0}#info{padding:12px 20px;color:#ffd68f}
@media(max-width:780px){main{display:block;height:auto}section{height:60vh}aside{height:45vh}}
</style>
<header><strong>INV48-CN · R10</strong> 75 器件 / 53 网络 / 83 过孔 <em>仅供预研 · 禁止制造和上电</em></header>
<main><section><nav><button id="home">整板</button><label style="color:#f78168"><input type="checkbox" checked id="topSide">顶层</label><label style="color:#5bafff"><input type="checkbox" checked id="bottomSide">底层</label><label><input type="checkbox" checked id="refs">位号</label></nav>
<svg id="board" viewBox="-150 -150 9749 6599"><g transform="translate(0 6299) scale(1 -1)">
<rect width="9449" height="6299" fill="#112f35" stroke="#629096" stroke-width="12"/>
@CANVAS@
<g id="mark"></g></g></svg><div id="info">点击右侧网络对可定位最小同层距离。点击物料可高亮对应焊盘。</div></section>
<aside><nav><button id="clearances">间距 204</button><button id="bom">物料 22</button></nav>
<div id="distances">@GAPS@</div><div id="groups" hidden>@GROUPS@</div></aside></main>
<footer>高压区按参考电位分组。标记为同层几何测量值，未校核绝缘、爬电或器件承压。位号位置仅为查看示意。</footer>
<script>
const get=id=>document.getElementById(id),svg=get('board'),mark=get('mark');
function reset(){
  svg.setAttribute('viewBox','-150 -150 9749 6599');
  mark.replaceChildren();
  document.querySelectorAll('.selected,.active').forEach(e=>e.classList.remove('selected','active'));
  get('info').textContent='预研板框 240 × 160 mm · 原生 DRC 0 · 安全和制造阻断';
}
get('home').onclick=reset;
for(const [id,sel] of [['topSide','.l1'],['bottomSide','.l2'],['refs','text']]){
  get(id).onchange=e=>svg.querySelectorAll(sel).forEach(t=>t.style.display=e.target.checked?'':'none');
}
for(const id of ['clearances','bom'])get(id).onclick=()=>{
  reset();get('distances').hidden=id==='bom';get('groups').hidden=id!=='bom';
};
document.querySelectorAll('button[data-gap],button[data-refs]').forEach(el=>el.onclick=()=>{
  reset();el.classList.add('active');
  if(el.dataset.gap){
    const [x,y,a,b]=el.dataset.gap.split(',').map(Number);
    const cx=(x+a)/2,cy=(y+b)/2,w=Math.max(760,Math.hypot(a-x,b-y)*1.65);
    svg.setAttribute('viewBox',[cx-w/2,6299-cy-w/2,w,w].join(' '));
    const line=document.createElementNS(svg.namespaceURI,'line');
    for(const [key,val] of Object.entries({x1:x,y1:y,x2:a,y2:b,stroke:'#bdff58','stroke-width':w/135,'stroke-linecap':'round'}))line.setAttribute(key,val);
    mark.append(line);
    get('info').textContent=el.firstChild.textContent+' · '+el.querySelector('b').textContent+' · '+el.querySelector('small').textContent+' · 绿色为最近点连线';
  }else{
    const refs=el.dataset.refs.split(' ');
    svg.querySelectorAll('polygon').forEach(p=>p.classList.toggle('selected',refs.includes(p.dataset.ref)));
    get('info').textContent=el.firstChild.textContent+' · '+el.dataset.refs;
  }
});
</script></html>"""
check(len(buttons)==204 and len(parts)==22,'viewer counts')
(h/'review.html').write_text(page.replace('@CANVAS@','\n'.join(canvas)).replace('@GAPS@','\n'.join(buttons))
                         .replace('@GROUPS@','\n'.join(parts)),encoding='utf8')
