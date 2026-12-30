// Exercise the packaged InkTitle HTML and MCP stdio service inside a simulated MCP Apps host.
let chromium;
try { ({ chromium } = require('playwright')); } catch { ({ chromium } = require('playwright-core')); }
const assert = require('node:assert/strict');
const cp = require('node:child_process');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const file = path.resolve(__dirname, '../plugins/ink-title/panel.py');
const temp = fs.mkdtempSync(path.join(os.tmpdir(), 'ink-title-ui-'));
const capture = process.env.TITLE_PREVIEWS;
const python = process.platform === 'win32'
  ? (cp.spawnSync('py', ['-3', '--version']).status === 0 ? ['py', '-3'] : ['python'])
  : ['/usr/bin/python3'];

function request(method, params = {}) {
  const input = JSON.stringify({ jsonrpc: '2.0', id: 1, method, params }) + '\n';
  const reply = JSON.parse(cp.execFileSync(python[0], [...python.slice(1), '-I', '-B', '-X', 'utf8', file], {
    input, encoding: 'utf8', env: { ...process.env, CODEX_HOME: temp }, timeout: 15000,
  }));
  assert(!reply.error, JSON.stringify(reply.error));
  return reply.result;
}

(async () => {
  const browser = await chromium.launch({ headless: true });
  try {
    const version = JSON.parse(fs.readFileSync(path.join(path.dirname(file), 'plugin.json'), 'utf8')).version;
    const uri = request('resources/list').resources[0].uri;
    const html = request('resources/read', { uri }).contents[0].text;
    const context = await browser.newContext({ locale: 'zh-CN', viewport: { width: 918, height: 760 } });
    const page = await context.newPage();
    page.setDefaultTimeout(5000);
    const errors = [];
    page.on('pageerror', err => { errors.push(String(err)); console.error(err); });

    const mockThreads = [
      {
        id: '00000000-0000-4000-8000-000000000011',
        name: 'Fix something',
        cwd: '/work/web-app',
        dirName: 'web-app',
        project: 'WebApp',
        branch: 'fix/auth-loop',
        updatedAt: Math.floor(Date.now()/1000) - 8*86400,
        lockState: 'protected', revision:'v1',
        request: 'Token refresh keeps retrying when 401 arrives',
        latest: 'Fixed refresh mutex race',
        result: 'Ready for verification',
      },
      {
        id: '00000000-0000-4000-8000-000000000012',
        name: 'New chat',
        cwd: '/work/core-api',
        dirName: 'core-api',
        project: 'CoreAPI',
        branch: 'main',
        updatedAt: Math.floor(Date.now()/1000) - 16*86400,
        lockState: 'unmanaged',
        request: 'Compare Stop hook vs UserPromptSubmit',
        latest: 'Checked async Stop hook behavior',
        result: 'Documented findings',
      },
    ];

    mockThreads.push({...mockThreads[0], id:'00000000-0000-4000-8000-000000000013',
      name:'Pinned title', updatedAt:Math.floor(Date.now()/1000) - 22*86400, lockState:'locked'});
    let lockedChats = [{...mockThreads[2], name:'登录页面设计与多语言适配', cwd:'/work/my-web-application/account-ui'}];
    let rejectUnlock = true;
    let suggestGate = Promise.withResolvers(), applyGate = Promise.withResolvers();
    function resumeSuggest() { suggestGate.resolve(); }
    function resumeApply() { applyGate.resolve(); }
    let large = false;
    const requests = [], writes = [];
    const many = Array.from({length:43}, (_,i) => ({...mockThreads[0],
      id:'00000000-0000-4000-8000-' + String(i+300).padStart(12,'0'), name:'Chat ' + i}));
    let generated, applied, failSuggest = false, failOne = false;
    let saveCount = 0, rejectSave = false, blockSave = null;
    let rejectToggle = false, hookTrust = 'trusted', cliDown = false;
    let stale = [], retry = [], syncRequest = null, sends = 0, retries = 0;
    await page.exposeFunction('sendSync', async params => {
      assert.equal(params.role, 'user');
      assert.match(params.content[0].text, /sync_ink_title_sidebar.*demo-request/);
      assert(!params.content[0].text.includes(mockThreads[0].id));
      sends++;
      stale = [];
      return {};
    });
    let undone = 0;
    await page.exposeFunction('tool', async args => {
      if (args.name === 'ink_panel_history') {
        const row = {title:'登录｜验证码倒计时', previous:'旧标题', historyId:'row1', ts:1704067200000, canUndo:!undone};
        return {structuredContent:{items:!args.arguments.query || row.title.includes(args.arguments.query) ? [row] : []}};
      }
      if (args.name === 'ink_panel_undo') {
        assert.deepEqual(args.arguments.ids,['row1']);
        undone++;
        return {structuredContent:{results:[{ok:true}]}};
      }
      if (args.name === 'ink_panel_diagnostics') return {structuredContent:{items:[
        {ts:1704067200000,event:'hook',detail:'',ms:8},{ts:1704067199000,event:'MANAGED',detail:'continuation',ms:null}]}};

      if (args.name === 'ink_panel_sidebar') return { structuredContent:{available:true, stale, retry} };
      if (args.name === 'ink_panel_retry') {
        assert.deepEqual(args.arguments.items, retry);
        retries++;
        retry = [];
        return {structuredContent:{saved:1}};
      }
      if (args.name === 'ink_panel_start_sync') {
        syncRequest = args.arguments.items;
        return {structuredContent:{requestId:'demo-request', done:false}};
      }
      if (args.name === 'ink_panel_sync_status') {
        assert.equal(args.arguments.requestId, 'demo-request');
        return {structuredContent:{done:true, confirmed:1, skipped:0, unconfirmed:0}};
      }
      if (args.name === 'ink_panel_toggle') {
        assert.deepEqual(Object.keys(args.arguments).sort(), ['enabled', 'revision']);
        if (rejectToggle) return {isError:true,content:[{text:'设置已在别处更改'}]};
        return request('tools/call', args);
      }
      if (args.name === 'ink_panel_load') {
        const result = request('tools/call', args);
        result.structuredContent.defaults.effort = 'none';
        if (!fs.existsSync(path.join(temp, 'ink-title', 'rules.json'))) {
          result.structuredContent.rules.effort = 'none';
        }
        Object.assign(result.structuredContent, {
          trust: hookTrust,
          hooks: [
            { event: 'userPromptSubmit', trust: 'trusted' },
            { event: 'stop', trust: 'trusted' },
          ],
          threadScope: 'managed',
          providerInfo: {
            isThirdParty: false,
            provider: '',
            autoResolvedModel: 'gpt-6.1-terra',
            autoResolvedName: 'GPT-6.1 Terra',
            autoResolvedEffort: 'none',
          },
          models: [
            { id: 'gpt-6.1-terra', name: 'GPT-6.1 Terra', efforts: ['none', 'low', 'high'], default: 'low', namingEffort: 'none' },
            { id: 'demo-fast', name: 'Demo Fast', efforts: ['low', 'high'], default: 'low' },
          ],
        });
        if (cliDown) Object.assign(result.structuredContent, {
          trust:'unknown', hooks:[], models:[],
          warning:'Codex CLI 的签名证书已被吊销，请更新桌面端或 CLI。',
          warningEn:'The Codex CLI signing certificate was revoked. Update the desktop app or CLI.',
          cliIssues:[{source:'Homebrew',version:'0.107.0',code:'revoked'},
            {source:'PATH',version:'0.119.0',code:'unsupported',api:'hooks/list'}],
        });
        return result;
      }
      if (args.name === 'ink_panel_sample') {
        if (args.arguments.sampleText === 'error') return { isError: true, content: [{ text: '模型暂不可用' }] };
        return { structuredContent: { title: '🎨 修复设置面板双栏滚动溢出' } };
      }
      if (args.name === 'ink_panel_pick_folder') {
        return { structuredContent: { path: '/studio/web-app' } };
      }
      if (args.name === 'ink_panel_projects') {
        return {
          structuredContent: {
            projects: [
              { dirName: 'web-app', path: '/work/web-app', count: 8, alias: '' },
              { dirName: 'core-api', path: '/work/core-api', count: 5, alias: '' },
              { dirName: 'docs', path: '/work/very-long-directory-name-without-spaces/to-test-custom-inktitle-folder-selection/docs', count: 1, alias: '' },
            ],
          },
        };
      }
      if (args.name === 'ink_panel_locked') return {structuredContent:{threads:lockedChats}};
      if (args.name === 'ink_panel_unlock') {
        const [{id,name,revision}] = lockedChats;
        assert.deepEqual(args.arguments, {id,expected:name,revision});
        if (rejectUnlock) return {isError:true, content:[{text:'会话已变化，请刷新列表'}]};
        lockedChats = [];
        return {structuredContent:{id,name,revision}};
      }
      if (args.name === 'ink_panel_scan') {
        if (large) return {structuredContent:{threads:many.slice(0,args.arguments.limit || many.length)}};
        return { structuredContent: { threads: mockThreads.filter(t => !args.arguments.cwd || t.cwd === args.arguments.cwd) } };
      }
      if (args.name === 'ink_panel_suggest') {
        generated = args.arguments.items.map(t => t.id);
        if (failSuggest) return {isError:true, content:[{text:'模型生成超时'}]};
        if (large) requests.push(generated); else await suggestGate.promise;
        suggestGate = Promise.withResolvers();
        return {
          structuredContent: {
            suggestions: args.arguments.items.map(it => ({
              id: it.id,
              suggested: it.dirName === 'web-app' ? '🔑 登录｜Token 刷新并发修复' : '🪝 钩子｜Stop 异步触发评估',
              reason: 'Summarized latest turn outcome',
              error: '',
            })),
          },
        };
      }
      if (args.name === 'ink_panel_apply') {
        applied = args.arguments.changes;
        if (large) writes.push(applied.map(x => x.id)); else await applyGate.promise;
        applyGate = Promise.withResolvers();
        return {
          structuredContent: {
            results: args.arguments.changes.map((c,i) => failOne && i === 1 ? {id:c.id,ok:false,error:'会话标题已变化'} : { id: c.id, ok: true, title: c.title }),
          },
        };
      }
      if (args.name === 'ink_panel_save') {
        saveCount++;
        if (blockSave) {
          blockSave.started.resolve();
          await blockSave.release.promise;
        }
        if (rejectSave) return {isError:true,content:[{text:'模拟写入失败'}]};
        return request('tools/call', args);
      }
      throw new Error('Unexpected tool call: ' + args.name);
    });

    await page.setContent('<style>body{margin:0}iframe{display:block;width:100%;height:100vh;border:0}</style><iframe sandbox="allow-scripts"></iframe>');
    await page.evaluate(() => {
      window.addEventListener('message', async e => {
        if (e.source !== document.querySelector('iframe').contentWindow) return;
        const { id, method, params } = e.data;
        if (!id || !method) return;
        if (method === 'ui/initialize') window.appVersion = params.appInfo.version;
        const result = method === 'ui/initialize' ? {
          protocolVersion: params.protocolVersion,
          hostInfo: { name: 'test', version: '1' },
          hostCapabilities: window.disableMessages ? {} : {message:{text:{}}},
          hostContext: { theme: 'light', displayMode: 'inline' },
        } : method === 'ui/message' ? await window.sendSync(params) : await window.tool(params);
        e.source.postMessage({ jsonrpc: '2.0', id, result }, '*');
      });
    });

    async function mount() {
      await page.evaluate(doc => { document.querySelector('iframe').srcdoc = doc; }, html);
      const panel = page.frameLocator('iframe');
      await panel.locator('#model option[value="demo-fast"]').waitFor({ state: 'attached', timeout: 10000 });
      return panel;
    }

    let ui = await mount();
    const shot = async name => {
      if (!capture) return;
      await page.mouse.move(1, 1);
      await page.screenshot({ path: path.join(capture, name + '.png'), animations: 'disabled' });
    };
    const field = selector => ui.locator(selector);
    const click = selector => field(selector).click();
    await field('#syncLabel').getByText('补刷异常标题（0）').waitFor();
    assert(await field('#syncSidebar').isDisabled());
    stale = [{id:mockThreads[0].id, key:'demo-revision'}];
    await click('#reload');
    await field('#syncLabel').getByText('补刷异常标题（1）').waitFor();
    await click('#syncSidebar');
    assert(await field('#syncSidebar').isDisabled());
    await field('#syncNote').getByText('已确认同步 1 条').waitFor();
    assert.equal(sends, 1);
    assert.deepEqual(syncRequest, [{id:mockThreads[0].id, key:'demo-revision'}]);
    assert(await field('#syncSidebar').isDisabled());
    retry = [{id:mockThreads[1].id, key:'failed-write'}];
    await click('#reload');
    await field('#retryWrites').getByText('重试写入（1）').waitFor();
    assert(await field('#syncSidebar').isDisabled());
    await click('#retryWrites');
    await field('#syncNote').getByText('已重试并写入 1 条。').waitFor();
    assert.equal(retries, 1);
    await page.evaluate(() => {window.disableMessages = true;});
    stale = [{id:mockThreads[0].id, key:'demo-revision'}];
    ui = await mount();
    await click('#syncSidebar');
    await field('#syncPrompt').waitFor();
    assert.match(await field('#syncPrompt').inputValue(), /sync_ink_title_sidebar.*demo-request/);
    assert.equal(sends, 1);
    stale = [];
    await page.evaluate(() => {window.disableMessages = false;});
    ui = await mount();
    const configFile = path.join(temp, 'ink-title', 'rules.json');
    const readConfig = () => JSON.parse(fs.readFileSync(configFile));
    const savePanel = () => field('#saved').getByText('已保存', {exact:true}).waitFor({timeout:10000});
    const importRules = async rules => {
      await click('#tab-general');
      await click('#importBtn');
      await field('#transferJson').fill(JSON.stringify(rules));
      await click('#applyImportBtn');
      await savePanel();
    };
    const fits = async () => {
      for (const target of ['html', '#scroll', 'footer']) {
        const overflow = await field(target).evaluate(e => e.scrollWidth > e.clientWidth && ({
          width: innerWidth, page: document.querySelector('section:not([hidden])').id, target: e.id || e.tagName,
          offenders: Array.from(e.querySelectorAll('*')).filter(x => x.getBoundingClientRect().right > e.getBoundingClientRect().right + 1).map(x => x.id || x.className || x.tagName),
        }));
        assert(!overflow, JSON.stringify(overflow));
      }
    };

    await fits();
    assert.equal(await field('h1 #brandVersion').innerText(), 'v' + version);
    assert.equal(await page.evaluate(() => window.appVersion), version);
    assert.equal(await field('#brand svg[data-ink-cat=wave]').count(), 1);
    assert.equal(await field('#sidebarList .sb-item').count(), 4);
    assert(await field('#vocabBox').isHidden()); // scope strategy hides vocab box
    assert(await field('#sepRow').isVisible());
    const inView = async selector => field(selector).evaluate(e => {
      const panel = document.querySelector('#scroll').getBoundingClientRect();
      const r = e.getBoundingClientRect();
      return r.top >= panel.top && r.bottom <= panel.bottom && r.height > 0;
    });
    assert.equal(await field('#sidebarList .sb-item:visible').count(), 1);
    await click('#togglePreview');
    assert.equal(await field('#sidebarList .sb-item:visible').count(), 4);
    await click('#togglePreview');
    await click('#previewLangBtn');
    assert.match(await field('.sb-item.is-active').innerText(), /Settings/);
    assert.equal(await field('#length').innerText(), '7/36');
    assert.equal(await field('#length.error').count(), 0);
    await field('#max_length').press('Home');
    assert.equal(await field('#length').innerText(), '7/8');
    await click('#previewLangBtn');
    assert.equal(await field('#length.error').innerText(), '13/8 · 超长');
    await field('#max_length').evaluate(el=>{
      el.value='36'; el.dispatchEvent(new Event('input',{bubbles:true}));
    });
    assert.equal(await field('#length').innerText(), '13/36');
    await click('#previewLangBtn');
    await click('#previewLangBtn');

    // A combination outside the presets must still show the active strategy.
    const selectedStrategy = () => field('#strategyGrid [aria-pressed=true]').getAttribute('data-strategy');
    await click('[data-slot=branch]');
    assert.equal(await selectedStrategy(), 'custom');
    assert.equal(await field('.custom-strategy code').innerText(), '模块｜任务｜分支');
    await click('[data-strategy=status]');
    assert.equal(await selectedStrategy(), 'status');
    assert(await field('#customRow').isVisible());
    await click('[data-strategy=custom]');
    assert.equal(await selectedStrategy(), 'custom');
    assert.equal(await field('#update_mode').inputValue(), 'topic');
    await click('#editStrategy');
    assert(await field('#template').isVisible());
    await field('#template').fill('');
    assert.equal(await field('#sidebarList .sb-item').count(), 0);
    assert(await field('#length').isHidden());
    assert.match(await field('#sidebarList').innerText(), /添加「任务」/);
    await click('[data-slot=topic]');
    assert.equal(await selectedStrategy(), 'custom');
    assert.equal(await field('#customFormat').innerText(), '任务');
    await click('[data-strategy=minimal]');
    assert.equal(await selectedStrategy(), 'minimal');
    assert.equal(await field('#length').innerText(), '9/36');
    await click('[data-strategy=scope]');
    assert.equal(await selectedStrategy(), 'scope');
    await field('#scroll').evaluate(e => e.scrollTop = 0);
    // Each active field exposes only its own optional editor in the builder.
    await click('[data-strategy="status"]');
    assert(await field('#vocabBox').isHidden());
    assert.equal(await field('#iconSource, #contentRows, .vocab-icon, #iconProgress, #iconContent').count(), 0);
    assert.equal(await field('#template').inputValue(), '{icon} {topic}');
    assert.match(await field('.sb-item.is-active').innerText(), /^🎨 /);
    assert.match(await field('[data-strategy=status]').innerText(), /图标 \+ 任务/);
    await shot('strategy-light');
    await click('[data-slot=icon]');
    assert.equal(await field('#template').inputValue(), '{topic}');
    assert.doesNotMatch(await field('.sb-item.is-active').innerText(), /🎨/);
    await click('[data-slot=icon]');
    assert.equal(await field('#template').inputValue(), '{icon} {topic}');
    await click('[data-slot=scope]');
    await page.setViewportSize({width:320,height:680});
    await fits();
    await click('[data-strategy=status]');
    await click('[data-strategy=custom]');
    assert.equal(await field('[data-slot=icon]').getAttribute('aria-pressed'), 'true');
    await click('[data-slot=scope]');
    assert.equal(await field('#template').inputValue(), '{icon} {topic}');
    assert.match(await field('.sb-item.is-active').innerText(), /^🎨 /);
    await page.setViewportSize({width:918,height:760});

    // Toggle a slot in builder (add branch) and verify active preview updates
    await click('[data-slot="branch"]');
    assert((await field('#sidebarList .sb-item').nth(1).innerText()).includes('feat/dark-ui'));

    // Auto and explicit Terra both default to Off. Model default remains a separate option.
    await field('#tab-strategy').press('ArrowRight');
    assert.equal(await field('#tab-general').getAttribute('aria-selected'), 'true');
    const parallel = '[name="naming_mode"][value="parallel"]';
    const follow = '[name="naming_mode"][value="follow"]';
    assert.equal(await field('#general > .box:first-child legend').innerText(), '命名模式');
    assert.equal(await field('#namingMode input[type=radio]').count(), 2);
    assert(await field(parallel).isChecked());
    assert.equal(await field('#model option[value=""]').count(), 0);
    assert(await field('#effortRow').isVisible());
    assert.equal(await field('#effort').inputValue(), 'none');
    assert.equal(await field('#effort option[value="none"]').textContent(), '关闭');
    assert.equal(await field('#effort option[value=""]').textContent(), '模型默认');
    for (const value of ['low', 'none']) {
      await field('#effort').selectOption(value);
      await savePanel();
      assert.equal(readConfig().effort, value);
    }
    assert(await field('#sample').isVisible());
    assert.equal(await field('#scope, #strategyHint, #modelhint, #efforthint, #sampleHint, #lengthHint, [data-i18n="strategySec.builderHint"]').count(), 0);
    assert.equal(await field('select').count(), 6);
    assert(await field('select').evaluateAll(nodes => nodes.every(el => getComputedStyle(el).appearance === 'base-select')));
    assert.equal(await field('#update_mode').inputValue(), 'topic');
    assert(await field('#preview').isHidden());
    await shot('general-model');
    await page.setViewportSize({width: 390, height: 680});
    await click('#update_mode');
    await field('#update_mode:open').waitFor();
    await shot('timing-light');
    await page.keyboard.press('Home');
    await page.keyboard.press('Enter');
    assert.equal(await field('#update_mode').inputValue(), 'first');
    await click('#showLocked');
    await field('#lockedList button').waitFor();
    assert.match(await field('#lockedHelp').innerText(), /仅首次/);
    assert.equal(await field('#lockedList button').innerText(),'解除保护');
    await page.keyboard.press('Escape');
    await field('#lockedView').waitFor({state:'hidden'});
    assert(await field('#showLocked').evaluate(el => el === el.ownerDocument.activeElement));
    await click('#model');
    await shot('model-light');
    await page.keyboard.press('Escape');
    assert.equal(await field('#model').inputValue(), 'auto');
    await page.setViewportSize({width: 350, height: 450});
    await savePanel();
    const beforeSample = readConfig();
    await click('#sample');
    await field('#sampleResult').getByText(/修复设置/).waitFor();
    assert(await inView('#sample') && await inView('#sampleBanner'));
    assert(await field('#tryline #sampleBanner').isVisible());
    assert.deepEqual(readConfig(), beforeSample);
    await field('#sampleInput').fill('error');
    assert(await field('#sampleBanner').isHidden());
    await click('#sample');
    await field('#sampleBanner.error').getByText('模型暂不可用').waitFor();
    assert(await inView('#sampleBanner'));
    await field('#sampleInput').fill('重构暗色主题设置面板并修复双栏滚动溢出');
    await page.setViewportSize({width: 390, height: 680});
    await field('#scroll').evaluate(e => e.scrollTop = 0);
    await click('#sample');
    await field('#sampleResult').getByText(/修复设置/).waitFor();
    await shot('sample-390');
    await page.setViewportSize({width: 918, height: 760});
    await field(parallel).press('ArrowRight');
    assert(await field(follow).isChecked());
    assert(await field('#model').isHidden());
    assert(await field('#effortRow').isHidden());
    assert(await field('#waitRow').isHidden());
    assert(await field('#update_mode').isVisible());
    assert(await field('#sampleBanner').isHidden());
    await shot('general-follow');
    await click('#parallelLabel');
    assert(await field('#waitRow').isVisible());
    await field('#model').selectOption('demo-fast');
    assert.equal(await field('#effort').inputValue(), 'low');
    assert.equal(await field('#effort option[value="none"]').count(), 0);
    await field('#effort').selectOption('high');
    await click('#followLabel');
    await savePanel();
    assert.equal(readConfig().naming_mode, 'follow');
    assert.equal(readConfig().model, 'demo-fast');
    assert.equal(readConfig().effort, 'high');
    ui = await mount();
    await click('#tab-general');
    assert(await field(follow).isChecked() && await field('#parallelSettings').isHidden());
    await click('#parallelLabel');
    assert.equal(await field('#model').inputValue(), 'demo-fast');
    assert.equal(await field('#effort').inputValue(), 'high');
    await field('#model').selectOption('gpt-6.1-terra');
    assert.equal(await field('#effort').inputValue(), 'none');
    await field('#model').selectOption('auto');
    await click('#followLabel');
    await savePanel();
    console.log('PASS  Parallel default, Follow mode, keyboard, saved model and effort on remount');

    // Marker choices remain independent of the strategy. Test with two same-name folders.
    await page.setViewportSize({width: 390, height: 680});
    await click('[data-page=strategy]');
    assert.equal(await field('[data-slot=project]').count(), 0);
    assert.equal(await field('[data-strategy=project_progress], [data-slot=status], #statusRows, option[value=progress]').count(), 0);
    assert.equal(await field('#update_mode option').count(), 2);
    await click('[data-strategy=type]');
    assert.equal(await field('#typeEditLabel').innerText(), '编辑类型文字');
    assert(await field('#typeRows').isHidden());
    assert.equal(await field('#vocabBox details:visible').count(), 1);
    assert(await field('#sepRow').isHidden());
    const hostTheme = theme => page.evaluate(theme => document.querySelector('iframe').contentWindow.postMessage({
      jsonrpc:'2.0',method:'ui/notifications/host-context-changed',params:{theme},
    }, '*'), theme);
    await hostTheme('dark');
    await field('html[data-theme=dark]').waitFor();
    await click('#typeVocabWrap summary');
    assert(await field('#typeRows').isVisible());
    assert.equal(await field('#typeVocabWrap .vocab-columns span:visible').count(),3);
    const typeLabel = field('#typeRows .vocab-row').first().locator('input').first();
    await typeLabel.fill('开发');
    assert.match(await field('.sb-item.is-active').innerText(), /开发/);
    await typeLabel.fill('功能');
    await hostTheme('light');
    await page.setViewportSize({width:320, height:600});
    await fits();
    await page.setViewportSize({width:390, height:680});
    await click('[data-slot=icon]');
    assert.equal(await field('#typeRows .vocab-row').first().locator('input').count(), 3);
    assert.match(await field('.sb-item.is-active').innerText(), /^🎨 /);
    await click('[data-strategy=minimal]');
    assert(await field('#vocabBox').isHidden());
    assert.equal(await field('#template').inputValue(), '{topic}');
    await click('[data-page=projects]');
    assert.equal(await field('#tab-projects').innerText(), '标识');
    assert(await field('#preview').isHidden());
    assert(await field('[name=marker_mode][value=off]').isChecked());
    const guideImages = async lang => {
      const images = field('#markerGuide img:visible');
      assert.equal(await images.count(), 2);
      assert(await images.evaluateAll(async (items, locale) => {
        await Promise.all(items.map(i => i.decode()));
        return items.every(i => i.lang === locale && i.alt && i.naturalWidth === 304 && i.src.startsWith('data:image/png;'));
      }, lang));
    };
    await guideImages('zh');
    assert(await inView('.mark-modes'));
    assert.match(await field('#markerGuide > p').innerText(), /「最近」管理项目.*建议开启.*按项目分组.*「不显示」.*重复显示项目名/s);
    assert.match(await field('#markerGuide').innerText(), /建议关闭/);
    await shot('markers-light');
    await click('#markerGuide summary');
    assert(await field('.guide-pair').isHidden());
    assert(await inView('#add'));
    assert(await field('[name=marker_mode][value=off]').isChecked());
    await click('#markerGuide summary');
    assert.equal(await field('[name=marker_mode]').count(), 2);
    assert.equal(await field('#markIcon, #palette, .mark-symbol').count(), 0);
    await click('[name=marker_mode][value=name]');
    assert(await field('#modeHelp').isVisible());
    await click('#tab-strategy');
    assert.equal(await field('.sb-item.is-active').innerText(), '暗色主题与双栏预览');
    await click('#tab-projects');
    await click('#add');
    await click('#scanProjects');
    await field('#scannedProjects .mark-item').first().waitFor({ state: 'visible' });
    await shot('marker-choose');
    await field('#findFolder').fill('web');
    assert.equal(await field('#scannedProjects .mark-item').count(), 1);
    await click('#scannedProjects .mark-item');
    await field('#markName').fill('前端');
    await shot('marker-edit');
    await click('#confirmMark');
    assert.match(await field('#markPreview').innerText(), /^前端｜/);
    await click('#add');
    await click('#pickFolder');
    await field('#markName').fill('工作台');
    await click('#confirmMark');
    await click('#add');
    await click('#manual summary');
    await field('#manualPath').fill('/studio/web-app/');
    await click('#usePath');
    assert(await field('#folderError').isVisible());
    await field('#manualPath').fill('/workspace/core-api');
    await click('#usePath');
    await field('#markName').fill('服务');
    await click('#confirmMark');
    await click('#moreMarks');
    assert.equal(await field('#aliases .mark-item').count(), 3);
    await shot('projects');
    await click('#moreMarks');
    await field('#aliases .mark-item').last().click();
    await click('#removeMark');
    await click('[data-page=strategy]');
    await click('[data-strategy=status]');
    await click('[data-slot=branch]');
    assert.match(await field('.sb-item.is-active').innerText(), /^前端｜🎨/);
    await page.setViewportSize({width: 918, height: 760});

    // Manual title protection is accessible from any tab, independent of directory selection.
    await page.setViewportSize({width:390,height:680});
    assert(await field('header #showLocked').isVisible());
    assert.equal(await field('#showLocked').innerText(), '已暂停会话');
    assert.match(await field('#showLocked').getAttribute('title'), /手动改名后，该会话暂停自动命名/);
    assert.equal(await field('#orgSource #showLocked').count(),0);
    await shot('protection-entry');
    await page.setViewportSize({width:390,height:680});
    await click('#showLocked');
    await field('#lockedList button').waitFor();
    await shot('locked');
    assert.equal(await field('#lockedList button').innerText(),'恢复自动命名');
    assert(await field('#orgActions').isHidden());
    await page.setViewportSize({width: 320, height: 560});
    await fits();
    await click('#lockedList button');
    await field('#lockedStatus').getByText(/会话已变化/).waitFor();
    assert.equal(await field('#lockedList button').count(),1);
    await click('#lockedRefresh');
    rejectUnlock = false;
    await click('#lockedList button');
    await field('#lockedStatus').getByText(/已恢复自动命名/).waitFor();
    assert.equal(await field('#lockedList button').count(),0);
    assert.equal(applied,undefined);
    await click('#lockedRefresh');
    await field('#lockedStatus').getByText(/暂无/).waitFor();
    await click('#lockedBack');
    // Organizer: no implicit selection, only explicit changes, and visible progress.
    await click('[data-page=organize]');
    assert(await field('#preview').isHidden());
    assert.equal(await field('#save,#cancel,#settingsActions').count(),0);
    await field('#orgCwd option[value="/work/web-app"]').waitFor({state:'attached'});
    assert(await field('#orgSuggest').isHidden());
    await page.setViewportSize({width:320,height:560});
    const longPath = await field('#orgCwd option').last().getAttribute('value');
    await field('#orgCwd').selectOption(longPath);
    await field('#orgHint').getByText(/没有可整理/).waitFor();
    await fits();
    assert.equal(await field('#orgCwd selectedcontent').innerText(), 'docs · ' + longPath);
    await shot('folder-closed');
    await click('#orgCwd');
    await shot('folder-open');
    await page.keyboard.press('Escape');
    await field('#orgCwd').selectOption('/work/core-api');
    await field('.org-card').waitFor();
    await click('.org-head');
    assert(await field('#orgSuggest').isEnabled());
    await fits();
    await field('#orgCwd').selectOption('');
    await field('.org-card').nth(2).waitFor();
    assert.equal(await field('.org-card').count(), 3);
    assert(await field('#orgSuggest').isDisabled());
    assert(await field('#orgApply').isHidden());
    assert(await field('.org-head input').last().isDisabled());
    assert.equal(await field('.org-edit').count(),0);
    await click('#orgSelectAll');
    assert.equal(await field('.org-head input:checked').count(),2);
    await field('.org-head').first().click();
    assert(await field('#orgSelectAll').evaluate(el => el.indeterminate));
    failSuggest = true;
    await click('#orgSuggest');
    await field('#orgNotice').getByText('模型生成超时').waitFor();
    assert.deepEqual(generated,[mockThreads[1].id]);
    assert(await field('#orgProgress').isHidden());
    assert(await field('#orgSuggest').isEnabled());
    failSuggest = false;
    await click('#orgSelectAll');
    await page.setViewportSize({width: 460, height: 680});
    assert(await field('#orgHint').isHidden());
    await shot('organize-select');
    await click('#orgSuggest');
    await field('#orgProgress[open]').waitFor();
    assert.match(await field('#orgActivity').innerText(),/2 条/);
    await field('#orgElapsed').getByText(/已用 [1-9]/).waitFor();
    assert(await field('#orgWait').isHidden());
    await shot('organize-loading');
    assert.deepEqual(generated,mockThreads.slice(0,2).map(t=>t.id));
    resumeSuggest();
    await field('.org-edit').nth(1).waitFor();
    assert((await field('.org-edit').nth(1).inputValue()).includes('Stop'));
    assert.equal(await field('#orgRestart').count(),0);
    assert(await field('#orgSuggest').isHidden());
    assert.equal(applied, undefined);
    await click('#showLocked');
    await field('#lockedStatus').getByText(/暂无/).waitFor();
    await click('#lockedBack');
    assert.equal(await field('.org-edit').count(), 2);
    assert.equal(await field('.org-head input:checked').count(), 2);
    await shot('organize');
    await page.setViewportSize({width: 320, height: 560});
    await fits();
    await click('#orgSelectAll');
    assert(await field('#orgApply').isDisabled());
    await field('.org-head').first().click();
    await field('.org-edit').first().fill(mockThreads[0].name);
    assert(await field('#orgApply').isDisabled());
    await field('.org-edit').first().fill('自定义新标题');
    await click('#orgApply');
    await field('#orgProgress[open]').waitFor();
    assert.match(await field('#orgActivity').innerText(), /更新 1 条/);
    assert(await field('#orgWait').isVisible());
    resumeApply();
    await field('.org-ok').waitFor();
    assert.deepEqual(applied,[{id:mockThreads[0].id,expected:mockThreads[0].name,revision:'v1',title:'自定义新标题'}]);
    assert.match(await field('#orgNotice').innerText(),/已写入并核对 1 条.*无需重复应用/);
    assert(await field('#orgApply').isDisabled());
    await click('#orgBack');
    assert.match(await field('.org-cur').first().innerText(),/自定义新标题/);
    await click('#orgRefresh');
    await field('.org-card').nth(2).waitFor();
    await click('#orgSelectAll');
    await click('#orgSuggest');
    await field('#orgProgress[open]').waitFor();
    resumeSuggest();
    await field('#orgApply').waitFor();
    failOne = true;
    await click('#orgApply');
    await field('#orgProgress[open]').waitFor();
    resumeApply();
    await field('.org-card .error').waitFor();
    assert.match(await field('#orgNotice').innerText(),/已写入并核对 1 条.*1 条未更新/);
    assert.equal(await field('.org-head input:checked').count(),1);
    failOne = false;
    await click('#orgApply');
    await field('#orgProgress[open]').waitFor();
    resumeApply();
    await field('#orgCwd').waitFor();
    assert.equal(applied.length,1);
    assert.match(await field('#orgNotice').innerText(),/已写入并核对 2 条/);
    assert.match(await field('.org-head time').first().innerText(),/1\s*周前/);
    assert.match(await field('.org-head time').nth(1).innerText(),/2\s*周前/);
    assert(await field('#orgShowOriginal').isChecked());
    assert.match(await field('.org-ok').first().innerText(),/原名 Fix something/);
    await fits();
    await shot('organize-done');
    await click('#orgShowOriginal');
    assert.equal(await field('.org-ok').first().innerText(),'已写入');
    // A previous update must not disable reviewing a second batch.
    await field('.org-head').first().click();
    await click('#orgSuggest');
    await field('#orgProgress[open]').waitFor();
    resumeSuggest();
    await field('.org-edit').waitFor();
    assert.equal(await field('.org-edit').count(),1);
    assert(await field('#orgApply').isDisabled());
    await click('#orgBack');
    // A first suggestion identical to the original must not strand the review page.
    await click('#orgSelectAll');
    await click('#orgSuggest');
    await field('#orgProgress[open]').waitFor();
    resumeSuggest();
    await field('.org-edit').nth(1).fill('只修改第二条');
    await field('.org-head input').nth(1).check();
    await click('#orgApply');
    await field('#orgProgress[open]').waitFor();
    resumeApply();
    await field('#orgCwd').waitFor();
    assert.equal(applied.length,1);
    assert.equal(applied[0].id,mockThreads[1].id);
    assert.deepEqual(await field('.org-cur').allTextContents(),['🔑 登录｜Token 刷新并发修复','只修改第二条','Pinned title']);
    assert.equal(await field('.org-head input:checked').count(),0);
    await page.setViewportSize({width: 918, height: 760});

    large = true;
    assert.deepEqual(await field('#orgLimit option').allTextContents(), ['最近 5 条','最近 10 条','不限制']);
    assert.equal(await field('#orgLimit').inputValue(), '10');
    await field('#orgCwd').selectOption('/work/web-app');
    await field('.org-card').nth(9).waitFor({state:'attached'});
    assert.equal(await field('.org-card').count(),10);
    await field('#orgLimit').selectOption('5');
    await field('.org-card').nth(5).waitFor({state:'detached'});
    assert.equal(await field('.org-card').count(),5);
    await field('#orgLimit').selectOption('0');
    await field('.org-card').nth(42).waitFor({state:'attached'});
    await click('#orgSelectAll');
    await click('#orgSuggest');
    await field('.org-edit').nth(42).waitFor({state:'attached'});
    assert.deepEqual(requests.map(g=>g.length),[20,20,3]);
    assert.deepEqual(requests.flat(),many.map(t=>t.id));
    assert.equal(writes.length,0);
    await click('#orgApply');
    await field('#orgNotice').getByText(/已写入并核对 43 条/).waitFor();
    assert.deepEqual(writes,requests);
    assert.equal(await field('.org-ok').count(),43);
    large = false;

    // Check that user-selected timing overrides the preset, including after reload.
    await click('#tab-general');
    assert.equal(await field('#update_mode').inputValue(), 'topic');
    await field('#update_mode').selectOption('first');

    // A single click persists the switch, leaving all draft settings untouched.
    const switchControl = ui.getByRole('switch', {name:'全局自动命名'});

    assert(await switchControl.isChecked());
    await click('#masterLabel');
    await field('#enabled:enabled:not(:checked)').waitFor();
    assert.equal(readConfig().enabled, false);
    assert.equal(await field('#update_mode').inputValue(), 'first');
    await shot('global-off');
    // Save settings & verify persisted JSON
    await savePanel();
    const saved = JSON.parse(fs.readFileSync(path.join(temp, 'ink-title', 'rules.json')));
    assert.equal(saved.naming_mode, 'follow');
    assert.equal(saved.projects['/work/web-app'], '前端');
    assert.equal(saved.projects['/studio/web-app'], '工作台');
    assert.deepEqual(saved.project_icons, {});
    assert.equal(saved.marker_mode, 'name');
    assert.equal(saved.update_mode, 'first');
    assert.equal(saved.enabled, false);

    // Reload iframe and verify persistence + Reset/Cancel
    await page.evaluate(() => { document.querySelector('iframe').srcdoc = ''; });
    await field('#sidebarList').waitFor({ state: 'detached' });
    ui = await mount();
    assert((await field('#sidebarList .sb-item').nth(1).innerText()).includes('feat/dark-ui'));
    assert(!await switchControl.isChecked());
    assert.equal(await selectedStrategy(), 'custom');
    assert(await field('#custom').isHidden());
    await click('#tab-general');
    await click('#reset');
    await field('#confirmSettings[open]').waitFor();
    await click('#keepSettings');
    assert(!await switchControl.isChecked());
    assert.deepEqual(readConfig(), saved);

    assert.equal(await field('#update_mode').inputValue(), 'first');
    rejectToggle = true;
    await switchControl.click();
    await field('#masterError').getByText('设置已在别处更改').waitFor();
    assert(!await switchControl.isChecked());
    assert.deepEqual(readConfig(), saved);
    rejectToggle = false;
    await switchControl.press('Space');
    await field('#enabled:enabled:checked').waitFor();
    assert.deepEqual(readConfig(), {...saved,enabled:true});
    assert(await field('#saveError').isHidden());
    assert(await field('#masterError').isHidden());
    // Removed icon modes are accepted as imports without leaking private names.
    for (const [mode, expected] of [['icon','off'],['both','name']]) {
      await click('#tab-general');
      await click('#importBtn');
      await field('#transferJson').fill(JSON.stringify({template:'{content_icon} {topic}', projects:{shop:'商城'},project_icons:{shop:'🟦'},marker_mode:mode}));
      await click('#applyImportBtn');
      await click('#tab-projects');
      assert(await field('[name=marker_mode][value='+expected+']').isChecked());
      assert.equal(await field('#markPreview').innerText(), (mode === 'both' ? '商城｜' : '')+'🎨 暗色主题与双栏预览');
      await savePanel();
      assert.equal(readConfig().marker_mode,expected);
    }
    // A legacy empty model meant Follow. Do not interpret it as a new install.
    await importRules({model:'',effort:''});
    assert(await field(follow).isChecked() && await field('#waitRow').isHidden());
    assert.equal(readConfig().naming_mode, 'follow');
    // Import a legacy template, check its slot, then restore the saved configuration.
    await click('#tab-general');
    await click('#importBtn');
    await field('#transferJson').fill(JSON.stringify({template:'{project}｜{topic} · {status}', strategy:'project_progress', update_mode:'progress', projects:{demo:'旧简称'}}));
    await click('#applyImportBtn');
    await click('#tab-projects');
    assert(await field('#legacyHint').isVisible());
    assert.equal(await field('#markPreview').innerText(), '旧简称｜暗色主题与双栏预览');
    await click('[name=marker_mode][value=off]');
    assert.equal(await field('#markPreview').innerText(), '暗色主题与双栏预览');
    await savePanel();
    await importRules(saved);
    assert(await switchControl.isChecked());
    assert(await field('[name=marker_mode][value=name]').isChecked());

    // Bilingual toggle EN <-> 中文
    await click('#langToggle');
    assert.equal(await field('#tab-strategy').innerText(), 'Strategy');
    assert.equal(await field('#tab-organize').innerText(), 'Organize');
    assert.equal(await field('#followLabel').innerText(), 'Follow mode');
    assert(await field(follow).isChecked());
    await click('#parallelLabel');
    await field('#model').selectOption('auto');
    assert.equal(await field('#effort option:checked').textContent(), 'Off');
    await field('#model').selectOption(saved.model);
    await click('#tab-projects');
    await page.setViewportSize({width: 320, height: 680});
    await field('#scroll').evaluate(e => e.scrollTop = 0);
    await guideImages('en');
    await fits();
    await shot('markers-en');
    await click('#langToggle');
    assert.equal(await field('#tab-strategy').innerText(), '策略');

    await savePanel();
    // Dark theme + responsive widths 320–918 px across all 4 tabs
    await page.evaluate(() => document.querySelector('iframe').contentWindow.postMessage({
      jsonrpc: '2.0', method: 'ui/notifications/host-context-changed', params: { theme: 'dark' },
    }, '*'));
    await field('html[data-theme=dark]').waitFor({ state: 'attached' });
    assert(await field('#brand svg').evaluate(e => getComputedStyle(e).getPropertyValue('--cat-rim').trim() === '#f6f5fa'));

    await click('#tab-projects');
    await page.setViewportSize({width: 360, height: 690});
    await field('#scroll').evaluate(e => e.scrollTop = 0);
    await guideImages('zh');
    assert(await field('#modeHelp').isHidden());
    assert(await field('#saveError').isHidden());
    await click('#markerGuide summary');
    assert(await field('#saveError').isHidden());
    await click('#markerGuide summary');
    await shot('markers-dark');
    const headerShot = async name => {
      if (!capture) return;
      await page.mouse.move(1,1);
      await field('header').screenshot({path:path.join(capture, name+'.png'),animations:'disabled'});
    };
    const headerFits = async () => {
      assert(await field('header').evaluate(h => {
        const toggle = h.querySelector('#enabled').getBoundingClientRect();
        const brand = h.querySelector('h1').getBoundingClientRect();
        const badge = h.querySelector('#brandVersion').getBoundingClientRect();
        const paused = h.querySelector('#showLocked').getBoundingClientRect();
        const saved = h.querySelector('#saved').getBoundingClientRect();
        return badge.width > 0 && badge.right <= brand.right + 1 && badge.bottom <= paused.top &&
          paused.top >= toggle.bottom && Math.abs(paused.right - toggle.right) < 2 &&
          paused.width <= 120 && saved.right < paused.left &&
          h.scrollWidth <= h.clientWidth && toggle.right <= h.clientWidth &&
          Math.abs(toggle.top+toggle.height/2-brand.top-brand.height/2)<2 &&
          h.querySelector('.hdr-right').getBoundingClientRect().left >= brand.right;
      }), 'Header overflow at '+page.viewportSize().width);
    };
    assert(await field('#hookState').isHidden() && await field('#help').isHidden());
    await headerShot('header-on');
    cliDown = true;
    await click('#reload');
    await field('#cliMessage').getByText(/证书已被吊销/).waitFor();
    assert(await field('#hookState').isHidden() && await field('#reload').isVisible());
    await click('#cliDetails summary');
    assert.match(await field('#cliAttempts').innerText(), /Homebrew · 0.107.0 · 签名证书已吊销/);
    assert.match(await field('#cliAttempts').innerText(), /0.119.0 · 接口不兼容 · hooks\/list/);
    await page.setViewportSize({width:320,height:600});
    await headerFits();
    await fits();
    await shot('cli-warning');
    await click('#langToggle');
    assert.match(await field('#cliMessage').innerText(), /signing certificate was revoked/);
    assert.match(await field('#cliAttempts').innerText(), /Incompatible interface/);
    await fits();
    await click('#langToggle');
    cliDown = false;
    await click('#cliRetry');
    await field('#cliWarning').waitFor({state:'hidden'});
    assert.equal(await field('#cliAttempts li').count(), 0);
    console.log('PASS  CLI diagnostics, narrow layout, language switch and successful retry');
    hookTrust = 'modified';
    await click('#reload');
    await field('#hookState').getByText('待审核').waitFor();
    assert(await field('#help').isHidden() && await field('#reload').isHidden());
    await headerShot('header-pending');
    for (const width of [320,350,356,360,366,381,390,411,415,680]) {
      await page.setViewportSize({width,height:690});
      await headerFits();
    }
    await page.setViewportSize({width:360,height:690});
    await click('#hookState');
    await field('#hookHelp').getByText(/UserPromptSubmit/).waitFor();
    await headerShot('header-help');
    await field('#hookState').press('Escape');
    assert(await field('#help').isHidden());
    await click('#langToggle');
    for (const width of [320,355,366,390,411,425,680]) {
      await page.setViewportSize({width,height:690});
      await headerFits();
    }
    await click('#langToggle');
    await page.setViewportSize({width:360,height:690});
    await click('#hookState');
    await switchControl.click();
    await field('#enabled:enabled:not(:checked)').waitFor();
    assert(await field('#help').isHidden() && await field('#hookState').isHidden());
    await headerShot('header-off');
    await switchControl.click();
    await field('#hookState').waitFor();
    assert(await field('#help').isHidden());
    await click('#hookState');
    hookTrust = 'trusted';
    await click('#recheck');
    await field('#reload:enabled').waitFor();
    assert(await field('#hookState').isHidden() && await field('#help').isHidden());
    assert(await field('#saveError').isHidden());
    await page.setViewportSize({width: 680, height: 760});
    await shot('markers-wide');
    await page.setViewportSize({width: 360, height: 690});
    await click('#tab-general');
    await click('#update_mode');
    await shot('timing-dark');
    await page.keyboard.press('Escape');
    await click('#tab-projects');
    await click('[name=marker_mode][value=off]');
    // Select a clean preset and save for crisp hero screenshots
    await click('[data-page=strategy]');
    await click('[data-strategy="scope"]');
    await savePanel();

    // Custom remains available after saving another strategy and remounting.
    const savedFormat = readConfig().custom_strategy;
    assert.equal(savedFormat.update_mode, 'first');
    assert.equal(savedFormat.template, saved.template);
    const reloadPanel = async () => {
      await page.evaluate(() => { document.querySelector('iframe').srcdoc = ''; });
      await field('#sidebarList').waitFor({state:'detached'});
      ui = await mount();
    };
    await click('#tab-general');
    assert(await field(parallel).isChecked());
    assert(await field('#wait_for_title').isChecked());
    await page.setViewportSize({width:320,height:680});
    await click('#history summary');
    await field('#historyItems').getByText(/验证码倒计时/).waitFor();
    await field('#historyQuery').fill('DNS');
    await click('#historyForm button');
    await field('#historyResult').getByText('暂无匹配记录').waitFor();
    await field('#historyQuery').fill('登录');
    await click('#historyForm button');
    await click('#historyItems input');
    await click('#undo');
    await click('#keepSettings');
    assert.equal(undone,0);
    await click('#undo');
    await click('#acceptSettings');
    await field('#historyResult').getByText(/已恢复 1 个/).waitFor();
    assert.equal(undone,1);
    await click('#diagnostics summary');
    await field('#summaryStats').getByText(/本地沿用 1 次/).waitFor();
    await fits();
    await shot('history-diagnostics');
    await click('#diagnostics summary');
    await click('#history summary');
    console.log('PASS  history search, cancel, confirmed undo, diagnostic counters at 320px');
    await click('#waitHelpBtn');
    assert.equal(await field('#waitHelpBtn').getAttribute('aria-expanded'), 'true');
    assert.match(await field('#waitHelp').innerText(), /5 秒.*取消本次命名.*后台命名/);
    await fits();
    await field('#waitHelpBtn').press('Escape');
    assert(await field('#waitHelp').isHidden());
    await field('#waitHelpBtn').press('Enter');
    assert(await field('#waitHelp').isVisible());
    await field('#waitHelpBtn').press('Space');
    assert(await field('#waitHelp').isHidden());
    for (const value of [false, true]) {
      await click('#wait_for_title');
      await savePanel();
      assert.equal(readConfig().wait_for_title, value);
      await reloadPanel();
      await click('#tab-general');
      assert.equal(await field('#wait_for_title').isChecked(), value);
    }
    console.log('PASS  Wait for title help, keyboard, autosave and reopen in both states');
    await page.setViewportSize({width:360,height:690});
    await reloadPanel();
    assert.equal(await selectedStrategy(), 'scope');
    assert(await field('#customRow').isVisible());
    await click('#editStrategy');
    assert.equal(await field('#template').inputValue(), saved.template);
    assert.equal(await field('#update_mode').inputValue(), 'first');
    await field('#template').fill('{scope}｜{topic}｜{branch}');
    await click('[data-strategy=status]');
    await savePanel();
    await reloadPanel();
    assert.equal(await selectedStrategy(), 'status');
    assert.equal(await field('#customFormat').innerText(), '模块｜任务｜分支');
    await click('#deleteStrategy');
    await click('#keepStrategy');
    assert(await field('#customRow').isVisible());
    await click('#deleteStrategy');
    await click('#confirmDeleteStrategy');
    assert.equal(await selectedStrategy(), 'status');
    assert(await field('#customRow').isHidden());
    await savePanel();
    assert.equal(readConfig().custom_strategy,null);
    await importRules({...saved,template:'{scope}｜{topic}｜{branch}',strategy:'custom'});
    await click('#tab-strategy');
    assert(await field('#customRow').isVisible());
    assert.equal(await field('#template').inputValue(), '{scope}｜{topic}｜{branch}');
    await click('#deleteStrategy');
    await click('#confirmDeleteStrategy');
    assert.equal(await selectedStrategy(), 'scope');
    await savePanel();
    await reloadPanel();
    assert.equal(readConfig().custom_strategy, null);
    assert(await field('#customRow').isHidden());
    await page.evaluate(() => document.querySelector('iframe').contentWindow.postMessage({
      jsonrpc:'2.0',method:'ui/notifications/host-context-changed',params:{theme:'dark'},
    }, '*'));
    await page.setViewportSize({width: 620, height: 740});
    await click('[data-slot=branch]');
    await click('#togglePreview');
    await field('#scroll').evaluate(e => e.scrollTop = 0);
    await shot('custom-strategy');
    await click('[data-strategy=scope]');
    await shot('custom-saved');
    await click('[data-strategy=custom]');
    await page.setViewportSize({width:320,height:680});
    await fits();
    await shot('custom-small');
    await click('#deleteStrategy');
    await fits();
    await shot('custom-delete');
    await click('#keepStrategy');
    await click('#togglePreview');
    await click('[data-strategy=scope]');
    await savePanel();
    for (const width of [320, 350, 390, 650, 780, 918]) {
      await page.setViewportSize({ width, height: 680 });
      await headerFits();
      for (const tab of ['strategy', 'general', 'projects', 'organize']) {
        await click('[data-page=' + tab + ']');
        await fits();
        assert(await field('header #enabled').isVisible());
        assert.equal(await field('#enabled').count(), 1);
        if (tab === 'strategy') {
          await field('#scroll').evaluate(e => e.scrollTop = 0);
          assert(await inView('[data-strategy=minimal]'));
          assert(await inView('#preview'));
          if ([320, 390, 918].includes(width)) await shot('dark-' + width);
        }
      }
    }
    await page.setViewportSize({ width: 390, height: 680 });
    await click('[data-page=strategy]');
    await field('#scroll').evaluate(e => e.scrollTop = e.scrollHeight);
    const beforeSwitch = await field('#scroll').evaluate(e => e.scrollTop);
    assert(beforeSwitch > 0 && await inView('#preview'));
    await click('[data-page=general]');
    await click('[data-page=strategy]');
    assert.equal(await field('#scroll').evaluate(e => e.scrollTop), beforeSwitch);
    await click('#togglePreview');
    assert(await inView('#preview'));
    await shot('expanded-390');
    await click('#togglePreview');
    await field('#scroll').evaluate(e => e.scrollTop = 0);
    await click('#langToggle');
    assert.equal(await field('#parallelLabel').innerText(), 'Parallel mode');
    for (const width of [320, 375, 520, 918]) {
      await page.setViewportSize({ width, height: 680 });
      await headerFits();
      for (const tab of ['strategy', 'general', 'projects', 'organize']) {
        await click('[data-page=' + tab + ']');
        await fits();
        if (width === 320) await shot('en-' + tab);
        if (width === 918 && tab === 'strategy') await shot('strategy-en');
      }
    }
    await click('#langToggle');
    await page.setViewportSize({ width: 350, height: 450 });
    await click('[data-page=strategy]');
    await fits();

    // Side effects must be limited to saved settings, even during slow writes.
    await page.setViewportSize({width:390,height:690});
    await click('[data-strategy=scope]');
    await field('#style').fill('first');
    await savePanel();
    const startCount = saveCount;
    await click('[data-slot=icon]');
    await click('[data-slot=branch]');
    await click('[data-slot=branch]');
    await savePanel();
    assert.equal(saveCount, startCount + 1);
    assert.equal(readConfig().template, '{icon} {scope}｜{topic}');
    assert(await field('#custom').isHidden());
    await headerFits();
    await shot('autosaved');
    await reloadPanel();
    assert(await field('#custom').isHidden());
    assert.equal(await field('#template').inputValue(), '{icon} {scope}｜{topic}');
    await click('#toggleCustom');
    const template = field('#template');
    await template.fill('{scope}');
    await field('#saveError').waitFor();
    assert.equal(readConfig().template, '{icon} {scope}｜{topic}');
    blockSave = {started:Promise.withResolvers(), release:Promise.withResolvers()};
    await template.fill('{scope} / {topic}');
    await blockSave.started.promise;
    assert.equal(await field('#scroll[inert]').count(),0);
    await template.fill('{scope} · {topic}');
    const scrollTop = () => field('#scroll').evaluate(el=>el.scrollTop);
    const position = await scrollTop();
    blockSave.release.resolve();
    blockSave = null;
    await savePanel();
    assert.equal(readConfig().template, '{scope} · {topic}');
    assert(await field('#template:focus').isVisible());
    assert.equal(await scrollTop(), position);
    rejectSave = true;
    await template.fill('{scope}｜{topic}｜{date}');
    await field('#saveError').getByText(/模拟写入失败/).waitFor();
    assert.equal(readConfig().template,'{scope} · {topic}');
    await shot('autosave-error');
    rejectSave = false;
    await click('#retrySave');
    await savePanel();
    assert.equal(readConfig().template,'{scope}｜{topic}｜{date}');
    assert(await field('#custom').isVisible());
    // An external revision cannot be overwritten by retry or a new edit.
    fs.writeFileSync(configFile,JSON.stringify({...readConfig(),style:'external'}));
    await field('#style').fill('local');
    await field('#saveError').getByText(/别处更改/).waitFor();
    assert.equal(readConfig().style,'external');
    await click('#readLatest');
    await click('#acceptSettings');
    await field('#saveError').waitFor({state:'hidden'});
    assert.equal(await field('#style').inputValue(),'external');
    const beforeReset = readConfig();
    await click('#tab-general');
    await click('#reset');
    await shot('confirm-reset');
    await click('#acceptSettings');
    await savePanel();
    assert.equal(readConfig().style,'');
    assert.equal(readConfig().naming_mode,'parallel');
    assert(await field(parallel).isChecked() && await field('#parallelSettings').isVisible());
    assert.equal(readConfig().enabled,beforeReset.enabled);
    assert.deepEqual(readConfig().projects,beforeReset.projects);
    assert.deepEqual(readConfig().custom_strategy,beforeReset.custom_strategy);
    // The global switch must use the revision returned by an in-flight edit.
    await click('#tab-strategy');
    blockSave = {started:Promise.withResolvers(), release:Promise.withResolvers()};
    await click('[data-slot=icon]');
    await blockSave.started.promise;
    await switchControl.click();
    await click('[data-slot=icon]'); // revert to the original while the first write is pending
    blockSave.release.resolve();
    blockSave=null;
    await field('#enabled:enabled:not(:checked)').waitFor();
    await savePanel();
    assert.equal(readConfig().enabled,false);
    assert.equal(readConfig().template,'{scope}｜{topic}');
    assert(await field('#masterError').isHidden());
    // Test native Windows paths even on non-Windows builders.
    await click('#tab-projects');
    await click('#add');
    await click('#manual summary');
    const drive = 'C:\\工作 区\\Web App';
    const unc = '\\\\NAS\\共享目录\\设计';
    await field('#manualPath').fill('"c:\\工作 区\\Web App\\"');
    await click('#usePath');
    assert.equal(await field('#markName').inputValue(),'Web App');
    await field('#markName').fill('前端网站');
    await click('#confirmMark');
    await savePanel();
    assert.equal(readConfig().projects[drive],'前端网站');
    await click('#add');
    await click('#manual summary');
    for (const path of ['C:/工作 区/web app','C:relative','..\\workspace','\\\\nas','C:\\work\\..\\a']) {
      await field('#manualPath').fill(path);
      await click('#usePath');
      assert(await field('#folderError').isVisible(),path);
    }
    await field('#manualPath').fill(unc);
    await click('#usePath');
    assert.equal(await field('#markName').inputValue(),'设计');
    await click('#confirmMark');
    await savePanel();
    assert.equal(readConfig().projects[unc],'设计');
    await reloadPanel();
    await click('#tab-projects');
    assert((await field('#aliases').innerText()).includes(unc));
    await page.setViewportSize({width:320,height:680});
    await fits();
    await click('#tab-strategy');
    // A close request inside the debounce window must flush before acknowledging.
    await field('#style').fill('teardown');
    await page.evaluate(() => new Promise(resolve=>{
      const frame=document.querySelector('iframe').contentWindow;
      const ack=e=>{
        if (e.source!==frame || e.data?.id!=='teardown') return;
        window.removeEventListener('message',ack);
        resolve();
      };
      window.addEventListener('message',ack);
      frame.postMessage({jsonrpc:'2.0',id:'teardown',method:'ui/resource-teardown'},'*');
    }));
    assert.equal(readConfig().style,'teardown');
    assert.deepEqual(errors, []);
    console.log('PASS  Autosave, slow writes, retry, conflicts, teardown, InkTitle MCP iframe, 5 strategies, compact preview, inline model test, i18n, organize, dark mode, 320–918 px');
  } finally {
    await browser.close();
    fs.rmSync(temp, { recursive: true, force: true });
  }
})().catch(e => { console.error(e); process.exitCode = 1; });
