'use strict';
const {chromium}=require('playwright');
const assert=require('node:assert/strict');
const {url}=JSON.parse(require('node:fs').readFileSync(0,'utf8'));
(async()=>{
    const browser=await chromium.launch({channel:'chrome',headless:true});
    const page=await browser.newPage({viewport:{width:1280,height:960},colorScheme:'dark',reducedMotion:'reduce'});
    const errors=[];
    page.on('console',m=>{if(m.type()==='error') errors.push(m.text());});
    page.on('pageerror',e=>errors.push(e.message));
    page.on('response',r=>{if(r.status()>=400) errors.push([r.status(),new URL(r.url()).pathname]);});
    page.on('request',r=>{if(/\/icon\/.*\.png/.test(r.url())) errors.push('unexpected artwork request');});
    page.setDefaultTimeout(9000);
    const click=async selector=>{
        await page.locator(selector).click();
        await page.waitForSelector('main:not([inert])');
    };
    try {
        await page.goto(url);
        await click('#skipWizard');
        await page.locator('#goal').fill('雷神从70级升到90级，天赋166到199，武器渔获90级；香菱从60级升到80级天赋188');
        await click('#preview');
        await page.locator('#heroes .hero').nth(1).waitFor();
        assert.deepEqual(await page.locator('#heroes .avatar .fallback').evaluateAll(nodes=>nodes.map(n=>n.dataset.initial)),['雷','香']);
        await page.locator('#rows .art .fallback').first().waitFor();
        await page.locator('#heroes .weapon .fallback').first().waitFor();
        for(const [id,child] of [['activity','#dates'],['setup','#checks'],['planner','#heroes']]) {
            await click('[data-page='+id+']');
            await page.locator('#'+id+' '+child).waitFor();
            assert((await page.locator(child).innerText()).trim());
            assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
        }
        await page.locator('html[data-theme=dark]').waitFor();
        await page.mouse.move(0,0);
        await page.evaluate(()=>Promise.all([...document.images].filter(i=>i.src).map(i=>i.decode())));
        await page.screenshot({path:'_preview/v100_clean_clone_dark.png',animations:'disabled'});
        assert.deepEqual(errors,[]);
        console.log('Chrome 1280 · 养成 / 活动 / 准备，零 JS、控制台和 HTTP 错误，零游戏图标请求');
    } finally {await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
