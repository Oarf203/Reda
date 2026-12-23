// Render completed answers only. Keep the original block until a local action needs its JSON.
const archify=(()=>{
  const example=[
    '{',
    '  "type": "workflow", "title": "供电检查",',
    '  "nodes": [',
    '    {"id": "a", "label": "输入"},',
    '    {"id": "b", "label": "负载"}',
    '  ],',
    '  "edges": [{"from": "a", "to": "b", "label": "供电"}]',
    '}'
  ].join('\n');
  const identifier=/^[a-zA-Z][a-zA-Z0-9_-]{0,31}$/;
  // Unicode mode treats a valid surrogate pair as one character.
  const unsafe=/[<>\u0000-\u001f\u007f-\u009f\u2028-\u202e\u2066-\u2069\ud800-\udfff]/gu;
  const disclaimer='图解仅供说明，不作为验收依据。';
  const formats=[['svg','SVG'],['html','HTML'],['excalidraw','Excalidraw']];

  function specification(raw){
    const text=raw.trim();
    // Accept a copied answer block as well as bare JSON in the editor.
    const block=text.match(/^```[ \t]*archify[ \t]*\r?\n([\s\S]*?)\r?\n[ \t]*`{3,}$/);
    let spec;
    try{spec=JSON.parse(block?block[1]:text);}
    catch{throw Error('无法解析图解 JSON，请检查引号、逗号和括号。');}
    function fields(object,name,allowed){
      if(!object||typeof object!=='object'||Array.isArray(object)||Object.keys(object).some(k=>!allowed.includes(k)))
        throw Error(name+' 只接受以下字段 '+allowed.join('、')+'。');
    }
    fields(spec,'图解',['type','title','nodes','edges']);
    if(!['workflow','architecture'].includes(spec.type))throw Error('type 仅支持 workflow 或 architecture。');
    if(!Array.isArray(spec.nodes)||!spec.nodes.length||spec.nodes.length>32)throw Error('nodes 应包含 1–32 个节点。');
    if(!Array.isArray(spec.edges)||spec.edges.length>64)throw Error('edges 应为数组，最多 64 条边。');
    function check(value,name,max,optional=false){
      if(optional&&value===undefined)return;
      if(typeof value!=='string'||!value.trim()||value.search(unsafe)!==-1||[...value].length>max)
        throw Error(name+' 需填写单行纯文本，最多 '+max+' 字，不可含 < > 或控制字符。');
    }
    check(spec.title,'标题 title',48);
    const ids=new Set();
    for(const node of spec.nodes){
      fields(node,'节点',['id','label','note']);
      if(typeof node.id!=='string'||!identifier.test(node.id)||ids.has(node.id))
        throw Error('节点 id 必须唯一，以英文字母开头，仅含字母、数字、下划线或短横线，最多 32 字。');
      ids.add(node.id);
      check(node.label,'节点 label',32);
      check(node.note,'节点 note',48,true);
    }
    for(const edge of spec.edges){
      fields(edge,'边',['from','to','label']);
      if(!ids.has(edge.from)||!ids.has(edge.to))throw Error('边的 from 和 to 必须是已有节点的 id。');
      check(edge.label,'边 label',24,true);
    }
    return spec;
  }

  function stageSnapshot(project){
    const stages=folders.get(project)?.data?.stages;
    if(!stages?.length)throw Error('本项目暂无可载入的工序。');
    if(stages.length>32)throw Error('本项目有 '+stages.length+' 个工序，超过 32 个节点上限，已保留原输入。');
    const clean=(value,max)=>{
      const chars=[...String(value).replaceAll('<','＜').replaceAll('>','＞').replace(unsafe,' ').replace(/\s+/g,' ').trim()];
      return chars.length>max?chars.slice(0,max-1).join('')+'…':chars.join('');
    };
    const reserved=new Set(stages.map(s=>s.id)),used=new Set();
    let next=1;
    const nodes=stages.map(({id,number,name,status})=>{
      if(typeof id!=='string'||!identifier.test(id)||used.has(id)){
        do{id='stage_'+next++;}while(reserved.has(id));
      }
      used.add(id);
      const state=Object.hasOwn(labels,status)?labels[status]:status;
      return {id,label:clean([number,name].join(' '),32)||id,note:clean(state||'',48)||'未知'};
    });
    const edges=nodes.slice(1).map((node,i)=>({from:nodes[i].id,to:node.id}));
    return JSON.stringify({type:'workflow',title:clean('工序目录与状态快照 · '+project,48),nodes,edges},null,2);
  }

  // Attach dialogs to their owner so unmounting the conversation also removes its editor/viewer.
  function dialog(parent,title,kind){
    const box=el('dialog','',parent);
    box.className='archify-dialog '+kind;
    box.setAttribute('aria-label',title);
    const bar=el('div','',box);bar.className='archify-bar';
    el('b',title,bar);
    el('button','关闭',bar).onclick=()=>box.close();
    box.onclose=()=>box.remove();
    return box;
  }

  function enlarge(parent,img){
    const view=dialog(parent,img.alt,'archify-view');
    const tools=el('div','',view);tools.className='archify-bar';
    const out=el('button','缩小',tools),ratio=el('output','',tools),plus=el('button','放大',tools);
    const fit=el('button','适应宽度',tools);
    el('small',disclaimer,tools);
    const frame=el('div','',view);frame.className='archify-frame';
    const large=el('img','',frame);large.src=img.src;large.alt=img.alt;
    let scale;
    function resize(value){
      scale=value;
      large.style.width=ratio.textContent=scale+'%';
      out.disabled=scale<=50;plus.disabled=scale>=400;
    }
    out.onclick=()=>resize(scale-25);plus.onclick=()=>resize(scale+25);fit.onclick=()=>resize(100);
    resize(100);
    view.showModal();
  }

  function panel(parent,key,raw,editor){
    const [project,stage]=JSON.parse(key),folder=folders.get(project);
    const card=el('section','',parent);card.className='archify';
    const current=()=>card.isConnected&&(!editor||parent.open)&&workbench.scope()===key&&
      folder&&folders.get(project)===folder;
    const bar=el('div','',card);bar.className='archify-bar';
    const title=el('b','图解',bar);
    const preview=el('button','预览',bar);preview.className='primary';
    const zoom=el('button','放大查看',bar);zoom.hidden=true;
    const format=el('select','',bar);format.setAttribute('aria-label','图解导出格式');
    for(const [value,label] of formats)el('option',label,format).value=value;
    format.value='svg';
    const save=el('button','导出',bar);save.title='保存到本项目';
    el('small',disclaimer,card);
    const picture=el('div','',card);picture.className='archify-picture';
    const path=el('div','',card);path.setAttribute('role','status');
    const error=el('div','',card);error.setAttribute('role','alert');
    let source,revision=0;
    function busy(value){
      preview.disabled=format.disabled=save.disabled=value;
      card.setAttribute('aria-busy',String(value));
    }
    function clearImage(){
      picture.replaceChildren();
      title.textContent='图解';preview.textContent='预览';zoom.hidden=true;zoom.onclick=null;
    }
    if(editor){
      editor.oninput=()=>{
        revision++;busy(false);clearImage();
        path.textContent=error.textContent='';
      };
    }else{
      source=el('details','',card);
      el('summary','图解原文',source);
      const copy=el('button','复制原文',source);
      el('code',raw,source);
      copy.onclick=async()=>{
        if(!current())return;
        try{
          await navigator.clipboard.writeText(raw);
          if(current())copy.textContent='已复制';
        }catch{
          if(current())error.textContent='无法访问剪贴板，请选中原文手动复制。';
        }
      };
    }
    async function run(exporting){
      if(!current()||preview.disabled)return;
      const version=revision;
      const valid=()=>current()&&version===revision;
      error.textContent='';
      busy(true);
      if(exporting)path.textContent='';
      try{
        const spec=specification(editor?editor.value:raw);
        if(exporting){
          const value=format.value;
          if(!formats.some(([id])=>id===value))throw Error('请选择图解导出格式。');
          const result=await invoke('archify_export',project,stage||'project',JSON.stringify({spec,format:value}));
          if(!valid())return;
          if(typeof result?.path!=='string'||!result.path)throw Error('未收到导出路径。');
          path.textContent='已导出到项目内 · '+result.path;
          path.scrollIntoView?.({block:'nearest'});
        }else{
          const result=await invoke('archify_preview',project,stage||'project',JSON.stringify({spec}));
          if(!valid())return;
          if(typeof result?.svg!=='string'||!result.svg.trim())throw Error('未收到预览图。');
          const src='data:image/svg+xml;charset=utf-8,'+encodeURIComponent(result.svg);
          const img=el('img','',picture);
          title.textContent=img.alt=result.title||spec.title;
          img.onload=()=>{if(valid()&&img.isConnected)picture.scrollIntoView?.({block:'nearest'});};
          img.onerror=()=>{
            if(!valid()||!img.isConnected)return;
            clearImage();error.textContent='无法显示预览图，请重试。';
          };
          img.src=src;
          zoom.hidden=false;preview.textContent='收起';
          zoom.onclick=()=>{if(valid()&&img.isConnected)enlarge(card,img);};
        }
      }catch(e){
        if(!valid())return;
        error.textContent=(exporting?'导出失败，':'预览失败，')+String(e?.message||e);
        if(source)source.open=true;
      }finally{
        if(valid())busy(false);
      }
    }
    preview.onclick=()=>{
      if(!current()||preview.disabled)return;
      if(!zoom.hidden)clearImage();
      else return run(false);
    };
    save.onclick=()=>run(true);
  }

  function bind(toolbar,key,active){
    const open=el('button','图解',toolbar);
    open.title='编辑、预览和导出 Archify 图解，无需模型';
    open.onclick=()=>{
      if(!active()||!open.isConnected)return;
      const [project]=JSON.parse(key);
      const box=dialog(toolbar,'图解 · '+project,'archify-editor');
      const tools=el('div','',box);tools.className='archify-bar';
      const load=el('button','载入本项目工序',tools);
      const sample=el('button','恢复示例',tools);
      const note=el('small','',box);
      const editor=el('textarea','',box);
      editor.setAttribute('aria-label','图解 JSON');editor.spellcheck=false;
      panel(box,key,null,editor);
      function show(text,message){
        editor.value=text;editor.oninput();
        note.textContent=message;
        editor.focus();editor.selectionStart=editor.selectionEnd=0;editor.scrollTop=0;
      }
      const hint='编辑或粘贴 Archify JSON，本地预览，无需模型。';
      sample.onclick=()=>{if(active()&&box.open)show(example,hint);};
      load.onclick=()=>{
        if(!active()||!box.open)return;
        try{show(stageSnapshot(project),'仅展示目录顺序和状态快照，连线不代表实际并行依赖或验收结果。');}
        catch(e){note.textContent=e.message;}
      };
      box.showModal();show(example,hint);
    };
  }

  // Split literal pipes only. In particular, never reinterpret a code example as a table or diagram.
  function cells(line){
    const text=line.trim(),parts=[];
    let part='',boundary=false;
    for(let i=0;i<text.length;i++){
      const ch=text[i];
      if(ch==='\\'&&text[i+1]==='|'){part+='|';i++;continue;}
      if(ch==='`'){
        const end=text.indexOf('`',i+1);
        if(end!==-1){part+=text.slice(i,end+1);i=end;continue;}
      }
      if(ch!=='|'){part+=ch;continue;}
      boundary=true;
      if(i>0)parts.push(part.trim());
      part='';
    }
    if(!boundary)return [];
    if(part)parts.push(part.trim());
    return parts;
  }

  function answer(node,value,key,appendText){
    const text=String(value??'');
    if(!text.includes('|')&&!text.includes('```'))return appendText(node,text);
    const lines=text.split('\n');
    let start=0;
    const flush=end=>{if(start<end)appendText(node,lines.slice(start,end).join('\n'));};
    for(let i=0;i<lines.length;i++){
      const fence=lines[i].match(/^[ \t]*(`{3,}|~{3,})(.*)\r?$/);
      if(fence){
        const [,marker,info]=fence,first=i;
        const close=new RegExp('^[ \\t]*'+marker[0]+'{'+marker.length+',}\\s*$');
        while(++i<lines.length&&!close.test(lines[i])){}
        if(i<lines.length&&marker==='```'&&info.trim()==='archify'){
          flush(first);
          panel(node,key,lines.slice(first,i+1).join('\n').replace(/\r$/,''));
          start=i+1;
        }
        continue;
      }
      const separator=lines[i+1];
      if(!lines[i].includes('|')||!separator?.includes('|')||!/^[\s|:-]+$/.test(separator))continue;
      const headers=cells(lines[i]),rules=cells(separator);
      if(!headers.length||headers.length!==rules.length||!rules.every(rule=>/^:?-+:?$/.test(rule)))continue;
      flush(i);
      const wrap=el('div','',node);wrap.className='chat-table';
      const table=el('table','',wrap);
      function row(parent,values,tag){
        const tr=el('tr','',parent);
        values.forEach((value,index)=>{
          const cell=el(tag,'',tr);
          if(tag==='th')cell.scope='col';
          if(rules[index].endsWith(':'))cell.dataset.align=rules[index].startsWith(':')?'center':'right';
          appendText(cell,value);
        });
      }
      row(el('thead','',table),headers,'th');
      const body=el('tbody','',table);
      i++;
      while(i+1<lines.length&&lines[i+1].includes('|')&&!/^\s*(`{3,}|~{3,})/.test(lines[i+1])){
        const values=cells(lines[i+1]);
        if(values.length!==headers.length)break;
        row(body,values,'td');i++;
      }
      start=i+1;
    }
    flush(lines.length);
  }

  return {answer,bind};
})();
