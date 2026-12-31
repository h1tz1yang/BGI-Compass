'use strict';
// Launched only by test_ui.py, with an ephemeral server and fake game services.
const assert = require('node:assert/strict');
const {chromium} = require('playwright');
const {url,pair:[first,second],schedule,scheduleUrl,guest,hasUpdates} = JSON.parse(require('node:fs').readFileSync(0,'utf8'));

async function test() {
  const browser = await chromium.launch({channel:process.env.BROWSER_CHANNEL || 'chrome',headless:true});
  const page = await browser.newPage({viewport:{width:1280,height:850}});
  await page.addInitScript(()=>{
    Object.defineProperty(navigator,'clipboard',{value:{
      async writeText(text){ this.copied = text; },
      async readText(){ return this.copied; }
    }});
  });
  page.setDefaultTimeout(7500);
  const $ = s=>page.locator(s);
  const button = (name,scope='body')=>$(scope).getByRole('button',{name,exact:true});
  const ready = ()=>page.waitForSelector('main:not([inert])');
  const click = async loc=>{ await loc.click(); await ready(); };
  const focus = loc=>loc.evaluate(e=>e===document.activeElement);
  const names = ()=>$('#heroes h2').allTextContents();
  const errors = [], calls = [];
  page.on('console',m=>{
    if (m.type()!=='error') return;
    if (m.location().url.endsWith('/api/ai_models') && m.text().includes('400 (Bad Request)')) return;
    const location = m.location().url;
    const path = location ? new URL(location, page.url()).pathname : '';
    errors.push(path+' '+m.text());
  });
  page.on('pageerror',e=>errors.push(e.message));
  page.on('request',req=>{
    const path = new URL(req.url()).pathname;
    if (path.startsWith('/api/')) calls.push(path.slice(5));
  });
  async function drop(name,content,selector='#dates') {
    const transfer = await page.evaluateHandle(({name,content})=>{
      const d = new DataTransfer();
      d.items.add(new File([content],name,{type:'application/json'}));
      return d;
    },{name,content});
    const zone = $(selector);
    await zone.dispatchEvent('dragover',{dataTransfer:transfer});
    assert.equal(await $(selector+'.dropTarget').count(),1);
    await zone.dispatchEvent('drop',{dataTransfer:transfer});
    await transfer.dispose(); await ready();
    assert.equal(await $(selector+'.dropTarget').count(),0);
  }
  try {
    await page.goto(url); await ready();
    await $('#popular .popular').first().waitFor();
    assert.equal(await $('#popular .popular').count(),6);
    if (hasUpdates) {
      for (const [text,name] of [['我想把冰神升到90级','安娜丝塔夏'],['安娜丝塔夏 70→90','安娜丝塔夏'],
        ['达尼卡 80→90','达妮卡'],['冰之女皇70→90天赋1/9/9武器银昼90','安娜丝塔夏'],
        ['达妮卡80→90天赋1/9/9武器春潮90','达妮卡']]) {
        await $('#goal').fill(text);
        await click($('#preview'));
        assert.deepEqual(await names(),[name]);
        await $('#heroes .avatar :is(img.loaded,.fallback)').waitFor();
        if (text.includes('武器')) await $('#heroes .weapon :is(img.loaded,.fallback)').waitFor();
        await page.waitForFunction(()=>Array.from(document.querySelectorAll('#rows .line .art'))
          .every(box=>box.querySelector('img.loaded')?.naturalWidth>0 || (!box.querySelector('img') && box.querySelector('.fallback')?.dataset.initial)));
      }
      await click($('#heroes .remove').first());
      await button('撤回').waitFor({state:'hidden'});
      await $('#goal').fill('');
      await $('#goal').blur();
      assert.deepEqual(errors,[]);
      console.log('OK  新角色与别名、天赋、武器、逐项素材图标');
    }
    await page.keyboard.press('/');
    assert(await focus($('#goal')));
    await page.keyboard.press('/');
    assert.equal(await $('#goal').inputValue(),'/');
    await page.keyboard.press('Control+2');
    assert(await $('#activity').isVisible());
    await page.keyboard.press('Control+k');
    assert(await focus($('#goal')));
    await $('#goal').fill('');
    await click(button('雷电将军','#popular'));
    assert.deepEqual(await names(),['雷电将军']);
    const bag = JSON.stringify({format:'GOOD',materials:{amakumoFruit:93,Mora:300,Valberry:999,AmakumoFruitFake:40}});
    const fruit = $('#rows .line[data-name="天云草实"] input');
    await fruit.fill('12');
    await drop('good.JSON',bag,'#materials');
    assert.match(await $('#toast').innerText(),/已导入 2 项材料/);
    assert.equal(await fruit.inputValue(),'93');
    assert.equal(await page.evaluate(()=>owned['落落莓']),undefined);
    await $('#budget:not([aria-busy])').waitFor();
    await click(button('撤回')); assert.equal(await fruit.inputValue(),'12');
    await $('#bagFile').setInputFiles({name:'bag.json',mimeType:'application/json',buffer:Buffer.from(bag)});
    await ready(); assert.equal(await fruit.inputValue(),'93');
    await click(button('撤回')); assert.equal(await fruit.inputValue(),'12');
    await drop('huge.json',' '.repeat(2097153),'#materials');
    assert.match(await $('#toast').innerText(),/2 MiB/);
    await drop('invalid.json','{','#materials');
    assert.match(await $('#toast').innerText(),/UTF-8/);
    assert.equal(await fruit.inputValue(),'12');
    await fruit.fill('0');
    console.log('OK  GOOD 选取与拖放、只更新当前材料、撤回、坏文件拒绝');
    await click($('#heroes .remove'));
    assert(await $('#empty').isVisible());
    assert(await page.evaluate(()=>{
      const box = selector=>document.querySelector(selector).getBoundingClientRect();
      return box('main').bottom<=box('#toast').top && box('#toast').bottom<=box('#dock').top;
    }));
    await click(button('撤回'));
    assert.deepEqual(await names(),['雷电将军']);
    await click(button('编辑','#heroes'));
    assert(await focus($('#editor input')));
    await $('#editor input').fill('65');
    await $('#editor select[aria-label="目标元素爆发"]').selectOption('9');
    await $('#editor select[aria-label="选择武器"]').selectOption('渔获');
    await click(button('保存修改'));
    await click(button('编辑','#heroes'));
    assert.equal(await $('#editor input').inputValue(),'65');
    assert.equal(await $('#editor select[aria-label="目标元素爆发"]').inputValue(),'9');
    assert.equal(await $('#editor select[aria-label="选择武器"]').inputValue(),'渔获');
    await page.keyboard.press('Escape');
    assert.equal(await $('#picker').isVisible(),false);
    await $('#goal').fill('剧诗备战：行秋80级');
    await click($('#preview'));
    assert.equal(await $('#pool input').count(),0);
    await click(button('养成'));
    await $('#goal').fill('剧诗备战：行秋从1级到80级');
    await click($('#preview'));
    assert.equal(await $('#pool input').inputValue(),'1');
    await click(button('移除行秋','#pool'));
    await click(button('养成'));
    for (const oldestFirst of [true,false]) {
      await $('#goal').fill('香菱80级；行秋80级；钟离80级');
      await click($('#preview'));
      await click($('#heroes .remove').first());
      await click($('#heroes .remove').first());
      assert.deepEqual(await names(),['钟离']);
      const undo = button('撤回');
      await click(oldestFirst ? undo.first() : undo.last());
      await click(undo);
      assert.deepEqual(await names(),['香菱','行秋','钟离']);
    }
    await $('#goal').fill('香菱从89到90级');
    await click($('#preview'));
    await $('#rows .line[data-name="大英雄的经验"] input').fill('28');
    await $('#rows .line[data-name="摩拉"] input').fill('200000');
    await $('#budget:not([aria-busy])').waitFor();
    assert.equal(await $('#budget').innerText(),'已备齐');
    assert.equal(await $('#rows .line[data-category="character-exp"] .gap').count(),0);
    await $('#rows .line[data-name="大英雄的经验"] input').fill('0');
    await $('#rows .line[data-name="摩拉"] input').fill('0');
    console.log('OK  剧诗未知等级与手填 1 级、连续移除双向撤回、跨品质经验抵扣');
    await $('#goal').fill(first+'90级天赋188；'+second+'90级天赋188');
    await click($('#preview'));
    assert.deepEqual(await names(),[first,second]);
    assert.equal(await $('.domain').count(),2);
    assert.equal(await $('.domain .domainArt :is(img[src^="/icon/UI_ItemIcon_"],.fallback)').count(),2);
    const originalTask = await $('.domain.selected').innerText();
    await click($('.domain').last());
    assert.equal(await $('#task').inputValue(),'1');
    await click(button('上移'+second));
    assert.deepEqual(await names(),[second,first]);
    assert.equal(await $('#task').inputValue(),'0');
    assert.notEqual(await $('.domain.selected').innerText(),originalTask);
    assert.equal(await $('.domain.selected .badge').innerText(),'首选');
    assert(await focus(button('下移'+second)));
    await $('#heroes .grip').first().dragTo($('#heroes .hero').last());
    await ready();
    assert.deepEqual(await names(),[first,second]);
    await click($('#heroes .remove').first());
    assert.deepEqual(await names(),[second]);
    await click(button('撤回'));
    assert.deepEqual(await names(),[first,second]);
    console.log('OK  快捷开始、编辑回填、键盘、推荐顺序、拖放与移除撤回');

    assert.match(await $('#budget').innerText(),/体力 · 约 .* 天/);
    for (const label of ['特产','魔物','首领','天赋书']) {
      await click(button(label,'#categories'));
      assert(await $('#rows .line:visible').count()>0);
    }
    assert.equal(await $('#rows .line:visible:not([data-category="talent-book"])').count(),0);
    await click($('#add'));
    await page.keyboard.press('Control+2');
    assert(await $('#planner').isVisible());
    await page.keyboard.press('Escape');
    assert(await $('#picker').isHidden());
    assert.equal(await button('天赋书','#categories').getAttribute('aria-pressed'),'true');
    await page.keyboard.press('Escape');
    assert.equal(await $('#rows .line[hidden]').count(),0);
    await click(button('天赋书','#categories'));
    const row = $('#rows .line:visible').first(), input = row.locator('input');
    const key = await row.getAttribute('data-name');
    await row.locator('button').last().click({modifiers:['Shift']});
    assert.equal(await input.inputValue(),'10');
    await input.press('Shift+ArrowDown'); await input.press('ArrowUp');
    assert.equal(await input.inputValue(),'1');
    await input.press('Shift+ArrowUp'); await input.press('ArrowDown');
    assert.equal(await input.inputValue(),'10');
    await page.waitForSelector('#budget:not([aria-busy])');
    const before = calls.filter(x=>x==='workspace').length;
    await input.fill('111'); await input.fill('999');
    await page.waitForSelector('#budget:not([aria-busy])');
    assert(await focus(input));
    assert.equal(await row.locator('.amount').innerText(),'已齐');
    assert.equal(calls.filter(x=>x==='workspace').length-before,1);
    await click(button('仅缺口'));
    assert.equal(await $('#rows .line:visible .amount.ok').count(),0);
    await click(button('全部','#categories'));
    await click($('#clearStock')); assert.equal(await input.inputValue(),'0');
    await click(button('撤回')); assert.equal(await input.inputValue(),'999');
    await click($('#theme'));
    await click($('#live'));
    assert(await focus($('.check[data-state=block]')));
    await click($('[data-provider=openai]'));
    await $('#aiKey').fill('isolated');
    for (const [id,base,model] of [
      ['deepseek','https://api.deepseek.com/v1','deepseek-flash'],
      ['qwen','https://dashscope.aliyuncs.com/compatible-mode/v1','qwen-flash'],
      ['glm','https://open.bigmodel.cn/api/paas/v4','glm-5.3-flash'],
      ['kimi','https://api.moonshot.cn/v1','kimi-k2.5'],
      ['ark','https://ark.cn-beijing.volces.com/api/v3','doubao-seed-1.6-flash'],
      ['silicon','https://api.siliconflow.cn/v1','Qwen/Qwen2.5-72B-Instruct']]) {
      await $('#preset').selectOption(id);
      assert.equal(await $('#aiBase').inputValue(),base);
      assert.equal(await $('#aiModel').inputValue(),model);
      assert.ok(await $('#modelList option').count()>=3);
      await $('#aiModel').fill('custom-model');
      assert.equal(await $('#preset').inputValue(),id);
      await $('#aiKey').fill('isolated');
      await $('#aiBase').fill('http://127.0.0.1');
      assert.equal(await $('#preset').inputValue(),'custom');
      assert.equal(await $('#aiKey').inputValue(),'');
    }
    await click($('[data-provider=ollama]'));
    const expectedDisconnect = page.waitForResponse(r=>r.url().endsWith('/api/ai_models'));
    await click($('#aiDetect'));
    assert.equal((await expectedDisconnect).status(),400);
    assert.equal(await $('#aiDetect').innerText(),'重新检测');
    assert.match(await $('#aiStatus').innerText(),/未连接 Ollama/);
    await click($('[data-provider=off]'));
    assert.match(await $('#checks').innerText(),/1920×1080/);
    assert.doesNotMatch(await $('#checks').innerText(),/复制说明|复制路径/);
    await click(button('养成')); await click($('#setupLink'));
    assert(await focus($('.check[data-state=block]')));
    await click($('#refresh'));
    await click(button('从其他 BetterGI 导入'));
    assert.match(await $('#counts').innerText(),/新增 1 条/);
    await click($('#cancelImport')); assert(!calls.includes('resource_import'));
    await click(button('从其他 BetterGI 导入'));
    await click($('#confirmImport'));
    assert.match(await $('#toast').innerText(),/已新增 1 项/);
    assert(!calls.includes('mcp_launch'));
    const healthBefore = calls.filter(x=>x==='health').length;
    await click($('#launchMcp'));
    assert(await $('#launchMcp').isDisabled());
    await page.keyboard.press('Control+1');
    assert(await $('#planner').isVisible());
    await page.waitForTimeout(2150);
    assert(!calls.includes('mcp_status'));
    await page.keyboard.press('Control+3');
    assert(await $('#setup').isVisible());
    await click($('#launchMcp'));
    await page.getByText('BetterGI-MCP 已连接',{exact:true}).waitFor();
    assert.equal(calls.filter(x=>x==='mcp_status').length,2);
    assert.equal(calls.filter(x=>x==='health').length-healthBefore,1);
    assert(await $('#launchMcp').isHidden());
    console.log('OK  快捷键、弹窗优先、清除筛选、切页停查、连接后仅刷新一次体检');
    console.log('OK  六个在线模型预设、手动切换、Ollama 重试、资源导入预览及确认');
    console.log('OK  预算、筛选、步进防抖、焦点、清空撤回、准备定位与行内指引');

    await click(button('活动'));
    await click($('#refreshDates'));
    assert.match(await $('#scheduleDialog').innerText(),/暂无已验证/);
    await click($('#cancelDates'));
    await click($('#refreshDates'));
    await $('#scheduleUrl').fill(scheduleUrl);
    await click($('#fetchDates'));
    assert.match(await $('#toast').innerText(),/排期已更新/);
    assert.equal(calls.filter(x=>x==='schedule_refresh').length,1);
    await drop('bad.txt','[]'); assert.match(await $('#toast').innerText(),/一个 JSON/);
    await drop('bad.json','{'); assert.match(await $('#toast').innerText(),/UTF-8/);
    await drop('large.json',' '.repeat(524289)); assert.match(await $('#toast').innerText(),/512 KiB/);
    assert(!calls.includes('import'));
    await drop('theater.JSON',JSON.stringify(schedule));
    assert.match(await $('#toast').innerText(),/排期已更新/);
    await $('#file').setInputFiles({name:'example.json',mimeType:'application/json',buffer:Buffer.from(JSON.stringify(schedule))});
    await ready(); assert.equal(calls.filter(x=>x==='import').length,2);
    await click($('#poolAdd')); assert(await focus($('#find')));
    await $('#find').fill(guest); await click(button(guest,'#grid'));
    await $('#pool input').fill('60');
    await click(button('轻简 8'));
    await $('.theaterCount strong').waitFor();
    assert.match(await $('.theaterCount strong').innerText(),/7 \/ 8 人/);
    assert.equal(await $('.training').count(),0);
    await click(button('卓越 22'));
    await click(button('＋ 加入养成'));
    assert.deepEqual(await names(),[first,second,guest]);
    assert.match(await $('#toast').innerText(),/加入养成计划/);
    await click(button('活动'));
    assert.equal(await $('#pool input').inputValue(),'60');
    await click(button('养成'));
    await click($('#condensed'));
    assert.equal(await $('#condensed').getAttribute('aria-pressed'),'true');
    assert.match(await $('#budget').getAttribute('title'),/本轮折合 60 原粹/);
    const mora = $('#rows .line[data-name="摩拉"] input');
    const originalMora = await mora.inputValue();
    await mora.fill('1');
    await $('#budget:not([aria-busy])').waitFor();
    assert.equal(await $('#condensed').getAttribute('aria-pressed'),'true');
    assert.match(await $('#budget').getAttribute('title'),/本轮折合 60 原粹/);
    assert(await page.evaluate(()=>ticket===null));
    await mora.fill(originalMora);
    await $('#budget:not([aria-busy])').waitFor();
    const selectedImage = await $('.domain.selected .domainArt').getAttribute('title');
    await click($('#run'));
    assert.match(await $('#reviewCost').innerText(),/1 浓缩（等值 60 原粹）/);
    assert.match(await $('#reviewSteps').innerText(),/1 浓缩（60）/);
    assert.equal(await $('#reviewTask .domainArt').getAttribute('title'),selectedImage);
    assert.match(await $('#reviewClock').innerText(),/剩余 (59|60) 秒/);
    assert(await focus($('#cancel')));
    await page.keyboard.press('Shift+Tab'); assert(await focus($('#agree')));
    await page.keyboard.press('Space'); await page.keyboard.press('Shift+Tab');
    assert(await focus($('#approve')));
    await page.keyboard.press('Enter'); assert(await $('#review').isVisible());
    await page.keyboard.press('Tab'); assert(await focus($('#agree')));
    await page.keyboard.press('Escape');
    assert(!calls.includes('execute'));
    assert(!await $('#review').isVisible());
    console.log('OK  排期拖放与文件选择、剧诗加入、确认焦点循环与回车防误触');

    const reviewOptions = async()=>page.evaluate(()=>[$('goal').value,selection,rounds,condensed,$('collect').checked]);
    const options = await reviewOptions();
    await click($('#run'));
    await click($('#agree'));
    const originalApproval = await page.evaluate(()=>approval.approval);
    await $('#reviewClock:has-text("剩余 59 秒")').waitFor();
    // A suspended window may wake after the deadline, before the next interval.
    await page.evaluate(()=>{
      const now = Date.now;
      Date.now = ()=>now()+61000;
      try { $('approve').click(); } finally { Date.now = now; }
    });
    assert.equal(await $('#reviewStatus').innerText(),'确认已过期，请重新核验');
    assert(await $('#agree').isDisabled());
    assert(!calls.includes('execute'));
    await click($('#recheck'));
    assert.notEqual(await page.evaluate(()=>approval.approval),originalApproval);
    assert(!await $('#agree').isChecked() && await $('#approve').isDisabled());
    assert.deepEqual(await reviewOptions(),options);
    for (const code of ['APPROVAL_INVALID','STALE_PREVIEW','NETWORK']) {
      await click($('#agree'));
      const held = await page.evaluate(()=>[approval.approval,ticket]);
      await page.evaluate(code=>{
        const original = window.fetch;
        window.attempts = 0;
        window.fetch = function(url,...args) {
          if (url!=='/api/execute') return original.call(window,url,...args);
          window.attempts++;
          return new Promise(resolve=>{
            window.rejectRun = ()=>{
              window.fetch = original;
              resolve(new Response(JSON.stringify({code,error:'模拟本地服务失败'}),{status:400}));
            };
          });
        };
        $('approve').click(); $('approve').click();
      },code);
      await page.waitForFunction(()=>window.attempts===1);
      assert.deepEqual(await page.evaluate(()=>[approval.approval,ticket]),held);
      assert(await $('#review').isVisible() && await $('#approve').isDisabled());
      await page.keyboard.press('Escape');
      assert(await $('#review').isVisible());
      await page.evaluate(()=>window.rejectRun()); await ready();
      assert.match(await $('#reviewStatus').innerText(),code==='NETWORK'?/模拟本地服务失败/:/确认已过期，请重新核验/);
      assert(await $('#agree').isChecked());
      assert.deepEqual(await reviewOptions(),options);
      await click($('#recheck'));
      assert(!await $('#agree').isChecked() && await $('#approve').isDisabled());
    }
    await click($('#cancel'));
    assert(!calls.includes('execute'));
    console.log('OK  60 秒倒计时、后台过期拦截、一次性确认、防重复提交、原地重验与浓缩档保留');

    await page.reload(); await ready(); await $('#heroes .hero').first().waitFor();
    assert.deepEqual(await names(),[first,second,guest]);
    assert.equal(await $('#original').getAttribute('aria-pressed'),'true');
    assert.equal(await $('html').getAttribute('data-theme'),'light');
    assert.equal(await $('#rows .line[data-name="'+key+'"] input').inputValue(),'999');
    await click(button('活动'));
    assert.equal(await $('#pool input').inputValue(),'60');
    await page.evaluate(()=>report(Object.assign(Error('核验未完成'),{code:'OCR_AFTER',requestId:'12345678abcdef'})));
    assert.match(await $('#toast').textContent(),/核验未完成.*手动核对.*12345678/);
    await page.evaluate(()=>report(Object.assign(Error('排期'.repeat(50)),{code:'INVALID_REQUEST'})));
    await $('#toast details').last().locator('summary').click();
    assert.match(await $('#toast details[open]').innerText(),/核对输入/);
    await click(button('养成'));
    await page.emulateMedia({reducedMotion:'reduce'});
    assert(await page.evaluate(()=>['.ring circle+circle','.domain','nav'].every(selector=>
      getComputedStyle(document.querySelector(selector),selector==='nav'?'::before':null).transitionDuration==='0s')));
    for (const width of [390,760,768,960,1024,1280]) {
      await page.setViewportSize({width,height:850});
      assert(await page.evaluate(()=>['html','main','.hero','.heroTools','footer .wrap'].every(selector=>
        [...document.querySelectorAll(selector)].every(e=>e.scrollWidth<=e.clientWidth+1))),'overflow at '+width);
      if (width>=760) {
        assert(await page.evaluate(()=>[...document.querySelectorAll('footer button,.heroTools button')]
          .every(e=>e.scrollWidth<=e.clientWidth+1 && e.offsetHeight<=40)),'wrapped control at '+width);
        assert(await page.evaluate(()=>{
          const tops = selector => [...document.querySelectorAll(selector)].filter(e=>e.offsetWidth)
            .map(e=>Math.round(e.getBoundingClientRect().top));
          const main = document.querySelector('main'), dock = document.querySelector('#dock');
          return new Set(tops('.stockActions button')).size===1 &&
            main.getBoundingClientRect().bottom<=dock.getBoundingClientRect().top &&
            dock.getBoundingClientRect().bottom<=innerHeight+1;
        }),'stock actions or dock misaligned at '+width);
      }
    }
    const stock = $('#rows .line[data-name="'+key+'"] input');
    const recalculating = page.waitForRequest(req=>req.url().endsWith('/api/restore'));
    await stock.fill('136');
    await recalculating;
    await stock.fill('137');
    await page.reload(); await ready(); await stock.waitFor();
    assert.equal(await stock.inputValue(),'137');
    await click(button('仅缺口'));
    const missing = $('#rows .line:visible').first().locator('input');
    const activeName = await missing.getAttribute('aria-label');
    await missing.fill('99999999');
    await $('#budget:not([aria-busy])').waitFor();
    assert(await focus(page.getByLabel(activeName,{exact:true})));
    await missing.press('Tab'); await page.keyboard.press('Tab');
    await page.getByLabel(activeName,{exact:true}).waitFor({state:'hidden'});
    await click($('#heroes .remove').last());
    await button('撤回').waitFor(); await button('撤回').waitFor({state:'hidden'});
    assert.deepEqual(await names(),[first,second]);
    await click(button('活动'));
    await click(button('排入单次任务'));
    assert.equal(await $('#original').textContent(),'1 次 · 20 原粹');
    assert.equal(await $('[data-rounds]:disabled').count(),4);
    await click($('#run'));
    assert.match(await $('#reviewCost').innerText(),/20 点原粹/);
    assert.match(await $('#reviewSteps').innerText(),/20 原粹/);
    await click($('#cancel'));
    await click(button('返回养成计划'));
    assert.equal(await $('#original').textContent(),'1 次 · 40 原粹');
    assert.deepEqual(await names(),[first,second]);
    assert.equal(await $('#original').getAttribute('aria-pressed'),'true');
    const teams = [
      ['图莱杜拉的回忆','珊瑚宫心海','鹿野院平藏','梦见月瑞希','八重神子'],
      ['西福斯的月光','神里绫华','枫原万叶','神里绫人'],
      ['终末嗟叹之诗','达达利亚','九条裟罗'],
      ['沙中伟贤的对答','罗莎莉亚','雷电将军'],
      ['究极霸王超级魔剑','荒泷一斗']
    ];
    const full = teams.flatMap(([weapon,...chars])=>chars.map(name=>name+'70→90天赋999到10/10/10武器'+weapon+'90'));
    await $('#goal').fill(full.join('；'));
    await click($('#preview'));
    const beforeReload = await page.evaluate(()=>current.plan.goals);
    assert.equal(beforeReload.length,12);
    await page.reload(); await ready(); await $('#heroes .hero').first().waitFor();
    assert.ok((await $('#goal').inputValue()).length<=500);
    await click($('#preview'));
    assert.deepEqual(await page.evaluate(()=>current.plan.goals),beforeReload);
    assert.ok(await page.evaluate(()=>!!ticket));
    console.log('OK  12 人完整天赋和武器计划恢复后可再次预览');
    assert.deepEqual(errors,[]);
    console.log('OK  草稿恢复、树脂重置、错误原因与建议、无意外控制台错误');
  } catch (error) {
    console.error({errors,calls,feedback:await $('#toast,#pickerError').allTextContents().catch(()=>[])});
    throw error;
  } finally { await browser.close(); }
}
test().catch(error=>{console.error(error);process.exitCode=1;});
