'use strict';
// Optional headless smoke test. Launched by test_ai_planner.py --preview.
const assert = require('node:assert/strict');
const {chromium} = require('playwright');
const {url,base,text,shots} = JSON.parse(require('node:fs').readFileSync(0,'utf8'));

async function run() {
  const browser = await chromium.launch({channel:process.env.BROWSER_CHANNEL || undefined,headless:true});
  try {
    const page = await browser.newPage({viewport:{width:1280,height:900},colorScheme:'light',reducedMotion:'reduce'});
    page.setDefaultTimeout(7000);
    const errors = [], paths = [];
    page.on('pageerror',e=>errors.push(e.message));
    await page.route('**/*',route=>{
      const target = new URL(route.request().url());
      if (target.origin!==new URL(url).origin) return route.abort();
      paths.push(target.pathname);
      return route.continue();
    });
    const $ = s=>page.locator(s);
    const ready = ()=>page.waitForSelector('main:not([inert])');
    const click = async s=>{ await $(s).click(); await ready(); };
    const shot = async name=>{
      if (!shots) return;
      await page.mouse.move(10,10);
      await page.evaluate(()=>Promise.all([...document.images].map(i=>i.decode().catch(()=>{}))));
      await page.screenshot({path:'_preview/'+name+'.png',animations:'disabled'});
    };
    await page.goto(url); await ready();
    await click('[data-page=setup]');
    await click('[data-provider=ollama]');
    assert.equal(await $('#aiBase').inputValue(),'http://127.0.0.1:11434');
    await $('#aiBase').fill(base);
    await click('#aiDetect');
    assert.equal(await $('#aiModel').inputValue(),'qwen3:8b');
    await click('#aiTest');
    assert.match(await $('#aiStatus').innerText(),/连接成功/);
    await click('#aiSave');
    await shot('ai_setup_light');
    await click('#theme'); await click('#theme');
    await click('[data-page=planner]');
    await $('#goal').fill(text);
    await page.evaluate(()=>{
      const field = document.getElementById('goal');
      field.dispatchEvent(new KeyboardEvent('keydown',{key:'Enter',isComposing:true}));
      if (field.hasAttribute('aria-busy')) throw Error('输入法选字时触发了提交');
      field.dispatchEvent(new KeyboardEvent('keydown',{key:'Enter'}));
      field.dispatchEvent(new KeyboardEvent('keydown',{key:'Enter',repeat:true}));
      document.getElementById('preview').click();
      if (document.getElementById('preview').textContent!=='理解中…') throw Error('缺少理解状态');
    });
    await ready();
    await $('#heroes h2').first().waitFor();
    assert.equal(await $('html').getAttribute('data-theme'),'dark');
    assert.deepEqual(await $('#heroes h2').allTextContents(),['雷电将军','行秋']);
    assert(await $('#aiSummary').isVisible() && await $('#rows .line').count()>5);
    await shot('ai_planner_dark');
    if (await $('#run').isEnabled()) {
      await click('#run');
      assert(await $('#review').isVisible());
      await click('#cancel');
    }
    assert.equal(paths.filter(p=>p==='/api/parse_nl').length,1);
    await click('#aiEdit');
    assert.equal(await $('#goal').inputValue(),text);
    await $('#goal').fill('香菱80级'); await click('#preview');
    assert.match(await $('#aiSummary').innerText(),/本地规则/);
    assert.equal(await $('#goal').inputValue(),'香菱80级');
    assert.deepEqual(await $('#heroes h2').allTextContents(),['香菱']);
    await $('#goal').fill('剧诗把行秋补到70级'); await click('#preview');
    assert.match(await $('#aiQuestions').innerText(),/多少级/);
    assert(await $('#answer').evaluate(e=>e===document.activeElement));
    await shot('ai_followup_dark');
    await page.setViewportSize({width:390,height:850});
    assert(await $('#interpretation').evaluate(e=>e.scrollWidth<=e.clientWidth+1));
    await page.setViewportSize({width:1280,height:900});
    await $('#answer').fill('60 级'); await $('#answer').press('Enter'); await ready();
    assert.equal(await $('#goal').inputValue(),'剧诗把行秋补到70级');
    assert(await $('#followUp').isHidden());
    assert.match(await $('#heroes .level').innerText(),/60/);
    assert.deepEqual(await $('#heroes h2').allTextContents(),['行秋']);
    assert(await $('#condensed').isDisabled() && await $('#run').isDisabled());
    assert.equal(await $('#rows input').count(),0);
    await click('[data-page=setup]');
    await click('[data-provider=openai]');
    await $('#aiBase').fill(base+'/v1');
    await $('#aiModel').fill('mock-model');
    await $('#aiKey').fill('only-a-mock-key');
    await click('#aiTest');
    await click('#aiSave');
    assert.equal(await $('#aiKey').inputValue(),'');
    assert.match(await $('#aiKey').getAttribute('placeholder'),/••••/);
    await click('#aiClear');
    assert(await $('#aiClear').isHidden());
    await click('[data-page=planner]');
    await $('#goal').fill('雷神90级'); await click('#preview');
    assert.deepEqual(await $('#heroes h2').allTextContents(),['雷电将军']);
    assert.equal(paths.filter(p=>p==='/api/parse_nl').length,5);
    console.log('OK  输入法、请求去重、原话保留、就地追问与规则回退');
    assert(!paths.includes('/api/execute'));
    assert.deepEqual(errors,[]);
  } finally { await browser.close(); }
}
run().catch(e=>{ console.error(e); process.exitCode=1; });
