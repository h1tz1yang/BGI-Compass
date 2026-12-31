'use strict';
const {chromium} = require('playwright');
const assert = require('node:assert/strict');
const {url} = JSON.parse(require('node:fs').readFileSync(0,'utf8'));

(async()=>{
  const browser = await chromium.launch({headless:true});
  const page = await browser.newPage({viewport:{width:1360,height:1020},colorScheme:'light',reducedMotion:'reduce'});
  const errors = [];
  page.on('pageerror',e=>errors.push(e.message));
  page.setDefaultTimeout(9000);
  const $ = s=>page.locator(s);
  const ready = ()=>page.waitForSelector('main:not([inert])');
  const click = async s=>{ await $(s).click(); await ready(); };
  async function shot(name) {
    await page.mouse.move(0,0);
    await page.evaluate(()=>Promise.all([...document.images].map(img=>img.decode().catch(()=>{}))));
    await page.screenshot({path:'_preview/compass_'+name+'.png',animations:'disabled'});
  }
  try {
    await page.goto(url);
    await ready();
    await click('#toast button:has-text("一键同步")');
    assert.match(await $('#syncTime').innerText(),/上次同步 · 刚刚/);
    assert.match(await $('#heroes').innerText(),/78/);
    const checked = page.waitForResponse(r=>r.url().endsWith('/api/progress'));
    await page.evaluate(()=>window.dispatchEvent(new Event('focus')));
    assert.equal((await (await checked).json()).available,false);
    await $('#toast .notice').last().waitFor({state:'hidden'});
    await shot('growth_light');
    await page.emulateMedia({colorScheme:'dark'});
    await shot('growth_dark');
    await click('#latestBag');
    await click('[data-page=setup]');
    await click('#latestAccount');
    assert.match(await $('#accountHint').innerText(),/6 名角色/);
    await click('#reopenWizard');
    for (let n=1;n<=4;n++) await click('#wizardNext');
    assert.equal(await $('#stepCount').innerText(),'5 / 5');
    await $('#toast .notice').last().waitFor({state:'hidden'});
    await shot('wizard');
    assert.deepEqual(errors,[]);
    console.log('OK  GOOD discovery, sync, focus, progress, wizard');
  } finally { await browser.close(); }
})().catch(err=>{ console.error(err); process.exitCode=1; });
