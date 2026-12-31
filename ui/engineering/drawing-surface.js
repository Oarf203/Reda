// The indexed drawing uses document coordinates. A native frame is always shown unmodified.
function drawingSurface(canvas) {
  const ctx=canvas.getContext('2d');
  let model, image, selected=[], highlighted=new Set(), points=[], bounds;
  let zoom=1, offsetX=0, offsetY=0, drag, width, height;
  const fit=()=>{ zoom=1; offsetX=offsetY=0; paint(); };
  function scaleBy(factor,x=width/2,y=height/2) {
    const next=Math.min(32,Math.max(.2,zoom*factor));
    offsetX=(offsetX+width/2-x)*next/zoom+x-width/2;
    offsetY=(offsetY+height/2-y)*next/zoom+y-height/2;
    zoom=next;
    paint();
  }
  function paint() {
    width=canvas.clientWidth; height=canvas.clientHeight;
    if (!width || !height) return;
    const dpr=window.devicePixelRatio||1;
    canvas.width=Math.round(width*dpr); canvas.height=Math.round(height*dpr);
    ctx.setTransform(dpr,0,0,dpr,0,0);
    $('#dv-scale').value=Math.round(zoom*100)+'%';
    points=[];
    if (!model?.board) return;
    const cx=width/2+offsetX, cy=height/2+offsetY;
    if (image) {
      const s=zoom*Math.min(width/image.width,height/image.height);
      ctx.drawImage(image,cx-image.width*s/2,cy-image.height*s/2,image.width*s,image.height*s);
      return;
    }
    ctx.fillStyle='#35505b';
    for (let x=cx%20;x<width;x+=20) for (let y=cy%20;y<height;y+=20) ctx.fillRect(x,y,1,1);
    const [left,top,right,bottom]=bounds;
    const size=zoom*Math.min(Math.max(40,width-110)/Math.max(1,right-left),Math.max(40,height-110)/Math.max(1,top-bottom));
    const X=x=>cx+(x-(left+right)/2)*size, Y=y=>cy-(y-(top+bottom)/2)*size;
    ctx.strokeStyle=model.document.kind==='pcb'?'#967251':'#588995';
    ctx.lineWidth=1.6;
    ctx.beginPath();
    for (const [x,y,u,v] of model.lines) {ctx.moveTo(X(x),Y(y));ctx.lineTo(X(u),Y(v));}
    ctx.stroke();
    const labels=[];
    for (const p of model.parts) {
      if (!Number.isFinite(p.x) || !Number.isFinite(p.y)) continue;
      const x=X(p.x),y=Y(p.y);
      if (x<-50 || x>width+50 || y<-30 || y>height+30) continue;
      points.push({x,y,p});
      const picked=selected.includes(p.object), match=highlighted.has(p.object);
      ctx.fillStyle=picked?'#ffcf72':match?'#8ae6dd':p.status==='conflict'?'#ff957d':'#71b4c3';
      ctx.beginPath();ctx.arc(x,y,picked?7:4,0,Math.PI*2);ctx.fill();
      if (picked) {
        ctx.strokeStyle='#ffcf72';
        ctx.beginPath();ctx.arc(x,y,12,0,Math.PI*2);ctx.stroke();
      }
      if (picked || match || model.parts.length<140 || zoom>2) labels.push({p,x,y,picked,match});
    }
    labels.sort((a,b)=>Number(b.picked)-Number(a.picked)||Number(b.match)-Number(a.match));
    ctx.font='12px Consolas,monospace';
    const taken=new Set();
    for (const {p,x,y,picked,match} of labels) {
      const cell=Math.round(x/42)+'/'+Math.round(y/20);
      if (taken.has(cell) && !picked) continue;
      taken.add(cell);
      const text=p.ref.slice(0,20), tw=ctx.measureText(text).width;
      const tx=Math.max(3,Math.min(x-tw/2,width-tw-3)),ty=y<30?y+24:y-12;
      ctx.fillStyle='#12232ee6';ctx.fillRect(tx-2,ty-11,tw+4,14);
      ctx.fillStyle=picked?'#ffcf72':match?'#95ffe3':'#d0e3eb';ctx.fillText(text,tx,ty);
    }
  }
  canvas.onwheel=e=>{e.preventDefault();scaleBy(e.deltaY<0?1.18:1/1.18,e.offsetX,e.offsetY);};
  canvas.onpointerdown=e=>{
    canvas.setPointerCapture(e.pointerId);
    drag={x:e.offsetX,y:e.offsetY,offsetX,offsetY};
  };
  canvas.onpointermove=e=>{
    if (!drag) return;
    offsetX=drag.offsetX+e.offsetX-drag.x;
    offsetY=drag.offsetY+e.offsetY-drag.y;
    paint();
  };
  canvas.onpointercancel=()=>{drag=null;};
  canvas.onpointerup=e=>{
    if (!drag) return;
    const click=Math.hypot(e.offsetX-drag.x,e.offsetY-drag.y)<5;
    drag=null;
    if (!click || image) return;
    let hit, nearest=15;
    for (const {p,x,y} of points) {
      const distance=Math.hypot(e.offsetX-x,e.offsetY-y);
      if (distance<nearest) {hit=p;nearest=distance;}
    }
    if (hit) canvas.dispatchEvent(new CustomEvent('pick',{detail:hit}));
  };
  canvas.ondblclick=fit;
  $('#dv-out').onclick=()=>scaleBy(.8);
  $('#dv-in').onclick=()=>scaleBy(1.25);
  $('#dv-fit').onclick=fit;
  new ResizeObserver(paint).observe(canvas);
  return {
    view:()=>({zoom,offsetX,offsetY}),
    restore(view){
      if(!view||![view.zoom,view.offsetX,view.offsetY].every(Number.isFinite))return;
      zoom=Math.min(32,Math.max(.2,view.zoom));
      offsetX=view.offsetX;offsetY=view.offsetY;paint();
    },
    load(data,frame,reset) {
      model=data; image=frame;
      if (model && !image) {
        let l=Infinity,t=-Infinity,r=-Infinity,b=Infinity;
        function add(x,y) {
          if (!Number.isFinite(x)||!Number.isFinite(y)) return;
          l=Math.min(l,x);r=Math.max(r,x);t=Math.max(t,y);b=Math.min(b,y);
        }
        for (const p of data.parts) add(p.x,p.y);
        for (const [x,y,u,v] of data.lines) {add(x,y);add(u,v);}
        bounds=[l,t,r,b];
      }
      if (reset) fit(); else paint();
    },
    highlight(ids,matches) {selected=ids;highlighted=matches;paint();}
  };
}

