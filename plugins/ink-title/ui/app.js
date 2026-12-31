'use strict';
const $ = id => document.getElementById(id);
const all = selector => Array.from(document.querySelectorAll(selector));
const api = settingsBridge;
const text = (id, value) => { if ($(id)) $(id).textContent = value; };

const scheme = matchMedia('(prefers-color-scheme:dark)');
function syncTheme() { document.documentElement.dataset.theme = scheme.matches ? 'dark' : 'light'; }
syncTheme();
if (document.documentElement.dataset.preview) scheme.addEventListener('change', syncTheme);

text('brandVersion', 'v' + document.documentElement.dataset.version);
$('brand').innerHTML = InkCat.svg('wave', {progress: 0});
InkCat.bind($('brand'), 'wave');

// Same title units as strategies._TITLE_UNIT, including hyphenated words and icons.
const TITLE_UNIT = /[A-Za-z0-9]+(?:['’._-][A-Za-z0-9]+)*|\S[\ufe0e\ufe0f\u{1f3fb}-\u{1f3ff}]*/gu;
const SLOT_ORDER = ['icon', 'project', 'scope', 'type', 'topic', 'branch', 'date'];
const SEPS = [
  {id: '｜', label: '｜'},
  {id: ' | ', label: '|'},
  {id: ' · ', label: '·'},
  {id: ' / ', label: '/'},
  {id: ' ', label: ''},
];
const CHAT_ICON_SVG = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M20.6 11.6c0 4.5-3.9 8.1-8.7 8.1a10 10 0 0 1-4.2-.9l-4.5 1.4 1.4-4.4a7.7 7.7 0 0 1-1.4-4.2c0-4.5 3.9-8.2 8.7-8.2s8.7 3.7 8.7 8.2Z"/></svg>';
const TRASH_SVG = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 6h16m-11 0V4h6v2M6 6l1 14h10l1-14m-8 4v6m4-6v6"/></svg>';

let state = null;
let busy = false;
let page = 'strategy';
const scrollPositions = new Map();
let sampleKey = '';
let uiLangPref = 'auto';
let uiLang = navigator.language.toLowerCase().startsWith('zh') ? 'zh' : 'en';
let previewLang = uiLang;
let activeStrategy = 'scope';
let customStrategy = null;
let editingCustom = false;
let currentSep = '｜';


function dict() { return window.INK_I18N[uiLang] || window.INK_I18N.zh; }
function tr(path, vars = {}) {
  let node = dict();
  for (const part of path.split('.')) node = node?.[part];
  if (typeof node !== 'string') return path;
  return node.replace(/\{(\w+)\}/g, (_, k) => (k in vars ? vars[k] : '{' + k + '}'));
}

function statusMsg(message = '', error = false) {
  text('message', message);
  $('message').classList.toggle('error', error);
}

function lock(value) {
  busy = value;
  $('scroll').inert = value || !state;
  $('reload').setAttribute('aria-busy', String(value));
  $('enabled').disabled = !state || busy || autosave.toggling;
  $('showLocked').disabled = $('reset').disabled = !state || busy;
  $('retrySave').disabled = $('readLatest').disabled = busy || markers.editingNow();
  $('langToggle').disabled = $('reload').disabled = $('recheck').disabled = $('cliRetry').disabled = busy || markers.editingNow();
  $('sample').disabled = busy;
  organizer.controls();
  sidebarSync.render();
}

function options(el, list, selected) {
  const items = list.map(([value, label]) => new Option(label, value));
  // Keep long model names and paths out of the arrow's space in the closed control.
  if (CSS.supports('appearance:base-select')) {
    const face = document.createElement('button');
    face.type = 'button';
    face.append(document.createElement('selectedcontent'));
    items.unshift(face);
  }
  el.replaceChildren(...items);
  el.value = selected;
}

function applyI18n() {
  const d = dict();
  activity();
  document.documentElement.lang = uiLang === 'zh' ? 'zh-CN' : 'en';
  text('brandText', d.brandTitle);
  $('brand').setAttribute('aria-label', d.brandAria);
  $('enabled').setAttribute('aria-label', d.generalSec.globalLabel);
  $('waitHelpBtn').setAttribute('aria-label', d.generalSec.waitHelpLabel);
  $('master').title = d.generalSec.globalLabel + ' · ' + d.generalSec.enabledHint;
  $('reload').title = d.refreshTitle;
  $('reload').setAttribute('aria-label', d.refreshTitle);
  $('langToggle').textContent = uiLang === 'zh' ? 'EN' : '中文';
  text('previewType', d.previewCaption);
  $('showLocked').title = d.organizeSec.lockReason;
  sidebarSync.render();
  $('lockedBack').setAttribute('aria-label', d.organizeSec.closeLocks);
  $('orgCwd').setAttribute('aria-label', d.organizeSec.folderLabel);
  $('orgLimit').setAttribute('aria-label', d.organizeSec.limitLabel);
  $('orgModel').setAttribute('aria-label', d.organizeSec.modelLabel);
  setPreviewExpanded($('togglePreview').getAttribute('aria-expanded') === 'true');
  $('previewLangBtn').title = d.previewSampleLang;
  $('previewLangBtn').setAttribute('aria-label', d.previewSampleLang);
  $('previewLangBtn').textContent = previewLang === 'zh' ? '中' : 'EN';
  $('style').placeholder = d.strategySec.stylePh;
  $('sampleInput').placeholder = d.generalSec.samplePh;
  if (!$('sampleInput').value || Object.values(window.INK_I18N).some(l => l.generalSec.sampleDefault === $('sampleInput').value)) {
    $('sampleInput').value = d.generalSec.sampleDefault;
  }
  $('transferJson').placeholder = d.generalSec.importPh;
  for (const el of all('[data-i18n]')) {
    const val = tr(el.dataset.i18n);
    if (el.dataset.i18n === 'strategySec.sepSpace') continue;
    el.textContent = val;
  }
  if (state) {
    renderCliWarning();
    renderTrust();
    markers.renderList();
    renderStrategyCards();
    renderBuilder();
    renderVocabEditors();
    populateModels($('model').value, $('effort').value);
    organizer.translate();
    change();
  }
}

function showHookHelp(open) {
  $('hookState').setAttribute('aria-expanded', String(open));
  $('help').hidden = !open;
}

function renderCliWarning() {
  $('cliWarning').hidden = !state.warning;
  text('cliMessage', (uiLang === 'en' && state.warningEn) || state.warning || '');
  const issues = state.cliIssues || [];
  $('cliDetails').hidden = !issues.length;
  if (!issues.length) $('cliDetails').open = false;
  const labels = dict().cli;
  $('cliAttempts').replaceChildren(...issues.map(({source, version, code, api}) => {
    const item = document.createElement('li');
    item.textContent = [source === 'Desktop' ? labels.desktop : source, version, labels[code], api]
      .filter(Boolean).join(' · ');
    return item;
  }));
}

function renderTrust() {
  if (!state) return;
  const enabled = state.rules.enabled;
  const issue = enabled && !['managed', 'trusted', 'unknown'].includes(state.trust);
  if (!autosave.toggling) $('enabled').checked = enabled;
  $('hookState').hidden = !issue;
  $('reload').hidden = issue;
  if (issue) {
    const d = dict();
    const [label, help] = d.trust[state.trust] || d.trust.missing;
    text('trust', label);
    text('hookHelp', help);
    $('enabled').setAttribute('aria-describedby', 'trust');
  } else {
    showHookHelp(false);
    $('enabled').removeAttribute('aria-describedby');
  }
}

function collapseSlots(text) {
  let prev;
  do {
    prev = text;
    text = text.replace(/\[[\s\0]*\]|【[\s\0]*】|\([\s\0]*\)|（[\s\0]*）/g, '\0');
  } while (text !== prev);
  return text
    .replace(/^(?:\s*\0\s*[｜|·/—:-]*\s*)+|(?:\s*[｜|·/—:-]*\s*\0\s*)+$/g, '')
    .replace(/\s*[｜|·/—:-]+\s*\0(\s*[｜|·/—:-]+\s*)/g, '$1')
    .replace(/\s*\0\s*[｜|·/—:-]+\s*|\s*[｜|·/—:-]+\s*\0\s*/g, ' ')
    .replace(/\0/g, '').replace(/\s+/g, ' ').trim();
}

function normalizeTemplate(tpl) {
  const text = tpl.replace(/\{\{|\}\}|\{content_icon\}|\{status\}/g, token =>
    token === '{content_icon}' ? '{icon}' : token === '{status}' ? '\0' : token);
  return text.includes('\0') ? collapseSlots(text) : text;
}

function templateFields(tpl) {
  tpl = normalizeTemplate(tpl);
  const fields = [];
  tpl = tpl.replace(/\{\{|\}\}/g, "");
  const re = /\{([a-z_]+)\}/g;
  let m;
  while ((m = re.exec(tpl)) !== null) {
    if (SLOT_ORDER.includes(m[1]) && !fields.includes(m[1])) fields.push(m[1]);
  }
  return fields;
}

function detectPreviewLang(r, topic) {
  if (r.title_lang === 'zh' || r.title_lang === 'en') return r.title_lang;
  return /[\u4e00-\u9fff]/.test(topic) ? 'zh' : 'en';
}

function renderPreviewTitle(r, sampleRow, entry = markers.example()) {
  const rowLang = (r.title_lang === 'zh' || r.title_lang === 'en') ? r.title_lang : previewLang;
  const topic = sampleRow.topic[rowLang] || sampleRow.topic.zh;
  const dispLang = detectPreviewLang(r, topic);
  const tpItem = r.types.find(t => t.enabled && (t.label === sampleRow.type.zh || t.en === sampleRow.type.en))
    || r.types.find(t => t.enabled) || {label: sampleRow.type.zh, en: sampleRow.type.en};
  const used = templateFields(r.template);
  if (!used.includes('topic')) return dict().strategySec.missingTopic;
  const fallback = page === 'projects' || used.includes('project') ? sampleRow.project[rowLang] : '';
  const proj = r.marker_mode === 'name' ? entry.name || fallback : '';
  const map = {
    topic,
    scope: sampleRow.scope[rowLang] || sampleRow.scope.zh,
    project: proj,
    type: dispLang === 'en' ? (tpItem.en || tpItem.label) : tpItem.label,
    icon: sampleRow.icon || '',
    branch: sampleRow.branch,
    date: sampleRow.date,
  };
  const sameScope = proj && used.includes('scope') && proj === map.scope;
  if (sameScope) map.project = '';
  let iconUsed = false;
  const body = normalizeTemplate(r.template).replace(/\{\{|\}\}|\{([a-z_]+)\}/g, (s, k) => {
    if (!k) return s[0];
    if (k === 'icon') {
      if (iconUsed) return '\0';
      iconUsed = true;
    }
    return map[k] || '\0';
  });
  const title = collapseSlots(body);
  if (!proj || sameScope || used.includes('project')) return title;
  const prefix = proj + (dispLang === 'en' ? ' | ' : '｜');
  return title.startsWith(prefix) ? title : prefix + title;
}

function setPreviewExpanded(expanded) {
  const btn = $('togglePreview');
  btn.setAttribute('aria-expanded', String(expanded));
  btn.title = expanded ? dict().previewCollapse : dict().previewExpand;
  btn.setAttribute('aria-label', dict().previewCaption + ' · ' + btn.title);
}

function renderSidebarPreview(r) {
  markers.renderExamples(r);
  if (page !== 'strategy') return;
  $('previewLangBtn').hidden = r.title_lang !== 'auto';
  const list = $('sidebarList');
  const missingTopic = !templateFields(r.template).includes('topic');
  for (const id of ['length','togglePreview']) $(id).hidden = missingTopic;
  if (missingTopic) {
    $('previewLangBtn').hidden = true;
    const hint = document.createElement('small');
    hint.className = 'error';
    hint.textContent = dict().strategySec.missingTopic;
    list.replaceChildren(hint);
    return;
  }
  const samples = state.sampleThreads || [];
  let activeLen = 0;
  list.replaceChildren(...samples.map(item => {
    const title = renderPreviewTitle(r, item);
    const row = document.createElement('div');
    row.className = 'sb-item' + (item.active ? ' is-active' : '');
    row.innerHTML = CHAT_ICON_SVG;
    const span = document.createElement('span');
    span.className = 'sb-text';
    span.textContent = title;
    row.title = title;
    row.append(span);
    if (item.active) activeLen = title.match(TITLE_UNIT)?.length || 0;
    return row;
  }));
  const over = activeLen > r.max_length;
  text('length', `${activeLen}/${r.max_length}${over ? dict().overLimit : ''}`);
  $('length').classList.toggle('error', over);
}

function detectStrategyFromTemplate(tpl) {
  for (const [sid, s] of Object.entries(state.strategies || {})) {
    if (tpl === s.zh.template || tpl === s.en.template) return sid;
  }
  return 'custom';
}

function formatTemplateBadge(tpl) {
  const d = dict();
  return normalizeTemplate(tpl).replace(/\{([a-z_]+)\}/g, (_, k) => d.slots[k] || k);
}

function renderStrategyCards() {
  if (!state?.strategies) return;
  const grid = $('presetGrid');
  const cards = [];
  const lang = document.querySelector('input[name=title_lang]:checked')?.value;
  const tplLang = lang === 'zh' || lang === 'en' ? lang : uiLang;
  for (const [sid, meta] of Object.entries(state.strategies)) {
    const info = meta[uiLang] || meta.zh;
    const previewTpl = meta[tplLang].template === '{icon} {topic}'
      ? (uiLang === 'zh' ? '🎬 视频脚本' : '🎬 Video script')
      : formatTemplateBadge(meta[tplLang].template);
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'strat-card';
    btn.dataset.strategy = sid;
    btn.setAttribute('aria-pressed', String(activeStrategy === sid));
    btn.innerHTML = '<strong></strong><code></code>';
    btn.children[0].textContent = info.name;
    btn.children[1].textContent = previewTpl;
    btn.onclick = () => selectStrategy(sid);
    cards.push(btn);
  }
  const active = activeStrategy === 'custom';
  const custom = active ? $('template').value : customStrategy?.template;
  const labels = dict().strategySec;
  $('customRow').hidden = !active && !customStrategy;
  $('deletePrompt').hidden = true;
  $('customRow').querySelector('[data-strategy]').setAttribute('aria-pressed', String(active));
  text('customFormat', formatTemplateBadge(custom || '') || labels.missingTopic);
  $('customFormat').title = custom || '';
  for (const id of ['editStrategy', 'deleteStrategy']) {
    $(id).title = labels[id];
    $(id).setAttribute('aria-label', labels[id]);
  }
  const focused = grid.contains(document.activeElement) && document.activeElement.dataset.strategy;
  grid.replaceChildren(...cards);
  if (focused) cards.find(btn => btn.dataset.strategy === focused)?.focus({preventScroll: true});
}

// Keep a separate slot for the last valid custom format, including its update timing.
// Incomplete input is still visible in the editor but cannot replace the saved format.
function rememberCustom() {
  if (activeStrategy !== 'custom') return;
  const template = $('template').value;
  const fields = normalizeTemplate(template).replace(/\{\{|\}\}|\{([a-z_]+)\}/g, (part, field) =>
    !field || SLOT_ORDER.includes(field) ? '' : part);
  if (templateFields(template).includes('topic') && !/[{}]/.test(fields)) {
    customStrategy = {template, update_mode: $('update_mode').value};
  }
}

function selectStrategy(sid) {
  const tl = document.querySelector('input[name=title_lang]:checked')?.value || 'auto';
  const langKey = tl === 'auto' ? uiLang : tl;
  if (sid === 'custom') {
    if (!customStrategy || activeStrategy === 'custom') return;
    $('template').value = customStrategy.template;
    $('update_mode').value = customStrategy.update_mode;
  } else {
    const meta = state.strategies[sid];
    if (!meta) return;
    $('template').value = meta[langKey].template;
    if (meta.recommended_update_mode) $('update_mode').value = meta.recommended_update_mode;
  }
  for (const group of all('#vocabBox details')) group.open = false;
  activeStrategy = sid;
  editingCustom = false;
  currentSep = langKey === 'en' ? ' | ' : '｜';
  $('custom').hidden = true;
  renderStrategyCards();
  renderBuilder();
  renderVocabEditors();
  change();
}

$('customRow').querySelector('[data-strategy]').onclick = () => selectStrategy('custom');
$('editStrategy').onclick = () => {
  selectStrategy('custom');
  editingCustom = true;
  $('deletePrompt').hidden = true;
  $('custom').hidden = false;
  $('template').focus();
  $('template').scrollIntoView({block:'nearest'});
};
$('deleteStrategy').innerHTML = TRASH_SVG;
$('deleteStrategy').onclick = () => {
  const labels = dict().strategySec;
  text('deleteQuestion', activeStrategy === 'custom' ? labels.deleteActive : labels.deleteInactive);
  $('deletePrompt').hidden = false;
  $('keepStrategy').focus();
};
$('keepStrategy').onclick = () => {
  $('deletePrompt').hidden = true;
  $('deleteStrategy').focus();
};
$('deletePrompt').onkeydown = e => {
  if (e.key === 'Escape') $('keepStrategy').click();
};
$('confirmDeleteStrategy').onclick = () => {
  customStrategy = null;
  if (activeStrategy === 'custom') selectStrategy('scope');
  else { renderStrategyCards(); change(); }
  $('presetGrid').querySelector('[aria-pressed=true]')?.focus({preventScroll:true});
};

function inferSeparator(tpl) {
  for (const s of SEPS) {
    if (s.id !== ' ' && tpl.includes(s.id)) return s.id;
  }
  return currentSep;
}

function fixedSeparator(previous) {
  if (['icon', 'type'].includes(previous)) return ' ';
  return null;
}

function buildTemplateFromBlocks(orderedSlots, sep) {
  const parts = [];
  for (let i = 0; i < orderedSlots.length; i++) {
    const slot = orderedSlots[i];
    const token = slot === 'type' ? '[{type}]' : `{${slot}}`;
    if (i === 0) {
      parts.push(token);
      continue;
    }
    const prev = orderedSlots[i - 1];
    parts.push((fixedSeparator(prev) ?? sep) + token);
  }
  return parts.join('');
}

function renderBuilder() {
  const d = dict();
  const tpl = $('template').value;
  const active = templateFields(tpl);
  currentSep = inferSeparator(tpl);

  $('slotToggles').replaceChildren(...SLOT_ORDER.filter(slot => slot !== 'project').map(slot => {
    const on = active.includes(slot);
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'chip-btn';
    btn.dataset.slot = slot;
    btn.setAttribute('aria-pressed', String(on));
    btn.disabled = slot === 'topic' && on;
    btn.textContent = d.slots[slot];
    if (slot === 'icon') btn.title = state.strategies.status[uiLang].desc;
    btn.onclick = () => {
      const cur = templateFields($('template').value);
      const next = cur.includes(slot) ? cur.filter(s => s !== slot)
        : slot === 'icon' ? [slot, ...cur] : [...cur, slot];
      $('template').value = buildTemplateFromBlocks(next, currentSep);
      onTemplateEdited();
    };
    return btn;
  }));

  $('blockOrder').replaceChildren(...active.map((slot, idx) => {
    const pill = document.createElement('span');
    pill.className = 'block-pill';
    const lbl = document.createElement('span');
    lbl.textContent = d.slots[slot];
    const left = document.createElement('button');
    left.type = 'button';
    left.textContent = '←';
    left.disabled = idx === 0;
    left.setAttribute('aria-label', 'Move left');
    left.onclick = () => {
      const next = [...active];
      [next[idx - 1], next[idx]] = [next[idx], next[idx - 1]];
      $('template').value = buildTemplateFromBlocks(next, currentSep);
      onTemplateEdited();
    };
    const right = document.createElement('button');
    right.type = 'button';
    right.textContent = '→';
    right.disabled = idx === active.length - 1;
    right.setAttribute('aria-label', 'Move right');
    right.onclick = () => {
      const next = [...active];
      [next[idx], next[idx + 1]] = [next[idx + 1], next[idx]];
      $('template').value = buildTemplateFromBlocks(next, currentSep);
      onTemplateEdited();
    };
    pill.append(lbl, left, right);
    return pill;
  }));

  $('sepRow').hidden = !active.some((slot, index) => index > 0 && fixedSeparator(active[index - 1]) === null);
  $('sepChoices').replaceChildren(...SEPS.map(s => {
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'chip-btn';
    btn.setAttribute('aria-pressed', String(currentSep === s.id));
    btn.textContent = s.label || d.strategySec.sepSpace;
    btn.onclick = () => {
      currentSep = s.id;
      $('template').value = buildTemplateFromBlocks(templateFields($('template').value), currentSep);
      onTemplateEdited();
    };
    return btn;
  }));

  $('insertChips').replaceChildren(...SLOT_ORDER.filter(slot => slot !== 'project').map(slot => {
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.textContent = `{${slot}}`;
    btn.onclick = () => {
      const el = $('template');
      const pos = el.selectionStart ?? el.value.length;
      el.value = el.value.slice(0, pos) + `{${slot}}` + el.value.slice(pos);
      el.focus();
      onTemplateEdited();
    };
    return btn;
  }));
}

function makeVocabRow(container, item = {label: '', en: '', enabled: true}) {
  const d = dict();
  const row = document.createElement('div');
  row.className = 'vocab-row';

  if (item.icon) row.dataset.legacyIcon = item.icon;
  const zhIn = document.createElement('input');
  zhIn.value = item.label || '';
  zhIn.placeholder = d.strategySec.vocabZhPh;

  const enIn = document.createElement('input');
  enIn.value = item.en || '';
  enIn.placeholder = d.strategySec.vocabEnPh;

  const chk = document.createElement('input');
  chk.type = 'checkbox';
  chk.checked = item.enabled !== false;

  const del = document.createElement('button');
  del.type = 'button';
  del.className = 'vocab-del';
  del.innerHTML = TRASH_SVG;
  del.onclick = () => { row.remove(); change(); };

  for (const input of [zhIn, enIn]) input.setAttribute('aria-label', input.placeholder);
  chk.setAttribute('aria-label', d.strategySec.vocabEnable);
  del.setAttribute('aria-label', d.strategySec.vocabDelete);
  row.append(zhIn, enIn, chk, del);
  container.append(row);
  return row;
}

function readVocabRows(container, validate) {
  const items = [];
  for (const row of container.children) {
    const [zh, en, enabled] = row.querySelectorAll('input');
    const label = zh.value.trim();
    if (validate && (!label || items.some(i => i.label.toLowerCase() === label.toLowerCase()))) {
      throw Error(dict().footer.invalidLabels);
    }
    const item = {label, en: en.value.trim() || label, enabled: enabled.checked};
    if (row.dataset.legacyIcon) item.icon = row.dataset.legacyIcon;
    items.push(item);
  }
  return items;
}

for (const panel of all('#vocabBox details')) {
  panel.ontoggle = () => {
    if (!panel.open || panel.hidden || page !== 'strategy') return;
    const scroll = $('scroll');
    const frame = scroll.getBoundingClientRect();
    const rect = panel.getBoundingClientRect();
    const top = getComputedStyle($('preview')).position === 'sticky'
      ? $('preview').getBoundingClientRect().bottom : frame.top;
    scroll.scrollTop += Math.max(0, Math.min(rect.bottom - frame.bottom + 8, rect.top - top - 6));
  };
}

function renderVocabEditors() {
  const slots = templateFields($('template').value);
  const d = dict().strategySec;
  const type = slots.includes('type');
  function group(key, visible, title) {
    const panel = $(key + 'VocabWrap');
    panel.hidden = !visible;
    if (!visible) panel.open = false;
    text(key + 'EditLabel', title);
    let columns = panel.querySelector('.vocab-columns');
    if (!columns) {
      columns = document.createElement('div');
      columns.className = 'vocab-columns';
      $(key + 'Rows').before(columns);
    }
    const labels = [d.vocabZhPh, d.vocabEnPh, d.vocabEnabled];
    columns.replaceChildren(...labels.map(label => {
      const span = document.createElement('span');
      span.textContent = label;
      return span;
    }));
  }
  group('type', type, d.editType);
  $('vocabBox').hidden = !type;
}

let legacyContentIcons = [];
function fillVocabLists(r) {
  for (const group of all('#vocabBox details')) group.open = false;
  legacyContentIcons = Array.isArray(r.content_icons) ? r.content_icons : [];
  $('typeRows').replaceChildren();
  (r.types || []).forEach(item => makeVocabRow($('typeRows'), item));
  renderVocabEditors();
}

function namingMode() {
  return document.querySelector('input[name=naming_mode]:checked').value;
}

function showNamingMode() {
  const follow = namingMode() === 'follow';
  $('parallelSettings').hidden = $('waitRow').hidden = follow;
  if (follow) {
    $('waitHelp').hidden = true;
    $('waitHelpBtn').setAttribute('aria-expanded', 'false');
    clearSample();
  }
}

function effectiveModelId() {
  const val = $('model').value;
  return val === 'auto' ? (state?.providerInfo?.autoResolvedModel || '') : val;
}

function namingEffort(model) {
  if (model === 'auto') return state.providerInfo?.autoResolvedEffort ?? '';
  const m = state.models.find(x => x.id === model);
  if (!m || m.custom) return '';
  return m.namingEffort ?? (m.efforts.includes('low') ? 'low' : '');
}

function effort(selected = '') {
  const d = dict();
  const effId = effectiveModelId();
  const m = state.models.find(m => m.id === effId);
  const separate = !!effId;
  const isCustom = !!(separate && (!m || m.custom));
  const opts = [['', isCustom ? d.generalSec.effortProvider : d.generalSec.effortDefault]];
  if (m && !m.custom) opts.push(...m.efforts.map(e => [e, d.efforts[e] || e]));
  else if (isCustom) opts.push(...['low', 'medium', 'high'].map(e => [e, d.efforts[e] || e]));
  if (selected && !opts.some(o => o[0] === selected)) opts.push([selected, d.efforts[selected] || selected]);
  options($('effort'), opts, selected);
  $('effort').disabled = !separate;
  $('effortRow').hidden = !separate;
  $('tryline').hidden = !separate;
}

function collect(validate = false) {
  const types = readVocabRows($('typeRows'), validate);
  if (validate && !types.some(t => t.enabled)) {
    throw Error(uiLang === 'zh' ? '请至少保留并启用一个类型选项' : 'Enable at least one task type');
  }
  const tpl = $('template').value;
  if (validate && !templateFields(tpl).includes('topic')) throw Error(dict().strategySec.missingTopic);
  return {
    enabled: state.rules.enabled,
    naming_mode: namingMode(),
    wait_for_title: $('wait_for_title').checked,
    ui_lang: uiLangPref,
    title_lang: document.querySelector('input[name=title_lang]:checked')?.value || 'auto',
    strategy: activeStrategy,
    custom_strategy: customStrategy,
    template: tpl,
    max_length: +$('max_length').value,
    update_mode: $('update_mode').value,
    model: $('model').value,
    effort: $('effort').value,
    content_icons: legacyContentIcons,
    types,
    ...markers.values(),
    replace_projects: true,
    style: $('style').value,
  };
}

// The global switch uses its own sparse write, but both kinds of write share one revision.
function draftKey({enabled, ...draft}) { return JSON.stringify(draft); }

function change(delay = 500) {
  if (!state) return;
  rememberCustom();
  const r = collect();
  text('maxOut', r.max_length);
  renderSidebarPreview(r);
  const serialized = draftKey(r);
  if (sampleKey && sampleKey !== serialized) clearSample();
  autosave.observe(serialized, delay);
}

function populateModels(model, strength) {
  const d = dict();
  const pi = state.providerInfo || {};
  const autoLabel = pi.autoResolvedName ? tr('generalSec.autoFast', {name: pi.autoResolvedName})
    : (pi.isThirdParty ? d.generalSec.autoThirdParty : d.generalSec.autoGeneric);
  const models = [
    ['auto', autoLabel],
    ...state.models.map(m => [m.id, m.custom ? `${m.name} · ${m.provider || 'custom'}` : m.name]),
  ];
  if (model && !models.some(o => o[0] === model)) models.push([model, model]);
  options($('model'), models, model ?? 'auto');
  effort(strength);
}

function fill(r, reset = false) {
  $('style').value = r.style || '';
  $('template').value = normalizeTemplate(r.template);
  $('max_length').value = r.max_length;
  $('update_mode').value = r.update_mode;
  for (const input of all('input[name=naming_mode]')) input.checked = input.value === r.naming_mode;
  showNamingMode();
  $('wait_for_title').checked = r.wait_for_title !== false;
  for (const input of all('input[name=title_lang]')) input.checked = input.value === (r.title_lang || 'auto');

  populateModels(r.model, r.effort);

  // Match the visible selection to the actual template, including imported drafts.
  editingCustom = false;
  customStrategy = r.custom_strategy ?? (reset ? customStrategy : null);
  if (customStrategy) customStrategy = {...customStrategy, template: normalizeTemplate(customStrategy.template)};
  activeStrategy = r.strategy === 'custom' ? 'custom' : detectStrategyFromTemplate($('template').value);
  rememberCustom();
  $('custom').hidden = true;
  fillVocabLists(r);
  markers.fill(r);
  renderStrategyCards();
  renderBuilder();
  if (!reset) autosave.initialize(draftKey(collect()));
  change();
}

function populateOrganizeModels() {
  const models = state.models || [];
  const opts = models.map(m => [m.id, m.custom ? `${m.name} · ${m.provider || 'custom'}` : m.name]);
  const sel = $('orgModel');
  const prev = sel.value;
  const fallback = effectiveModelId() || state.providerInfo?.autoResolvedModel || (models[0]?.id || '');
  const chosen = [prev, fallback].find(value => opts.some(([id]) => id === value));
  options(sel, opts.length ? opts : [['', dict().generalSec.noModel]], chosen || opts[0]?.[0] || '');
  sel.disabled = !opts.length;
}

// A click can only submit the exact revisions returned by the last check.
const sidebarSync = (() => {
  const sync = $('syncSidebar'), retry = $('retryWrites'), prompt = $('syncPrompt');
  let snapshot, running = false, checking = false, note = '', error = false;
  const label = (key, n) => tr('sync.' + key, {n});
  function render() {
    const d = dict().sync, count = snapshot?.stale.length, failed = snapshot?.retry.length;
    const unavailable = snapshot && !snapshot.available;
    sync.disabled = busy || checking || running || !count || unavailable;
    sync.title = unavailable ? d.unavailableHelp : d.help;
    text('syncLabel', running ? d.busy : unavailable ? d.unavailable : label('label', count ?? '…'));
    retry.hidden = !failed;
    retry.disabled = busy || checking || running;
    text('retryWrites', label('retry', failed || 0));
    const message = [note, !running && count && d.hint, !running && failed && d.failed].filter(Boolean).join(' ');
    text('syncNote', message);
    $('syncNote').classList.toggle('error', error);
    $('syncFeedback').hidden = !message && prompt.hidden;
  }
  async function check() {
    if (running || checking || !state) return;
    checking = true;
    render();
    try {
      snapshot = await api('sidebar');
    } catch {
      snapshot = {available:false, stale:[], retry:[]};
    } finally {
      checking = false;
      render();
    }
  }
  async function start(kind) {
    const items = snapshot?.[kind].slice(0, 20);
    if (busy || checking || running || !items?.length) return;
    running = true;
    error = false;
    note = '';
    render();
    try {
      if (kind === 'retry') {
        const result = await api('retryWrites', {items});
        note = label('retried', result.saved);
        return;
      }
      let result = await api('startSync', {items});
      if (!result.done) {
        const requestId = result.requestId;
        const message = tr('sync.request', {id:requestId});
        const sent = await api.sendSync(message).catch(() => false);
        note = sent ? dict().sync.waiting : dict().sync.fallback;
        prompt.hidden = sent;
        prompt.value = sent ? '' : message;
        render();
        const until = Date.now() + 300000;
        while (!result.done && Date.now() < until) {
          await new Promise(resolve => setTimeout(resolve, 1500));
          result = await api('syncStatus', {requestId});
        }
      }
      note = result.done ? [label('result', result.confirmed),
        result.skipped && label('skipped', result.skipped),
        result.unconfirmed && label('unknown', result.unconfirmed)].filter(Boolean).join(' · ') : dict().sync.timeout;
      error = !result.done || !!result.unconfirmed;
    } catch (e) {
      note = e.message;
      error = true;
    } finally {
      prompt.hidden = true;
      prompt.value = '';
      running = false;
      await check();
    }
  }
  sync.onclick = () => start('stale');
  retry.onclick = () => start('retry');
  prompt.onclick = () => prompt.select();
  document.addEventListener('visibilitychange', () => { if (!document.hidden) check(); });
  return {render, check};
})();

// A selection is local to its directory. Review only contains the requested rows.
const organizer = (() => {
  let folders = null, threads = [], review = null, feedback = '', loading = '';
  let lockedRows = null, lockMessage = '', lockError = '';
  const d = () => dict().organizeSec;
  const label = (key, vars) => tr('organizeSec.' + key, vars);
  const rows = () => review || threads;
  const selectable = item => item.lockState !== 'locked' && (!review || (item.draft != null && !item.applied));
  const selected = () => rows().filter(item => selectable(item) && item.checked);
  const changes = () => selected().filter(t => t.draft?.trim() && t.draft.trim() !== t.name)
    .map(t => ({id:t.id, expected:t.name, revision:t.revision, title:t.draft.trim()}));

  function sources() {
    const cwd = $('orgCwd');
    const list = [['?', d().choose], ['', d().allCwd], ...(folders || []).map(p => [p.path, p.dirName + ' · ' + p.path])];
    options(cwd, list, cwd.options.length && list.some(([path]) => path === cwd.value) ? cwd.value : '?');
    cwd.options[0].disabled = true;
    options($('orgLimit'), [['5', label('recent', {n:5})], ['10', label('recent', {n:10})], ['0', d().unlimited]], $('orgLimit').value || '10');
  }

  function controls() {
    const count = selected().length;
    const total = rows().filter(selectable).length;
    const check = $('orgSelectAll');
    check.checked = count > 0 && count === total;
    check.indeterminate = count > 0 && count < total;
    check.disabled = !total || busy;
    text('orgCount', label('selected', {n:count, total:rows().length}));
    text('orgSuggest', d().suggestBtn);
    $('orgSuggest').disabled = busy || !count || !$('orgModel').value;
    const edits = review ? changes().length : 0;
    text('orgApply', label('applyBtn', {n:edits}));
    $('orgApply').disabled = busy || !edits;
    $('orgActions').hidden = page !== 'organize' || !rows().length;
    $('orgGenerate').hidden = !!review;
    $('orgConfirm').hidden = !review;
    $('orgRefresh').disabled = busy;
    $('orgCwd').disabled = $('orgLimit').disabled = busy || !folders;
  }

  const lockDialog = $('lockedView');
  const canResume = () => $('enabled').checked && $('update_mode').value !== 'first';

  function renderLocked() {
    const action = canResume() ? d().unlock : d().unprotect;
    text('lockedTitle', d().lockList + (lockedRows.length ? ' · ' + lockedRows.length : ''));
    text('lockedHelp', !$('enabled').checked ? d().lockOff :
      $('update_mode').value === 'first' ? d().lockFirst : d().lockHelp);
    text('lockedStatus', lockError || d()[lockMessage] || (!lockedRows.length ? d().noLocks : ''));
    $('lockedStatus').classList.toggle('error', !!lockError);
    $('lockedList').replaceChildren(...lockedRows.map(item => {
      const line = document.createElement('div');
      line.className = 'line';
      line.innerHTML = '<div class="mark-meta"><span></span><small></small></div><button type="button" class="mini-btn"></button>';
      const name = item.name || d().untitled;
      line.querySelector('span').textContent = name;
      const path = line.querySelector('small');
      path.title = path.textContent = item.cwd;
      const button = line.querySelector('button');
      button.textContent = action;
      button.setAttribute('aria-label', action + ' · ' + name);
      button.onclick = () => updateLocked(item);
      return line;
    }));
  }

  async function updateLocked(item = null) {
    if (busy) return;
    lockError = '';
    lockMessage = item ? '' : 'loadingLocks';
    if (!item) {
      lockedRows = [];
      renderLocked();
      if (!lockDialog.open) lockDialog.showModal();
    }
    lock(true);
    $('lockedRefresh').disabled = true;
    $('lockedList').inert = true;
    let changed = false;
    try {
      if (item) {
        const result = await api('unlock', {id:item.id, expected:item.name, revision:item.revision});
        lockedRows = lockedRows.filter(t => t.id !== result.id);
        for (const t of threads.concat(review || [])) {
          if (t.id !== result.id) continue;
          Object.assign(t, result, {lockState:'managed', checked:false, applied:false});
          changed = true;
        }
        lockMessage = canResume() ? 'unlocked' : 'unprotected';
      } else {
        lockedRows = (await api('locked')).threads;
        const locked = new Map(lockedRows.map(t => [t.id, t]));
        // A manual rename invalidates a pending suggestion, even after protection is removed.
        for (const t of threads.concat(review || [])) {
          if (!locked.has(t.id)) continue;
          Object.assign(t, locked.get(t.id), {lockState:'locked', checked:false, applied:false, draft:null, error:''});
          changed = true;
        }
        lockMessage = '';
      }
    } catch (e) {
      lockError = e.message;
    } finally {
      lock(false);
      $('lockedRefresh').disabled = $('lockedList').inert = false;
      if (lockDialog.open) renderLocked();
      else { lockedRows = null; $('showLocked').focus({preventScroll:true}); }
      if (changed) render();
    }
  }

  $('showLocked').onclick = $('lockedRefresh').onclick = () => updateLocked();
  $('lockedBack').onclick = () => lockDialog.close();
  lockDialog.onclose = () => {
    lockedRows = null;
    $('lockedList').replaceChildren();
  };

  const relativeTime = {
    zh: new Intl.RelativeTimeFormat('zh-CN', {style:'short'}),
    en: new Intl.RelativeTimeFormat('en', {style:'short'}),
  };
  function activity(stamp) {
    const date = new Date(stamp * 1000);
    const age = Math.max(0, (Date.now() - date.getTime()) / 1000);
    const time = document.createElement('time');
    time.dateTime = date.toISOString();
    time.title = d().activity + ' · ' + date.toLocaleString(document.documentElement.lang);
    const unit = [[31536000,'year'], [2592000,'month'], [604800,'week'],
      [86400,'day'], [3600,'hour'], [60,'minute']].find(([seconds]) => age >= seconds);
    time.textContent = unit ? relativeTime[uiLang].format(-Math.floor(age / unit[0]), unit[1]) : d().justNow;
    return time;
  }

  function row(item) {
    const card = document.createElement('div');
    card.className = 'org-card';
    card.innerHTML = '<label class="org-head"><input type="checkbox"><span class="org-cur"></span></label>';
    const check = card.querySelector('input');
    check.disabled = !selectable(item);
    check.checked = item.checked;
    check.onchange = () => {
      item.checked = check.checked;
      if (!review) feedback = '';
      renderNotice();
      controls();
    };
    const title = item.name || d().untitled;
    card.querySelector('.org-cur').textContent = title;
    if (item.updatedAt) card.querySelector('.org-head').append(activity(item.updatedAt));
    function note(message, type = '') {
      const el = document.createElement('small');
      el.className = type;
      el.textContent = message;
      card.append(el);
      return el;
    }
    if (item.lockState === 'locked') note(d().locked);
    else if (item.applied) {
      const previous = (review || $('orgShowOriginal').checked) && item.previousName;
      note(previous ? d().appliedOk + ' · ' + d().original + ' ' + previous : d().appliedOk, 'org-ok');
    }
    else if (review && item.draft != null) {
      const edit = document.createElement('input');
      edit.className = 'org-edit';
      edit.setAttribute('aria-label', d().edit + ' · ' + title);
      edit.value = item.draft;
      card.append(edit);
      const same = note(d().unchanged);
      same.hidden = item.draft.trim() !== item.name;
      edit.oninput = () => {
        item.draft = edit.value;
        same.hidden = item.draft.trim() !== item.name;
        controls();
      };
    } else if (!review) {
      if ($('orgShowOriginal').checked && item.previousName) {
        note(d().original + ' ' + item.previousName, 'org-original');
      } else {
        const detail = [!$('orgCwd').value && item.dirName, !item.name && item.request].filter(Boolean);
        if (detail.length) note(detail.join(' · '), 'org-snip');
      }
    }
    if (item.error) note(item.error, 'error');
    return card;
  }

  function render() {
    $('orgSource').hidden = !!review;
    $('orgReview').hidden = !review;
    $('orgResults').hidden = !rows().length;
    $('orgCompare').hidden = !!review || !threads.some(t => t.previousName);
    $('orgList').replaceChildren(...rows().map(row));
    let hint = '';
    if ($('orgCwd').value === '?') hint = d().hint;
    else if (!threads.length) hint = d().noThreads;
    else if (!$('orgModel').value) hint = d().needModel;
    else if ($('orgCwd').value) hint = d().folderScope;
    text('orgHint', loading || (feedback && !threads.length ? '' : hint));
    renderNotice();
    controls();
  }

  function renderNotice() {
    const applied = threads.filter(item => item.applied).length;
    const failed = review?.filter(item => item.error).length || 0;
    const notice = [applied && label('applyDone', {n:applied}), applied && d().sidebar,
      failed && label('failed', {n:failed}), feedback].filter(Boolean).join(' ');
    text('orgNotice', notice);
    $('orgNotice').hidden = !notice;
    $('orgNotice').classList.toggle('error', !!(feedback || failed));
  }

  async function refresh(reloadFolders = false) {
    if (busy || review) return;
    threads = [];
    feedback = '';
    loading = reloadFolders ? d().folders : d().scanning;
    lock(true);
    render();
    try {
      if (reloadFolders) {
        folders = (await api('projects', {organizer:true})).projects || [];
        sources();
      }
      const cwd = $('orgCwd').value;
      if (cwd !== '?') {
        text('orgHint', d().scanning);
        const result = await api('scan', {cwd, limit:+$('orgLimit').value});
        threads = result.threads.map(t => ({...t, checked:false}));
      }
    } catch (e) {
      feedback = e.message;
    } finally {
      loading = '';
      lock(false);
      render();
    }
  }

  // Keep the status in the viewport even when the list is scrolled to the end.
  async function run(action, count, work) {
    const applying = action === 'applying';
    const modal = $('orgProgress');
    const start = performance.now();
    const tick = () => text('orgElapsed', label('seconds', {n:Math.floor((performance.now() - start) / 1000)}));
    text('orgActivity', label(action, {n:count}));
    text('orgWait', applying ? d().verifying : '');
    tick();
    const timer = setInterval(tick, 1000);
    feedback = '';
    renderNotice();
    lock(true);
    try {
      modal.showModal();
      await work();
    } catch (e) {
      const message = e.name === 'TimeoutError' ? d().timeout : e.message;
      feedback = applying ? d().unknown + ' ' + message : message;
    } finally {
      clearInterval(timer);
      modal.close();
      lock(false);
      render();
      $('scroll').scrollTop = 0;
    }
  }

  // Keep the model context and each write request bounded, even with no list limit.
  async function inBatches(items, work) {
    const size = 20;
    for (let start = 0; start < items.length; start += size) {
      if (items.length > size) {
        text('orgWait', label('batch', {n:1 + start / size, total:Math.ceil(items.length / size)}));
      }
      await work(items.slice(start, start + size));
    }
  }

  $('orgProgress').oncancel = e => e.preventDefault();
  $('orgRefresh').onclick = () => refresh(true);
  $('orgShowOriginal').onchange = render;
  $('orgCwd').onchange = $('orgLimit').onchange = () => refresh();
  $('orgModel').onchange = controls;
  $('orgSelectAll').onchange = () => {
    if (!review) feedback = '';
    for (const item of rows()) item.checked = selectable(item) && $('orgSelectAll').checked;
    render();
  };
  $('orgSuggest').onclick = () => {
    const model = $('orgModel').value;
    const items = selected();
    if (busy || review || !model || !items.length) return;
    return run('suggesting', items.length, async () => {
      const rules = collect(true);
      const byId = new Map();
      try {
        await inBatches(items, async group => {
          const result = await api('suggest', {rules, items:group, model, effort:''});
          for (const suggestion of result.suggestions) byId.set(suggestion.id, suggestion);
        });
      } catch (e) {
        if (!byId.size) throw e;
        feedback = e.name === 'TimeoutError' ? d().timeout : e.message;
      }
      for (const item of threads) item.applied = false;
      review = items.map(t => {
        const s = byId.get(t.id);
        const draft = s?.suggested?.trim();
        return draft ? {...t, draft, checked:draft !== t.name} :
          {...t, checked:false, error:s?.error || d().missing};
      });
    });
  };
  $('orgBack').onclick = () => {
    for (const item of review) {
      const original = threads.find(t => t.id === item.id);
      original.checked = item.checked || !!item.error;
    }
    review = null;
    feedback = '';
    render();
    $('scroll').scrollTop = 0;
  };
  $('orgApply').onclick = () => {
    if (busy || !review) return;
    const batch = changes();
    if (!batch.length) return;
    return run('applying', batch.length, async () => {
      const originals = new Map(threads.map(item => [item.id, item]));
      const reviewed = new Map(review.map(item => [item.id, item]));
      await inBatches(batch, async group => {
        const result = await api('apply', {changes:group});
        const byId = new Map(result.results.map(r => [r.id, r]));
        for (const change of group) {
          const item = reviewed.get(change.id);
          const r = byId.get(change.id);
          if (!r?.ok) {
            item.error = r?.error || d().unknown;
            continue;
          }
          const original = originals.get(change.id);
          Object.assign(original, {previousName:change.expected || d().untitled,
            name:r.title, revision:r.revision ?? original.revision,
            checked:false, applied:!r.skipped, lockState:'managed'});
          Object.assign(item, original, {draft:null, error:''});
        }
      });
      sidebarSync.check();
      // An unchanged suggestion has no edit to apply. Return to the original directory
      // and preserve its order, including chats that weren't selected for generation.
      if (review.every(t => !t.error && (t.applied || t.draft == null || t.draft.trim() === t.name))) {
        for (const t of threads) t.checked = false;
        $('orgShowOriginal').checked = true;
        review = null;
      }
    });
  };

  return {
    controls,
    refreshLockHelp() { if (lockedRows !== null) renderLocked(); },
    translate() { sources(); render(); },
    enter() {
      controls();
      if (page === 'organize' && !folders) refresh(true);
    },
  };
})();

async function load(discard = false) {
  lock(true);
  try {
    // Never replace the visible draft with an older read during a write.
    if (discard) await autosave.settled();
    else if (!await autosave.flush()) return;
    const result = await api('load');
    $('masterError').hidden = true;
    state = result;
    uiLangPref = result.rules.ui_lang || 'auto';
    uiLang = uiLangPref === 'auto' ? (navigator.language.startsWith('zh') ? 'zh' : 'en') : uiLangPref;
    previewLang = uiLang;
    fill(state.rules);
    populateOrganizeModels();
    applyI18n();
    statusMsg();
    sidebarSync.check();
  } catch (e) {
    statusMsg(e.message, true);
    if (!state) {
      text('masterError', dict().loadFail + ' · ' + dict().loadFailHelp);
      $('masterError').hidden = false;
    }
  } finally {
    lock(false);
  }
}

function clearSample() {
  sampleKey = '';
  $('sampleBanner').hidden = true;
  text('sampleResult', '');
}

function showSample(label, value = '', error = false) {
  const banner = $('sampleBanner');
  text('sampleBadge', label);
  text('sampleResult', value);
  banner.classList.toggle('error', error);
  banner.hidden = false;
  // Reveal only as much as needed, without scrolling the surrounding Codex chat.
  const panel = $('scroll');
  const bottom = banner.getBoundingClientRect().bottom - panel.getBoundingClientRect().bottom + 12;
  const room = $('sample').getBoundingClientRect().top - panel.getBoundingClientRect().top - 8;
  panel.scrollTop += Math.max(0, Math.min(bottom, room));
}

async function testTitle() {
  if (busy || namingMode() !== 'parallel') return;
  lock(true);
  try {
    sampleKey = draftKey(collect());
    showSample(dict().footer.testing);
    const result = await api('sample', {rules: collect(true), sampleText: $('sampleInput').value.trim()});
    showSample(dict().generalSec.sampleResult, result.title);
  } catch (e) {
    showSample(dict().generalSec.sampleError, e.message, true);
  } finally {
    lock(false);
  }
}

// Serialize mutations across the switch and the form. Only acknowledge the
// snapshot sent to disk: a response must never rebuild an editor under the cursor.
const autosave = (() => {
  let baseline = '', current = '', writing = false, toggling = false;
  let timer, feedback, composing = false;
  let tail = Promise.resolve();
  function enqueue(action) {
    const next = tail.then(action);
    tail = next.catch(() => {});
    return next;
  }
  function clearFeedback() {
    clearTimeout(feedback);
    text('saved', '');
    $('saveError').hidden = true;
  }
  function saved() {
    clearFeedback();
    text('saved', dict().footer.saved);
    feedback = setTimeout(() => text('saved', ''), 1500);
  }
  function initialize(key) {
    clearTimeout(timer);
    baseline = current = key;
    clearFeedback();
  }
  function observe(key, delay) {
    if (current === key) return; // tab changes and preview actions are not edits
    current = key;
    clearFeedback();
    statusMsg();
    clearTimeout(timer);
    // Reverting during a write still needs a second write after it completes.
    if (!composing && (writing || current !== baseline)) timer = setTimeout(flush, delay);
  }
  function flush() {
    clearTimeout(timer);
    const key = current;
    return enqueue(async () => {
      if (composing || key !== current) return false;
      if (key === baseline) return true;
      writing = true;
      try {
        const rules = collect(true);
        const result = await api('save', {revision:state.revision, rules});
        if (!result.revision || !result.rules) throw Error(dict().loadFailHelp);
        state.revision = result.revision;
        state.rules = result.rules;
        baseline = key;
        if (current === key) saved();
        return current === key;
      } catch (e) {
        if (current === key) {
          text('saveReason', tr('footer.failed', {reason:e.message}));
          $('saveError').hidden = false;
        }
        return false;
      } finally {
        writing = false;
      }
    });
  }
  function toggle() {
    const enabled = $('enabled').checked;
    toggling = true;
    $('masterError').hidden = true;
    $('enabled').disabled = true;
    $('enabled').setAttribute('aria-busy', 'true');
    return enqueue(async () => {
      try {
        const result = await api('toggle', {enabled, revision:state.revision});
        if (result.enabled !== enabled || !result.revision) throw Error(dict().loadFailHelp);
        state.rules.enabled = enabled;
        state.revision = result.revision;
        if (current === baseline) saved();
      } catch (e) {
        $('masterError').hidden = false;
        text('masterError', e.message);
      } finally {
        toggling = false;
        $('enabled').disabled = busy;
        $('enabled').removeAttribute('aria-busy');
        renderTrust();
        organizer.refreshLockHelp();
      }
    });
  }
  function composition(active) {
    composing = active;
    clearTimeout(timer);
    if (!active && (writing || current !== baseline)) timer = setTimeout(flush, 1000);
  }
  return {initialize, observe, toggle, flush, composition, settled: () => tail,
    get toggling() { return toggling; },
    get pending() { return writing || toggling || current !== baseline; }};
})();

function confirmSettings(reset) {
  const d = dict().footer;
  text('confirmTitle', reset ? d.confirmReset : d.confirmReload);
  text('confirmBody', reset ? d.resetInfo : d.reloadInfo);
  text('acceptSettings', reset ? d.reset : d.latest);
  const dialog = $('confirmSettings');
  $('acceptSettings').onclick = () => {
    dialog.close();
    if (!reset) return load(true);
    fill({...state.defaults, projects:markers.values().projects}, true);
    autosave.flush();
  };
  dialog.showModal();
}
$('keepSettings').onclick = () => $('confirmSettings').close();
$('readLatest').onclick = () => confirmSettings(false);
$('retrySave').onclick = () => autosave.flush();

function onTemplateEdited(event) {
  // An explicit pencil edit can intentionally match a preset.
  activeStrategy = editingCustom ? 'custom' : detectStrategyFromTemplate($('template').value);
  renderStrategyCards();
  renderBuilder();
  renderVocabEditors();
  change(event ? 1000 : 500);
}

const tabs = all('nav button');
function switchTab(btn) {
  if (busy || !state || markers.editingNow()) return;
  scrollPositions.set(page, $('scroll').scrollTop);
  page = btn.dataset.page;
  for (const b of tabs) {
    b.setAttribute('aria-selected', String(b === btn));
    b.tabIndex = b === btn ? 0 : -1;
  }
  for (const s of all('section')) s.hidden = s.id !== page;
  change();
  organizer.enter();
  $('scroll').scrollTop = scrollPositions.get(page) || 0;
}
tabs.forEach((btn, i) => {
  btn.onclick = () => switchTab(btn);
  btn.onkeydown = e => {
    const next = {ArrowLeft: (i + tabs.length - 1) % tabs.length, ArrowRight: (i + 1) % tabs.length, Home: 0, End: tabs.length - 1}[e.key];
    if (next === undefined || busy || !state) return;
    e.preventDefault();
    switchTab(tabs[next]);
    tabs[next].focus();
  };
});

$('brand').onclick = () => switchTab(tabs[0]);
$('langToggle').onclick = () => {
  uiLang = uiLang === 'zh' ? 'en' : 'zh';
  uiLangPref = uiLang;
  previewLang = uiLang;
  applyI18n();
};
$('togglePreview').onclick = () => {
  const expanded = $('togglePreview').getAttribute('aria-expanded') !== 'true';
  setPreviewExpanded(expanded);
  if (expanded) {
    const panel = $('scroll').getBoundingClientRect();
    const preview = $('preview').getBoundingClientRect();
    // A compact preview can be pinned above the editor. Keep it in view on expansion.
    $('scroll').scrollTop += Math.min(preview.top - panel.top, Math.max(0, preview.bottom - panel.bottom + 8));
  }
};
$('previewLangBtn').onclick = () => {
  previewLang = previewLang === 'zh' ? 'en' : 'zh';
  $('previewLangBtn').textContent = previewLang === 'zh' ? '中' : 'EN';
  change();
};
for (const radio of all('input[name=naming_mode]')) radio.onchange = showNamingMode;
$('model').onchange = () => {
  effort(namingEffort($('model').value));
  change();
};
$('toggleCustom').onclick = () => { $('custom').hidden = !$('custom').hidden; if (!$('custom').hidden) $('template').focus(); };
$('template').oninput = onTemplateEdited;
for (const radio of all('input[name=title_lang]')) {
  radio.onchange = () => {
    if (activeStrategy !== 'custom' && !templateFields($('template').value).includes('project') && state?.strategies[activeStrategy]) {
      const langKey = radio.value === 'en' ? 'en' : (radio.value === 'zh' ? 'zh' : (uiLang === 'en' ? 'en' : 'zh'));
      $('template').value = state.strategies[activeStrategy][langKey].template;
      renderStrategyCards();
      renderBuilder();
    }
    change();
  };
}
$('addType').onclick = () => { makeVocabRow($('typeRows')).querySelector('input').focus(); change(); };
markers.init();

$('exportBtn').onclick = async () => {
  try {
    const r = collect(false);
    const json = JSON.stringify(r, null, 2);
    $('transferJson').value = json;
    $('transferArea').hidden = false;
    $('applyImportBtn').hidden = true;
    if (Object.keys(r.projects).some(markers.absolute)) {
      statusMsg(dict().generalSec.exportedReady);
      return;
    }
    try {
      await navigator.clipboard.writeText(json);
      statusMsg(dict().generalSec.exportedCopied);
    } catch {
      statusMsg(dict().generalSec.exportedReady);
    }
  } catch (e) {
    statusMsg(e.message, true);
  }
};

$('importBtn').onclick = () => {
  $('transferJson').value = '';
  $('transferArea').hidden = false;
  $('applyImportBtn').hidden = false;
  $('transferJson').focus();
};
$('closeTransferBtn').onclick = () => { $('transferArea').hidden = true; };
$('applyImportBtn').onclick = () => {
  try {
    const parsed = JSON.parse($('transferJson').value);
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) throw Error('JSON must be an object');
    const stored = parsed.custom_strategy;
    if (parsed.update_mode === 'progress') parsed.update_mode = 'topic';
    if (stored?.update_mode === 'progress') stored.update_mode = 'topic';
    if (parsed.template) parsed.template = normalizeTemplate(parsed.template);
    if (parsed.strategy === 'project_progress') delete parsed.strategy;
    if (stored != null && (typeof stored.template !== 'string' || stored.template.length > 200 ||
        !templateFields(stored.template).includes('topic') || !['first','topic'].includes(stored.update_mode))) {
      throw Error(uiLang === 'zh' ? '自定义策略格式无效' : 'Invalid custom strategy');
    }
    const merged = {...state.defaults, ...parsed};
    if (parsed.model === '') {
      merged.naming_mode = parsed.naming_mode ?? 'follow';
      merged.model = 'auto';
      merged.effort = namingEffort('auto');
    }
    if (!['parallel', 'follow'].includes(merged.naming_mode)) {
      throw Error(uiLang === 'zh' ? '命名模式无效' : 'Invalid naming mode');
    }
    if (!Object.hasOwn(parsed, 'effort')) merged.effort = namingEffort(merged.model);
    if (!parsed.strategy) merged.strategy = detectStrategyFromTemplate(merged.template);
    if (!Object.hasOwn(parsed, 'marker_mode')) delete merged.marker_mode;
    fill(merged, true);
    $('transferArea').hidden = true;
    autosave.flush();
  } catch (e) {
    statusMsg(e.message, true);
  }
};

$('scroll').oninput = e => {
  if (e.target.id === 'sampleInput') return clearSample();
  if (e.target.closest('#organize, #transferArea, #markChoose, #markEdit')) return;
  change(e.target.matches('textarea,input[type=text],input:not([type])') ? 1000 : 500);
};
$('scroll').oncompositionstart = () => autosave.composition(true);
$('scroll').oncompositionend = () => autosave.composition(false);
$('enabled').onchange = autosave.toggle;
$('waitHelpBtn').onclick = () => {
  $('waitHelp').hidden = !$('waitHelp').hidden;
  $('waitHelpBtn').setAttribute('aria-expanded', String(!$('waitHelp').hidden));
};
$('waitRow').onkeydown = e => {
  if (e.key === 'Escape' && !$('waitHelp').hidden) {
    $('waitHelpBtn').click();
    $('waitHelpBtn').focus({preventScroll:true});
  }
};
$('sample').onclick = testTitle;
$('reload').onclick = () => load();
$('hookState').onclick = () => showHookHelp($('help').hidden);
$('cliRetry').onclick = $('recheck').onclick = async () => {
  await load();
  const target = !$('cliWarning').hidden ? $('cliRetry') : $('hookState').hidden ? $('reload') : $('hookState');
  target.focus({preventScroll: true});
};
document.querySelector('header').addEventListener('keydown', e => {
  if (e.key === 'Escape' && !$('help').hidden) {
    showHookHelp(false);
    $('hookState').focus();
  }
});
$('reset').onclick = () => confirmSettings(true);
document.addEventListener('keydown', e => {
  if ((e.metaKey || e.ctrlKey) && e.key === 's') {
    e.preventDefault();
    autosave.flush();
  }
});
api.beforeTeardown = autosave.flush;
document.addEventListener('visibilitychange', () => {
  if (document.hidden && autosave.pending) autosave.flush();
});
window.addEventListener('beforeunload', e => {
  if (autosave.pending) autosave.flush();
  if (autosave.pending || markers.editingNow()) { e.preventDefault(); e.returnValue = ''; }
});

const activity = (() => {
  let pageVersion = 0;
  const selected = () => all('#historyItems input:checked').map(c => c.value);
  const node = (tag, s) => {
    const el = document.createElement(tag);
    el.textContent = s;
    return el;
  };
  function toolbar() {
    const n = selected().length;
    $('undo').disabled = !n || n > 20;
    text('undo', tr('history.undo') + (n ? ' (' + n + '/20)' : ''));
  }
  async function refreshHistory(notice = '') {
    const version = ++pageVersion;
    const list = $('historyItems');
    list.replaceChildren();
    toolbar();
    text('historyResult',tr('history.waiting'));
    try {
      const {items} = await api('history',{query:$('historyQuery').value.trim()});
      if (version !== pageVersion) return;
      for (const item of items) {
        const line = document.createElement('label');
        const box = document.createElement('input');
        box.type = 'checkbox';
        box.disabled = !item.canUndo;
        box.value = item.historyId;
        box.onchange = toolbar;
        const date = new Date(item.ts).toLocaleDateString(uiLang, {month:'numeric',day:'numeric'});
        line.append(box,node('span',(item.previous || tr('history.noTitle')) + ' → ' + item.title),node('time',date));
        list.append(line);
      }
      text('historyResult',notice || (!items.length ? tr('history.empty') : ''));
    } catch (e) { if (version === pageVersion) text('historyResult',e.message); }
  }
  async function stats() {
    const list = $('eventList');
    list.replaceChildren();
    try {
      const {items} = await api('diagnostics');
      text('summaryStats',tr('history.summary',{n:items.length,calls:items.filter(i=>i.event==='request').length,
        keep:items.filter(i=>i.detail==='continuation').length}));
      for (const item of items) {
        const line = document.createElement('div');
        const label = item.event + (item.detail ? ' · ' + item.detail : '');
        line.append(node('time',new Date(item.ts).toLocaleTimeString(uiLang)), node('span',label));
        if (item.ms !== null) line.append(node('b',item.ms + ' ms'));
        list.append(line);
      }
    } catch (e) { text('summaryStats',tr('history.failed')); }
  }
  $('history').ontoggle = () => { if ($('history').open) refreshHistory(); };
  $('historyFind').onclick = () => refreshHistory();
  $('historyQuery').onkeydown = e => {
    if (e.key === 'Enter' && !e.isComposing) { e.preventDefault(); refreshHistory(); }
  };
  $('diagnostics').ontoggle = () => { if ($('diagnostics').open) stats(); };
  $('refreshStats').onclick = stats;
  $('undo').onclick = () => {
    const ids = selected();
    if (!ids.length || ids.length > 20) return;
    const dialog = $('confirmSettings');
    text('confirmTitle',tr('history.ask',{n:ids.length}));
    text('confirmBody',tr('history.safe'));
    text('acceptSettings',tr('history.undo'));
    $('acceptSettings').onclick = async () => {
      dialog.close();
      $('historyItems').inert = true;
      $('undo').disabled = true;
      try {
        const {results} = await api('undo',{ids});
        const ok = results.filter(r=>r.ok).length;
        await refreshHistory(tr('history.done',{ok,skip:results.length-ok}));
        sidebarSync.check();
      } catch (e) { text('historyResult',e.message); }
      finally { $('historyItems').inert = false; toolbar(); }
    };
    dialog.showModal();
  };
  return () => {
    $('historyQuery').placeholder = tr('history.query');
    $('historyQuery').setAttribute('aria-label',tr('history.query'));
    if ($('history').open) refreshHistory();
    if ($('diagnostics').open) stats();
  };
})();

applyI18n();
load();
