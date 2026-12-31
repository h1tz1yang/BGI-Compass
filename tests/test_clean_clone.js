'use strict';
const {chromium}=require('playwright');
const assert=require('node:assert/strict');
const {url,version}=JSON.parse(require('node:fs').readFileSync(0,'utf8'));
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
        await page.locator('nav .hasUpdate').waitFor();
        await click('[data-page=setup]');
        await page.locator('#updateInstall').waitFor();
        assert.equal(await page.locator('#updateCurrent').innerText(),version);
        assert.equal(await page.locator('#updateNotes img').count(),0);
        assert.match(await page.locator('#updateNotes').innerText(),/<img/);
        await click('#updateInstall');
        assert(await page.locator('#updateDialog').isHidden());
        await page.locator('#updateProgress[value="512"]').waitFor();
        assert.match(await page.locator('#updateStatus').innerText(),/50%/);
        await click('#updateCancel');
        await page.locator('#updater[data-phase=cancelled]').waitFor();
        await click('[data-page=planner]');
        await page.locator('#goal').fill('更新到最新版');
        await click('#preview');
        await page.locator('#updater[data-phase=checked] #updateCheck').waitFor();
        assert.equal(await page.locator('nav .hasUpdate').count(),0);
        assert(await page.locator('#updateInstall').isHidden());
        assert.match(await page.locator('#updateStatus').innerText(),/已是最新版本/);
        assert(await page.locator('#updater').evaluate(e=>e.getBoundingClientRect().bottom<=innerHeight));
        await page.mouse.move(0,0);
        await page.screenshot({path:'_preview/v120_updater_dark.png',animations:'disabled'});
        await click('[data-page=planner]');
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
        await click('[data-page=setup]');
        const qrId='isolated-qr', calls=[];
        const required={status:'verification_required',code:'CAPTCHA_1034',step:'list',expiresIn:120};
        await page.route('**/api/mhy_qr_*',route=>{
            const request=route.request(), name=request.url().split('_').pop();
            const body=request.postDataJSON();
            calls.push([name,body]);
            if(name==='start') return route.fulfill({json:{qrId,expiresIn:2,status:'waiting',
                image:'data:image/svg+xml,%3Csvg xmlns="http://www.w3.org/2000/svg"/%3E'}});
            if(name==='verify') return route.fulfill({json:{status:'verifying',expiresIn:120}});
            if(name==='cancel') return route.fulfill({json:{status:'cancelled'}});
            return route.fulfill({json:required});
        });
        await click('#accountMhy');
        const verify=page.locator('#qrVerify.primary');
        await verify.waitFor();
        assert.equal(await page.locator('#qrStatus').innerText(),'登录已确认，需手动完成官方安全验证');
        assert.equal(await verify.innerText(),'完成验证并重试');
        assert(await page.locator('#qrGood').isVisible() && await page.locator('#qrCancel').isVisible());
        assert(await page.locator('#qrFrame').isHidden());
        assert.deepEqual(calls,[['start',{}],['poll',{qrId}]]);
        await click('#qrVerify');
        await page.locator('#login[data-phase=verifying]').waitFor();
        assert.equal(await verify.innerText(),'重新打开验证页');
        await page.locator('#login[data-phase=verification_required]').waitFor(); // A second 1034 requires another click.
        const cancelled=page.waitForResponse(r=>r.url().endsWith('/api/mhy_qr_cancel'));
        await click('#qrCancel');
        await cancelled;
        assert(await page.locator('#login').isHidden());
        assert.deepEqual(calls.slice(2),[['verify',{qrId}],['poll',{qrId}],['cancel',{qrId}]]);
        assert.deepEqual(errors,[]);
        console.log('Chrome 1280 · 更新蓝点、摘要、下载进度、取消、指令 / 养成 / 活动 / 准备 / 1034 手动验证与重试，零 JS、控制台和 HTTP 错误，零游戏图标请求');
    } finally {await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