// A decoded PNG can still be an empty render while the editor changes tabs.
async function renderedImage(png) {
  const image=new Image();
  image.src='data:image/png;base64,'+png;
  try {await image.decode();} catch {return null;}
  const probe=document.createElement('canvas');
  probe.width=Math.min(image.width,256);
  probe.height=Math.min(image.height,192);
  const ctx=probe.getContext('2d');
  ctx.imageSmoothingQuality='high';
  ctx.drawImage(image,0,0,probe.width,probe.height);
  const pixels=new Uint32Array(ctx.getImageData(0,0,probe.width,probe.height).data.buffer);
  return pixels.some(value=>value!==pixels[0])?image:null;
}

function drawingLayout(dialog) {
  const body=document.body, divider=$('#dv-divider'), expand=$('#dv-expand');
  const pane=$('#browser'), key='reda.engineering.width';
  const updateWidth=percent=>{
    if (Number.isFinite(percent)&&percent>0) body.style.setProperty('--view-width',`${percent}vw`);
    else body.style.removeProperty('--view-width');
  };
  try {updateWidth(Number(localStorage.getItem(key)));} catch {}
  const persist=()=>{
    try {localStorage.setItem(key,String(pane.offsetWidth*100/window.innerWidth));} catch {}
  };
  const resize=width=>updateWidth(Math.min(window.innerWidth,Math.max(264,width))*100/window.innerWidth);
  let drag;
  divider.onpointerdown=e=>{
    if (e.button!==0) return;
    divider.setPointerCapture(e.pointerId);
    drag={x:e.clientX,width:pane.offsetWidth};
    body.classList.add('resizing');
  };
  divider.onpointermove=e=>{
    if (drag && divider.hasPointerCapture(e.pointerId)) resize(drag.width+drag.x-e.clientX);
  };
  divider.onlostpointercapture=()=>{
    drag=null;
    body.classList.remove('resizing');
    persist();
  };
  divider.ondblclick=()=>{
    updateWidth(null);
    try {localStorage.removeItem(key);} catch {}
  };
  divider.onkeydown=e=>{
    if (e.key==='Enter') return divider.ondblclick();
    if (!['ArrowLeft','ArrowRight'].includes(e.key)) return;
    e.preventDefault();
    resize(pane.offsetWidth+(e.key==='ArrowLeft'?24:-24));
    persist();
  };
  new ResizeObserver(()=>{
    const percent=Math.round(pane.offsetWidth*100/window.innerWidth);
    divider.setAttribute('aria-valuenow',String(percent));
    divider.setAttribute('aria-valuetext',`工程视图宽度 ${pane.offsetWidth} 像素`);
  }).observe(pane);
  function maximize(value) {
    body.classList.toggle('maximized',value);
    expand.setAttribute('aria-pressed',String(value));
    expand.title=value?'恢复分栏':'最大化工程视图';
    expand.setAttribute('aria-label',expand.title);
    expand.textContent=value?'⧉':'⤢';
  }
  expand.onclick=()=>maximize(!body.classList.contains('maximized'));
  document.addEventListener('keydown',e=>{
    if (e.key==='Escape' && !e.isComposing && !document.querySelector(':modal') && body.classList.contains('maximized')) {
      e.preventDefault();
      maximize(false);
    }
  });
  return visible=>{
    if (!visible) maximize(false);
    if (!visible && manager.open && manager.classList.contains('sheet')) manager.close();
    body.classList.toggle('docked',visible);
    dialog.hidden=!visible;
    $('#panel-body').hidden=visible;
    $('#open-drawing').setAttribute('aria-pressed',String(visible));
    for (const tab of document.querySelectorAll('#tabs button')) {
      tab.setAttribute('aria-pressed',String(!visible && tab.dataset.page===activeTab));
    }
  };
}
