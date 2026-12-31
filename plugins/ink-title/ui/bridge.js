'use strict';
// Same page in an MCP Apps frame or a Codex in-app loopback preview.
const settingsBridge = (() => {
  const preview = document.documentElement.dataset.preview === 'true';
  const pending = new Map();
  let seq = 0, ready, canMessage = false;
  const TOOL_MAP = {
    load: 'ink_panel_load',
    toggle: 'ink_panel_toggle',
    save: 'ink_panel_save',
    sample: 'ink_panel_sample',
    folder: 'ink_panel_pick_folder',
    projects: 'ink_panel_projects',
    scan: 'ink_panel_scan',
    history: 'ink_panel_history',
    diagnostics: 'ink_panel_diagnostics',
    undo: 'ink_panel_undo',
    locked: 'ink_panel_locked',
    sidebar: 'ink_panel_sidebar',
    startSync: 'ink_panel_start_sync',
    syncStatus: 'ink_panel_sync_status',
    retryWrites: 'ink_panel_retry',
    unlock: 'ink_panel_unlock',
    suggest: 'ink_panel_suggest',
    apply: 'ink_panel_apply',
  };
  function send(message) {
    window.parent.postMessage({jsonrpc: '2.0', ...message}, '*');
  }
  function rpc(method, params, timeout = 15000) {
    const id = ++seq;
    return new Promise((resolve, reject) => {
      const timer = setTimeout(() => {
        pending.delete(id);
        reject(Error('Codex 未响应，请刷新面板 / Codex timed out'));
      }, timeout);
      pending.set(id, {resolve, reject, timer});
      send({id, method, params});
    });
  }
  if (!preview) window.addEventListener('message', async event => {
    if (event.source !== window.parent || event.source === window || event.data?.jsonrpc !== '2.0') return;
    const {id, result, error, method, params} = event.data;
    if (method === 'ui/notifications/host-context-changed') {
      if (params?.theme) document.documentElement.dataset.theme = params.theme;
      return;
    }
    if (method) {
      // Give the last debounced edit a chance to finish before the host removes the frame.
      if (method === 'ui/resource-teardown') await settingsBridge.beforeTeardown?.();
      if (id !== undefined) send({id, ...(['ping', 'ui/resource-teardown'].includes(method) ? {result: {}} : {error: {code: -32601, message: 'Unknown method'}})});
      return;
    }
    const request = pending.get(id);
    if (!request) return;
    clearTimeout(request.timer);
    pending.delete(id);
    if (error) request.reject(Error(error.message));
    else request.resolve(result);
  });
  async function connect() {
    const info = await rpc('ui/initialize', {
      appInfo: {name: 'ink-title', version: document.documentElement.dataset.version},
      appCapabilities: {availableDisplayModes: ['inline', 'fullscreen']},
      protocolVersion: '2026-01-26',
    });
    send({method: 'ui/notifications/initialized', params: {}});
    canMessage = !!info.hostCapabilities?.message;
    if (info.hostContext?.theme) document.documentElement.dataset.theme = info.hostContext.theme;
    if (info.hostContext?.displayMode === 'inline') send({method: 'ui/notifications/size-changed', params: {height: 740}});
  }
  async function api(action, body = {}) {
    const name = TOOL_MAP[action];
    if (!name) throw Error('Unknown panel action: ' + action);
    const args = action === 'sample'
      ? {rules: body.rules, ...(body.sampleText ? {sampleText: body.sampleText} : {})}
      : body;
    const timeout = action === 'folder' ? 120000 : (action === 'sample' || action === 'suggest') ? 95000 : (action === 'apply' ? 40000 : 25000);
    let response;
    if (preview) {
      const payload = JSON.stringify({name, arguments: args});
      const result = await fetch('./settings', {
        method: 'POST',
        signal: AbortSignal.timeout(timeout),
        headers: {'Content-Type': 'application/json', 'X-Title-Panel': '1'},
        body: payload,
        keepalive: (action === 'save' || action === 'toggle') && new Blob([payload]).size < 65536,
        cache: 'no-store',
        credentials: 'omit',
      });
      if (!result.ok) throw Error('面板已关闭，请重新打开 / Panel closed');
      response = await result.json();
    } else {
      if (!ready) ready = connect().catch(e => { ready = null; throw e; });
      await ready;
      response = await rpc('tools/call', {name, arguments: args}, timeout);
    }
    if (response?.isError) throw Error(response.content?.[0]?.text || '请刷新后重试 / Action failed');
    if (!response?.structuredContent) throw Error('未读到设置，请重新打开面板 / Empty response');
    return response.structuredContent;
  }
  api.sendSync = async message => {
    if (preview || !canMessage) return false;
    const result = await rpc('ui/message', {role:'user', content:[{type:'text', text:message}]}, 30000);
    return !result?.isError;
  };
  return api;
})();
