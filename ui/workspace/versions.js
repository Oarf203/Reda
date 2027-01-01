let versionRequest=0;
async function showVersions(){
  const project=selectedProject, request=++versionRequest, panel=$('#version-panel');
  panel.replaceChildren();
  if(!project||!$('#versions').open)return;
  const current=()=>request===versionRequest&&project===selectedProject;
  const send=(action,args={})=>invoke(action,project,'',JSON.stringify(args));
  const view=await send('version_status');
  if(!current())return;
  const mode=formField(panel,'文件保留方式',{value:view.mode,
    choices:{latest:'只保留当前文件',full:'全量记录（Git 快照）'}});
  function update(button,action,values){
    return buttonAction(button,async()=>{
      if(!current())return;
      await send(action,values());
      if(current())await showVersions();
    },e=>{
      if(current()){mode.value=view.mode;error(e);}
    });
  }
  mode.onchange=update(mode,'version_mode',()=>({mode:mode.value}));
  if(view.mode==='full'){
    const message=formField(panel,'版本说明',{placeholder:'版本说明'});
    const save=el('button','保存当前版本',panel);
    save.onclick=update(save,'version_save',()=>({message:message.value}));
  }
  for(const {id,message,date} of view.history){
    const group=detailBox(panel,message+' · '+id.slice(0,7));
    const body=el('div','',group);
    let loading=false;
    group.ontoggle=async()=>{
      if(!current()||!group.open||loading||body.childElementCount)return;
      loading=true;
      try{
        const files=await send('version_files',{id});
        if(!current())return;
        el('small',date,body);
        const preview=el('pre','',body);
        function action(label,cmd,describe,args={id}){
          const button=el('button',label,body);
          button.onclick=buttonAction(button,async()=>{
            if(!current())return;
            const result=await send(cmd,args);
            if(current())preview.textContent=describe(result);
          },e=>{if(current())error(e);});
        }
        action('与前一版比较','version_diff',changes=>changes.map(r=>
          (({A:'新增',D:'删除',M:'修改'})[r.status]||r.status)+' '+r.path).join('\n')||'无差异');
        action('恢复到新目录','version_restore',r=>'已恢复 '+r.count+' 个文件\n'+r.path);
        for(const path of files)action(path,'version_preview',r=>r.text,{id,path});
      }catch(e){if(current())error(e);}
      finally{loading=false;}
    };
  }
}
$('#versions').ontoggle=()=>showVersions().catch(error);
