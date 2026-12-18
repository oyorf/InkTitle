// Capture a small, privacy-safe sidebar illustration from verified title readbacks.
const {execFileSync} = require('node:child_process');
const path = require('node:path');
let chromium;
try { ({chromium} = require('playwright')); } catch { ({chromium} = require('playwright-core')); }

const samples = JSON.parse(execFileSync('/usr/bin/python3', ['-I', '-B', path.join(__dirname, 'verify.py')]));
const target = path.resolve(__dirname, '../../plugins/ink-title/ui/guide');

(async () => {
  const browser = await chromium.launch({headless:true});
  try {
    const page = await browser.newPage({viewport:{width:152, height:84}, deviceScaleFactor:2});
    await page.setContent(`<style>
      body {margin:0; font: 500 13px/28px -apple-system, "PingFang SC", sans-serif; color:#302c39}
      div {display:flex; align-items:center; height:28px; white-space:nowrap; padding:0 4px}
      b {color:#6227c4; font-weight:600}
      small {margin-left:auto; color:#706b77; font-size:11px}
      svg {width:15px; height:15px; stroke:currentColor; stroke-width:1.7; fill:none; margin-right:5px}
      .chat {margin-left:11px; padding-left:11px; border-left:1px solid #c3bfce}
    </style><main></main>`);
    for (const [lang, modes] of Object.entries(samples)) {
      for (const [mode, data] of Object.entries(modes)) {
        for (const view of ['recent','grouped']) {
          await page.evaluate(({data,view,lang}) => {
            const grouped = view === 'grouped';
            const root = document.querySelector('main');
            root.replaceChildren();
            if (grouped) {
              const folder = document.createElement('div');
              folder.innerHTML = '<svg viewBox="0 0 24 24"><path d="M3 7a2 2 0 0 1 2-2h5l2 3h7a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2zM3 11h18"/></svg>';
              folder.append(data.folder);
              root.append(folder);
            }
            for (const [idx,title] of data[view].entries()) {
              const row = document.createElement('div');
              const end = title.indexOf(lang === 'zh' ? '｜' : ' | ');
              if (end >= 0) {
                const name = document.createElement('b');
                name.textContent = title.slice(0,end);
                row.append(name);
              }
              const topic = document.createElement('span');
              topic.style.whiteSpace = 'pre';
              topic.textContent = title.slice(Math.max(0,end));
              row.append(topic);
              if (grouped) row.className = 'chat';
              else {
                const time = document.createElement('small');
                time.textContent = ['2m','5m','8m'][idx];
                row.append(time);
              }
              root.append(row);
              if (row.scrollWidth > row.clientWidth) throw Error('Clipped sample: ' + title);
            }
          }, {data,view,lang});
          const file = mode === 'name' ? path.join(target, lang+'-'+view+'.png')
            : path.join(__dirname, 'without-markers', lang+'-'+view+'.png');
          await page.screenshot({path:file, omitBackground:true});
        }
      }
    }
    console.log('PASS  isolated title readback, both views with and without markers, zh/en');
  } finally { await browser.close(); }
})().catch(e => {console.error(e); process.exitCode=1;});
