'use strict';

// Edits stay local to this view until Confirm. Confirmed changes use the shared autosave queue.
const markers = (() => {
  const views = ['markHome', 'markChoose', 'markEdit'];
  let entries = [], draft = null, editing = -1, view = 'markHome';
  let discoveredProjects = [];
  let recentLoaded = false, visibleCount = 5, lastScroll = 0;
  const d = () => dict().marks;
  const mode = () => document.querySelector('[name=marker_mode]:checked').value;
  const windows = value => /^(?:[a-z]:[\\/]|[\\/]{2})/i.test(value);
  const absolute = value => windows(value) || value.startsWith('/');
  const folderName = path => path.split(/[\\/]/).filter(Boolean).pop() || path;
  const description = path => absolute(path) ? path : d().legacy + ' · ' + path;

  function normalizePath(raw) {
    let value = raw.trim().replace(/^"([^"]+)"$/, '$1');
    if (/[\x00-\x1f]/.test(value) || !absolute(value)) return '';
    const win = windows(value);
    if (win) {
      value = value.replaceAll('\\', '/').replace(/^\/\/\?\/UNC\//i, '//').replace(/^\/\/\?\/(?=[a-z]:\/)/i, '');
    } else if (value.includes('\\')) return '';
    const unc = value.startsWith('//');
    const parts = value.split('/').filter(Boolean);
    if (parts.some(part => part === '.' || part === '..')) return '';
    if (!win) return '/' + parts.join('/');
    if (unc && parts.length < 2) return '';
    if (parts.slice(unc ? 0 : 1).some(part => /[<>:"|?*]/.test(part) || /[. ]$/.test(part))) return '';
    if (unc) return '\\\\' + parts.join('\\');
    if (!/^[a-z]:\//i.test(value)) return '';
    return parts[0].toUpperCase() + '\\' + parts.slice(1).join('\\');
  }

  function matchKey(value) {
    const path = normalizePath(value) || value;
    return windows(path) ? path.toLowerCase() : path;
  }
  const duplicate = path => entries.some((m,i) => i !== editing && matchKey(m.path) === matchKey(path));
  const editingNow = () => view !== 'markHome';

  function fill(r) {
    const saved = r.marker_mode ?? (templateFields(r.template).includes('project') ? 'name' : 'off');
    // Legacy icon-only markers must not start disclosing folder names.
    const next = saved === 'both' ? 'name' : saved === 'icon' ? 'off' : saved;
    if (!['off','name'].includes(next)) throw Error(d().invalid);
    entries = Object.entries(r.projects || {}).map(([path, name]) => ({path, name}));
    for (const radio of all('[name=marker_mode]')) radio.checked = radio.value === next;
    renderList();
  }

  function values() {
    return {
      marker_mode: mode(),
      projects: Object.fromEntries(entries.map(m => [m.path, m.name])),
    };
  }

  function example(i = 0) {
    return entries.length ? entries[i % entries.length] : {name: ''};
  }

  function renderExamples(r) {
    if (page !== 'projects' || editingNow()) return;
    const expanded = $('moreMarks').getAttribute('aria-expanded') === 'true';
    text('moreMarks', expanded ? d().collapse : d().expand);
    $('modeHelp').hidden = mode() === 'off' || entries.length > 0;
    $('legacyHint').hidden = !templateFields(r.template).includes('project');
    const samples = [...state.sampleThreads].sort((a, b) => Number(b.active) - Number(a.active));
    $('markPreview').replaceChildren(...samples.slice(0, expanded ? 3 : 1).map((s, i) => {
      const row = document.createElement('div');
      row.textContent = renderPreviewTitle(r, s, example(i));
      return row;
    }));
  }

  function item(name, path, action) {
    const row = document.createElement('button');
    row.type = 'button';
    row.className = 'mark-item';
    row.innerHTML = '<span class="mark-meta"><strong></strong><small></small></span><span class="mark-action"></span>';
    row.querySelector('strong').textContent = name;
    row.querySelector('small').textContent = path;
    row.querySelector('.mark-action').textContent = action;
    row.title = path;
    return row;
  }

  function renderList() {
    text('markCount', tr('marks.count', {n: entries.length}));
    const list = $('aliases');
    list.replaceChildren(...entries.map((entry, i) => {
      const row = item(entry.name, description(entry.path), '›');
      row.onclick = () => {
        editing = i;
        draft = {...entry};
        openEdit();
      };
      return row;
    }));
    if (!entries.length) {
      const empty = document.createElement('small');
      empty.className = 'mark-empty';
      empty.textContent = d().empty;
      list.append(empty);
    }
    $('findFolder').placeholder = d().find;
    $('manualPath').placeholder = state.platform === 'win32' ? 'C:\\Projects\\app' : '/Users/…/app';
    $('manualPath').setAttribute('aria-label', d().paste);
    text('scanProjects', recentLoaded ? d().refresh : d().load);
  }

  function show(next) {
    if (!editingNow()) lastScroll = $('scroll').scrollTop;
    view = next;
    for (const id of views) $(id).hidden = id !== next;
    document.querySelector('footer').hidden = editingNow();
    document.querySelector('nav').hidden = editingNow();
    for (const id of ['brand','langToggle','reload','recheck','retrySave','readLatest']) $(id).disabled = editingNow();
    $('scroll').scrollTop = editingNow() ? 0 : lastScroll;
    if (!editingNow()) {
      draft = null;
      renderList();
      change();
      ($('aliases').children[editing] || $('add')).focus({preventScroll: true});
    }
  }

  function folderError(msg = '') {
    text('folderError', msg);
    $('folderError').hidden = !msg;
  }

  function choose() {
    folderError();
    $('manual').open = false;
    $('manualPath').value = $('findFolder').value = '';
    visibleCount = 5;
    $('recentList').hidden = !recentLoaded;
    text('scanProjects', recentLoaded ? d().refresh : d().load);
    if (recentLoaded) renderFolders();
    show('markChoose');
    $('pickFolder').focus({preventScroll: true});
  }

  function usePath(raw) {
    const path = normalizePath(raw);
    if (!path) return folderError(d().invalidPath);
    if (duplicate(path)) return folderError(d().duplicate);
    draft = draft ? {...draft, path} : {path, name: folderName(path)};
    openEdit();
  }

  function renderFolders() {
    const search = $('findFolder').value.trim().toLowerCase();
    const matches = discoveredProjects.filter(p => p.path.toLowerCase().includes(search));
    const list = $('scannedProjects');
    list.replaceChildren(...matches.slice(0, visibleCount).map(p => {
      const exists = duplicate(p.path);
      const row = item(p.dirName, p.path, exists ? d().exists : tr('marks.chats', {n: p.count}) + '  ＋');
      row.disabled = exists;
      row.onclick = () => usePath(p.path);
      return row;
    }));
    if (!matches.length) list.textContent = d().none;
    $('moreFolders').hidden = matches.length <= visibleCount;
  }

  async function loadFolders() {
    if (busy) return;
    lock(true);
    try {
      const res = await api('projects');
      discoveredProjects = res.projects || [];
      recentLoaded = true;
      text('scanProjects', d().refresh);
      if (page === 'projects') {
        folderError();
        $('recentList').hidden = false;
        renderFolders();
      }
    } catch (e) {
      if (page === 'projects') folderError(e.message);
      else statusMsg(e.message, true);
    } finally {
      lock(false);
    }
  }

  function editPreview() {
    draft.name = $('markName').value.trim();
    const r = collect();
    r.marker_mode = 'name';
    const sample = state.sampleThreads.find(s => s.active);
    text('editPreview', renderPreviewTitle(r, sample, draft));
    $('markError').hidden = true;
  }

  function openEdit() {
    text('editTitle', editing < 0 ? d().create : d().edit);
    text('markFolder', folderName(draft.path));
    text('markPath', description(draft.path));
    text('editCaption', mode() === 'off' ? d().disabled : d().example);
    $('markName').value = draft.name;
    $('removeMark').hidden = editing < 0;
    show('markEdit');
    editPreview();
    $('markName').focus({preventScroll: true});
    $('markName').select();
  }

  function init() {
    $('moreMarks').onclick = () => {
      const btn = $('moreMarks');
      btn.setAttribute('aria-expanded', String(btn.getAttribute('aria-expanded') !== 'true'));
      renderExamples(collect());
    };
    $('add').onclick = () => { editing = -1; draft = null; choose(); };
    $('chooseBack').onclick = () => draft ? openEdit() : show('markHome');
    $('editBack').onclick = () => show('markHome');
    $('changeFolder').onclick = choose;
    $('pickFolder').onclick = async () => {
      if (busy) return;
      lock(true);
      folderError();
      try {
        const {path} = await api('folder');
        if (path) usePath(path);
      } catch (e) {
        folderError(e.message);
        $('manual').open = true;
      } finally {
        lock(false);
        if (view === 'markEdit') $('markName').focus({preventScroll:true});
      }
    };
    $('usePath').onclick = () => usePath($('manualPath').value);
    $('manualPath').onkeydown = e => { if (e.key === 'Enter') $('usePath').click(); };
    $('scanProjects').onclick = loadFolders;
    $('findFolder').oninput = () => { visibleCount = 5; renderFolders(); };
    $('moreFolders').onclick = () => { visibleCount += 5; renderFolders(); };
    $('markName').oninput = editPreview;
    $('confirmMark').onclick = () => {
      if (!draft.name || /[\p{C}\u2028\u2029]/u.test(draft.name)) {
        text('markError', d().invalid);
        $('markError').hidden = false;
        return;
      }
      if (editing < 0) entries.push(draft);
      else entries[editing] = draft;
      show('markHome');
    };
    $('removeMark').onclick = () => { entries.splice(editing, 1); show('markHome'); };
  }
  return {init, values, fill, absolute, renderList, renderExamples, example, editingNow};
})();
