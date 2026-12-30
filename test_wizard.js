'use strict';
const {chromium} = require('playwright');
const assert = require('node:assert/strict');
const {url,preview} = JSON.parse(require('node:fs').readFileSync(0,'utf8'));

async function run() {
  const browser = await chromium.launch({headless:true});
  const page = await browser.newPage({viewport:{width:1280,height:900},colorScheme:'dark',reducedMotion:'reduce'});
  const errors = [];
  page.on('pageerror',e=>errors.push(e.message));
  page.setDefaultTimeout(8000);
  const $ = selector=>page.locator(selector);
  const ready = ()=>page.waitForSelector('main:not([inert])');
  const click = async selector=>{ await $(selector).click(); await ready(); };
  const shot = async name=>{
    if (!preview || (preview==='sync' && name!=='wizard_sync_dark')) return;
    await page.mouse.move(0,0);
    await page.evaluate(()=>Promise.all([...document.images].map(i=>i.decode().catch(()=>{}))));
    await page.screenshot({path:'_preview/'+name+'.png',animations:'disabled'});
  };
  try {
    await page.goto(url); await ready();
    assert(await $('#wizard').isVisible() && await $('#planner').isHidden());
    assert.equal(await $('.wizardSteps i').count(),5);
    assert.equal(await $('#stepCount').innerText(),'1 / 5');
    assert.match(await $('#wizardBody').innerText(),/操作权限[\s\S]*游戏连接/);
    assert(await $('#wizardLaunch').isEnabled());
    assert.match(await $('#wizardBody').innerText(),/启动 BetterGI-MCP/);
    await shot('wizard_step1_dark');
    if (!preview) {
      // Drive only the connection timers, including a late response from a retired watch.
      const lifecycle = await page.evaluate(async()=>{
        const original = {setInterval,clearInterval,setTimeout,clearTimeout,fetch};
        const intervals = new Map(), deadlines = new Map();
        const probes = [];
        const counts = ()=>[intervals.size,deadlines.size];
        try {
          window.setInterval = (fn,ms)=>ms===2000 ? (intervals.set(fn,fn),fn) : original.setInterval.call(window,fn,ms);
          window.clearInterval = id=>intervals.delete(id) || original.clearInterval.call(window,id);
          window.setTimeout = (fn,ms)=>ms===30000 ? (deadlines.set(fn,fn),fn) : original.setTimeout.call(window,fn,ms);
          window.clearTimeout = id=>deadlines.delete(id) || original.clearTimeout.call(window,id);
          window.fetch = (url,options)=>url==='/api/mcp_status'
            ? new Promise(resolve=>probes.push({resolve,signal:options.signal}))
            : original.fetch.call(window,url,options);
          watchConnection();
          const old = connectionWatch;
          const pending = old.interval();
          await old.interval();
          watchConnection();
          old.timeout();
          probes[0].resolve({ok:true,json:async()=>({available:true})});
          await pending;
          const active = counts();
          document.getElementById('wizardRefresh').click();
          while (busy) await new Promise(resolve=>setTimeout(resolve,10));
          const refreshed = counts();
          watchConnection();
          goToStep(2);
          const moved = counts();
          goToStep(1);
          watchConnection();
          connectionWatch.timeout();
          const timedOut = counts();
          watchConnection();
          window.dispatchEvent(new PageTransitionEvent('pagehide',{persisted:true}));
          return [probes.length,probes[0].signal.aborted,active,refreshed,moved,timedOut,counts()];
        } finally {
          stopWatching();
          Object.assign(window,original);
        }
      });
      assert.deepEqual(lifecycle,[1,true,[1,1],[0,0],[0,0],[0,0],[0,0]]);
      await page.setViewportSize({width:375,height:720});
      assert(await page.evaluate(()=>document.querySelector('main').scrollWidth<=375));
      await page.setViewportSize({width:1280,height:900});
    }
    await page.keyboard.press('Control+1');
    assert(await $('#planner').isHidden());
    await click('#skipWizard');
    await page.reload(); await ready();
    assert(await $('#planner').isVisible() && await $('#wizard').isHidden());
    await click('[data-page=setup]');
    assert(await $('#launchMcp').isVisible() && await $('#launchMcp').isEnabled());
    await shot('setup_fixed_dark');
    if (!preview) {
      assert.equal(await $('#progress b').innerText(),'83%');
      assert.match(await $('#ready').innerText(),/还差 1 项必做/);
      assert.match(await $('#count').innerText(),/5 \/ 6.*2 项可选/);
      await page.evaluate(()=>{env.setup.installed=false;renderChecks();});
      assert(await $('#checks a.download').isVisible());
      assert.equal(await $('#checks button.mcpStart').count(),0);
    }
    await click('#reopenWizard');
    if (!preview) {
      await click('#wizardLaunch');
      assert(await $('#switchDialog').isVisible());
      await click('#retrySwitch');
      assert(await $('#wizardLaunch').isDisabled());
      await page.getByText('已连接',{exact:true}).first().waitFor();
      assert.equal(await $('#wizardLaunch').count(),0);
    }
    await click('#wizardNext');
    assert.equal(await $('#stepCount').innerText(),'2 / 5');
    assert.match(await $('#wizardBody').innerText(),/部分访问[\s\S]*首页「启动」/);
    await click('#wizardRefresh');
    if (!preview) assert.match(await $('#wizardBody').innerText(),/2560×1440/);
    await click('#wizardNext');
    await page.emulateMedia({colorScheme:'light'});
    await $('html[data-theme=light]').waitFor();
    assert.equal(await $('#stepCount').innerText(),'3 / 5');
    await click('[data-provider=openai]');
    assert.equal(await $('#aiModel').inputValue(),'deepseek-flash');
    assert.equal(await $('#modelList option').count(),3);
    await shot('wizard_step3_light');
    if (!preview) {
      await page.setViewportSize({width:375,height:720});
      assert(await page.evaluate(()=>document.querySelector('main').scrollWidth<=375));
      await page.setViewportSize({width:1280,height:900});
    }
    if (!preview) {
      await $('#aiKey').fill('isolated');
      await click('#aiDetect');
      assert.equal(await $('#aiModel').inputValue(),'test-model');
      await click('#aiTest');
      assert.match(await $('#aiStatus').innerText(),/连接成功/);
    }
    await click('#wizardNext');
    await page.emulateMedia({colorScheme:'dark'});
    await $('html[data-theme=dark]').waitFor();
    assert.equal(await $('#stepCount').innerText(),'4 / 5');
    assert.equal(await $('.wizardSteps i.filled').count(),4);
    assert.equal(await $('#wizardTitle').innerText(),'同步你的角色资料');
    assert(await $('#wizard #generateGood.primary').isVisible());
    assert(await $('#wizard #accountMhy.link').isVisible());
    assert((await $('#accountMhy').boundingBox()).y > (await $('#accountGood').boundingBox()).y);
    assert(await $('#wizard #accountGood').isVisible());
    assert.equal(await $('#wizardNext').innerText(),'稍后再同步');
    await shot('wizard_sync_dark');
    await click('#wizardNext');
    assert.equal(await $('#stepCount').innerText(),'5 / 5');
    assert.equal(await $('#wizardTitle').innerText(),'从你的角色中开始');
    await $('.wizardPicks :is(img.loaded,.fallback)').last().waitFor();
    assert.equal(await $('.wizardPicks .avatar').count(),6);
    await shot('wizard_step5_dark');
    if (preview) await click('#wizardNext');
    else {
      await click('#wizardBack');
      await click('#accountMhy');
      await $('#qrImage').waitFor();
      await click('#qrAdvanced summary');
      await $('#cookie').fill('test=discard');
      await page.setViewportSize({width:375,height:720});
      assert(await page.evaluate(()=>document.querySelector('main').scrollWidth<=375));
      await page.setViewportSize({width:1280,height:900});
      await click('#qrClose');
      await click('#wizardBack');
      assert.equal(await $('#aiKey').inputValue(),'');
      await click('#wizardNext');
      assert(await $('#login').isHidden());
      assert.equal(await $('#cookie').inputValue(),'');
      await click('#accountMhy');
      await $('#qrImage').waitFor();
      await click('#qrAdvanced summary');
      await $('#cookie').fill('test=isolated');
      await click('#syncMhy');
      assert.equal(await $('#cookie').inputValue(),'');
      assert.match(await $('#wizard #accountHint').innerText(),/已同步 1 名角色.*100\*\*\*789/);
      assert.equal(await $('#accountMhy').innerText(),'米游社同步');
      assert.equal(await $('#wizardNext.primary').innerText(),'继续');
      await click('#accountMhy');
      await $('#qrImage').waitFor();
      await click('#savedMhy');
      await click('#wizardNext');
      assert.equal(await $('#wizardTitle').innerText(),'从你的角色中开始');
      assert.equal(await $('.wizardPicks button').count(),1);
      assert.match(await $('.wizardPicks button').innerText(),/芙宁娜\s*Lv\. 73/);
      await click('.wizardPicks button:has-text("芙宁娜")');
      assert(await $('#planner').isVisible() && await $('#wizard').isHidden());
      assert.match(await $('#goal').inputValue(),/芙宁娜从73.*天赋 4\/6\/7→.*西风剑从60/);
      assert.equal(await $('#heroes h2').innerText(),'芙宁娜');
      assert(await $('#save').isEnabled());
      await page.reload(); await ready();
      assert.equal(await $('#heroes h2').innerText(),'芙宁娜');
      await click('[data-page=setup]');
      assert.equal(await $('#setup #accountMhy').innerText(),'米游社同步');
      assert.equal(await $('#progress b').innerText(),'100%');
      assert.equal(await $('#launchMcp').count(),0);
      await click('#reopenWizard');
      for (let i=0;i<3;i++) await click('#wizardNext');
      assert.match(await $('#wizard #accountHint').innerText(),/已同步 1 名角色.*100\*\*\*789/);
      await click('#accountMhy');
      await $('#qrImage').waitFor();
      await click('#qrAdvanced summary');
      await $('#cookie').fill('test=discard');
      await click('#qrClose');
      await click('#skipWizard');
      await click('[data-page=setup]');
      assert(await $('#setup #accountMhy').isVisible() && await $('#login').isHidden());
      assert.equal(await $('#cookie').inputValue(),'');
    }
    assert.deepEqual(errors,[]);
    console.log(preview?'OK  已截取引导界面':'OK  五步引导、跳过与重开、冲突重试、连接轮询、模型选择、账号同步与角色持久化');
  } catch (err) {
    console.error(errors,await $('#toast').allTextContents());
    throw err;
  } finally { await browser.close(); }
}
run().catch(err=>{console.error(err);process.exitCode=1;});
