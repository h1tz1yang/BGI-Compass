'use strict';
const {chromium} = require('playwright');
const assert = require('node:assert/strict');
const {url,good,target,cookie,shots} = JSON.parse(require('node:fs').readFileSync(0,'utf8'));

async function run() {
  const browser = await chromium.launch({channel:process.env.BROWSER_CHANNEL || 'chrome',headless:true});
  const page = await browser.newPage({viewport:{width:1280,height:900},colorScheme:'dark',reducedMotion:'reduce'});
  const errors = [];
  let qrPolls = 0;
  page.on('request',request=>{
    if (request.url().endsWith('/api/mhy_qr_poll')) qrPolls++;
    if (!request.url().startsWith(new URL(url).origin+'/') && !request.url().startsWith('data:')) errors.push('非本地请求');
  });
  page.on('response',async response=>{
    if (response.url().includes('/api/mhy_qr_')) {
      const raw = await response.text().catch(()=>'');
      if (/isolated-demo-|ltoken_v2|ltmid_v2|stoken|game_token|cookie_token|DROP_SECRET/.test(raw)) errors.push('响应包含凭据');
    }
  });
  page.on('pageerror',e=>errors.push(e.message));
  page.on('console',m=>{
    if (m.type()!=='error') return;
    const url=m.location().url;
    if (/\/api\/(good_scan|good_latest)$/.test(url) && m.text().includes('400 (Bad Request)')) return;
    errors.push(url+' '+m.text());
  });
  page.setDefaultTimeout(7000);
  const $ = selector=>page.locator(selector);
  const ready = ()=>page.waitForSelector('main:not([inert])');
  const click = async selector=>{ await $(selector).click(); await ready(); };
  const focused = selector=>$(selector).first().evaluate(e=>document.activeElement===e);
  async function cycle(first,last) {
    await $(first).first().focus();
    await page.keyboard.press('Shift+Tab');
    assert(await focused(last),'反向循环应停在 '+last);
    await page.keyboard.press('Tab');
    assert(await focused(first),'正向循环应回到 '+first);
  }
  const shot = async name=>{
    if (!shots || (process.env.REVIEW_ONLY && name!=='good_review_dark')) return;
    await page.mouse.move(0,0);
    await page.evaluate(()=>Promise.all([...document.images].map(i=>i.decode().catch(()=>{}))));
    await page.screenshot({path:'_preview/'+name+'.png',animations:'disabled'});
  };
  good.artifacts = ['flower','plume','sands','goblet','circlet'].map((slotKey,i)=>({
    slotKey,location:'RaidenShogun',rarity:5,level:20,
    setKey:i===3?'GladiatorsFinale':'EmblemOfSeveredFate',
    mainStatKey:['hp','atk','enerRech_','electro_dmg_','critRate_'][i],
    substats:[
      {key:i===4?'atk_':'critRate_',value:[7.8,10.5,6.6,7.0,9.9][i],rolls:1},
      {key:'critDMG_',value:[21.8,14.0,20.2,18.7,24.9][i],rolls:2},
      {key:i===2?'atk_':'enerRech_',value:[11.0,5.8,9.3,10.4,11.7][i],rolls:1},
      {key:i===1?'hp':'atk',value:[19,239,16,18,19][i]}
    ]
  }));
  const sync = async ()=>{
    await $('#accountFile').setInputFiles({name:'account.json',mimeType:'application/json',buffer:Buffer.from(JSON.stringify(good))});
    await ready();
    assert.match(await $('#toast').innerText(),/已同步 6 名角色、2 项材料/);
  };
  const models = async ()=>{
    await click('[data-provider=openai]');
    await click('#aiDetect');
    assert.equal(await $('#aiModel').inputValue(),'deepseek-flash');
    assert.match(await $('#aiStatus').innerText(),/检测到 2 个模型/);
    assert.deepEqual(await $('#modelList option').allTextContents(),['deepseek-flash','deepseek-chat']);
    await $('#modelList').selectOption('deepseek-chat');
    assert.equal(await $('#aiModel').inputValue(),'deepseek-chat');
    await $('#aiModel').fill('custom-model');
    await $('#modelList').selectOption('deepseek-flash');
    assert.equal(await $('#aiModel').inputValue(),'deepseek-flash');
  };
  try {
    await page.goto(url); await ready();
    await click('#wizardPaths input[value=game]');
    await click('#wizardNext');
    assert.match(await $('#wizardLaunch').innerText(),/一键安装 BetterGI-MCP/);
    assert.match(await $('#wizardLaunch').innerText(),/BetterGI-MCP.*|安装位置/);
    await shot('wizard_install_dark');
    await click('#wizardLaunch button');
    const suggested = await $('#destination').inputValue();
    assert.match(suggested,/BetterGI-MCP(?:-Compass)?$/);
    assert.doesNotMatch(suggested,/^E:\\BetterGI-MCP$/i);
    await click('#installBack');
    await click('#skipWizard');
    assert.equal(await $('#emptyAction.primary').innerText(),'同步我的角色');
    await click('#emptyAction');
    assert(await focused('#generateGood'));
    await click('#latestAccount');
    assert(await focused('#account .goodMissing .primary'));
    const chooser = page.waitForEvent('filechooser');
    await click('#account .goodMissing .primary');
    const input = await chooser;
    assert.equal(await input.element().getAttribute('id'),'accountFile');
    await input.setFiles([]);
    await $('#account').scrollIntoViewIfNeeded();
    await shot('setup_account_dark');
    assert(await $('#generateGood.primary').isVisible());
    assert((await $('#accountMhy').boundingBox()).y > (await $('#accountGood').boundingBox()).y);
    await click('#generateGood');
    await $('#scanStatus:has-text("未连接")').waitFor();
    assert(await $('#scanFile').isVisible() && await $('#scanLatest').isVisible());
    await cycle('#scanClose','#scanFile');
    await click('#scanConnect');
    assert(await focused('#checks .installBox button'));
    assert.equal(await $('#planNext').innerText(),'返回角色同步');
    await click('#planNext');
    assert(await focused('#generateGood'));
    await page.route('**/api/mhy_qr_start',r=>r.fulfill({json:{status:'error',message:'安全验证（1034）'}}),{times:1});
    await click('#accountMhy');
    await $('#qrStatus:has-text("1034")').waitFor();
    assert(await focused('#qrClose'));
    await cycle('#qrClose','#qrAdvanced summary');
    await click('#qrGood');
    await $('#scanStatus:has-text("未连接")').waitFor();
    assert(await $('#login').isHidden());
    await page.keyboard.press('Escape');
    await $('#scanner').waitFor({state:'hidden'});
    assert(await page.evaluate(()=>scanSession===null));
    assert(await focused('#generateGood') || await focused('#accountMhy'));
    await page.route('**/api/good_scan',r=>r.fulfill({json:{observation:{kind:'material',name:'摩拉',quantity:3}}}),{times:1});
    await click('#generateGood');
    await $('#scanReview:enabled').waitFor();
    await click('#scanReview');
    await cycle('#scanClose','#scanFile');
    await page.keyboard.press('Escape');
    assert(await page.evaluate(()=>scanSession===null));
    assert(await focused('#generateGood'));
    assert.match(await $('#scanDraft').innerText(),/1 项待核对/);
    await click('#resumeScan');
    const held = $('#scanRows label:has-text("持有数量") input');
    assert.equal(await held.inputValue(),'3');
    await held.fill('31');
    await click('#scanClose');
    const refused = page.waitForEvent('dialog').then(async d=>{
      assert.match(d.message(),/未导入的扫描结果/);
      await d.dismiss();
    });
    await click('#exit'); await refused;
    await page.route('**/api/good_scan',r=>r.fulfill({json:{observation:{kind:'material',name:'摩拉',quantity:42}}}),{times:1});
    await click('#generateGood');
    await $('#scanReview:enabled').waitFor();
    await click('#scanCancel');
    assert.equal(await $('#draftChoice option').count(),2);
    await $('#draftChoice').selectOption('1');
    await click('#resumeScan');
    assert.equal(await held.inputValue(),'31');
    await click('#scanRows .scanHeading button');
    await click('#scanCancel');
    assert.equal(await $('#draftChoice option').count(),1);
    await click('#resumeScan');
    assert.equal(await held.inputValue(),'42');
    await click('#scanRows .scanHeading button');
    await click('#scanCancel');
    assert(await $('#scanDraft').isHidden());
    const autoRow = (name,quantity,review=[])=>({kind:'material',name,quantity,review});
    const autoBatch = [autoRow('摩拉',160),autoRow('大英雄的经验',null,['quantity'])];
    for (const key of ['F12','Escape','close','statusError']) {
      await page.route('**/api/auto_start',r=>r.fulfill({json:{observations:autoBatch,done:false,tab:'mora',tabs:['development']}}),{times:1});
      await page.route('**/api/auto_cancel',r=>r.fulfill({json:{observations:[autoRow('绝云椒椒',40,['quantity'])],done:true,message:'已停止扫描'}}),{times:1});
      if (key==='statusError') await page.evaluate(()=>{
        const original=window.fetch;
        window.fetch=function(url,...args) {
          if (url!=='/api/auto_status') return original.call(window,url,...args);
          window.fetch=original;
          return Promise.resolve(new Response(JSON.stringify({error:'状态读取失败'}),{status:400}));
        };
      });
      await click('#autoBag');
      if (key!=='statusError') await $('#scanCount:has-text("2 项材料")').waitFor();
      if (key==='close') {
        await click('#scanClose');
        await $('#scanDraft').waitFor();
        assert(await focused('#autoBag'));
        await click('#resumeScan');
      } else if (key!=='statusError') await page.keyboard.press(key);
      await $('#scanImport').waitFor();
      if (key==='statusError') assert.match(await $('#scanGuide').innerText(),/状态读取失败/);
      assert.equal(await $('#scanRows section').count(),3);
      assert.match(await $('#scanIssues').innerText(),/2 \/ 3 项异常/);
      await click('#scanOnly');
      assert.equal(await $('#scanRows section:visible').count(),2);
      await click('#scanNext');
      assert(await focused('#scanRows [aria-label="大英雄的经验"] input'));
      await click('#scanNext');
      assert(await focused('#scanRows [aria-label="绝云椒椒"] input'));
      await click('#scanNext');
      assert(await focused('#scanRows [aria-label="大英雄的经验"] input'));
      await $('#scanRows [aria-label="大英雄的经验"] input').fill('19');
      await click('#scanNext');
      assert.equal(await $('#scanRows section:visible').count(),1);
      await click('#scanCancel');
      assert.match(await $('#scanDraft').innerText(),/3 项待核对/);
      await click('#resumeScan');
      assert.equal(await $('#scanRows [aria-label="大英雄的经验"] input').inputValue(),'19');
      for (let i=0;i<3;i++) await click('#scanRows section:first-child button');
      await click('#scanCancel');
      assert(await $('#scanDraft').isHidden());
    }
    console.log('OK  关闭与急停保留结果，异常筛选与循环定位，恢复已修改的数量');
    const frames = [
      {kind:'level',name:'芙宁娜',level:80,cap:90},
      {kind:'talent',name:'芙宁娜',talents:[6,8,9]},
      {kind:'weapon',name:'芙宁娜',weapon:'西风剑',level:70,cap:80,refinement:3,review:['weapon','weaponLevel']},
      {kind:'material',name:'大英雄的经验',quantity:105,review:['name','quantity']}
    ];
    await page.route('**/api/good_scan',r=>r.fulfill({json:{observation:frames.shift()}}),{times:frames.length});
    await click('#generateGood');
    await $('#scanCount:has-text("1 名角色 · 1 项材料")').waitFor();
    await click('#scanReview');
    await $('#scanRows label:has-text("命座") input').fill('0');
    await $('#scanRows label:has-text("锁定") select').selectOption('false');
    const headings = await $('#scanRows .scanHeading').allTextContents();
    assert.match(headings[1],/西风剑需核对 · 名称、等级/);
    assert.match(headings[2],/大英雄的经验需核对 · 名称、持有数量/);
    const player = await $('#scanRows label:has-text("角色等级") input').boundingBox();
    const weapon = await $('#scanRows label:has-text("武器等级") input').boundingBox();
    const title = await $('#scanRows .scanHeading:has-text("西风剑") b').boundingBox();
    assert.equal(player.x,weapon.x);
    assert.equal(player.x,title.x);
    assert(title.y+title.height < weapon.y);
    assert.equal(await $('#scanRows label.scanCheck').count(),2);
    assert.equal(await $('#scanRows label:has-text("武器等级") input').getAttribute('min'),'70');
    assert.equal(await $('#scanRows label:has-text("角色等级") input').getAttribute('max'),'90');
    await shot('good_review_dark');
    const material = $('#scanRows label:has-text("持有数量") input');
    await material.fill('106');
    await material.press('Enter');
    await ready();
    assert(await $('#scanner').isVisible());
    await click('#scanLatest');
    assert(await focused('#scanFile.primary'));
    const scanChooser = page.waitForEvent('filechooser');
    await click('#scanFile');
    await (await scanChooser).setFiles([]);
    assert.equal(await material.inputValue(),'106');
    assert(await $('#scanReview').isHidden());
    await page.route('**/api/good_scan',r=>r.fulfill({json:{duplicate:true,
      observation:{kind:'material',name:'大英雄的经验',quantity:105,review:['name','quantity']}}}),{times:1});
    await click('#scanRetry');
    await $('#scanStatus:has-text("已跳过重复识别")').waitFor();
    await click('#scanReview');
    assert.equal(await material.inputValue(),'106');
    const download = page.waitForEvent('download');
    await click('#scanImport');
    const file = await download;
    const snapshot = JSON.parse(require('node:fs').readFileSync(await file.path(),'utf8'));
    assert.equal(snapshot.materials.HerosWit,106);
    assert(!JSON.stringify(snapshot).includes('review'));
    assert.deepEqual(snapshot.characters[0].talent,{auto:6,skill:8,burst:9});
    assert.deepEqual(snapshot.weapons[0],{key:'FavoniusSword',location:'Furina',level:70,ascension:5,refinement:3,lock:false});
    assert(await $('.goodMissing').isHidden());
    await click('#accountNext');
    assert(await focused('#find'));
    await cycle('#picker .close','#grid button:last-child');
    await page.keyboard.press('Escape');
    assert.equal(await $('#emptyAction.primary').innerText(),'选择养成角色');
    await click('#emptyAction');
    assert(await focused('#find'));
    await page.keyboard.press('Escape');
    await click('#toast button:has-text("撤回")');
    assert.equal(await $('#emptyAction').innerText(),'同步我的角色');
    await $('#goal').fill('最近不知道练谁');
    await click('#preview');
    await click('#planOptions button:has-text("同步账号角色")');
    assert(await focused('#generateGood'));
    await sync();
    assert.equal(await $('#accountNext').innerText(),'按原话重新规划');
    await click('#accountNext');
    assert.equal(await $('#goal').inputValue(),'最近不知道练谁');
    assert(await $('#planOptions .applyLabel').count()>=2);
    await click('#toast button:has-text("撤回")');
    assert.equal(await $('#planOptions button').count(),0);
    await click('#emptyAction');
    await click('#checks .installBox button');
    await $('#destination').fill(target);
    await click('#installOK');
    await $('#launchMcp').waitFor();
    await ready();
    assert.equal(await $('#launchMcp').innerText(),'启动 BetterGI-MCP');
    await models();
    await click('#accountMhy');
    await $('#qrImage').waitFor();
    assert(await $('#cookie').isHidden());
    assert.match(await $('#qrImage').getAttribute('src'),/^data:image\/svg\+xml;base64,/);
    await $('#qrRetry').waitFor();
    assert.match(await $('#qrStatus').innerText(),/已过期/);
    assert(await $('#qrGood').isVisible());
    await click('#qrRetry');
    await $('#qrImage').waitFor();
    assert.equal(await $('#qrStatus').innerText(),'等待扫码');
    await shot('mhy_qr_dark');
    await $('#qrStatus:has-text("已扫码")').waitFor();
    await $('#qrStatus:has-text("正在同步角色")').waitFor();
    await $('#qrStatus:has-text("已同步 1 名角色")').waitFor();
    await $('#login').waitFor({state:'hidden'});
    assert.match(await $('#accountHint').innerText(),/100\*\*\*789/);
    await click('#clearMhy');
    await click('#accountMhy');
    await $('#qrImage').waitFor();
    const cancelled = page.waitForResponse(r=>r.url().endsWith('/api/mhy_qr_cancel'));
    await page.keyboard.press('Escape');
    await $('#login').waitFor({state:'hidden'});
    await cancelled;
    const count = qrPolls;
    await page.waitForTimeout(1700);
    assert.equal(qrPolls,count);
    assert.equal(await $('#qrImage').getAttribute('src'),null);
    await click('#accountMhy');
    await $('#qrImage').waitFor();
    await click('#qrAdvanced summary');
    await $('#cookie').fill(cookie);
    await click('#syncMhy');
    assert.equal(await $('#cookie').inputValue(),'');
    assert.match(await $('#accountHint').innerText(),/100\*\*\*789/);
    await click('#clearMhy');
    assert(await $('#clearMhy').isHidden());
    await sync();
    await click('#toast button:has-text("撤回")');
    assert.match(await $('#accountHint').innerText(),/已同步 1 名角色/);
    await sync();
    await click('[data-page=activity]');
    assert.equal(await $('#pool input').count(),6);
    assert.equal(await $('#pool input[aria-label="雷电将军等级"]').inputValue(),'78');
    await $('#pool input[aria-label="雷电将军等级"]').fill('76');
    await click('#poolSync');
    assert(await $('#accountGood').isVisible());
    assert(await focused('#generateGood'));
    assert.equal(await $('#accountNext').innerText(),'返回角色池');
    await click('#accountNext');
    assert(await focused('#poolAdd'));
    await click('#poolSync');
    await click('#reopenWizard');
    await click('#wizardNext');
    await click('#wizardNext');
    await models();
    await click('#wizardNext');
    assert.equal(await $('#stepCount').innerText(),'4 / 5');
    await click('#generateGood');
    await click('#scanConnect');
    assert.equal(await $('#stepCount').innerText(),'2 / 5');
    assert.equal(await $('#wizardNext').innerText(),'返回角色同步');
    await click('#wizardNext');
    assert.equal(await $('#stepCount').innerText(),'4 / 5');
    assert.match(await $('#wizard #accountHint').innerText(),/已同步 6 名角色/);
    assert.equal(await $('#accountMhy').innerText(),'米游社同步');
    assert(await $('#wizard #generateGood.soft').isVisible());
    assert.equal(await $('#wizardNext').innerText(),'选择角色');
    const subset = {format:'GOOD',characters:good.characters.slice(-2)};
    await $('#wizard #accountFile').setInputFiles({name:'subset.json',mimeType:'application/json',buffer:Buffer.from(JSON.stringify(subset))});
    await ready();
    assert.match(await $('#accountHint').innerText(),/已同步 2 名角色/);
    await click('#wizardNext');
    assert.equal(await $('.wizardPicks button').count(),2);
    await click('#toast button:has-text("撤回")');
    assert.equal(await $('.wizardPicks button').count(),6);
    assert.equal(await $('#stepCount').innerText(),'5 / 5');
    await page.emulateMedia({colorScheme:'light'});
    await $('html[data-theme=light]').waitFor();
    await $('.wizardPicks :is(img.loaded,.fallback)').last().waitFor();
    assert.match(await $('.wizardPicks button').first().innerText(),/哥伦比娅\s*Lv. 90/);
    await $('#toast .notice').last().waitFor({state:'hidden'});
    await shot('wizard_account_step5_light');
    await click('#wizardNext');
    await page.reload(); await ready();
    assert.match(await $('#popular').innerText(),/雷电将军\s*Lv. 78/);
    await click('[data-page=activity]');
    assert.equal(await $('#pool input[aria-label="雷电将军等级"]').inputValue(),'76');
    await click('[data-page=planner]');
    await click('#add');
    await click('#grid button:has-text("雷电将军")');
    assert.equal(await $('#editor input').inputValue(),'78');
    assert.equal(await $('#editor [aria-label="当前元素爆发"]').inputValue(),'9');
    assert.equal(await $('#editor [aria-label="目标元素爆发"]').inputValue(),'9');
    assert.equal(await $('#editor [aria-label="选择武器"]').inputValue(),'渔获');
    assert.match(await $('#editor').innerText(),/Lv. 70/);
    await click('#editor .artifactButton');
    assert.equal(await $('.artifactCard').count(),5);
    await page.keyboard.press('Escape');
    assert(await $('#picker').isVisible());
    assert(await $('#artifacts').isHidden());
    assert(await focused('#editor .artifactButton'));
    await click('#editor .primary');
    assert(await $('#picker').isHidden());
    assert.match(await $('#heroes').innerText(),/雷电将军/);
    assert.match(await $('#goal').inputValue(),/渔获从70/);
    await page.emulateMedia({colorScheme:'dark'});
    await $('html[data-theme=dark]').waitFor();
    await click('#heroes .artifactButton');
    assert.match(await $('#artifactBody').innerText(),/绝缘之旗印 4 件/);
    assert.equal(await $('.artifactSub').count(),20);
    assert.match(await $('.artifactMain').nth(2).innerText(),/51.8%/);
    await page.mouse.move(0,0);
    await shot('v130_artifacts_dark');
    for (const width of [760,960,1280]) {
      await page.setViewportSize({width,height:900});
      assert(await $('#artifacts').evaluate(d=>d.scrollWidth<=d.clientWidth));
    }
    await $('#artifactBody select').selectOption('芙宁娜');
    assert.match(await $('#artifactBody').innerText(),/未同步圣遗物/);
    await click('#artifactDone');
    assert(await focused('#heroes .artifactButton'));
    for(const text of ['查看圣遗物','看雷电将军圣遗物']) {
      await $('#goal').fill(text);
      await click('#preview');
      assert(await $('#artifacts').isVisible());
      assert.match(await $('#artifactTitle').innerText(),/雷电将军/);
      await click('#artifacts .close');
    }
    console.log('OK  圣遗物详情、编辑返回、角色切换、空态、自然语言和三档宽度');
    await click('#setupLink');
    assert.equal(await $('#fightStatus').innerText(),'无现成策略');
    assert(await $('#fightAction.primary').isVisible());
    await click('#fightAction');
    assert(await focused('#launchMcp'));
    console.log('OK  空状态、同步回程、弹窗焦点循环、扫描撤销与策略入口');
    assert.deepEqual(errors,[]);
    console.log('OK  本地安装、自动复检、两处模型切换、账号同步与撤回、剧诗微调、引导和首页、装备与天赋预填');
  } catch (e) {
    console.error(errors,await $('#toast,#pickerError,#manualError').allTextContents());
    throw e;
  } finally {
    await browser.close();
  }
}
run().catch(e=>{console.error(e);process.exitCode=1;});
