let config;
const modelDialog = $('#model-dialog');
const modelError = $('#model-error');
const providerForm = $('#model-form');
const schemeForm = $('#scheme-form');
const providerField = name => providerForm.elements.namedItem(name);
const providerName = providerField('name');
const providerBase = providerField('base_url');
const keySource = providerField('key_source');
const keyEnv = providerField('key_env');
const apiKey = providerField('api_key');
let editingProfile = '';
let modelBusy = false;

async function modelAction(button, action) {
  if (modelBusy) return;
  modelBusy = true;
  modelError.textContent = '';
  const panels = [providerForm, schemeForm, $('#provider-list'), $('#provider-delete')];
  for (const panel of panels) panel.inert = true;
  button.disabled = $('#models').disabled = true;
  try { await action(); }
  catch (e) { modelError.textContent = String(e); }
  finally {
    for (const panel of panels) panel.inert = false;
    button.disabled = $('#models').disabled = false;
    modelBusy = false;
  }
}

function clearProviderKey() {
  apiKey.value = '';
}

function clearSubmittedKey() {
  if (!apiKey.value) return;
  clearProviderKey();
  $('#provider-key-hint').textContent = apiKey.required
    ? '本次输入已清空，请重新输入 API Key。'
    : '本次输入已清空。留空会沿用已存密钥，如需更换请重新输入。';
}

function updateKeySource() {
  const local = keySource.value === 'local';
  $('#provider-env').hidden = keyEnv.disabled = local;
  $('#provider-local').hidden = apiKey.disabled = !local;
  keyEnv.required = !local;
  const profile = config.profiles[editingProfile];
  const saved = profile?.key_source === 'local';
  const base = url => url.trim().replace(/\/+$/, '');
  const changed = saved && base(providerBase.value) !== base(profile.base_url);
  apiKey.required = local && (!saved || changed);
  $('#provider-key-hint').textContent = changed ? 'API 基址已更改，请重新输入 API Key。'
    : saved ? '已加密保存，留空沿用已存密钥。更换 API 基址须重新输入。'
    : '仅由 Windows 当前用户加密保存。更换 API 基址须重新输入。';
}

function validateProviderName() {
  const name = providerName.value.trim();
  const duplicate = name !== editingProfile && Object.hasOwn(config.profiles, name);
  providerName.setCustomValidity(!name ? '请填写配置名称。' : duplicate ? '已有同名配置，请更换名称。' : '');
  return !providerName.validationMessage;
}

function validateKeyEnv() {
  if (keyEnv.disabled) return true;
  const value = keyEnv.value.trim();
  const looksLikeKey = /^(?:sk_(?:live|test)_|AIza\w{30}|ghp_\w{30})/.test(value);
  if (value && (!/^[A-Za-z_][A-Za-z0-9_]*$/.test(value) || looksLikeKey)) {
    keyEnv.value = '';
    modelError.textContent = '这里只能填写环境变量名。要输入 API Key，请切换密钥来源。';
    return false;
  }
  if (value !== keyEnv.value) keyEnv.value = value;
  return true;
}

function resetProviderKey() {
  clearProviderKey();
  updateKeySource();
}
keySource.onchange = resetProviderKey;
providerBase.addEventListener('input', resetProviderKey);
providerForm.oninput = event => {
  modelError.textContent = '';
  if (event.target === keyEnv && !validateKeyEnv()) return;
  if (event.target === providerName) validateProviderName();
  if (providerName.value || event.target === providerName) modelError.textContent = providerName.validationMessage;
};
providerForm.addEventListener('invalid', event => {
  event.target.closest('details')?.setAttribute('open', '');
  if (event.target === providerName) modelError.textContent = providerName.validationMessage;
  if (event.target === keyEnv) validateKeyEnv();
  clearSubmittedKey();
}, true);
window.addEventListener('pagehide', clearProviderKey);

