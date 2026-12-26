'use strict';
const {chromium}=require('playwright');
const assert=require('node:assert/strict');
const {url}=JSON.parse(require('node:fs').readFileSync(0,'utf8'));
(async()=>{
  const browser=await chromium.launch({headless:true});
  const page=await browser.newPage({viewport:{width:1280,height:980},colorScheme:'light',reducedMotion:'reduce'});
  const errors=[], calls=[];
  page.on('pageerror',e=>errors.push(e.message));
  page.on('request',r=>calls.push(new URL(r.url()).pathname));
  page.setDefaultTimeout(10000);
  const $=s=>page.locator(s);
  const ready=()=>page.waitForSelector('main:not([inert])');
  const click=async s=>{await $(s).first().click(); await ready();};
  async function shot(name) {
    await page.mouse.move(0,0);
    await page.evaluate(()=>Promise.all([...document.images].map(img=>img.decode().catch(()=>{}))));
    await page.screenshot({path:'_preview/compass_'+name+'.png',animations:'disabled'});
  }
  try {
    await page.goto(url); await ready();
    assert.equal(await page.title(),'BGI Compass');
    assert.ok(await $('#refreshProgress').isVisible());
    await click('#refreshProgress');
    await $('#syncTime:has-text("已刷新")').waitFor();
    assert.ok(await $('#latestBag').isVisible());
    await click('[data-page=activity]');
    await $('.training.pick').first().waitFor();
    assert.equal(await $('.theaterCount strong').innerText(),'当前 19 / 22 人 · 还差 3 人');
    assert.equal(await $('.training.pick').count(),3);
    await shot('theater_light');
    for (const n of [10,14,18,22]) {
      await click('.tierSwitch button:has-text("'+n+'")');
      await $('.theaterCount strong').waitFor();
      assert.match(await $('.theaterCount strong').innerText(),new RegExp('19 / '+n+' 人'));
    }
    await click('#groups .primary');
    assert.equal(await $('#heroes .hero').count(),4);
    await click('#toast button:has-text("撤回")');
    assert.equal(await $('#heroes .hero').count(),1);
    await page.emulateMedia({colorScheme:'dark'});
    await click('[data-page=setup]');
    await $('.check button:has-text("自动备齐")').first().waitFor();
    await page.evaluate(()=>document.querySelector('main').scrollTo(0,0));
    await shot('setup_dark');
    assert.equal(await $('.check button:has-text("切到 BetterGI")').count(),2);
    await click('.check button:has-text("切到 BetterGI")');
    await $('#ready:has-text("已准备就绪")').waitFor();
    await click('.check:has-text("地方特产路线") button');
    await click('.check:has-text("敌人与魔物路线") button');
    assert.equal(await $('.check:has-text("已覆盖")').count(),2);
    await click('[data-page=planner]');
    const observations=calls.filter(x=>x==='/api/observe').length;
    assert.deepEqual(await $('#resins button').allTextContents(),
      ['1 次 · 40 原粹','1 浓缩（60）','2 次 · 80','3 次 · 120','4 次 · 160']);
    for(const rounds of [1,2,3]) {
      await click(rounds===1?'#original':'[data-rounds="'+rounds+'"]');
      await click('#run');
      assert.equal(await $('#reviewSteps li').count(),rounds);
      assert.equal(await $('#reviewCost').innerText(),'本次上限 · '+rounds*40+' 点原粹树脂');
      await click('#cancel');
    }
    await click('[data-rounds="4"]');
    await click('#collect'); await click('#run');
    assert.equal(await $('#reviewSteps li').count(),6);
    assert.match(await $('#reviewCost').innerText(),/160 点原粹/);
    const steps=await $('#reviewSteps li').allTextContents();
    assert(steps.slice(0,4).every(t=>t.endsWith(' · 40 原粹')));
    assert(steps.slice(4).every(t=>t.endsWith(' · 0 体力')));
    assert.ok(await $('#approve').isDisabled());
    await click('#agree');
    await $('#toast .notice').last().waitFor({state:'hidden'});
    await shot('planner_dark');
    assert.equal(calls.filter(x=>x==='/api/observe').length,observations);
    assert.ok(!calls.includes('/api/execute'));
    const afterTask=page.waitForRequest(r=>r.url().endsWith('/api/progress'));
    await click('#approve');
    await afterTask;
    assert.match(await $('#toast').textContent(),/第 2\/6 步暂停/);
    assert.equal(await $('#original').getAttribute('aria-pressed'),'true');
    await click('[data-page=setup]');
    await click('#reopenWizard');
    for (let i=1;i<=2;i++) {
      for (const label of ['操作权限','游戏连接'])
        assert.match(await $('#wizardBody .wizardRow:has-text("'+label+'")').innerText(),/✓.*|已就绪/);
      await click('#wizardNext');
    }
    assert.deepEqual(errors,[]);
    console.log('OK  Compass 19/22、四档难度、批量加入和撤回、自动感应、按需导入、六步确认和熔断');
  } finally {await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
