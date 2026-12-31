'use strict';
const {chromium}=require('playwright');
const assert=require('node:assert/strict');
const {url}=JSON.parse(require('node:fs').readFileSync(0,'utf8'));
(async()=>{
  const browser=await chromium.launch({channel:'chrome',headless:true});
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
    assert(await $('.goodMissing .primary').isVisible());
    assert.ok(await $('#latestBag').isVisible());
    await click('[data-page=activity]');
    await $('.training.pick').first().waitFor();
    assert.equal(await $('.theaterCount strong').innerText(),'当前 19 / 22 人 · 还差 3 人');
    assert.equal(await $('.training.pick').count(),3);
    await shot('theater_light');
    const clock=await page.evaluate(()=>{
      const saved=dates;
      const start='2026-12-20T04:00:00+08:00', end='2026-12-27T20:00:00Z';
      const window={begin:start,end}, reset=Date.parse(end);
      try {
        dates=[saved[0],{begin:start,end:'2027-01-26T04:00:00+08:00'},window];
        return [dateLabel(end),countdown(window,reset-86400000),countdown(window,reset-1),
          countdown(window,reset),countdown({begin:'',end:''},reset),
          stygianStatus(reset-900001).canRun,stygianStatus(reset-900000).canRun,
          stygianStatus(reset).live];
      } finally { dates=saved; }
    });
    assert.deepEqual(clock,['2026.12.28 04:00','剩余 1 天','剩余 1 分钟','已结束 · 待更新','暂无排期',true,false,false]);
    assert.match(await $('.training.pick .cost').first().innerText(),/原粹.*\s+只差 2 级/);
    for (const n of [8,12,16,22]) {
      await click('.tierSwitch button:has-text("'+n+'")');
      await $('.theaterCount strong').waitFor();
      assert.match(await $('.theaterCount strong').innerText(),new RegExp((n<16?22:19)+' / '+n+' 人'));
      assert.match(await $('.theaterCount small').innerText(),new RegExp((n<16?60:70)+' 级'));
      if (n!==22) {
        await click('.theaterCount button');
        await $('.theaterCount strong').waitFor();
        assert.ok((await $('.theaterCount strong').innerText()).includes(' / '+(n+2)+' 人'));
      }
    }
    await click('#groups .primary');
    assert.equal(await $('#heroes .hero').count(),4);
    await click('[data-page=activity]');
    await $('.training').first().waitFor();
    assert.equal(await $('.training button:disabled').count(),3);
    assert.equal(await $('#groups .primary').count(),0);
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
    assert.equal(await $('#fightStatus').innerText(),'已匹配');
    assert.match(await $('#fightName').innerText(),/今日队伍/);
    assert(await $('#fightAction').isHidden());
    await click('.check:has-text("地方特产路线") button');
    await click('.check:has-text("敌人与魔物路线") button');
    assert.equal(await $('.check:has-text("已覆盖")').count(),2);
    assert.match(await $('#toast').textContent(),/官方仓库下载 1 条/);
    await click('[data-page=planner]');
    const observations=calls.filter(x=>x==='/api/observe').length;
    assert.deepEqual(await $('#resins button').allTextContents(),
      ['1 次 · 40 原粹','1 浓缩（60）','2 次 · 80','3 次 · 120','4 次 · 160','5 次 · 200']);
    assert.equal(await $('#original').getAttribute('aria-pressed'),'true');
    for(const width of [760,960,1280]) {
      await page.setViewportSize({width,height:850});
      await click('[data-rounds="5"]');
      const layout=await page.evaluate(()=>{
        const box=e=>e.getBoundingClientRect();
        const buttons=[...document.querySelectorAll('#resins button')];
        const controls=[...document.querySelectorAll('#dock .wrap > :not([hidden])')];
        const dock=box(document.querySelector('#dock .wrap'));
        const inside=(r,b)=>r.left>=b.left && r.right<=b.right && r.top>=b.top && r.bottom<=b.bottom;
        const overlap=(a,b)=>a.left<b.right && a.right>b.left && a.top<b.bottom && a.bottom>b.top;
        return {
          rows:new Set(buttons.map(e=>box(e).top)).size,
          clipped:buttons.filter(e=>e.scrollWidth>e.clientWidth+1 || !inside(box(e),box(e.parentNode))).map(e=>e.innerText),
          blocked:controls.filter((e,i)=>!inside(box(e),dock) ||
            controls.slice(i+1).some(f=>overlap(box(e),box(f)))).map(e=>e.id||e.className),
          visible:dock.bottom<=innerHeight && dock.left>=0 && dock.right<=innerWidth
        };
      });
      console.log('Chrome',width,layout);
      assert.deepEqual(layout,{rows:1,clipped:[],blocked:[],visible:true});
      await shot('dock_'+width);
    }
    await page.setViewportSize({width:1280,height:980});
    for(const rounds of [1,2,3,5]) {
      await click(rounds===1?'#original':'[data-rounds="'+rounds+'"]');
      await click('#run');
      assert.match(await $('#reviewFight').innerText(),/今日队伍（已匹配）/);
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
