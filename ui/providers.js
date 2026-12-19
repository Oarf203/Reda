let config;
const providerForm = $('#model-form');
let editingProfile = '';
function editProvider(name = '') {
  editingProfile = name;
  const profile = config.profiles[name] || {};
  $('#provider-list').hidden = true;
  providerForm.hidden = false;
  $('#model-title').textContent = name ? '编辑模型配置' : '添加模型配置';
  $('#model-error').textContent = '';
  const field = providerForm.elements.namedItem('name');
  field.value = name;
  field.readOnly = Boolean(name);
  if(!providerForm.elements.namedItem('data_scope')){
    const api=el('select','',el('label','接口协议',providerForm));api.name='protocol';
    for(const [value,label] of Object.entries({chat:'Chat Completions',responses:'OpenAI Responses',messages:'Anthropic Messages'}))el('option',label,api).value=value;
    const backup=el('select','',el('label','备用配置',providerForm));backup.name='fallback';
    const routing=el('select','',el('label','备用配置使用方式',providerForm));routing.name='route_policy';
    for(const [key,title] of [['fallback','仅在主模型不可用时回退'],['background','后台只读任务优先使用'],['review','器件、电气、制造及首件审查优先使用']]){
      el('option',title,routing).value=key;
    }
    const label=document.createElement('label');label.textContent='允许发送的数据';
    const scope=el('select','',label);scope.name='data_scope';
    for(const [k,v] of Object.entries({question:'仅当前问题',stage:'问题与工序上下文',full:'问题、工序上下文、历史与记忆'})){
      el('option',v,scope).value=k;
    }
    providerForm.insertBefore(label,providerForm.querySelector('small'));
    const limits=el('details','',providerForm);
    el('summary','工具调用与执行预算',limits);
    const protocol=el('select','',el('label','工具协议',limits));
    protocol.name='tool_mode';
    el('option','文本 JSON',protocol).value='text';
    const native=el('option','原生 Function Calling',protocol);native.value='native';
    const batch=el('select','',el('label','原生工具调用方式',limits));
    batch.name='batch_reads';
    el('option','每次一个（兼容模式）',batch).value='false';
    el('option','批量只读（每次最多 4 个）',batch).value='true';
    el('small','独立文件读取最多两项并发，按请求顺序返回并逐项计入预算。共用工程索引的查询按顺序执行。写入、检查和派工须单独调用。',limits);
    const stream=el('select','',el('label','响应方式',providerForm));stream.name='stream';
    el('option','流式优先（SSE）',stream).value='true';
    el('option','非流式（JSON）',stream).value='false';
    const base=providerForm.elements.namedItem('base_url');
    const hint=providerForm.querySelector('small');
    api.onchange=scope.onchange=protocol.onchange=base.oninput=()=>{
      native.disabled=scope.value==='question';
      if(native.disabled)protocol.value='text';
      batch.disabled=protocol.value!=='native';
      const suffix={chat:'/chat/completions',responses:'/responses',messages:'/messages'}[api.value];
      const url=base.value.trim().replace(/\/+$/,'');
      const wrong=/\/(chat\/completions|responses|messages)$/.test(url)&&!url.endsWith(suffix);
      base.setCustomValidity(wrong?'地址末尾与所选协议不符，请更正协议或使用 API 基址。':'');
      hint.textContent=wrong?base.validationMessage:`请求地址：${url||'API 基址'}${url.endsWith(suffix)?'':suffix}`;
    };
    providerForm.append(api.parentNode,hint,stream.parentNode,backup.parentNode,routing.parentNode,limits,providerForm.querySelector('div'));
    el('small','按任务路由还需匹配窗口、批量读取设置和执行预算。连接测试仅使用所选配置。',routing.parentNode);
    el('small','仅当前问题时不调用工具。备用模型须使用相同数据范围、工具模式和单价。按任务优先使用时还须匹配协议、窗口、批量读取和预算。临时不可用时最多切换一次。',backup.parentNode);
    for(const [key,title,min,max] of [['max_tools','工具调用上限',1,64],['max_seconds','执行时限（秒）',1,3600],['max_tokens_total','累计 Token 上限（可选）',0,10000000]]){
      const input=el('input','',el('label',title,limits));
      Object.assign(input,{name:key,type:'number',min,max,step:1});
    }
    for(const [key,title] of [['max_cost','单轮费用上限'],['input_price','每百万输入 Token 单价'],['output_price','每百万输出 Token 单价']]){
      const input=el('input','',el('label',title,limits));
      Object.assign(input,{name:key,type:'number',min:0,step:'any',placeholder:'可选，同一币种'});
    }
  }
  providerForm.elements.namedItem('data_scope').value=profile.data_scope||'full';
  for(const field of ['max_cost','input_price','output_price'])providerForm.elements.namedItem(field).value=profile[field]??'';
  providerForm.elements.namedItem('protocol').value=profile.protocol||'chat';
  const backup=providerForm.elements.namedItem('fallback');backup.replaceChildren();
  el('option','不回退',backup).value='';
  for(const key of Object.keys(config.profiles))if(key!==name)el('option',key,backup).value=key;
  backup.value=profile.fallback||'';
  providerForm.elements.namedItem('route_policy').value=profile.route_policy||'fallback';
  providerForm.elements.namedItem('stream').value=String(profile.stream!==false);
  providerForm.elements.namedItem('batch_reads').value=String(profile.batch_reads===true);
  for(const [key,initial] of Object.entries({tool_mode:'text',max_tools:12,max_seconds:300,max_tokens_total:''})){
    providerForm.elements.namedItem(key).value=profile[key]||initial;
  }
  for (const key of ['base_url','model','key_env','window']) {
    providerForm.elements.namedItem(key).value = profile[key] || '';
  }
  providerForm.elements.namedItem('protocol').onchange();
  providerForm.elements.namedItem(name ? 'model' : 'name').focus();
}
function syncScheme(scheme) {
  const select = $('#create-scheme');
  const custom = select.querySelector('[value="custom"]');
  custom.disabled = !scheme.routes.project;
  custom.textContent = custom.disabled ? '自定义方案（待配置）' : '自定义方案';
  select.value = scheme.mode;
}
const schemeForm = $('#scheme-form');
$('#edit-scheme').onclick = async () => {
  try {
    const scheme = await invoke('model_scheme');
    const routes = $('#scheme-routes'); routes.replaceChildren();
    for (const [i, name] of ['项目主代理', ...names].entries()) {
      const scope = i === 0 ? 'project' : `P${i-1}`;
      const select = el('select','',el('label',`P${i} ${name}`,routes));
      select.name = scope;
      el('option', i ? '跟随项目主代理' : '请选择项目模型', select).value = '';
      for (const profile of Object.keys(config.profiles)) el('option',profile,select).value = profile;
      select.value = scheme.routes[scope] || '';
    }
    schemeForm.elements.mode.value = scheme.mode;
    schemeForm.elements.mode.onchange = () => {routes.hidden=schemeForm.elements.mode.value==='default';};
    schemeForm.elements.mode.onchange();
    $('#model-title').textContent='项目模型方案'; $('#provider-list').hidden=true;schemeForm.hidden=false;
    $('#model-error').textContent='';
  } catch(e) { $('#model-error').textContent=String(e); }
};
$('#scheme-back').onclick=()=>showProviders();
schemeForm.onsubmit=async e=>{
  e.preventDefault();
  const {mode,...routes}=Object.fromEntries(new FormData(schemeForm));
  try {syncScheme(await invoke('save_model_scheme','','',JSON.stringify({mode,routes})));showProviders();}
  catch(err){$('#model-error').textContent=String(err);}
};
function showProviders() {
  schemeForm.hidden=true;
  $('#model-title').textContent = '模型供应商';
  $('#provider-list').hidden = false;
  providerForm.hidden = true;
  $('#model-error').textContent = '';
  const cards = $('#provider-cards');
  cards.replaceChildren();
  if (!Object.keys(config.profiles).length) el('p','尚未配置模型。添加自己的供应商后，点击「设为默认」。',cards);
  const health = invoke('model_health').catch(()=>({}));
  for (const [name, profile] of Object.entries(config.profiles)) {
    const card = el('article','',cards);
    card.className = 'provider-card';
    const active = name === config.active;
    const title = el('div','',card);
    el('strong',name,title);
    if (active) el('small','当前默认',title).className = 'active-provider';
    el('p',`${profile.model} · ${profile.protocol||'chat'}${profile.fallback?' · 备用 '+profile.fallback:''}`,card);
    const address=el('small',profile.base_url,card);
    const state=el('small','',card);
    function updateHealth(all) {
      const info=all[name];
      if (!info) return;
      address.textContent=info.endpoint||profile.base_url;
      state.textContent=info.error||(info.retry_in?`冷却中，约 ${info.retry_in} 秒后可重试`:info.failures?`临时失败 ${info.failures} 次`:'');
    }
    health.then(updateHealth);
    const output=el('p','',card);output.className='probe-result';output.setAttribute('role','status');
    const actions = el('footer','',card);
    el('button','编辑',actions).onclick = () => editProvider(name);
    const test=el('button','检测模型',actions);
    test.title='仅发送一次固定问题，不带工程资料，不执行工具，可能计费';
    test.onclick=async()=>{
      test.disabled=true;test.textContent='检测中…';output.textContent='';
      try {
        const r=await invoke('model_probe',selectedProject,'project',name);
        const tool=r.native?'原生工具已响应':profile.tool_mode==='native'?'未观察到工具调用':'未请求原生工具';
        const transport=r.streamed?'SSE 流式响应':'JSON 响应';
        output.textContent=`${r.latency_ms} ms · ${transport} · ${tool}\n输入 ${r.usage.prompt??'未上报'} / 输出 ${r.usage.completion??'未上报'} tokens`;
      } catch(e) { output.textContent=String(e); }
      finally {
        test.textContent='重新检测';test.disabled=false;
        invoke('model_health').then(updateHealth).catch(()=>{});
      }
    };
    if (!active) {
      const use = el('button','设为默认',actions);
      use.onclick = async () => {
        use.disabled = true;
        try { config = await invoke('activate',name); showProviders(); render(); }
        catch (e) { $('#model-error').textContent = String(e); use.disabled = false; }
      };
    }
  }
}
$('#models').onclick = async () => {
  try { config = await invoke('providers'); showProviders(); $('#model-dialog').showModal(); }
  catch (e) { error(e); }
};
$('#add-provider').onclick = () => editProvider();
$('#cancel-provider').onclick = showProviders;
$('#dismiss').onclick = () => $('#model-dialog').close();
providerForm.onsubmit = async event => {
  event.preventDefault();
  const {name, ...fields} = Object.fromEntries(new FormData(providerForm));
  fields.stream=fields.stream==='true';
  fields.batch_reads=fields.tool_mode==='native' && fields.batch_reads==='true';
  if (!editingProfile && Object.hasOwn(config.profiles, name.trim())) {
    $('#model-error').textContent = '已有同名配置，请从列表中编辑。'; return;
  }
  try {
    config = await invoke('save_profile',name.trim(),'',JSON.stringify(fields));
    showProviders(); render();
  } catch (e) { $('#model-error').textContent = String(e); }
};
