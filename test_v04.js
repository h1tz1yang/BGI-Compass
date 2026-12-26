'use strict';
const {chromium}=require('playwright');
const assert=require('node:assert/strict');
const {url}=JSON.parse(require('node:fs').readFileSync(0,'utf8'));
(async()=>{
  const browser=await chromium.launch({headless:true});
  const page=await browser.newPage({viewport:{width:1280,height:940},colorScheme:'light',reducedMotion:'reduce'});
  const errors=[],calls=[];
  page.on('pageerror',e=>errors.push(e.message));
  page.setDefaultTimeout(8000);
  await page.route('**/*',r=>{
    const target=new URL(r.request().url());
    if(target.origin!==new URL(url).origin) return r.abort();
    calls.push(target.pathname);
    return r.continue();
  });
  const $=s=>page.locator(s);
  const ready=()=>page.waitForSelector('main:not([inert])');
  const click=async s=>{await $(s).first().click(); await ready();};
  const command=async text=>{await $('#goal').fill(text);await click('#preview');};
  async function capture(name){
    await page.mouse.move(10,10);
    await page.evaluate(()=>Promise.all([...document.images].map(i=>i.decode().catch(()=>{}))));
    await page.screenshot({path:'_preview/v04_'+name+'.png',animations:'disabled'});
  }
  try {
    await page.goto(url); await ready();
    await command('最近不知道练谁');
    assert.equal(await $('.planCard').count(),3);
    assert.equal(await $('#quickReplies button').count(),3);
    assert(await $('#run').isDisabled());
    await capture('nl_options_dark');
    await page.setViewportSize({width:390,height:850});
    assert(await $('#interpretation').evaluate(e=>e.scrollWidth<=e.clientWidth+1));
    await page.setViewportSize({width:1280,height:940});
    await click('#quickReplies button');
    assert.equal(await $('[data-rounds="2"]').getAttribute('aria-pressed'),'true');
    await command('最近不知道练谁');
    await click('.planCard:nth-child(2)');
    assert.deepEqual(await $('#heroes h2').allTextContents(),['行秋','香菱']);
    assert.equal(await $('[data-rounds="3"]').getAttribute('aria-pressed'),'true');
    assert.equal(calls.filter(p=>p==='/api/apply_option').length,1);
    await command('最近不知道练谁');
    await command('选第一个，再把体力改成120');
    assert.deepEqual(await $('#heroes h2').allTextContents(),['雷电将军']);
    await command('加上采集');
    assert(await $('#collect').isChecked());
    await click('#collect');
    await click('[data-page=setup]');
    assert.equal(await $('#fightStatus').innerText(),'部分匹配');
    await click('[data-page=planner]');
    await click('#run');
    assert.match(await $('#reviewFight').innerText(),/根据队伍自动选择/);
    assert.match(await $('#reviewCost').innerText(),/120/);
    await click('#agree'); await click('#approve');
    await $('#runResult[data-kind=resin_uncertain]').waitFor();
    assert.match(await $('#runResult').innerText(),/人工核对/);
    assert.equal(calls.filter(p=>p==='/api/execute').length,1);
    await click('#theme');
    await click('[data-page=setup]');
    await click('#generateFight');
    assert.equal(await $('html').getAttribute('data-theme'),'light');
    assert.match(await $('#draftScript').innerText(),/attack\(4\)/);
    await $('#toast .notice').last().waitFor({state:'hidden'});
    await capture('fight_heal_light');
    await click('#installFight');
    assert.equal(await $('#fightStatus').innerText(),'已匹配');
    await click('[data-page=planner]'); await click('#run');
    assert.match(await $('#reviewFight').innerText(),/Compass-雷电将军/);
    await click('#cancel');
    assert.equal(calls.filter(p=>p==='/api/execute').length,1);
    assert.deepEqual(errors,[]);
    console.log('OK  方案卡、快捷追问、连续调整、单次确认、树脂熔断、策略预览安装与回读');
  } catch(e){
    console.error(await $('#toast,#aiSummary,#fightName').allTextContents(),errors);
    throw e;
  } finally {await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
