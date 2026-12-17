const inspector=(()=>{
  const spec=board=>({file:board.file,snapshot:board.snapshot});
  const call=(name,project,stage,params)=>invoke(name,project,stage,JSON.stringify(params));
  function view(title){
    const body=sheet(title);
    body.className='inspector';
    return body;
  }
  function listing(parent,entries,display){
    const input=el('input','',parent);
    input.type='search';input.placeholder='筛选';
    const list=el('div','',parent);
    const more=el('button','查看更多',parent);
    let rows,start;
    more.onclick=()=>{
      for(const entry of rows.slice(start,start+80))display(entry,list);
      start+=80;more.hidden=start>=rows.length;
    };
    input.oninput=()=>{
      const q=input.value.trim().toLowerCase();
      rows=q?entries.filter(r=>JSON.stringify(r).toLowerCase().includes(q)):entries;
      list.replaceChildren();start=0;
      if(!rows.length)el('p','无匹配项',list);
      more.onclick();
    };
    input.oninput();
  }
  function material(body,model,board){
    el('p',`${Object.keys(model.bom).length} 个器件 · ${model.baseline.status}`,body);
    listing(body,Object.entries(model.bom),([ref,item],list)=>{
      const row=el('div','',list);row.className='bom-line';
      el('button',ref,row).onclick=()=>drawingTools.locate(ref,board);
      for(const field of ['mpn','value','package'])el('span',item[field]||'未标注',row);
    });
  }
  function topology(body,model,board){
    const nets=Object.entries(model.nets);
    el('p',`${nets.length} 个网络 · ${model.branches.length} 条识别支路 · ${model.constraints.length} 项约束`,body);
    for(const branch of model.branches.slice(0,80)){
      const row=el('div','',body);
      el('strong',branch.kind,row);
      for(const ref of branch.refs)el('button',ref,row).onclick=()=>drawingTools.locate(ref,board);
      el('small',[branch.formula,branch.nominal,branch.evidence].filter(Boolean).join(' · '),row);
    }
    for(const c of model.constraints.slice(0,80)){
      const row=el('div','',body);
      el('button',c.ref,row).onclick=()=>drawingTools.locate(c.ref,board);
      el('span',`${c.status} · ${c.reason||''}`,row);
    }
    listing(body,nets,([name,pins],list)=>{
      const row=el('details','',list);
      el('summary',`${name} · ${pins.length} 引脚 ${model.rails[name]?JSON.stringify(model.rails[name])+' V':''}`,row);
      row.ontoggle=()=>{
        if(!row.open||row.childElementCount>1)return;
        const tree=el('div','',row);tree.className='net-tree';
        for(const pin of pins.slice(0,500))el('button',pin,tree).onclick=()=>drawingTools.locate(pin,board);
        if(pins.length>500)el('small','前 500 个引脚',tree);
      };
    });
  }
  function overview(parent,title,ir,highlight){
    const section=el('section','',parent);
    el('strong',title,section);
    const canvas=el('canvas','',section);
    canvas.width=680;canvas.height=340;
    const ctx=canvas.getContext('2d');
    const parts=Object.entries(ir.components).filter(([,p])=>Number.isFinite(p.placement?.x)&&Number.isFinite(p.placement?.y));
    const xs=parts.map(([,p])=>p.placement.x),ys=parts.map(([,p])=>p.placement.y);
    const left=Math.min(...xs),top=Math.max(...ys);
    const midX=(left+Math.max(...xs))/2,midY=(top+Math.min(...ys))/2;
    const scale=Math.min(568/Math.max(1,Math.max(...xs)-left),264/Math.max(1,top-Math.min(...ys)));
    const centers=[];
    const marked=new Set();
    function paint(){
      centers.length=0;
      ctx.fillStyle='#132831';ctx.fillRect(0,0,680,340);
      ctx.font='20px Consolas';ctx.textAlign='center';
      for(const [ref,p] of parts){
        const x=340+(p.placement.x-midX)*scale;
        const y=170+(midY-p.placement.y)*scale;
        centers.push({x,y,ref});
        ctx.fillStyle=marked.has(ref)?'#fff':highlight.has(ref)?'#ffb269':'#7dd9d2';
        ctx.beginPath();ctx.arc(x,y,marked.has(ref)?11:6,0,Math.PI*2);ctx.fill();
        if(parts.length<90||marked.has(ref))ctx.fillText(ref,x,y-13);
      }
    }
    const refs=el('input','',section);refs.placeholder='模块位号，用逗号分隔';
    const update=()=>{marked.clear();for(const ref of refs.value.split(/[,，\s]+/).filter(Boolean))marked.add(ref);paint();};
    refs.oninput=update;paint();
    canvas.onclick=e=>{
      const x=e.offsetX*680/canvas.clientWidth,y=e.offsetY*340/canvas.clientHeight;
      const p=centers.find(p=>Math.hypot(x-p.x,y-p.y)<22);
      if(!p)return;
      if(marked.has(p.ref))marked.delete(p.ref);else marked.add(p.ref);
      refs.value=[...marked].join(',');paint();
      refs.dispatchEvent(new Event('input',{bubbles:true}));
    };
    const license=el('select','',section);
    for(const l of ['unknown','owned','MIT','Apache-2.0','BSD-2-Clause','BSD-3-Clause','CC0-1.0'])license.add(new Option(l,l));
    license.title='模块许可';
    const details=el('details','',section);el('summary','端口和验证记录',details);
    const ports=el('textarea','',details),records=el('textarea','',details);
    ports.placeholder='{"VCC":{"direction":"in","type":"DC","voltage":[3,5],"ma":20}}';
    records.placeholder='[{"status":"PASS","evidence":"报告路径","sha256":"文件摘要"}]';
    el('small',ir.snapshot,details);
    return ()=>({refs:[...marked],license:license.value,ports:JSON.parse(ports.value||'{}'),
      records:JSON.parse(records.value||'[]').map(r=>({...r,snapshot:ir.snapshot}))});
  }
  function assembly(body,project,stage,board,a){
    const panel=el('details','',body);panel.className='assembly';
    el('summary','模块库与自动组合',panel);
    const invokeTool=(name,params)=>call(name,project,stage,params);
    const list=el('div','',panel),form=el('div','',panel);
    const labels=[];
    function add(){
      const i=el('input','',form);
      i.placeholder='模块名称关键词';
      i.ariaLabel='位置 M'+(labels.length+1);
      labels.push(i);
    }
    add();add();
    el('button','增加模块',panel).onclick=e=>{add();e.target.disabled=labels.length>=12;};
    const budget=el('input','',panel);
    budget.type='number';budget.min=1;budget.max=100;budget.value=24;budget.ariaLabel='最多尝试次数';
    el('small','最多尝试次数',panel);
    const cost=el('input','',panel);
    cost.type='number';cost.min=0;cost.placeholder='物料上限（分，可选）';
    const preview=el('button','比较组合方案',panel);
    const output=el('div','',panel);
    panel.oninput=()=>output.replaceChildren();
    async function refresh(){
      try{
        const rows=await invokeTool('module_list',{});
        list.replaceChildren();
        el('p',rows.length?rows.map(m=>m.name).join(' · '):'当前项目暂无模块',list);
      }catch(e){list.textContent=String(e);}
    }
    panel.ontoggle=()=>{if(panel.open)refresh();};
    preview.onclick=async()=>{
      output.replaceChildren();
      const target=el('div','',output);
      const slots=Object.fromEntries(labels.map((i,k)=>['M'+(k+1),i.value.trim()]));
      const args={slots,budget:budget.valueAsNumber};
      if(cost.value)args.max_fen=cost.valueAsNumber;
      preview.disabled=true;
      try{
        const r=await invokeTool('synthesis_plan',args);
        if(!target.isConnected)return;
        el('strong',r.status+' · '+r.scope,target);
        if(r.missing.length)el('p','未找到模块 '+r.missing.join('、'),target);
        for(const t of r.attempts){
          const d=el('details','',target);
          el('summary','方案 '+t.iteration+' · '+t.status+' · '+(t.score==null?
            [...t.failures,...t.blocked,...t.unknown].join('，'):t.score+' 分 · '+(t.total_fen==null?'报价不全':t.total_fen+' 分钱')),d);
          el('pre',JSON.stringify(t,null,2),d);
        }
        if(!r.candidate)return;
        const best=r.candidate;
        el('p','优选方案 '+best.choice.iteration+' · '+best.verification.pins+' 个引脚 · 采购 '+best.materials.status,target);
        const save=el('button','保存候选网表',target);
        save.onclick=async()=>{
          save.disabled=true;
          try{
            const receipt=await invokeTool('synthesis_publish',{...args,plan_id:r.plan_id});
            el('p',receipt.source+' · 工程基线 '+receipt.baseline.status,target);
          }catch(e){el('p',String(e),target);save.disabled=false;}
        };
      }catch(e){target.textContent=String(e);}finally{preview.disabled=false;}
    };
    const reg=el('details','',panel);
    el('summary','从当前板提取模块',reg);
    const pair=el('div','',reg);pair.className='board-pair';
    const selection=overview(pair,project,a,new Set());
    const name=el('input','',reg);name.placeholder='模块名称';
    const save=el('button','保存到模块库',reg),status=el('p','',reg);
    save.onclick=async()=>{
      save.disabled=true;
      try{
        const item=await invokeTool('module_register',{board:spec(board),version:a.snapshot,name:name.value,selection:selection()});
        status.textContent=item.name+' · '+item.id+(item.undeclared.length?' · 未声明 '+item.undeclared.join('、'):'');
        await refresh();
      }catch(e){status.textContent=String(e);}finally{save.disabled=false;}
    };
  }
  function compare(body,project,stage,board,a){
    const choose=el('select','',body),file=el('select','',body),result=el('div','',body);
    choose.add(new Option('选择参考项目',''));
    for(const name of folders.keys())choose.add(new Option(name,name));
    file.hidden=true;
    let version=0;
    choose.onchange=async()=>{
      const name=choose.value,seq=++version;
      result.replaceChildren();file.replaceChildren();file.hidden=true;
      if(!name)return;
      try{
        const source=await call('canvas_view',name,'project',{});
        if(seq!==version||!body.isConnected)return;
        for(const path of source.files)if(name!==project||path!==board.file)file.add(new Option(path,path));
        if(!file.length)return void el('p','项目中没有其他板文件',result);
        file.hidden=false;file.onchange();
      }catch(e){if(seq===version)reportError(e);}
    };
    file.onchange=async()=>{
      const seq=++version,name=choose.value;
      result.textContent='读取中…';
      try{
        const source=await call('canvas_view',name,'project',{board_file:file.value});
        const b=await call('design_model',name,'project',spec(source.board));
        if(seq!==version||!body.isConnected)return;
        result.replaceChildren();
        const diff=[],changed=new Set();
        for(const [field,label] of [['components','器件'],['nets','网络'],['bom','物料'],['rails','电源']]){
          const keys=new Set([...Object.keys(a[field]),...Object.keys(b[field])]);
          for(const key of keys){
            const left=a[field][key],right=b[field][key];
            if(JSON.stringify(left)===JSON.stringify(right))continue;
            if(field==='components')changed.add(key);
            diff.push([label,key,left??null,right??null]);
          }
        }
        el('p',`${diff.length} 项差异 · 橙色为不同器件 · 白色为模块选区`,result);
        const pair=el('div','',result);pair.className='board-pair';
        const left=overview(pair,`目标 · ${project}`,a,changed),right=overview(pair,`参考 · ${name}`,b,changed);
        const connections=el('input','',result);
        connections.placeholder='接口连接，例如 source.VOUT → target.VCC';
        const check=el('button','提取模块并核对接口',result);
        const receipt=el('div','',result);
        result.oninput=()=>receipt.replaceChildren();
        check.onclick=async()=>{
          receipt.replaceChildren();
          const output=el('section','',receipt);
          try{
            const inputs={project:name,source:spec(source.board),target:spec(board),versions:[a.snapshot,b.snapshot],
              left:left(),right:right(),connections:connections.value.split(/[,，]/).filter(Boolean).map(s=>s.split(/\s*(?:→|->)\s*/))};
            const plan=await call('reuse_plan',project,stage,inputs);
            if(!output.isConnected)return;
            const c=plan.check;
            el('strong',`${c.status} · ${c.scope}`,output);
            for(const reason of [...c.failures,...c.blocked,...c.unknown])el('p',reason,output);
            for(const step of plan.tasks)el('small',step,output);
            const save=el('button','保存复用计划',output);
            save.onclick=async()=>{
              save.disabled=true;
              try{
                const r=await call('reuse_save',project,stage,{...inputs,id:plan.id});
                el('p',r.file,output);
              }catch(e){el('p',String(e),output);save.disabled=false;}
            };
          }catch(e){el('p',String(e),output);}
        };
        listing(result,diff,([type,key,l,r],list)=>{
          const d=el('details','',list);
          el('summary',`${type} · ${key} · ${l===null?'仅参考':r===null?'仅目标':'内容不同'}`,d);
          d.ontoggle=()=>{if(d.open&&d.childElementCount===1)el('pre',JSON.stringify({目标:l,参考:r},null,2),d);};
        });
      }catch(e){if(seq===version)result.textContent=String(e);}
    };
  }
  async function open(project,actor,data,action){
    const body=view({bom:'物料清单',topology:'电路拓扑',compare:'工程对比与模块复用'}[action]);
    body.textContent='读取中…';
    try {
      const model=await call('design_model',project,actor,spec(data.board));
      if(!body.isConnected)return;
      body.replaceChildren();
      if(action==='compare'){
        compare(body,project,actor,data.board,model);
        assembly(body,project,actor,data.board,model);
      }else if(action==='bom'){
        const audit=el('button','核对物料与替代料',body),output=el('div','',body);
        const assemble=el('button','交互式装配图',body);assemble.className='bom-ibom';
        body.insertBefore(assemble,output);
        assemble.onclick=async()=>{
          assemble.disabled=true;
          try{
            const r=await call('pcb_ibom',project,actor,{board:spec(data.board),options:{}});
            if(!output.isConnected)return;
            output.replaceChildren();
            boardInsight.ibom(output,r,{project});
          }catch(e){output.textContent=String(e);}finally{assemble.disabled=false;}
        };
        audit.onclick=async()=>{
          audit.disabled=true;
          try{
            const r=await call('parts_review',project,actor,{board:spec(data.board),version:model.snapshot});
            output.replaceChildren();
            el('p',r.status+' · '+r.scope,output);
            listing(output,Object.entries(r.lines),([ref,item],parent)=>{
              const d=el('details','',parent);
              el('summary',ref+' · '+item.mpn+' · '+item.status,d);
              el('pre',JSON.stringify(item,null,2),d);
            });
          }catch(e){output.textContent=String(e);}finally{audit.disabled=false;}
        };
        material(body,model,data.board);
      }
      else topology(body,model,data.board);
    }catch(e){body.textContent=String(e);}
  }
  async function sessions(project,actor){
    const body=view('本工序立创查看会话');
    try{
      const {sessions}=await call('canvas_sessions',project,actor,{});
      if(!sessions.length)el('p','没有登记的查看副本',body);
      for(const item of sessions){
        const row=el('div',`${item.board_file} · ${item.snapshot.slice(0,10)} · ${item.current?'本实例':'其他实例或上次运行'}`,body);
        const close=el('button','断开',row);
        close.onclick=async()=>{
          try{
            if(drawingTools.owns(item.connection)){manager.close();$('#dv-connect').click();return;}
            const result=await call('canvas_disconnect',project,actor,{connection:item.connection});
            row.textContent=result.retained?`已保留 ${result.retained}`:'已断开';
          }catch(e){reportError(e);}
        };
      }
    }catch(e){body.textContent=String(e);}
  }
  return {open,sessions};
})();
