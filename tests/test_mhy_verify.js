'use strict';
const {chromium} = require('playwright');
const assert = require('node:assert/strict');
const {url, callback, event} = JSON.parse(require('node:fs').readFileSync(0,'utf8'));

(async()=>{
  const channel = process.env.BROWSER_CHANNEL || 'chrome';
  const browser = await chromium.launch({channel,headless:true});
  try {
    const desk = await browser.newPage({reducedMotion:'reduce'});
    const widget = await browser.newPage();
    const errors = [], posts = [];
    let cancels = 0;
    for (const page of [desk,widget]) {
      page.setDefaultTimeout(8000);
      page.on('pageerror',e=>errors.push(e.message));
    }
    desk.on('request',r=>{if (r.url().endsWith('/api/mhy_qr_cancel')) cancels++});
    widget.on('response',r=>{if (r.url().endsWith('/complete')) posts.push(r.status())});
    await widget.route('https://static.geetest.com/**',r=>r.fulfill({
      contentType:'application/javascript',
      body:`window.initGeetest=(_,setup)=>setup({
        onReady(f){f()}, onError(f){window.fail=f}, onSuccess(f){window.submitResult=f},
        appendTo(){}, getValidate(){return window.result}
      })`
    }));
    await desk.goto(url);
    await desk.locator('#skipWizard').click();
    await desk.locator('#emptyAction').click();
    await desk.locator('#accountMhy').click();
    await desk.locator('#qrVerify').waitFor();

    // Delay a poll past the click. Its late failure must not close the new tab.
    let stale, release;
    const pending = new Promise(resolve=>{stale=resolve});
    const resume = new Promise(resolve=>{release=resolve});
    await desk.route('**/api/mhy_qr_poll',async r=>{
      stale();
      await resume;
      await r.fulfill({json:{status:'expired'}});
    },{times:1});
    await desk.evaluate(()=>{window.oldPoll=pollQr(qrSession)});
    await pending;
    await desk.locator('#qrVerify').click();
    const hide = ()=>desk.evaluate(()=>{
      Object.defineProperty(document,'hidden',{configurable:true,value:true});
      document.dispatchEvent(new Event('visibilitychange'));
      delete document.hidden;
    });
    await hide();
    release();
    await desk.evaluate(()=>window.oldPoll);
    await desk.locator('#login[data-phase=verifying]').waitFor();
    await hide();
    assert.equal(await desk.locator('#qrVerify').innerText(),'重新打开验证页');

    const check = async (value, expected)=>{
      await widget.goto(callback);
      await widget.evaluate(v=>{window.result=v;return window.submitResult()},value);
      const status = await widget.locator('#status').innerText();
      assert(status.includes(expected),status);
      assert.doesNotMatch(status,/private-|geetest_|cookie|csrf/i);
    };
    await check({},'缺少极验结果');
    await check({...event,geetest_validate:'private-<bad>'},'HTTP 400');
    await widget.route('**/complete',r=>r.continue({headers:{
      ...r.request().headers(),'x-verify-csrf':'wrong'
    }}),{times:1});
    await check(event,'HTTP 403');
    await widget.route('**/complete',r=>r.abort(),{times:1});
    await check(event,'回调连接已断开');
    await desk.route('**/api/mhy_qr_poll',r=>r.fulfill({json:{status:'syncing'}}),{times:1});
    await check(event,'已提交验证结果');
    await widget.evaluate(()=>window.submitResult());
    await desk.locator('#login[data-phase=syncing]').waitFor();
    await hide();
    assert(await desk.locator('#qrGuide').isHidden());
    await desk.locator('#login[data-phase=confirmed]').waitFor();
    await desk.locator('#login').waitFor({state:'hidden'});
    assert.deepEqual(posts,[400,403,204]);
    assert.equal(cancels,0);
    assert.deepEqual(errors,[]);
    console.log(channel+' · opening → verifying → syncing → confirmed，零取消，零 JS 错误，回调诊断与单次提交通过');
  } finally {await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
