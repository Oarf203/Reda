// A connection belongs only to this open dialog. Never persist its binding or pictures.
(() => {
  const byId=id=>document.getElementById(id);
  const get=id=>byId('gw-'+id);
  const dialog=byId('gateway'), port=get('port'), consent=get('consent'), action=get('action');
  const viewConsent=get('view-consent');
  const image=get('image'), query=get('query'), source=get('source'), snapshot=get('snapshot');
  const searches=['devices','footprints','models3d'];
  const visuals=['screenshot','preview3d','render'];
  const scoped={pcb:['pcb','stackup','drc','unrouted','crosscheck','preview3d'],
    sch:['schematic','erc','netlist','render']};
  const permitted=name=>searches.includes(name)||name==='screenshot'||scoped[session.document].includes(name);
  const fields=new Map(Object.entries({
    document:'当前文档',scope:'范围',revision:'工程版本',cliCompared:'已与 CLI 核对',fileDifferences:'文件差异',
    cliDifferences:'CLI 差异',different:'存在差异',identity:'图页标识',runtime:'运行环境',version:'编辑器版本',
    systemApi:'系统接口',saveFile:'编辑器支持保存文件',
    componentCount:'返回器件',componentTotal:'器件总数',tracks:'走线',vias:'过孔',pours:'覆铜',
    fills:'填充',outlineCount:'板框',wireCount:'导线',otherCount:'其他图元',layerCount:'层数',
    total:'总数',count:'返回数',target:'检查对象',totalCount:'检查总数',errorCount:'错误',
    warningCount:'警告',passed:'工具自报通过（非验收）',state:'工具状态',failedItems:'失败项',
    incomplete:'未完成',unroutedCount:'未布通',format:'格式',chars:'字符数',netCount:'网络数',
    ref:'位号',primitiveId:'图元 ID',rotation:'旋转',pinCount:'引脚数',type:'类型',name:'名称',
    supplierId:'供应商编号',footprint:'封装',model3D:'3D 模型',symbol:'符号',material:'材料',
    thickness:'厚度',width:'宽度',height:'高度',cropped:'局部裁剪',verified:'已核验'
  }));
  const coords=['x','y','w','h'].map(get);
  let session=null, busy=false, generation=0, expiry;
  // Only local workspace calls can populate a cross-check. Never take a path from the gateway.
  const boards=new Map(), manifest=get('manifest');
  let target=null, localGeneration=0;

  function controls(){
    const connected=!!session;
    get('state').textContent=busy?(connected?'读取中':'连接中'):(connected?'已连接 · 只读':'未连接');
    get('state').dataset.tone=busy?'active':connected?'ok':'idle';
    port.disabled=consent.disabled=busy||connected;
    get('connect').disabled=busy||connected||!consent.checked;
    get('connect').hidden=busy||connected;
    get('disconnect').hidden=!busy&&!connected;
    get('tools').hidden=!connected;
    get('tools').disabled=busy||!connected;
    get('read').disabled=busy||!connected||(visuals.includes(action.value)&&!viewConsent.checked)||
      (action.value==='crosscheck'&&!target);
  }

  function clearResult(){
    get('result').hidden=image.hidden=true;
    image.removeAttribute('src');
    get('details').open=false;
    get('status').dataset.partial='false';
    for(const key of ['status','error','summary','issues','items','count','next'])get(key).replaceChildren();
  }

  function disconnect(message=''){
    // Invalidate even an outstanding connect; a late reply must not restore access.
    generation++;
    clearTimeout(expiry);
    session=null;
    busy=consent.checked=viewConsent.checked=get('local').checked=false;
    action.value='pcb';
    query.value='';
    get('scope').textContent='';
    resetBoards();
    for(const field of coords)field.value=field.defaultValue;
    clearResult();
    get('status').textContent=message;
    controls();
  }

  function resetBoards(){
    localGeneration++;
    target=null;
    boards.clear();
    source.replaceChildren();
    manifest.checked=false;
    source.disabled=manifest.disabled=true;
    snapshot.textContent=get('project').textContent='';
  }

  const relative=path=>typeof path==='string'&&/^(engineering|candidates)\//.test(path)&&!/[:\\\x00-\x1f]/.test(path)&&
    path.split('/').every(part=>part&&part!=='.'&&part!=='..');
  const digest=value=>typeof value==='string'&&/^[a-f\d]{64}$/.test(value);
  const current=(ticket,project)=>ticket===localGeneration&&project===selectedProject&&
    dialog.open&&session&&action.value==='crosscheck';

  async function selectBoard(){
    const ticket=++localGeneration, project=selectedProject, board=boards.get(source.value);
    clearResult();
    target=null;
    controls();
    manifest.disabled=!board;
    if(manifest.disabled)manifest.checked=false;
    if(!board){snapshot.textContent='请选择要核对的工作区板文件。';return;}
    let file=board.file, revision=board.snapshot;
    if(manifest.checked){
      snapshot.textContent='正在读取该板的硬件 IR 摘要…';
      try{
        const model=await invoke('design_model',project,selectedStage||'project',
          JSON.stringify({file,snapshot:revision}));
        if(!current(ticket,project))return;
        if(!digest(model.snapshot))throw Error();
        file=board.manifest;
        revision=model.snapshot;
      }catch{
        if(current(ticket,project))snapshot.textContent='无法读取同版硬件 IR，请刷新列表或改用板快照。';
        return;
      }
    }
    target={project,source:file,snapshot:revision};
    snapshot.textContent=(manifest.checked?'硬件 IR':'板快照')+' · '+file+' · '+revision;
    controls();
  }

  async function loadBoards(){
    if(!session||!permitted('crosscheck')||action.value!=='crosscheck')return;
    const preferred=source.value;
    resetBoards();
    clearResult();
    controls();
    const ticket=localGeneration;
    const project=selectedProject;
    get('project').textContent=project?'当前项目 · '+project:'请先在工作区选择 Reda 项目';
    if(!project)return;
    const key=JSON.stringify([project,selectedStage||'project']);
    const visible=byId('drawing').open?byId('dv-board').value:'';
    const prior=preferred||visible||workbench.states.get(project)?.views?.[key]?.file;
    snapshot.textContent='正在读取本地工作区板快照…';
    try{
      const index=await invoke('project_index',project,selectedStage||'project',
        'index:'+JSON.stringify({query:'',board_file:''}));
      if(!current(ticket,project))return;
      for(const {file,snapshot,manifest} of index.boards){
        if(!relative(file)||!/[.]epcb2$/i.test(file)||!digest(snapshot))continue;
        if(!relative(manifest)||!/[.]eprj3$/i.test(manifest))continue;
        boards.set(file,{file,snapshot,manifest});
      }
      if(!boards.size){snapshot.textContent='未找到可用板快照，请先在工作区导入工程。';return;}
      for(const file of ['',...boards.keys()]){
        const option=document.createElement('option');
        option.value=file;
        option.textContent=file||'请选择板文件';
        source.append(option);
      }
      source.disabled=false;
      source.value=boards.has(prior)?prior:boards.size===1&&!prior?boards.keys().next().value:'';
      return selectBoard();
    }catch{
      if(current(ticket,project))snapshot.textContent='无法读取工作区板列表，请检查项目后刷新。';
    }
  }

  function selectAction(){
    clearResult();
    const name=action.value, search=searches.includes(name);
    viewConsent.checked=false;
    query.hidden=get('library').hidden=!search;
    get('ratlines').hidden=name!=='unrouted';
    get('read').textContent=search?'检索':name==='crosscheck'?'核对':'读取';
    get('visual').hidden=!visuals.includes(name);
    get('crop').hidden=name!=='screenshot';
    get('region').hidden=name!=='screenshot'||!get('local').checked;
    get('cross').hidden=name!=='crosscheck';
    if(name==='crosscheck')return loadBoards();
    resetBoards();
    controls();
  }

  function parameters(){
    const name=action.value;
    if(!permitted(name))throw Error('请选择当前图页支持的只读观察内容。');
    const payload={action:name,port:session.port,binding:session.binding};
    if(searches.includes(name)){
      payload.query=query.value.trim();
      if(!payload.query||payload.query.length>80)throw Error('请填写不超过 80 字的检索词。');
    }
    if(visuals.includes(name)){
      if(!viewConsent.checked)throw Error('请先确认本次读取画面的影响。');
      payload.viewConsent=true;
    }
    if(name==='screenshot'&&get('local').checked){
      const region=coords.map(field=>field.valueAsNumber);
      const [x,y,w,h]=region;
      if(region.some(n=>!Number.isFinite(n)||n<0||n>100)||w<=0||h<=0||x+w>100||y+h>100)
        throw Error('请输入 0–100 的百分比。宽高须大于零，且范围不能超出画布。');
      payload.region=region;
    }
    if(name==='crosscheck'){
      const board=boards.get(source.value);
      if(!board||!target||target.project!==selectedProject||
        target.source!==(manifest.checked?board.manifest:board.file))throw Error('请重新选择待核对的板。');
      Object.assign(payload,target);
    }
    return payload;
  }

  function display(reply){
    // Render only observation fields, never the raw envelope or executable markup.
    const privateKey=/binding|token|secret|authorization|api[_-]?key|password|base64|^image$/i;
    const text=value=>{
      if(value===null)return '未知';
      if(typeof value==='boolean')return value?'是':'否';
      const str=typeof value==='string'?value:JSON.stringify(value,(key,v)=>privateKey.test(key)?undefined:v);
      return str.replaceAll(session.binding,'[已隐藏]');
    };
    function add(parent,tag,value){
      const node=document.createElement(tag);
      node.textContent=text(value);
      get(parent).append(node);
    }
    const label=reply.action==='connect'?'本机连接':action.selectedOptions[0].textContent;
    const completeness=reply.complete===true?'本次返回完整':'结果不完整，需复核';
    const conflict=reply.status==='CONFLICT';
    get('status').textContent=label+' · '+text(reply.channel)+' · '+completeness+
      (conflict?' · 存在冲突':reply.status==='UNVERIFIED'?' · 待验证':'')+' · 仅观察';
    get('status').dataset.partial=String(conflict||reply.complete!==true);
    for(const issue of reply.issues)add('issues','li',issue);
    if(reply.next)get('next').textContent='下一步：'+text(reply.next);
    const entries=obj=>Object.entries(obj).filter(([key])=>!privateKey.test(key));
    for(const [key,value] of entries(reply.summary)){
      add('summary','dt',fields.get(key)||key);
      add('summary','dd',value);
    }
    get('details').hidden=!reply.items.length;
    get('count').textContent='观察明细（'+reply.items.length+' 条）';
    for(const item of reply.items){
      const parts=entries(item).map(([key,value])=>(fields.get(key)||key)+'：'+text(value));
      if(parts.length)add('items','li',parts.join(' · '));
    }
    if(visuals.includes(reply.action)&&reply.image){
      if(typeof reply.image==='string'&&/^data:image\/png;base64,iVBORw0KGgo[A-Za-z0-9+/]+={0,2}$/.test(reply.image)){
        image.src=reply.image;
        image.hidden=false;
      }else add('issues','li','画面格式无效，已拒绝加载。');
    }
    get('result').hidden=false;
    get('result').scrollTop=0;
  }

  async function request(payload){
    const ticket=++generation;
    busy=true;
    viewConsent.checked=false;
    controls();
    clearResult();
    get('status').textContent='正在等待本机 EDA 响应…';
    try{
      const reply=await invoke('gateway','','',JSON.stringify(payload));
      if(ticket!==generation||!dialog.open)return;
      if(reply?.action!==payload.action||typeof reply.binding!=='string'||!reply.binding.trim()||
        (session&&session.binding!==reply.binding)||typeof reply.status!=='string'||
        /expired|stale|fail|error|denied|invalid|disconnect|timeout|unauthorized|过期|失效|失败/i.test(reply.status))
        throw Error('invalid session');
      if(payload.action==='connect'){
        const kind=reply.summary.document;
        if(kind!=='pcb'&&kind!=='sch')throw Error('invalid document');
        session={port:payload.port,binding:reply.binding,document:kind};
        expiry=setTimeout(()=>disconnect('连接已过期，请重新授权。'),600000);
        for(const option of action.options)option.disabled=!permitted(option.value);
        action.value=kind==='sch'?'schematic':'pcb';
        get('scope').textContent='当前图页：'+(kind==='sch'?'原理图':'PCB')+'。切换图页或工程后请重新连接。';
        selectAction();
      }
      display(reply);
      busy=false;
      controls();
    }catch(error){
      if(ticket!==generation||!dialog.open)return;
      disconnect();
      // Native exceptions may include credentials or editor paths. Do not echo them.
      get('error').textContent=/过期|失效|expired|stale/i.test(String(error))?
        '连接已失效，请核实当前工程并重新授权。':
        '连接或读取失败，已清空本次观察。请核对本机端口、令牌和当前工程后重新授权。';
    }
  }

  byId('open-gateway').onclick=()=>{
    disconnect();
    port.value=port.defaultValue;
    dialog.showModal();
  };
  consent.onchange=controls;
  viewConsent.onchange=controls;
  get('connect').onclick=()=>{
    if(!dialog.open||busy||session||!consent.checked)return;
    if(!/^4980\d$/.test(port.value)){
      get('error').textContent='本机端口须为 49800–49809 之间的整数。';
      return;
    }
    return request({action:'connect',port:Number(port.value),consent:true});
  };
  action.onchange=selectAction;
  get('refresh').onclick=loadBoards;
  source.onchange=manifest.onchange=selectBoard;
  get('local').onchange=selectAction;
  get('tools').oninput=clearResult;
  get('read').onclick=()=>{
    if(!dialog.open||busy||!session)return;
    try{return request(parameters());}
    catch(error){clearResult();get('error').textContent=error.message;}
  };
  get('disconnect').onclick=()=>disconnect('已断开，本次观察已清除。');
  get('close').onclick=()=>dialog.close();
  dialog.onclose=()=>{if(!dialog.open)disconnect();};
  document.addEventListener('reda-selection',()=>{
    if(dialog.open)disconnect('工作区已切换，请重新授权。');
  });
  window.addEventListener('pagehide',()=>disconnect());
})();
