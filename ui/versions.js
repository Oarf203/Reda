let versionRequest = 0;
async function showVersions() {
  const project = selectedProject, request = ++versionRequest, panel = $('#version-panel');
  panel.replaceChildren();
  if (!project || !$('#versions').open) return;
  const send = (action, args = {}) => invoke(action, project, '', JSON.stringify(args));
  const view = await send('version_status');
  if (request !== versionRequest || project !== selectedProject) return;
  const mode = el('select', '', panel);
  mode.setAttribute('aria-label', '文件保留方式');
  el('option', '只保留当前文件', mode).value = 'latest';
  el('option', '全量记录（Git 快照）', mode).value = 'full';
  mode.value = view.mode;
  mode.onchange = async () => {
    mode.disabled = true;
    try { await send('version_mode', {mode: mode.value}); await showVersions(); }
    catch (e) { error(e); mode.disabled = false; mode.value = view.mode; }
  };
  if (view.mode === 'full') {
    const message = el('input', '', panel); message.placeholder = '版本说明';
    const save = el('button', '保存当前版本', panel);
    save.onclick = async () => {
      save.disabled = true;
      try { await send('version_save', {message: message.value}); await showVersions(); }
      catch (e) { error(e); save.disabled = false; }
    };
  }
  for (const entry of view.history) {
    const group = el('details', '', panel);
    el('summary', entry.message + ' · ' + entry.id.slice(0, 7), group);
    const body = el('div', '', group);
    group.ontoggle = async () => {
      if (!group.open || body.childElementCount) return;
      try {
        const files = await send('version_files', {id:entry.id});
        el('small', entry.date, body);
        const preview = el('pre', '', body);
        for (const path of files) {
          const button = el('button', path, body);
          button.onclick = async () => {
            try { preview.textContent = (await send('version_preview', {id:entry.id, path})).text; }
            catch (e) { error(e); }
          };
        }
      } catch (e) { error(e); }
    };
  }
}
$('#versions').ontoggle = () => showVersions().catch(error);