function editProvider(name = '') {
  editingProfile = name;
  const profile = config.profiles[name] || {};
  $('#provider-list').hidden = true;
  providerForm.hidden = false;
  $('#model-title').textContent = name ? '编辑模型配置' : '添加模型配置';
  modelError.textContent = '';
  providerName.value = name;
  providerName.setCustomValidity('');
  if(!providerField('data_scope')){
    const select=(parent,title,name,choices)=>formField(el('label',title,parent),title,{name,choices});
    const scope=select(providerForm,'允许发送的数据','data_scope',{
      question:'仅当前问题',stage:'问题与工序上下文',full:'问题、工序上下文、历史与记忆'
    });
    const hint=$('#model-endpoint');
    providerForm.insertBefore(scope.parentNode,hint);
    const api=select(providerForm,'接口协议','protocol',{
      chat:'Chat Completions',responses:'OpenAI Responses',messages:'Anthropic Messages'
    });
    select(providerForm,'响应方式','stream',{true:'流式优先（SSE）',false:'非流式（JSON）'});
    const backup=select(providerForm,'备用配置','fallback',{});
    const routing=select(providerForm,'备用配置使用方式','route_policy',{
      fallback:'仅在主模型不可用时回退',background:'后台只读任务优先使用',review:'器件、电气、制造及首件审查优先使用'
    });
    const limits=detailBox(providerForm,'工具调用与执行预算');
    const protocol=select(limits,'工具协议','tool_mode',{
      text:'文本 JSON',native:'原生 Function Calling',auto:'自动 · 参考最近一次模型检测'
    });
    el('small','DeepSeek 官方 Flash 和 V4 Pro 在自动模式下优先使用原生函数，工具轮关闭思考，避免回传内部推理。旧版 DeepSeek Responses 的默认文本配置会按原生模式打开，可重新选文本 JSON 保存。其他自动配置沿用最近 24 小时的原生检测结果，未检测时先用文本 JSON。临时故障至多重试两次，断流时可改用非流式，重试可能计费。',limits);
    const batch=select(limits,'原生工具调用方式','batch_reads',{
      false:'每次一个（兼容模式）',true:'批量只读（每次最多 4 个）'
    });
    el('small','独立文件读取最多两项并发，按请求顺序返回并逐项计入预算。共用工程索引的查询按顺序执行。写入、检查和派工须单独调用。',limits);
    const base=providerBase;
    api.onchange=scope.onchange=protocol.onchange=base.oninput=()=>{
      const restricted=scope.value==='question';
      for(const option of protocol.options)if(option.value!=='text')option.disabled=restricted;
      if(restricted)protocol.value='text';
      batch.disabled=protocol.value!=='native';
      const suffix={chat:'/chat/completions',responses:'/responses',messages:'/messages'}[api.value];
      const url=base.value.trim().replace(/\/+$/,'');
      const wrong=/\/(chat\/completions|responses|messages)$/.test(url)&&!url.endsWith(suffix);
      base.setCustomValidity(wrong?'地址末尾与所选协议不符，请更正协议或使用 API 基址。':'');
      hint.textContent=wrong?base.validationMessage:`请求地址：${url||'API 基址'}${url.endsWith(suffix)?'':suffix}`;
    };
    providerForm.insertBefore(api.parentNode,hint);
    providerForm.append($('#provider-actions'));
    el('small','按任务路由还需匹配窗口、批量读取设置和执行预算。连接测试仅使用所选配置。',routing.parentNode);
    el('small','仅当前问题时不调用工具。备用模型须使用相同数据范围、工具模式和单价。按任务优先使用时还须匹配协议、窗口、批量读取和预算。临时不可用时最多切换一次。',backup.parentNode);
    const price={min:0,step:'any',placeholder:'可选，同一币种'};
    for(const [key,title,props] of [
      ['max_tools','工具调用上限',{min:1,max:64,step:1}],
      ['max_seconds','执行时限（秒）',{min:1,max:3600,step:1}],
      ['max_tokens_total','累计 Token 上限（主代理含派工，可选）',{min:0,max:10000000,step:1}],
      ['max_cost','单轮费用上限',price],['input_price','每百万输入 Token 单价',price],
      ['output_price','每百万输出 Token 单价',price]
    ]) formField(el('label',title,limits),title,{name:key,type:'number',...props});
  }
  const defaults={data_scope:'full',protocol:'chat',route_policy:'fallback',max_tools:12,max_seconds:300,
    max_tokens_total:'',base_url:'',model:'',window:''};
  for(const [key,initial] of Object.entries(defaults))providerField(key).value=profile[key]||initial;
  for(const key of ['max_cost','input_price','output_price'])providerField(key).value=profile[key]??'';
  const backup=providerField('fallback');backup.replaceChildren();
  el('option','不回退',backup).value='';
  for(const key of Object.keys(config.profiles))if(key!==name)el('option',key,backup).value=key;
  backup.value=profile.fallback||'';
  providerField('stream').value=String(profile.stream!==false);
  providerField('batch_reads').value=String(profile.batch_reads===true);
  providerField('tool_mode').value=name ? profile.tool_mode||'text' : 'auto';
  keySource.value = profile.key_source === 'local' ? 'local' : 'env';
  keyEnv.value = keySource.value === 'env' ? profile.key_env || '' : '';
  resetProviderKey();
  validateKeyEnv();
  providerField('protocol').onchange();
  providerName.focus();
}
function syncScheme(scheme) {
  const select = $('#create-scheme');
  const custom = select.querySelector('[value="custom"]');
  custom.disabled = Boolean(scheme.needs_review || !scheme.routes.project);
  custom.textContent = scheme.needs_review ? '自定义方案（待重设）' : custom.disabled ? '自定义方案（待配置）' : '自定义方案';
  select.value = custom.disabled ? 'default' : scheme.mode;
}
$('#edit-scheme').onclick = () => modelAction($('#edit-scheme'), async () => {
  const scheme = await invoke('model_scheme');
  syncScheme(scheme);
  $('#scheme-review').hidden = !scheme.needs_review;
  const routes = $('#scheme-routes'); routes.replaceChildren();
  for (const [i, name] of ['项目主代理', ...names].entries()) {
    const scope = i === 0 ? 'project' : builtinStageKeys[i-1];
    const select = el('select','',el('label',`P${i} ${name}`,routes));
    select.name = scope;
    el('option', i ? '跟随项目主代理' : '请选择项目模型', select).value = '';
    for (const profile of Object.keys(config.profiles)) el('option',profile,select).value = profile;
    const selected = scheme.routes[scope] || '';
    select.value = Object.hasOwn(config.profiles, selected) ? selected : '';
  }
  schemeForm.elements.mode.value = scheme.mode;
  schemeForm.elements.mode.onchange = () => {routes.hidden=schemeForm.elements.mode.value==='default';};
  schemeForm.elements.mode.onchange();
  $('#model-title').textContent='项目模型方案'; $('#provider-list').hidden=true;schemeForm.hidden=false;
});
$('#scheme-back').onclick=()=>showProviders();
schemeForm.onsubmit=async e=>{
  e.preventDefault();
  const {mode,...routes}=Object.fromEntries(new FormData(schemeForm));
  await modelAction(schemeForm.querySelector('button.primary'), async () => {
    syncScheme(await invoke('save_model_scheme','','',JSON.stringify({mode,routes})));
    showProviders();
  });
};
function showProviders() {
  if(typeof installCreateSecurity==='function'&&$('#create-security'))installCreateSecurity();
  clearProviderKey();
  editingProfile = '';
  hideProviderDelete();
  schemeForm.hidden=true;
  $('#model-title').textContent = '模型供应商';
  $('#provider-list').hidden = false;
  providerForm.hidden = true;
  modelError.textContent = '';
  const cards = $('#provider-cards');
  cards.replaceChildren();
  if (!Object.keys(config.profiles).length) el('p','尚未配置模型。添加自己的供应商后，点击「设为默认」。',cards);
  const health = invoke('model_health').catch(()=>({}));
  for (const [name, profile] of Object.entries(config.profiles)) {
    const card=container(cards,'provider-card','article');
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
    const output=container(card,'probe-result','p');output.setAttribute('role','status');
    const actions = el('footer','',card);
    el('button','编辑',actions).onclick = () => editProvider(name);
    const test=el('button','检测模型',actions);
    test.title='仅发送一次固定问题，不带工程资料，不执行工具，可能计费';
    test.onclick=async()=>{
      test.disabled=true;test.textContent='检测中…';output.textContent='';
      try {
        const r=await invoke('model_probe',selectedProject,'project',name);
        const tool=r.native?'原生工具已响应':['native','auto'].includes(profile.tool_mode)?'未确认原生工具调用':'未请求原生工具';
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
      use.onclick = () => modelAction(use, async () => {
        config = await invoke('activate',name);
        showProviders();
        render();
      });
    }
    const remove = el('button','删除',actions);
    remove.className = 'delete-provider danger';
    remove.onclick = () => confirmProviderDelete(name, remove);
  }
}

async function refreshProviders() {
  showProviders();
  render();
  try { syncScheme(await invoke('model_scheme')); }
  catch (e) {
    syncScheme({routes:{}});
    modelError.textContent = '配置已更新，但刷新项目模型方案失败，请重新打开方案核对。' + String(e);
  }
}

function hideProviderDelete() {
  $('#provider-delete').hidden = true;
  $('#confirm-delete-provider').onclick = $('#cancel-delete-provider').onclick = null;
}

function confirmProviderDelete(name, trigger) {
  modelError.textContent = '';
  $('#model-title').textContent = '删除模型配置';
  $('#provider-list').hidden = true;
  $('#delete-provider-name').textContent = name;
  $('#provider-delete').hidden = false;
  const cancel = $('#cancel-delete-provider');
  cancel.onclick = () => {
    $('#model-title').textContent = '模型供应商';
    hideProviderDelete();
    $('#provider-list').hidden = false;
    modelError.textContent = '';
    trigger.focus();
  };
  const confirm = $('#confirm-delete-provider');
  confirm.onclick = () => modelAction(confirm, async () => {
    config = await invoke('delete_profile', name, '', JSON.stringify({confirm:true}));
    await refreshProviders();
  });
  cancel.focus();
}

$('#models').onclick = async () => {
  $('#models').disabled = true;
  try { config = await invoke('providers'); showProviders(); modelDialog.showModal(); }
  catch (e) { error(e); }
  finally { $('#models').disabled = false; }
};
$('#add-provider').onclick = () => editProvider();
$('#cancel-provider').onclick = showProviders;
$('#dismiss').onclick = () => {
  clearProviderKey();
  modelDialog.close();
};
modelDialog.onclose = clearProviderKey;
modelDialog.oncancel = event => {
  clearProviderKey();
  if (!$('#provider-delete').hidden && !modelBusy) {
    event.preventDefault();
    $('#cancel-delete-provider').click();
  }
};
providerForm.onsubmit = async event => {
  event.preventDefault();
  if (modelBusy) return;
  updateKeySource();
  if (!validateProviderName() || !validateKeyEnv() || !providerForm.reportValidity()) {
    clearSubmittedKey();
    if (providerName.validationMessage) {
      modelError.textContent = providerName.validationMessage;
      providerName.focus();
    }
    return;
  }
  const {name, ...fields} = Object.fromEntries(new FormData(providerForm));
  clearSubmittedKey();
  if (fields.key_source === 'local') {
    fields.api_key = fields.api_key.trim();
    if (apiKey.required && !fields.api_key) {
      modelError.textContent = '请输入 API Key。';
      apiKey.focus();
      return;
    }
  } else {
    fields.key_env = fields.key_env.trim();
  }
  fields.stream=fields.stream==='true';
  fields.batch_reads=fields.tool_mode==='native' && fields.batch_reads==='true';
  await modelAction($('#save-provider'), async () => {
    try {
      config = await invoke('save_profile', name.trim(), editingProfile, JSON.stringify(fields));
    } catch (e) {
      let message = String(e);
      if (fields.api_key) {
        const escaped = JSON.stringify(fields.api_key).slice(1, -1);
        message = message.replaceAll(escaped, '••••').replaceAll(fields.api_key, '••••');
      }
      modelError.textContent = message;
      return;
    } finally {
      delete fields.api_key;
    }
    await refreshProviders();
  });
};
