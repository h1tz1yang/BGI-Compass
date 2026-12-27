'use strict';
const {chromium} = require('playwright');
const assert = require('node:assert/strict');
const {url,goal,strategy} = JSON.parse(require('node:fs').readFileSync(0,'utf8'));

(async()=>{
  const browser = await chromium.launch({channel:'chrome',headless:true});
  const page = await browser.newPage({viewport:{width:1280,height:940},reducedMotion:'reduce'});
  const errors=[],calls=[];
  page.on('pageerror',e=>errors.push(e.message));
  page.on('console',m=>{ if (m.type()==='error') errors.push(m.text()); });
  page.on('request',r=>calls.push(new URL(r.url()).pathname));
  const $=s=>page.locator(s);
  const ready=()=>page.waitForSelector('main:not([inert])');
  const click=async s=>{await $(s).click(); await ready();};
  const command=async text=>{await $('#goal').fill(text);await click('#preview');};
  page.setDefaultTimeout(9000);
  try {
    await page.goto(url); await ready();
    await command(goal);
    await command('帮我配个挂机队');
    await $('#afkCards button:disabled').first().waitFor();
    assert.equal(await $('#afkCards .afkCard').count(),3);
    assert.equal(await $('#afkCards .afkMember').count(),12);
    await click('#subscribeFight');
    await click('[data-page=planner]');
    await command('自动备齐路线');
    assert.equal(await $('.check:has-text("已覆盖")').count(),2);
    await click('[data-page=planner]');
    await command('推荐自动战斗配队');
    await click('.afkCard:first-child button');
    assert.equal(await $('#fightStatus.ok').innerText(),'已匹配');
    assert.match(await $('#fightTeam').innerText(),/当前挂机配队/);
    const team=await $('#fightTeam>span').allTextContents();
    assert.equal(team.length,4);
    assert((await $('#fightName').innerText()).includes(strategy));
    await click('[data-page=planner]');
    await command('自动配队');
    await $('#toast').waitFor({state:'hidden'});
    for (const theme of ['dark','light']) {
      if (theme==='light') { await click('#theme'); await click('#theme'); }
      assert.equal(await $('html').getAttribute('data-theme'),theme);
      await page.evaluate(()=>document.querySelector('main').scrollTo(0,0));
      await page.mouse.move(1,1);
      await page.evaluate(()=>Promise.all([...document.images].map(i=>i.decode().catch(()=>{}))));
      await page.screenshot({path:'_preview/v09_afk_team_'+theme+'.png',animations:'disabled'});
    }
    for (const width of [760,960,1280]) {
      await page.setViewportSize({width,height:940});
      assert(await page.evaluate(()=>[...document.querySelectorAll('#afk,.afkCard,.afkFaces')]
        .every(e=>e.scrollWidth<=e.clientWidth+1)));
    }
    await click('[data-page=planner]');
    for (const rounds of [1,5]) {
      await click(rounds===1?'#original':'[data-rounds="5"]');
      await click('#run');
      await $('#review').waitFor();
      const description=await $('#reviewFight').innerText();
      assert(description.includes(team.join('、')) && description.includes(strategy),description);
      assert.equal(await $('#reviewCost').innerText(),'本次上限 · '+rounds*40+' 点原粹树脂');
      assert(await $('#approve').isDisabled());
      await click('#cancel');
    }
    assert(!calls.includes('/api/execute'));
    assert.equal(calls.filter(c=>c==='/api/fight_adopt').length,1);
    assert.deepEqual(errors,[]);
    console.log('OK  Chrome · 空配置、三条配队指令、订阅、两类路线、四人队、40/200 原粹确认、双主题，零 JS 错误');
  } catch (e) {
    console.error(errors,await $('#toast,#afkHint,#aiSummary').allTextContents(),calls.slice(-12));
    throw e;
  } finally { await browser.close(); }
})().catch(e=>{console.error(e);process.exitCode=1;});
