'use strict';
const $ = id => document.getElementById(id);
const all = selector => [...document.querySelectorAll(selector)];
const el = (tag, cls, ...children) => {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  e.append(...children);
  return e;
};
const span = (...args) => el('span', ...args);
const small = text => el('small', '', text);
const strong = text => el('b', '', text);
const button = (label, action, cls = '') => {
  const b = el('button', cls, label);
  b.onclick = action;
  return b;
};
const pressed = (b, yes) => b.setAttribute('aria-pressed', String(yes));
const symbols = new Map([...$('symbols').content.children].map(svg=>[svg.dataset.icon,svg]));
function symbol(name) {
  const svg = symbols.get(name).cloneNode(true);
  svg.setAttribute('aria-hidden','true');
  return svg;
}
function statusMark(state) {
  const ok = state==='ok', optional = state==='warn';
  const mark = span(ok?'ok':'warn',symbol(ok?'pass':optional?'optional':'attention'));
  mark.setAttribute('role','img');
  mark.setAttribute('aria-label',ok?'已通过':optional?'需留意':'需处理');
  return mark;
}
const number = n => n.toLocaleString('zh-CN');
const asset = path => '/asset/' + path;
const icon = data => data?.file ? '/icon/' + data.file : '';
const resinIcon = key => asset(key + '_resin.svg');
const domains = ['忘却之峡','塞西莉亚苗圃','太山府','震雷连山密宫','堇色之庭','砂流之庭','昏识塔','有顶塔','苍白的遗荣','深潮的余响','蕴火的幽墟','深古瞭望所','无光的深都','失落的月庭','荒坠的圣迹','妄念的创痕'];
const countries = ['蒙德','璃月','稻妻','须弥','枫丹','纳塔','挪德卡莱','至冬'];
const categories = {'talent-book':'天赋书',boss:'首领','local-specialty':'特产',enemy:'魔物','weekly-boss':'周本首领','talent-crown':'天赋素材','weapon-material':'武器突破','character-exp':'角色经验',gem:'突破宝石','weapon-exp':'武器经验',mora:'通用货币'};
const topPicks = ['哥伦比娅','兹白','玛薇卡','丝柯克','芙宁娜','雷电将军'];
const levels = [20,40,50,60,70,80,90];
const media = matchMedia('(prefers-color-scheme: dark)');
const themes = ['system','light','dark'];
let mode = 'system', session, heartbeat, ended = false, busy = false, workOrigin, focusAfterWork;
let info, icons, env, dates, current, ticket, approval, condensed = false, command = '', changed = false;
let rounds = 1;
let savedGrowth = [], removalOrder, timer, selection = '', filter = '', poolMode, editing, manual = false;
let pending = Promise.resolve(), revision = 0, baseRevision = 0, dirty = false;
let materialFilter = '', refreshStock = false, dragged = null;
let aiMode = 'off', aiSource = '';
let followUp = null, connectionWatch = null;
const reducedMotion = matchMedia('(prefers-reduced-motion: reduce)');
const owned = Object.create(null), roster = Object.create(null);
const tiles = new Map();

async function api(name, body = {}, key = session, signal) {
  let response;
  try {
    response = await fetch('/api/' + name, {
      method:'POST', credentials:'omit', mode:'same-origin', signal, keepalive:['leave','mhy_qr_cancel'].includes(name),
      headers:{'Content-Type':'application/json','X-Desk-Key':key}, body:JSON.stringify(body)
    });
  } catch {
    throw Error('本地服务未响应，请重新打开 BGI Compass。');
  }
  const data = await response.json();
  if (!response.ok) throw Object.assign(Error(data.error || '连接已失效，请重新启动 BGI Compass。'),
    {code:data.code,requestId:data.requestId,diagnosis:data.diagnosis});
  return data;
}
function explain(err) {
  const hints = {
    ...info?.errorHints,
    BUSY:'请稍候再试。', INVALID_PLAN:'请核对角色、等级和天赋。',
    INVALID_REQUEST:'请核对输入后重试。', INVALID_JSON:'请选择 UTF-8 编码的 JSON 文件。',
    STALE_PREVIEW:'请重新预览目标。', HEALTH_FAILED:'请在准备页重新检查。'
  };
  const hint = hints[err.code];
  const message = err.message || hint || '操作未完成，请稍后重试。';
  return message + (hint && !message.includes(hint) && !message.includes('请') ? ' '+hint : '') +
    (err.requestId ? ' · 请求号 '+err.requestId.slice(0,8) : '');
}
function toast(text, action, label='撤回', error=false) {
  const host = $('toast');
  host.querySelector('.brief')?.remove();
  const long = error && text.length>52;
  const item = el('div','notice'+(!action && !long?' brief':''));
  if (long) {
    item.append(el('details','',el('summary','',text.slice(0,32)+'…'),span('',text)));
    const close = button(symbol('close'),()=>item.remove(),'round');
    close.setAttribute('aria-label','关闭提示'); item.append(close);
  } else {
    item.append(span('',text));
    if (action) {
      const deadline = Date.now()+5000;
      item.append(button(label,()=>{
        if (busy || ended || Date.now()>=deadline) return;
        item.remove(); action();
      }));
    }
    setTimeout(()=>item.remove(),action?5000:error?4800:2800);
  }
  host.append(item);
  host.scrollTop = host.scrollHeight;
  return item;
}
function report(err,prefix='') {
  const message = prefix+explain(err);
  if ($('picker').open) $('pickerError').textContent = message;
  else if ($('scanner').open) $('scanStatus').textContent = message;
  else if ($('review').open) invalidateReview(message);
  else toast(message,null,'',true);
}
async function work(fn, commandStatus = '', quiet = false) {
  if (busy || ended) return;
  busy = true;
  workOrigin = document.activeElement;
  $('pickerError').textContent = '';
  let notice;
  if (commandStatus) {
    $('goal').setAttribute('aria-busy','true');
    $('preview').disabled = $('reply').disabled = true;
    $('preview').textContent = commandStatus;
  }
  const wait = commandStatus || quiet ? null : setTimeout(()=>{ if (!$('picker').open) notice = toast('正在处理…'); },900);
  for (const e of all('main,header,footer,dialog')) e.inert = true;
  try {
    clearTimeout(timer);
    await pending;
    if (ended) return;
    if (dirty || refreshStock) await writeDraft();
    if (!ended) await fn();
  } catch (err) {
    report(err);
  } finally {
    clearTimeout(wait); notice?.remove();
    if (commandStatus) {
      $('goal').removeAttribute('aria-busy');
      $('preview').disabled = $('reply').disabled = false;
      $('preview').replaceChildren(symbol('enter'));
    }
    busy = false;
    for (const e of all('main,header,footer,dialog')) e.inert = ended;
    controls();
    const dialog = document.activeElement.closest('dialog[open]') || all('dialog[open]').at(-1);
    let target = focusAfterWork || workOrigin;
    if (dialog && !dialog.contains(target)) target = dialog.querySelector('[autofocus]') || dialogButtons(dialog)[0];
    workOrigin = focusAfterWork = null;
    if (!ended && target?.isConnected && (!quiet || dialog || document.activeElement===document.body))
      target.focus({preventScroll:true});
  }
}
function theme() {
  document.documentElement.dataset.theme = mode === 'system' ? (media.matches ? 'dark' : 'light') : mode;
  const pos = themes.indexOf(mode);
  $('theme').replaceChildren(symbol(mode));
  $('theme').title = ['跟随系统','浅色','深色'][pos] + ' · 切换到' + ['浅色','深色','跟随系统'][pos];
  $('theme').setAttribute('aria-label',$('theme').title);
}
function art(src, label, rank, cls = '') {
  const box = span('art ' + cls);
  if (rank) box.dataset.rank = rank;
  box.title = label;
  const fallback = span('fallback');
  fallback.dataset.initial = Array.from(label.replace(/^[「『]/,''))[0] || '✦';
  fallback.setAttribute('aria-hidden','true');
  box.append(fallback);
  if (src) {
    const img = new Image();
    img.alt = ''; img.draggable = false;
    img.onload = () => { fallback.remove(); img.classList.add('loaded'); };
    img.onerror = () => img.remove();
    img.src = src;
    box.append(img);
  }
  return box;
}
function portrait(name) {
  const a = icons.avatars[name];
  const box = art(icon(a),name,a?.rank,'avatar');
  box.dataset.el = a?.element || '';
  return box;
}
function element(key) {
  const box = art(icon(icons.elements[key]), key);
  box.dataset.el = key;
  return box;
}
function ring(value = 0) {
  const e = $('ring').content.firstElementChild.cloneNode(true);
  setRing(e, value);
  return e;
}
function setRing(e, value) {
  const arc = e.querySelector('circle+circle');
  arc.setAttribute('stroke-dasharray',value+' 100');
  arc.style.opacity = value ? '1' : '0';
  e.querySelector('b').textContent = value+'%';
}
function step(label, initial, min, max, update) {
  const input = el('input');
  input.type = 'number'; input.min = min; input.max = max; input.value = initial;
  input.setAttribute('aria-label',label);
  function apply(n) {
    const value = Math.min(max,Math.max(min,Math.floor(Number(n) || 0)));
    if (input.valueAsNumber!==value) input.value = value;
    update(value);
  }
  input.oninput = () => {
    if (!input.value) return;
    apply(input.valueAsNumber);
  };
  input.onblur = () => { if (!input.value) apply(min); };
  const adjust = (event,direction) => apply(+input.value+direction*(event.shiftKey?10:1));
  input.onkeydown = event=>{
    if (event.key!=='ArrowUp' && event.key!=='ArrowDown') return;
    event.preventDefault(); adjust(event,event.key==='ArrowUp'?1:-1);
  };
  const minus = button(symbol('minus'),e=>adjust(e,-1));
  const plus = button(symbol('plus'),e=>adjust(e,1));
  minus.title = plus.title = input.title = '按住 Shift 每次调整 10';
  minus.setAttribute('aria-label','减少'+label); plus.setAttribute('aria-label','增加'+label);
  return span('step',minus,input,plus);
}
function materialTitle(group,category,rank) {
  if (category === 'talent-book') return '「'+group+'」的'+['','','教导','指引','哲学'][rank];
  if (category === 'weapon-material') return Object.keys(icons.materials).find(n =>
    n.startsWith(group) && icons.materials[n].category==='武器突破素材' && icons.materials[n].rank===rank);
}
function bossArt() {
  return art('','幽境困难',5);
}
function domainLabel(t) {
  const i = domains.indexOf(t.domain);
  const region = countries[Math.floor(i/2)];
  const category = i%2 ? 'weapon-material' : 'talent-book';
  const ranks = category==='weapon-material' ? [5,4,3,2] : [4,3,2];
  const title = ranks.map(rank=>materialTitle(t.group,category,rank)).find(n=>icons.materials[n]?.file);
  const item = icons.materials[title];
  const image = art(icon(item),title || t.group,item?.rank,'domainArt');
  return span('material',image,span('',t.domain,small([region,t.group].filter(Boolean).join(' · '))));
}
function material(row) {
  const {group,name,category} = row;
  const rank = ['','','绿色','蓝色','紫色','金色'].indexOf(name.split('·').at(-1));
  const title = materialTitle(group,category,rank) || name;
  const item = icons.materials[title], boss = info.bosses[name];
  const src = icon(item);
  const img = art(src, title, item?.rank || (rank > 0 ? rank : 3));
  const desc = categories[category] || '养成素材';
  const label = span('',title,small(boss ? desc+' · '+boss : desc));
  return span('material',img,label);
}
function goalText(g, compact = false) {
  const space = compact ? '' : ' ';
  const from = g.talentFrom.join(compact && !g.talentFrom.includes(10) ? '' : '/');
  let text = g.characterName+'从'+g.levelFrom+'→'+g.levelTo+space+'天赋'+space+from+'→'+g.talentTo.join('/');
  if (g.weapon) text += space+'武器'+g.weapon.weaponName+(g.weapon.levelFrom>1?'从'+g.weapon.levelFrom+'→':'')+g.weapon.levelTo;
  return text;
}
function goalCommand(goals, extra = '') {
  const format = compact => [...goals.map(g=>goalText(g,compact)),extra].filter(Boolean).join('；');
  const text = format(false);
  // Keep long restored plans within the parser's 500-character limit.
  return text.length>500 ? format(true) : text;
}
function goalList() {
  return savedGrowth;
}
function hero(g, i) {
  const name = g.characterName, a = icons.avatars[name];
  const w = g.weapon, weapon = w && icons.weapons[w.weaponName.replace(/[「」]/g,'')];
  const meta = span('who',span('affinity',element(a.element),span('',a.element+'元素')),span('separator'));
  if (w) meta.append(span('equipment',art(icon(weapon),w.weaponName,null,'weapon'),w.weaponName+' '+w.levelTo));
  else meta.append(info.profiles[name].weapon);
  const identity = el('div','identity',el('h2','',name),span('stars','★'.repeat(a.rank)),meta);
  const stat = (label,from,to,cls) => el('div','stat '+cls,small(label),
    el('b','',span('from',from),span('arrow','→'),span('to',to)));
  const tools = el('div','heroTools',button('编辑',()=>picker(false,i)),button('移除',()=>removeGoal(i),'remove'));
  if (goalList().length > 1) {
    const move = (label,offset) => {
      const b = button(label,()=>reorder(i,i+offset),'move');
      b.dataset.edge = String(i+offset<0 || i+offset>=goalList().length);
      b.setAttribute('aria-label',label+name);
      return b;
    };
    tools.prepend(move('上移',-1),move('下移',1));
  }
  if (piecesFor(name).length) tools.append(artifactButton(name));
  const card = el('article','hero',portrait(name),identity,stat('等级',g.levelFrom,g.levelTo,'level'),
    stat('天赋',g.talentFrom.join('/'),g.talentTo.join('/'),'talent'),tools,span('readiness',ring(),small('备齐度')));
  card.dataset.el = a.element;
  card.dataset.name = name;
  if (current.plan.mode==='theater') {
    tools.replaceChildren(button('剧诗备战',()=>openPage('activity')));
  } else if (goalList().length>1) {
    const grip = span('grip',span('dots'),small(String(i+1)));
    grip.title = '拖动调整优先级，也可以用上移、下移按钮';
    card.prepend(grip);
    card.draggable = true;
    let onTool = false;
    card.onpointerdown = e=>{ onTool = !!e.target.closest('button'); };
    card.ondragstart = e=>{
      if (changed || busy || onTool) { e.preventDefault(); return; }
      dragged = i;
      e.dataTransfer.effectAllowed = 'move';
      e.dataTransfer.setData('text/plain',name);
      card.classList.add('dragging');
    };
    card.ondragover = e=>{
      if (dragged===null || dragged===i) return;
      e.preventDefault(); e.dataTransfer.dropEffect = 'move';
      const marker = dragged<i?'insertAfter':'insertBefore';
      if (!card.classList.contains(marker)) {
        for (const c of all('#heroes .insertBefore,#heroes .insertAfter')) c.classList.remove('insertAfter','insertBefore');
        card.classList.add(marker);
      }
    };
    card.ondragleave = e=>{ if (!card.contains(e.relatedTarget)) card.classList.remove('insertAfter','insertBefore'); };
    card.ondragend = stopDragging;
    card.ondrop = e=>{
      if (dragged===null) return;
      e.preventDefault();
      const from = dragged;
      stopDragging(); reorder(from,i);
    };
  }
  return card;
}
function stopDragging() {
  dragged = null;
  for (const c of all('#heroes .hero')) c.classList.remove('dragging','insertAfter','insertBefore');
}
function reorder(from,to) {
  if (from===to || changed || to<0 || to>=goalList().length) return;
  work(async()=>{
    const order = goalList().map(g=>g.characterName);
    const [name] = order.splice(from,1);
    order.splice(to,0,name);
    const before = new Map(all('#heroes .hero').map(c=>[c.dataset.name,c.getBoundingClientRect().top]));
    resume(await api('reorder',{order}));
    for (const c of all('#heroes .hero')) {
      const offset = before.get(c.dataset.name)-c.getBoundingClientRect().top;
      if (offset && !reducedMotion.matches) {
        c.style.setProperty('--reorder-offset',offset+'px');
        c.classList.add('reordering');
        const finish = ()=>c.classList.remove('reordering');
        c.addEventListener('animationend',finish,{once:true});
        c.addEventListener('animationcancel',finish,{once:true});
      }
      if (c.dataset.name===name) {
        const moves = c.querySelectorAll('.move');
        const next = moves[to>from?1:0];
        focusAfterWork = next.disabled ? c.querySelector('.move:enabled') : next;
      }
    }
  });
}
function removeGoal(i) {
  const list = [...goalList()];
  // Consecutive removals share the order before the first deletion, even for FIFO undo.
  const order = removalOrder || list.map(g=>g.characterName);
  const [removed] = list.splice(i,1);
  work(async()=>{
    if (list.length) await preview(goalCommand(list),false,false);
    else { await api('clear'); resetPlan(); }
    removalOrder = order;
    focusAfterWork = $('heroes').children[Math.min(i,list.length-1)]?.querySelector('.remove') || $('add');
    toast('已移除 '+removed.characterName,()=>work(async()=>{
      const goals = [...goalList()];
      if (goals.some(g=>g.characterName===removed.characterName)) return toast('该角色已在计划中');
      const rank = order.indexOf(removed.characterName);
      const next = goals.findIndex(g=>order.indexOf(g.characterName)>rank);
      const consecutive = removalOrder===order;
      goals.splice(consecutive ? (next<0 ? goals.length : next) : i,0,removed);
      await preview(goalCommand(goals),false,false);
      if (consecutive) removalOrder = order;
      openPage('planner');
      const restored = all('#heroes .hero').find(card=>card.dataset.name===removed.characterName);
      focusAfterWork = restored?.querySelector('.heroTools button:not(.move)');
      restored?.scrollIntoView({block:'nearest'});
    }));
  });
}
function clearPlan() {
  work(async()=>{
    await api('clear');
    resetPlan();
  });
}
function resetPlan() {
  dismissAI();
  removalOrder = null;
  manual = false; materialFilter = '';
  current = ticket = null; condensed = changed = false;
  savedGrowth = [];
  $('goal').value = command = '';
  renderPlan(); controls();
}
function progress() {
  const plan = current.plan;
  const available = {...owned};
  const blocks = plan.goals.map(()=>[]);
  for (const x of plan.gaps) {
    const perGoal = new Map();
    for (const a of x.allocations) {
      const used = Math.min(a.need,available[x.name] || 0);
      available[x.name] = (available[x.name] || 0)-used;
      for (const i of a.roles) {
        if (!a.need) continue;
        const row = perGoal.get(i) || {need:0,used:0};
        row.need+=a.need; row.used+=used;
        perGoal.set(i,row);
      }
    }
    for (const [i,v] of perGoal) blocks[i].push(v);
  }
  all('.hero .ring').forEach((r,i) => {
    const rows = blocks[i];
    let sum = 0;
    for (const x of rows) {
      sum += x.used/x.need;
    }
    if (plan.goals[i].weapon?.unavailable) {
      setRing(r,0);
      r.querySelector('b').textContent='—';
      r.title='武器暂无公开消耗数据';
    } else setRing(r,sum===rows.length ? 100 : Math.min(99,Math.round(100*sum/rows.length)));
  });
  const items = new Map(plan.gaps.map(x=>[x.name,x]));
  let count = 0;
  for (const row of all('#rows .line')) {
    const item = items.get(row.dataset.name);
    if (row.children[1].textContent!==number(item.need))
      row.children[1].textContent = number(item.need);
    const gap = Math.max(0,item.need-(owned[item.name] || 0));
    const tag = row.querySelector('.amount');
    const label = gap ? number(gap) : '已齐';
    if (tag.textContent!==label) {
      tag.textContent = label;
      tag.className = 'amount '+(gap ? 'gap' : 'ok');
    }
    row.querySelector('.bar').style.width = (gap ? 1-gap/item.need : 1)*100+'%';
    if (!gap) count++;
  }
  $('total').textContent = (plan.budget?.unavailable?.length ? '已知缺口 ' : '缺口 ')+(plan.gaps.length-count)+' / '+plan.gaps.length+' 项';
  $('clearStock').disabled = !Object.values(owned).some(Boolean);
  filterRows();
}
function filterRows() {
  $('rows').classList.toggle('byCategory',!!materialFilter && materialFilter!=='missing');
  let visible = 0;
  for (const row of all('#rows .line')) {
    const match = !materialFilter || (materialFilter==='missing' ?
      !!row.querySelector('.gap') || row.matches(':focus-within') : row.dataset.category===materialFilter);
    if (row.hidden===match) row.hidden = !match;
    if (match) visible++;
  }
  $('rows').querySelector('.emptyNote').hidden = !!visible;
}
function filters(rows) {
  const options = [['','全部'],['missing','仅缺口'],...Object.entries(categories).filter(([key])=>rows.some(r=>r.category===key))];
  if (!options.some(([key])=>key===materialFilter)) materialFilter = '';
  $('categories').replaceChildren(...options.map(([key,title])=>{
    const b = button(title,()=>{
      if (materialFilter===key) return;
      materialFilter = key;
      for (const item of $('categories').children) pressed(item,item===b);
      filterRows();
    });
    pressed(b,key===materialFilter);
    return b;
  }));
}
function draft() {
  return {owned,roster,revision,baseRevision,writer:info.writer};
}
async function writeDraft() {
  if (ended) return;
  const version = revision;
  if (dirty) {
    await api('workspace',draft());
    baseRevision = version;
    if (version!==revision) return;
    dirty = false;
  }
  if (!refreshStock || ended) return;
  const result = await api('restore');
  if (version!==revision) return;
  refreshStock = false;
  current = result;
  // Restore computes the original-resin budget. Never reuse it for a condensed run.
  ticket = changed || condensed ? null : result.ticket;
  progress(); renderTasks(); controls();
}
function persist(stockChanged=false) {
  ticket = null; dirty = true; revision++;
  if (stockChanged) {
    refreshStock = true;
    progress(); controls();
    $('budget').setAttribute('aria-busy','true');
  }
  clearTimeout(timer);
  timer = setTimeout(()=>{
    pending = pending.then(writeDraft).catch(err=>{
      if (refreshStock) $('budget').textContent = '预算待更新';
      report(err,dirty?'草稿未保存。':'重算失败。');
    });
  },240);
}
function resume(result,keepOptions=false) {
  dismissAI();
  removalOrder = null;
  changed = false;
  if (!keepOptions) {
    condensed = manual = false; rounds = 1; $('collect').checked = false;
  }
  current = result; ticket = condensed ? null : result.ticket;
  savedGrowth = current.plan.goals;
  $('goal').value = command = goalCommand(goalList());
  dates = result.schedules;
  renderPlan(); activities(); controls();
}
function stock(row,n) {
  if ((owned[row.name] || 0)===n) return;
  if (n) owned[row.name] = n; else delete owned[row.name];
  persist(true);
}
function syncStock() {
  if (current?.plan.mode==='grow') {
    for (const row of all('#rows .line')) row.querySelector('input').value = owned[row.dataset.name] || 0;
  }
  persist(current?.plan.mode==='grow');
}
let bagNotice, syncReturn = 'planner';
function accountNames() {
  return Object.keys(info.workspace.accountChars).sort((a,b)=>
    info.workspace.accountChars[b].level-info.workspace.accountChars[a].level ||
    icons.avatars[b].rank-icons.avatars[a].rank || info.names.indexOf(b)-info.names.indexOf(a));
}
function picks() {
  const names = accountNames();
  return names.length ? names.slice(0,6) : topPicks;
}
function initialGoal(name) {
  const c = info.workspace.accountChars[name];
  if (!c) return null;
  const g = {characterName:name,levelFrom:c.level,levelTo:90,talentFrom:c.talents,
    talentTo:c.talents.map((v,i)=>Math.max(v,[1,8,8][i]))};
  if (c.weapon) g.weapon = {weaponName:c.weapon.name,levelFrom:c.weapon.level,levelTo:90};
  return g;
}
function quickGoal(name) {
  const g = initialGoal(name);
  return g ? goalText(g) : name+'从1级升到90级，天赋1/8/8';
}
function pickLabel(b,name) {
  b.append(name);
  const c = info.workspace.accountChars[name];
  if (c) b.append(small('Lv. '+c.level));
  return b;
}
function renderAccount() {
  const count = accountNames().length;
  $('accountHint').textContent = (count ? '已同步 '+count+' 名角色' : '可使用 OCR 扫描，也可以直接导入 GOOD 文件') +
    (info.mhy.hasCookie ? '　·　米游社 '+info.mhy.uid : '');
  $('clearMhy').hidden = !info.mhy.hasCookie;
  $('cookie').placeholder = info.mhy.hasCookie ? '已保存 Cookie，留空即可同步' : '粘贴米游社 Cookie';
  $('empty').querySelector('h1').textContent = count ? '从你的角色中选择养成目标' : '选一个想练的角色开始';
  $('emptyHint').textContent = count ? '点头像预览升到 90 级的材料，或自己设定目标。' :
    '同步后按实际等级计算。也可以直接点头像，从 1 级开始预览。';
  $('emptyAction').textContent = count ? '选择养成角色' : '同步我的角色';
  $('emptyAction').onclick = count ? ()=>picker() : ()=>openPage('setup','account');
  $('accountNext').hidden = !count;
  $('accountNext').textContent = syncReturn==='activity' ? '返回角色池' :
    syncReturn==='command' ? '按原话重新规划' : current ? '返回养成计划' : '选择养成角色';
  $('popular').replaceChildren(...picks().map(name=>pickLabel(
    button(portrait(name),()=>work(()=>preview(quickGoal(name),false,false)),'popular'),name)));
}
async function acceptSync(result, plan=false, silent=false) {
  document.querySelector('.goodMissing')?.remove();
  if ($('planOptions').childElementCount) dismissAI();
  info.workspace.lastSync = result.lastSync;
  syncLabel();
  baseRevision = revision = result.revision;
  ticket = null;
  info.workspace.accountChars = result.accountChars;
  // Equipment can change without changing the plan or its level targets.
  for (const card of all('#heroes .hero[data-name]')) {
    const tools = card.querySelector('.heroTools');
    tools.querySelector('.artifactButton')?.remove();
    if (current?.plan.mode==='grow' && piecesFor(card.dataset.name).length)
      tools.append(artifactButton(card.dataset.name));
  }
  info.mhy = result.mhy;
  for (const [dest,source] of [[roster,result.roster],[owned,result.owned]]) {
    for (const k of Object.keys(dest)) delete dest[k];
    Object.assign(dest,source);
  }
  renderAccount(); activities();
  if (wizardStep===4 && wizardRoute==='good' && !silent) wizardImported = !!result.undo;
  if (wizardStep===4 || wizardStep===5) renderWizard();
  if (!silent && result.characterCount && !$('login').open) {
    if (wizardStep===4) focusAfterWork = $('wizardNext');
    else if (!$('setup').hidden) focusAfterWork = $('accountNext');
  }
  bagNotice?.remove();
  if (result.undo) {
    const parts = [];
    if (result.characterCount) parts.push(result.characterCount+' 名角色');
    if (result.materialCount) parts.push(result.materialCount+' 项材料');
    const msg = (plan && !result.characterCount?'已导入 ':'已同步 ')+parts.join('、')+
      (result.skipped?'，另有 '+result.skipped+' 名未匹配':'')+
      (result.capped?'，其中 '+result.capped+' 名超出规划上限，按 90 级计算':'');
    bagNotice = toast(msg,()=>work(async()=>acceptSync(await api('sync_undo',{token:result.undo}))));
  } else if (!silent) toast('已撤回同步');
  if (current?.plan.mode==='grow') {
    for (const row of all('#rows .line')) row.querySelector('input').value = owned[row.dataset.name] || 0;
    if (result.goalsChanged) {
      const restored = await api('restore');
      if (!changed) resume(restored,true);
      else {
        current = restored;
        savedGrowth = current.plan.goals;
        renderPlan();
      }
    } else {
      refreshStock = true;
      await writeDraft();
    }
  }
  if (!$('setup').hidden && !wizardStep && !silent) await refresh();
}
function importBag(files, account=false) {
  work(async()=>{
    if (!account && current?.plan.mode!=='grow') throw Error('请先预览养成目标。');
    const [file] = files;
    if (files.length!==1 || !/\.json$/i.test(file.name)) throw Error('请选择一个 GOOD JSON。');
    if (file.size>2097152) throw Error('文件不能超过 2 MiB。');
    let content;
    try {
      content = new TextDecoder('utf-8',{fatal:true}).decode(await file.arrayBuffer());
      JSON.parse(content);
    } catch { throw Error('无法读取文件，请检查 JSON 格式和 UTF-8 编码。'); }
    const scope = account?'account':current.plan.gaps.map(x=>x.name);
    const result = await api('good',{content,scope,modified:file.lastModified,baseRevision});
    if ($('scanner').open) closeScan();
    if (account) loginOpen(false);
    await acceptSync(result,!account);
  });
}
let scanTimer, checking = false, notifiedStamp = 0, labelTimer;
function syncLabel(message='') {
  clearTimeout(labelTimer);
  if (ended) return;
  const last = info.workspace.lastSync;
  const minutes = Math.max(0,Math.floor((Date.now()-last)/60000));
  const age = minutes<1 ? '刚刚' : minutes<60 ? minutes+' 分钟前' :
    minutes<1440 ? Math.floor(minutes/60)+' 小时前' : Math.floor(minutes/1440)+' 天前';
  $('syncTime').textContent = message || (last ? '上次同步 · '+age : '尚未同步');
  labelTimer = setTimeout(()=>syncLabel(),message ? 8000 : 60000);
}
function goodMissing(account, host) {
  document.querySelector('.goodMissing')?.remove();
  const choose = button('选择 GOOD 文件',()=>$(account?'accountFile':'bagFile').click(),wizardStep?'soft':'primary');
  const note = el('div','goodMissing',small('下载、桌面和文档里没有找到 GOOD 文件。'),choose);
  note.setAttribute('role','status');
  host.after(note);
  return choose;
}
function importLatest(account) {
  return work(()=>loadLatest(account));
}
async function loadLatest(account) {
    const scope = account ? 'account' : current.plan.gaps.map(x=>x.name);
    let result;
    try { result = await api('good_latest',{scope,baseRevision}); }
    catch (err) {
      if ($('scanner').open) {
        if (scanSession.running) pauseScan(scanSession,explain(err));
        else $('scanStatus').textContent = explain(err);
        $('scanFile').className = 'primary';
        focusAfterWork = $('scanFile');
        return;
      }
      if (!err.message.includes('未找到 GOOD')) throw err;
      if (account && wizardStep && wizardStep!==4) {
        toast('未找到 GOOD 文件',()=>$('accountFile').click(),'选择文件');
        return;
      }
      if (wizardStep===4 && wizardRoute==='good') {
        toast('未找到 GOOD 文件，请手动选择 JSON 文件。');
        focusAfterWork = $('wizardNext');
        return;
      }
      const host = account && !$('account').getClientRects().length ? document.querySelector('.progressActions') :
        account ? $('latestAccount').parentElement : $('latestBag').closest('.heading');
      focusAfterWork = goodMissing(account,host);
      focusAfterWork.scrollIntoView({block:'nearest'});
      return;
    }
    if ($('scanner').open) closeScan();
    if (account) loginOpen(false);
    await acceptSync(result,!account);
}
function queueProgress(delay=250) {
  clearTimeout(scanTimer);
  if (ended) return;
  scanTimer = setTimeout(()=>refreshProgress(),delay);
}
async function refreshProgress(manual=false) {
  if (ended || ['watch','ready'].includes(info?.gg?.phase) || document.querySelector('dialog[open]')) return;
  if (busy || checking || dirty || refreshStock) {
    if (busy || checking) queueProgress(800);
    return;
  }
  const version = revision;
  checking = true;
  $('refreshProgress').disabled = true;
  if (manual) syncLabel('正在刷新…');
  try {
    const result = await api('progress',{manual});
    if (ended) return;
    if (result.status==='busy') return queueProgress(800);
    if (result.available && result.stamp!==notifiedStamp && !document.hidden && version===revision) {
      notifiedStamp = result.stamp;
      toast('发现更新的 GOOD 文件',()=>importLatest(true),'一键同步');
    }
    if (result.status==='failed') return syncLabel('角色同步暂不可用');
    if (busy || dirty || version!==revision || document.querySelector('dialog[open]')) return;
    if (result.refresh) {
      await work(async()=>{
        try {
          const synced = await api('progress_apply',{refresh:result.refresh,revision});
          if (synced.unchanged) {
            info.workspace.lastSync = synced.lastSync;
            syncLabel();
          } else await acceptSync(synced,false,true);
        } catch { syncLabel('进度暂未更新'); }
      },'',true);
    } else {
      if (current?.plan.mode==='grow') progress();
      syncLabel(manual ? (result.stamp ? '本地进度已刷新' : '已刷新 · 未找到 GOOD 文件') : '');
      if (manual && !result.stamp) goodMissing(true,document.querySelector('.progressActions'));
    }
  } catch { syncLabel('进度暂未更新'); }
  finally { checking = false; $('refreshProgress').disabled = false; }
}
let qrSession = null;
function stopQr() {
  const state = qrSession;
  qrSession = null;
  $('qrImage').removeAttribute('src');
  if (!state) return;
  clearInterval(state.clock);
  clearTimeout(state.poll);
  clearTimeout(state.probe);
  if (!state.done) api('mhy_qr_cancel',state.id ? {qrId:state.id} : {}).catch(()=>{});
}
function qrPhase(phase, text) {
  $('login').dataset.phase = phase;
  $('qrStatus').textContent = text;
  const showCode = phase==='waiting';
  const retry = phase==='expired' || phase==='error';
  const verify = phase==='verification_required' || phase==='opening' || phase==='verifying';
  $('qrGuide').hidden = verify || phase==='syncing' || phase==='confirmed';
  $('qrFrame').hidden = verify;
  $('qrVerify').hidden = phase!=='verification_required' && phase!=='verifying';
  $('qrVerify').disabled = false;
  $('qrVerify').textContent = phase==='verifying'?'重新打开验证页':'完成验证并重试';
  $('qrCancel').hidden = !verify;
  $('qrImage').hidden = !showCode;
  $('qrRetry').hidden = !retry;
  $('qrGood').hidden = !retry && !verify;
  $('qrMark').hidden = showCode || retry;
  $('qrMark').replaceChildren(...(phase==='scanned' || phase==='confirmed' ? [symbol('pass')] : []));
  if (!showCode) $('qrImage').removeAttribute('src');
  if (!showCode && phase!=='scanned') $('qrTime').textContent = '';
}
function qrFailure(result) {
  stopQr();
  if (result.status==='expired') qrPhase('expired',result.message || '二维码已过期');
  else qrPhase('error',result.message || '无法完成登录，请刷新重试。');
}
async function pollQr(state, verify=false) {
  if (!state || state!==qrSession || state.done) return;
  if (verify ? ($('qrVerify').hidden || $('qrVerify').disabled) : state.polling) return;
  const qrId = state.id;
  // A click supersedes an outstanding expiry poll, including its phase probe.
  clearTimeout(state.poll);
  clearTimeout(state.probe);
  const request = state.polling = Symbol();
  const currentRequest = ()=>state===qrSession && state.polling===request;
  if (verify) {
    clearInterval(state.clock);
    state.verification = true;
    qrPhase('opening','正在打开官方安全验证页…');
  } else if ($('login').dataset.phase==='verifying') {
    // This poll may consume the one-shot callback and commit the sync.
    $('qrVerify').disabled = true;
  }
  // Peek only at local state while a slow role sync owns the operation lock.
  const probe = async()=>{
    if (!currentRequest()) return;
    const phase = await api('mhy_qr_poll',{qrId,phaseOnly:true}).catch(()=>null);
    if (!currentRequest()) return;
    if (phase?.status==='syncing') {
      clearInterval(state.clock);
      qrPhase('syncing','正在同步角色…');
    } else state.probe = setTimeout(probe,650);
  };
  state.probe = setTimeout(probe,400);
  let result;
  try {
    result = await api(verify ? 'mhy_qr_verify' : 'mhy_qr_poll',{qrId});
  } catch (err) {
    if (err.code==='BUSY') result = verify
      ? {status:'verification_required',message:'上次操作尚未结束，请稍后重新打开验证页。'}
      : {status:'waiting'};
    else result = {status:'error'};
  }
  if (!currentRequest()) return;
  state.polling = false;
  $('qrVerify').disabled = false;
  clearTimeout(state.probe);
  if (result.status==='verification_required') {
    clearInterval(state.clock);
    state.verification = true;
    qrPhase(result.status,'登录已确认，需手动完成官方安全验证');
    $('qrTime').textContent = result.message || '请在浏览器中完成安全验证（1034）。';
    // Wait for an explicit click. The verification session outlives the QR code.
    if (result.expiresIn) state.poll = setTimeout(()=>pollQr(state),result.expiresIn*1000);
    return;
  }
  if (result.status==='expired' && state.verification) {
    return qrFailure({status:'expired',message:'安全验证已过期，请重新扫码。'});
  }
  if (result.status==='confirmed') {
    clearInterval(state.clock);
    state.done = true;
    qrPhase('syncing','正在同步角色…');
    await work(()=>acceptSync(result),'',true);
    if (state!==qrSession) return;
    qrPhase('confirmed','已同步 '+result.characterCount+' 名角色');
    $('qrTime').textContent = 'UID '+result.uid;
    $('savedMhy').hidden = true;
    state.poll = setTimeout(()=>loginOpen(false),1500);
    return;
  }
  if (result.status==='opening' || result.status==='verifying') {
    clearInterval(state.clock);
    state.verification = true;
    qrPhase(result.status,result.status==='opening'?'正在打开官方安全验证页…':'请在浏览器中完成官方安全验证，随后将自动重试同步。');
  } else if (result.status==='syncing') {
    clearInterval(state.clock);
    qrPhase('syncing','正在同步角色…');
  } else if (result.status==='scanned') qrPhase('scanned','已扫码，请在手机上确认');
  else if (result.status!=='waiting') return qrFailure(result);
  state.poll = setTimeout(()=>pollQr(state),1500);
}
async function startQr() {
  stopQr();
  const state = qrSession = {};
  qrPhase('loading','正在获取二维码…');
  let result;
  try { result = await api('mhy_qr_start'); }
  catch { result = {status:'error'}; }
  if (state!==qrSession) {
    if (result.qrId) api('mhy_qr_cancel',{qrId:result.qrId}).catch(()=>{});
    return;
  }
  if (!result.qrId) return qrFailure(result);
  state.id = result.qrId;
  const deadline = Date.now()+result.expiresIn*1000;
  const tick = ()=>{
    const seconds = Math.max(0,Math.ceil((deadline-Date.now())/1000));
    $('qrTime').textContent = seconds+' 秒后过期';
    if (!seconds && !state.polling) qrFailure({status:'expired'});
  };
  $('qrImage').src = result.image;
  qrPhase('waiting','等待扫码');
  state.clock = setInterval(tick,1000);
  tick();
  state.poll = setTimeout(()=>pollQr(state),1500);
}
function loginOpen(show) {
  const dialog = $('login');
  $('accountMhy').setAttribute('aria-expanded', String(show));
  $('cookie').value = $('manualError').textContent = '';
  if (!show) {
    stopQr();
    if (dialog.open) dialog.close();
    return;
  }
  dialog.removeAttribute('data-manual');
  $('qrAdvanced').open = false;
  $('savedMhy').hidden = !info.mhy.hasCookie;
  dialog.showModal();
  startQr();
}
let scanSession, scanOrigin;
const scanDrafts = [];
// Keep unfinished scans separate. A subsequent scan or file import must not overwrite one.
function updateScanDrafts() {
  const draft = $('scanDraft');
  draft.hidden = !scanDrafts.length;
  draft.firstElementChild.textContent = '本窗口已保留 '+scanDrafts.length+' 份未导入的扫描结果'+
    (scanDrafts.length===1?' · '+scanDrafts[0].rows.size+' 项待核对':'');
  $('draftChoice').hidden = scanDrafts.length<2;
  $('draftChoice').replaceChildren(...scanDrafts.map(({rows},i)=>
    new Option((i+1)+' · '+rows.values().next().value.name+' 等 '+rows.size+' 项',i)));
  try {
    const saved = scanDrafts.map(({rows,frames,lastItem,bag})=>({
      frames,lastItem,bag,rows:[...rows].map(([key,row])=>[key,{...row,review:[...row.review]}])
    }));
    if (saved.length) sessionStorage.setItem('deskScans',JSON.stringify(saved));
    else sessionStorage.removeItem('deskScans');
  } catch { draft.firstElementChild.textContent += ' · 仅本页保留，请勿刷新'; }
}
function keepScan(state) {
  if (!state?.rows.size) return;
  if (!scanDrafts.includes(state)) scanDrafts.unshift(state);
  updateScanDrafts();
}
function resumeScan() {
  if (busy || ended || scanSession || !scanDrafts.length) return;
  const [state] = scanDrafts.splice($('draftChoice').selectedIndex,1);
  scanSession = state;
  state.closed = false;
  updateScanDrafts();
  scanMode(false);
  $('scanTitle').textContent = '核对扫描结果';
  $('scanPrivacy').textContent = '核对后才会导入';
  $('scanGuide').textContent = '已恢复上次未导入的结果和修改。';
  $('scanCount').textContent = '待导入 '+state.rows.size+' 项';
  $('scanConnect').hidden = true;
  $('scanFile').className = 'link';
  scanOrigin = $('resumeScan');
  $('scanner').showModal();
  reviewScan(state);
}
let leaveScanStamp = 0;
function canLeaveScans() {
  if (!scanSession?.rows.size && !scanDrafts.length) return true;
  const now = Date.now();
  if (now - leaveScanStamp < 6000) { leaveScanStamp = 0; return true; }
  leaveScanStamp = now;
  toast('还有未导入的扫描结果，退出窗口后将丢失；6 秒内再点一次确认放弃。');
  return false;
}
function recordFrame(state, item) {
  const key = (item.kind==='material'?'material:':'character:')+item.name;
  const row = state.rows.get(key) || {name:item.name, review:new Set()};
  const replaced = {
    level:['level','cap'], constellation:['constellation'], talent:['talent0','talent1','talent2'],
    weapon:['weapon','weaponLevel','weaponCap'], material:[]
  }[item.kind];
  if (item.kind==='level' || !item.review?.includes('name')) replaced.push('name');
  if (item.quantity != null) replaced.push('quantity');
  if (item.refinement || (item.weapon && item.weapon!==row.weapon)) replaced.push('refinement');
  for (const field of replaced) row.review.delete(field);
  for (const field of item.review || []) row.review.add(field);
  if (item.kind==='material') row.quantity = item.quantity ?? row.quantity ?? null;
  if (item.kind==='level') Object.assign(row,{level:item.level,cap:item.cap});
  if (item.kind==='constellation') row.constellation = item.constellation ?? row.constellation;
  if (item.kind==='talent') row.talents = item.talents.map((v,i)=>v ?? row.talents?.[i] ?? null);
  if (item.kind==='weapon') {
    if (row.weapon!==item.weapon) { delete row.lock; delete row.refinement; }
    row.review.delete('weaponMissing');
    Object.assign(row,{weapon:item.weapon,weaponLevel:item.level,weaponCap:item.cap});
    if (item.refinement) row.refinement = item.refinement;
    if (typeof item.lock==='boolean') row.lock = item.lock;
  }
  state.rows.set(key,row);
}
function pauseScan(state, message) {
  if (state.manual && state.running) api('good_stop').catch(()=>{});
  clearTimeout(state.timer);
  state.running = false;
  $('scanStatus').textContent = message;
  $('scanRetry').hidden = false;
  $('scanReview').hidden = !state.rows.size;
}
async function readScan(state) {
  if (scanSession!==state || !state.running || ended) return;
  if (Date.now()>state.deadline) return pauseScan(state,'已扫描 5 分钟，自动暂停。');
  try {
    const {observation:item,duplicate} = await api('good_scan');
    if (scanSession!==state || !state.running) {
      if (!ended && state.closed && item && (!duplicate || JSON.stringify(item)!==state.lastItem)) {
        recordFrame(state,item);
        keepScan(state);
      }
      return;
    }
    state.frames++;
    // A request may finish after review opens. Accept its cached result on resume
    // only if this client has not already applied that observation.
    const signature = JSON.stringify(item);
    const repeated = !!item && duplicate && signature===state.lastItem;
    state.lastItem = signature;
    if (item && !repeated) recordFrame(state,item);
    const labels = {level:'属性',talent:'天赋',weapon:'武器',constellation:'命之座',material:'材料'};
    const materials = [...state.rows.values()].filter(row=>'quantity' in row).length;
    $('scanStatus').textContent = repeated ? '画面未变化，已跳过重复识别。请切换页面。' :
      item ? '已识别 '+item.name+' · '+labels[item.kind]+(item.review?.length?'（需核对）':'')+'，请切换页面。' :
      state.rows.size ? '当前页未识别到新内容 · 已保留 '+(state.rows.size-materials)+' 名角色 / '+materials+' 项材料，请继续翻页' :
      '未识别到可用条目，请停留在角色详情或材料详情页。';
    $('scanCount').textContent = '已读取 '+state.frames+' 帧 · '+(state.rows.size-materials)+' 名角色 · '+materials+' 项材料';
    $('scanReview').disabled = !state.rows.size;
  } catch (err) {
    if (scanSession!==state || !state.running) return;
    if (err.code!=='BUSY') {
      $('scanConnect').hidden = !!state.rows.size || (!!mcpConnected() && !err.message.includes('未连接'));
      return pauseScan(state,err.message+' 也可以直接导入 GOOD 文件。');
    }
  }
  state.timer = setTimeout(()=>readScan(state),1100);
}
function scanMode(auto) {
  $('scanNav').hidden = true;
  $('scanCancel').textContent = auto?'停止扫描':'关闭';
  $('scanClose').setAttribute('aria-label',auto?'停止扫描并关闭':'关闭扫描');
  $('scanAdmin').hidden = true;
  $('scanImport').classList.replace('soft','primary');
  $('autoProgress').hidden = !auto;
  $('scanTitle').textContent = auto?'自动扫描全角色':'扫描游戏画面，生成 GOOD 文件';
  $('scanGuide').textContent = auto?'请先按 C 打开角色页。扫描时保持游戏在前台，按 Esc 或 F12 可随时停止。':
    '请依次打开属性、武器、命之座和天赋页，或在背包点选材料。每页停留约 3 秒。';
  $('scanPrivacy').textContent = auto?'仅在游戏前台自动翻页 · 16∶9 简体中文 · 截图不落盘':'手动翻页只读扫描 · 不操作游戏，不保存截图';
  $('scanCancel').classList.toggle('stop',auto);
  $('scanRetry').textContent = auto?'改用手动翻页':'继续扫描';
  $('scanLatest').parentElement.hidden = auto;
}
function startScan(previous, auto=false, missingOnly=false) {
  scanMode(auto);
  const state = scanSession = {rows:previous?.rows || new Map(),frames:previous?.frames || 0,
    lastItem:previous?.lastItem,running:true,deadline:Date.now()+300000,bag:auto==='bag',missingOnly};
  $('scanRows').replaceChildren();
  $('scanStatus').textContent = '正在连接 BetterGI-MCP 并识别画面…';
  $('scanCount').textContent = '';
  $('scanFile').className = 'link';
  $('scanReview').hidden = false;
  $('scanReview').disabled = !state.rows.size;
  $('scanImport').hidden = $('scanRetry').hidden = $('scanConnect').hidden = true;
  if (!$('scanner').open) {
    scanOrigin = workOrigin || document.activeElement;
    $('scanner').showModal();
  }
  $('scanCancel').focus({preventScroll:true});
  if (!auto) { state.manual = true; return readScan(state); }
  state.auto = true;
  $('scanReview').hidden = true;
  $('scanPerson').textContent = '正在确认角色页…';
  $('scanStatus').textContent = '正在连接游戏，请保持当前角色页打开。';
  $('scanCount').textContent = '已扫描 0 名角色';
  const labels = state.bag ? ['摩拉','养成道具','材料'] : ['属性','武器','命之座','天赋'];
  $('scanSteps').replaceChildren(...labels.map(label=>span('',label)));
  if (state.bag) {
    $('scanTitle').textContent = '自动扫描背包';
    $('scanGuide').textContent = '按 B 打开背包，保持游戏在前台。扫描时请勿移动鼠标，按 Esc 或 F12 可随时停止。';
    $('scanPerson').replaceChildren(strong('正在确认背包…'),span('bagMode',missingOnly?'提速 · 仅扫缺口':'扫描全部材料'));
    $('scanStatus').textContent = missingOnly?'正在核对养成目标和库存…':'正在连接游戏…';
    $('scanCount').textContent = '已扫描 0 项材料';
  }
  const options = state.bag ? {mode:'bag',missingOnly} : {};
  if ($('forceScan').checked) {
    options.force = true;
    $('forceScan').checked = false;
  }
  state.start = api('auto_start',options);
  pollAuto(state,state.start);
}
function endAuto(state, message, canRelaunchAdmin=false) {
  if (state!==scanSession || !state.auto) return;
  state.auto = false;
  if (state.closeWhenStopped) {
    if (!state.rows.size) toast(message || '扫描已停止，尚无可核对条目。');
    return closeScan();
  }
  scanMode(false);
  $('scanTitle').textContent = '核对扫描结果';
  $('scanPrivacy').textContent = '自动翻页已停止 · 核对后才会导入';
  $('scanGuide').textContent = message;
  $('scanRetry').textContent = '改用手动翻页';
  $('scanCount').textContent = '已扫描 '+state.rows.size+(state.bag?' 项材料':' 名角色');
  if (state.rows.size) reviewScan(state);
  else {
    pauseScan(state,'尚无可核对条目。请检查游戏连接或选择其他同步方式。');
    $('scanConnect').hidden = !!mcpConnected();
  }
  if (canRelaunchAdmin) {
    $('scanAdmin').hidden = false;
    $('scanConnect').hidden = true;
    $('scanTitle').textContent = state.rows.size?'核对扫描结果':'自动扫描已暂停';
    $('scanPrivacy').textContent = '重启需通过 Windows 授权，之后请重新开始扫描。';
    if (state.rows.size) {
      $('scanGuide').textContent += ' 重启前请先导入要保留的结果。';
      $('scanImport').classList.replace('primary','soft');
    } else {
      $('scanStatus').textContent = '也可以重新扫描，在倒计时结束前手动切到游戏。';
    }
  }
}
function showBagProgress(state,progress) {
  const names = {mora:'摩拉',development:'养成道具',materials:'材料'};
  const tabs = ['mora',...progress.tabs];
  const index = tabs.indexOf(progress.tab);
  $('scanSteps').replaceChildren(...tabs.map((tab,i)=>span(i===index?'active':i<index?'complete':'',names[tab])));
  const item = icons.materials[progress.name];
  const title = progress.name || (progress.tab==='mora'?'正在读取底栏…':'正在定位网格…');
  $('scanPerson').replaceChildren(...(item?[art(icon(item),title,item.rank,'bagIcon')]:[]),
    strong(title),span('bagMode',state.missingOnly?'提速 · 仅扫缺口':'扫描全部材料'));
  $('scanStatus').textContent = '正在扫描「'+names[progress.tab]+'」'+(progress.page?' · 第 '+progress.page+' 屏':'');
  $('scanCount').textContent = '已扫描 '+state.rows.size+' 项材料'+(progress.checked?' · 已检查 '+progress.checked+' 格':'');
}
function mergeScanFrames(state,progress,offset) {
  // Status and cancellation can return overlapping observations.
  for (const item of progress.observations.slice(state.frames-offset)) {
    recordFrame(state,item);
    state.frames++;
  }
}
async function pollAuto(state, request) {
  const offset = state.frames;
  try {
    const progress = await request;
    if (state!==scanSession || !state.auto) return;
    mergeScanFrames(state,progress,offset);
    if (progress.done) return endAuto(state,progress.message,progress.canRelaunchAdmin);
    if (state.cancelling && request!==state.cancelRequest) return;
    state.timer = setTimeout(()=>pollAuto(state,api('auto_status',{offset:state.frames})),progress.message?200:280);
    if (progress.message) {
      $('scanPerson').textContent = progress.message.includes('菜单')?'正在重新识别菜单':'等待原神进入前台';
      if ($('scanStatus').textContent!==progress.message) $('scanStatus').textContent = progress.message;
      return;
    }
    if (state.bag) return showBagProgress(state,progress);
    const index = ['level','weapon','constellation','talent','next'].indexOf(progress.tab);
    const steps = [...$('scanSteps').children];
    steps.forEach((step,i)=>step.className=i===index?'active':i<index?'complete':'');
    $('scanPerson').replaceChildren(...(progress.name?[portrait(progress.name),strong(progress.name)]:['正在确认角色页…']));
    $('scanStatus').textContent = index===4?'正在切换下一名角色…':'正在识别 · '+steps[index].textContent;
    $('scanCount').textContent = '已扫描 '+state.rows.size+' 名角色';
  } catch (err) {
    if (state!==scanSession || !state.auto) return;
    let message = explain(err);
    if (request!==state.start) {
      if (state.cancelling && request!==state.cancelRequest) return;
      // A failed status read may still have delivered new rows to the server.
      state.cancelling = true;
      try {
        const offset = state.frames;
        const stopped = await api('auto_cancel',{offset});
        if (state!==scanSession || !state.auto) return;
        mergeScanFrames(state,stopped,offset);
      } catch {
        message += ' 无法确认已停止，请按 F12 急停。';
        state.closeWhenStopped = false;
      }
    }
    endAuto(state,message);
  }
}
function cancelScan(close=false) {
  const state = scanSession;
  if (!state?.auto) return closeScan();
  if (close===true) state.closeWhenStopped = true;
  if (state.cancelling) return;
  state.cancelling = true;
  clearTimeout(state.timer);
  $('scanStatus').textContent = '正在停止…';
  state.start.then(()=>{
    if (state!==scanSession || !state.auto) return;
    state.cancelRequest = api('auto_cancel',{offset:state.frames});
    pollAuto(state,state.cancelRequest);
  },()=>{});
}
let scanCursor;
function filterScan() {
  const sections = all('#scanRows section');
  let count = 0;
  for (const section of sections) {
    const issue = !!section.querySelector('.scanCheck,:invalid');
    section.classList.toggle('issue',issue);
    if (issue) count++;
    section.hidden = $('scanOnly').checked && !issue && !section.matches(':focus-within');
  }
  $('scanIssues').textContent = count ? count+' / '+sections.length+' 项异常' : '暂无异常';
  $('scanNext').disabled = !count;
  if (!count && $('scanOnly').checked) {
    $('scanOnly').checked = false;
    for (const section of sections) section.hidden = false;
  }
  $('scanOnly').disabled = !count;
}
function nextScanIssue() {
  filterScan();
  const issues = all('#scanRows .issue');
  if (!issues.length) return;
  const section = scanCursor = issues[(issues.indexOf(scanCursor)+1)%issues.length];
  const target = section.querySelector(':invalid, .scanCheck input, .scanCheck select') || section;
  target.focus({preventScroll:true});
  section.scrollIntoView({block:'center'});
}
function reviewScan(state) {
  pauseScan(state,[...state.rows.values()].every(row=>'quantity' in row) ?
    '请核对材料名称和持有数量，补齐或移除空白项。未扫描的库存会保留。' :
    '请补齐空白项，核对等级上限和不含加成的基础天赋。未扫描的条目会保留。');
  $('scanReview').hidden = true;
  $('scanNav').hidden = false;
  $('scanOnly').checked = false;
  $('scanCancel').textContent = '稍后核对';
  $('scanTitle').textContent = '核对扫描结果';
  scanCursor = null;
  $('scanImport').hidden = false;
  $('scanRows').replaceChildren();
  for (const [key,row] of state.rows) {
    let fields = el('div','scanFields');
    const remove = button('移除',()=>{
      state.rows.delete(key);
      section.remove();
      $('scanImport').disabled = !state.rows.size;
      $('scanCount').textContent = '待导入 '+state.rows.size+' 项';
      filterScan();
    },'link');
    remove.type = 'button';
    const marks = [];
    const heading = (title,labels)=>{
      const line = el('div','scanHeading',strong(title));
      const note = span('');
      marks.push(()=>{
        const marked = Object.keys(labels).filter(k=>row.review.has(k)).map(k=>labels[k]);
        note.className = marked.length?'scanCheck':'';
        note.textContent = marked.length?'需核对 · '+marked.join('、'):'';
      });
      line.append(note);
      return line;
    };
    if ('quantity' in row) {
      if (row.quantity==null) row.review.add('quantity');
    } else {
      if (row.constellation==null) row.review.add('constellation');
      if (!row.weapon) row.review.add('weaponMissing');
      for (let i=0;i<3;i++) if (row.talents?.[i]==null) row.review.add('talent'+i);
      if (row.weapon && row.refinement==null) row.review.add('refinement');
      if (row.weapon && row.lock==null) row.review.add('lock');
    }
    const title = heading(row.name,{name:'名称',level:'等级',cap:'上限',constellation:'命座',weaponMissing:'武器未读取',talent0:'普通攻击',
      talent1:'元素战技',talent2:'元素爆发',quantity:'持有数量'});
    title.append(remove);
    const section = el('section','',title,fields);
    section.tabIndex = -1;
    section.setAttribute('aria-label',row.name);
    const update = ()=>{
      for (const render of marks) render();
      for (const input of section.querySelectorAll('input,select'))
        input.parentElement.classList.toggle('scanCheck',row.review.has(input.dataset.field) || !input.validity.valid);
    };
    section.oninput = section.onchange = ()=>{ update(); filterScan(); };
    const field = (label,obj,k,min,max,choices)=>{
      const input = el(choices?'select':'input');
      if (choices) {
        input.add(new Option('请选择',''));
        choices.forEach(([label,value])=>input.add(new Option(label,value)));
      } else Object.assign(input,{type:'number',min,max,step:1});
      input.required = true;
      input.dataset.field = obj===row.talents ? 'talent'+k : k;
      input.value = obj[k] ?? '';
      input.oninput = ()=>{
        obj[k] = input.value==='' ? null : k==='lock' ? input.value==='true' : Number(input.value);
        if (input.validity.valid) row.review.delete(input.dataset.field);
      };
      fields.append(el('label','',label,input));
      return input;
    };
    const levels = (label,key,capKey)=>{
      const caps = [20,40,50,60,70,80,90];
      const level = field(label,row,key,1,90);
      const cap = field('等级上限',row,capKey,0,0,caps.map(n=>[n,n]));
      const bounds = ()=>{
        level.min = caps[caps.indexOf(Number(cap.value))-1] || 1;
        level.max = cap.value || 90;
      };
      cap.onchange = bounds;
      bounds();
    };
    if ('quantity' in row) field('持有数量',row,'quantity',0,999999999);
    else {
      levels('角色等级','level','cap');
      field('命座',row,'constellation',0,6);
      row.talents ||= [];
      ['普通攻击','元素战技','元素爆发'].forEach((name,i)=>field(name,row.talents,i,1,10));
      if (row.weapon) {
        fields = el('div','scanFields');
        section.append(heading(row.weapon,{weapon:'名称',weaponLevel:'等级',weaponCap:'上限',refinement:'精炼',lock:'锁定'}),fields);
        levels('武器等级','weaponLevel','weaponCap');
        field('精炼',row,'refinement',1,5);
        field('锁定',row,'lock',0,0,[['已锁定',true],['未锁定',false]]);
      }
    }
    update();
    $('scanRows').append(section);
  }
  filterScan();
  $('scanRows').scrollTop = 0;
  $('scanImport').disabled = !state.rows.size;
  $('scanRows').querySelector('input,select')?.focus({preventScroll:true});
}
function closeScan(imported=false) {
  if (scanSession?.manual && scanSession.running) api('good_stop').catch(()=>{});
  clearTimeout(scanSession?.timer);
  if (scanSession && !imported) {
    scanSession.running = false;
    scanSession.closed = true;
    keepScan(scanSession);
  }
  scanSession = null;
  $('scanRows').replaceChildren();
  $('scanner').close();
  const origin = scanOrigin?.getClientRects().length ? scanOrigin :
    !$('generateGood').getClientRects().length ? (wizardStep ? $('wizardNext') : $('goal')) : $('generateGood');
  if (busy) focusAfterWork = origin;
  else origin.focus({preventScroll:true});
}
let ggTimer, ggGeneration = 0;
function showGG(status) {
  clearTimeout(ggTimer);
  info.gg = status;
  const downloading = status.phase==='download', active = status.phase!=='idle';
  $('ggAction').hidden = active;
  $('ggAction').textContent = status.installed?'启动 GGScanner 并自动导入':'一键获取 GGScannerOCR';
  $('ggGuide').hidden = !status.installed || status.phase==='ready';
  $('ggCancel').hidden = !active;
  $('ggCancel').textContent = downloading?'取消下载':'停止监听';
  $('ggProgress').hidden = !downloading;
  if (downloading) {
    $('ggProgress').max = status.total;
    $('ggProgress').value = status.downloaded;
  }
  const note = downloading?'正在获取官方 OCR 版 · '+Math.floor(status.downloaded/status.total*100)+'%':status.message;
  $('ggStatus').textContent = note;
  $('ggStatus').hidden = !note;
  if (active && !ended) ggTimer = setTimeout(pollGG,600);
}
async function pollGG() {
  if (ended) return;
  const id = ggGeneration;
  try {
    const status = await api('gg_status');
    if (id!==ggGeneration || ended) return;
    showGG(status);
    // Preserve the full undo interval while the user is in the game or a modal.
    if (status.phase!=='ready' || busy || document.hidden || !document.hasFocus() ||
        document.querySelector('dialog[open]')) return;
    await work(async()=>{
      if (id!==ggGeneration) return;
      const result = await api('gg_import');
      showGG({phase:'idle',installed:true,message:'已读取 GGScanner 导出。材料数量请用自带背包扫描补齐。'});
      await acceptSync(result);
    },'',true);
  } catch (err) {
    if (id!==ggGeneration || ended) return;
    if (err.code==='BUSY') ggTimer = setTimeout(pollGG,800);
    else showGG({phase:'idle',installed:info.gg.installed,message:explain(err)});
  }
}
function bindScanner() {
  window.addEventListener('beforeunload',event=>{
    if (!ended && (scanSession?.rows.size || scanDrafts.length)) {
      event.preventDefault();
      event.returnValue = true;
    }
  });
  try {
    const saved = JSON.parse(sessionStorage.getItem('deskScans') || '[]');
    for (const draft of saved) {
      draft.rows = new Map(draft.rows.map(([key,row])=>[key,{...row,review:new Set(row.review)}]));
      if (draft.rows.size) scanDrafts.push(draft);
    }
    updateScanDrafts();
  } catch { toast('上次的扫描结果无法恢复，请重新扫描。'); }
  $('resumeScan').onclick = resumeScan;
  $('scanOnly').onchange = ()=>{ scanCursor = null; filterScan(); $('scanRows').scrollTop = 0; };
  $('scanNext').onclick = nextScanIssue;
  $('scanRows').onfocusout = ()=>requestAnimationFrame(()=>{
    if (scanSession && !$('scanNav').hidden && $('scanOnly').checked) filterScan();
  });
  $('scanClose').onclick = ()=>cancelScan(true);
  showGG(info.gg);
  $('ggAction').onclick = ()=>work(async()=>{
    ++ggGeneration;
    showGG(await api(info.gg.installed?'gg_launch':'gg_get'));
  });
  $('ggCancel').onclick = ()=>work(async()=>{
    showGG(await api('gg_cancel'));
    ++ggGeneration;
  });
  $('autoGood').onclick = ()=>startScan(null,true);
  $('bagMissing').checked = !!info.workspace.goals.length;
  $('autoBag').onclick = ()=>work(()=>startScan(null,'bag',$('bagMissing').checked),'',true);
  $('generateGood').onclick = ()=>startScan();
  $('scanRetry').onclick = ()=>startScan(scanSession);
  $('scanAdmin').onclick = ()=>work(async()=>{
    if (!canLeaveScans()) return;
    $('scanStatus').textContent = '请在 Windows 提示中确认授权…';
    try {
      await api('relaunch_admin');
    } catch (err) {
      $('scanStatus').textContent = err.message;
      return;
    }
    stopBackground();
    sessionStorage.removeItem('desk');
    $('scanStatus').textContent = '已请求以管理员身份重新启动，可以关闭此窗口。';
    window.close();
  },'',true);
  $('scanReview').onclick = ()=>reviewScan(scanSession);
  $('scanCancel').onclick = ()=>cancelScan();
  $('scanConnect').onclick = ()=>{
    closeScan();
    returnToSync = true;
    if (wizardStep) work(async()=>{ goToStep(2); await refresh(); });
    else openPage('setup','connection');
  };
  $('scanner').oncancel = event=>{event.preventDefault(); if (!busy) cancelScan();};
  $('scanFile').onclick = ()=>{
    if (scanSession.running) pauseScan(scanSession,'已暂停，可以选择文件或继续扫描。');
    $('accountFile').click();
  };
  $('scanLatest').onclick = ()=>importLatest(true);
  $('scanForm').onsubmit = event=>{
    event.preventDefault();
    if (!scanSession || scanSession.running || $('scanImport').hidden) return;
    work(async()=>{
      let result;
      const rows = [...scanSession.rows.values()].map(({review,...row})=>row);
      try { result = await api('good_generate',{rows,baseRevision}); }
      catch (err) { $('scanStatus').textContent = err.message; return; }
      const bagOnly = rows.every(row=>'quantity' in row);
      closeScan(true);
      const link = el('a');
      link.href = URL.createObjectURL(new Blob([JSON.stringify(result.snapshot,null,2)],{type:'application/json'}));
      link.download = bagOnly ? 'good.json' : 'BGI-Compass-GOOD-'+Date.now()+'.json';
      link.click();
      setTimeout(()=>URL.revokeObjectURL(link.href),30000);
      await acceptSync(result);
    },'',true);
  };
}

function bindAccount() {
  $('refreshProgress').onclick = ()=>refreshProgress(true);
  $('latestBag').onclick = ()=>importLatest(false);
  $('latestAccount').onclick = ()=>importLatest(true);
  syncLabel();
  renderAccount();
  $('poolSync').onclick = ()=>openPage('setup','pool');
  $('accountNext').onclick = ()=>{
    const from = syncReturn;
    openPage(from==='activity'?'activity':'planner');
    if (from==='activity') $('poolAdd').focus();
    else if (from==='command') {
      const text = $('goal').value.trim();
      work(()=>submitCommand(text),'规划中…');
    } else if (!current) { $('add').focus(); picker(); }
    else $('goal').focus();
  };
  $('accountGood').onclick = ()=>$('accountFile').click();
  $('accountFile').onchange = ()=>{
    const files = [...$('accountFile').files]; $('accountFile').value = '';
    if (files.length) importBag(files,true);
  };
  $('accountMhy').onclick = ()=>work(()=>loginOpen(true),'',true);
  $('qrGood').onclick = ()=>{ loginOpen(false); startScan(); };
  bindScanner();
  $('qrClose').onclick = $('qrCancel').onclick = ()=>loginOpen(false);
  $('qrVerify').onclick = ()=>pollQr(qrSession,true);
  $('login').onclose = ()=>{ if (!$('login').open) loginOpen(false); };
  $('qrRetry').onclick = startQr;
  $('qrAdvanced').ontoggle = ()=>{
    if (!$('login').open) return;
    const manual = $('qrAdvanced').open;
    $('login').toggleAttribute('data-manual',manual);
    $('manualError').textContent = '';
    if (manual) { stopQr(); $('cookie').focus(); }
    else {
      $('cookie').value = '';
      if (!qrSession) startQr();
    }
  };
  $('savedMhy').onclick = ()=>{ stopQr(); $('syncMhy').click(); };
  $('syncMhy').onclick = ()=>work(async()=>{
    const cookie = $('cookie').value.trim();
    $('cookie').value = '';
    let result;
    try {
      if (!cookie && !info.mhy.hasCookie) throw Error('请先粘贴米游社 Cookie。');
      result = await api('mhy_sync',{cookie});
    } catch (err) {
      if ($('qrAdvanced').open) {
        $('manualError').textContent = explain(err);
        $('qrGood').hidden = false;
      }
      else qrFailure({message:'已保存的账号无法同步，请重新扫码。'});
      return;
    }
    loginOpen(false);
    await acceptSync(result);
  });
  $('clearMhy').onclick = ()=>work(async()=>{
    info.mhy = await api('mhy_clear');
    loginOpen(false); renderAccount(); toast('已清除米游社凭据');
  });
}
function clearStock() {
  const snapshot = {...owned};
  for (const key of Object.keys(owned)) delete owned[key];
  syncStock();
  toast('已清空库存',()=>{
    for (const [key,n] of Object.entries(snapshot)) owned[key] ??= n;
    syncStock();
  });
}
function renderPlan() {
  $('empty').hidden = !!current;
  const theater = current?.plan.mode==='theater';
  const show = current?.plan.mode==='grow' || theater;
  $('bento').hidden = !show || !current.plan.goals.length;
  $('latestBag').hidden = $('importBag').hidden = $('clearStock').hidden = theater;
  $('heroes').replaceChildren(...(show ? current.plan.goals.map(hero) : []));
  if (show) {
    if (theater && !current.plan.goals.length)
      $('heroes').append(el('article','hero',el('h2','','剧诗备战'),button('查看角色池',()=>openPage('activity'),'soft')));
    const rows = [...current.plan.gaps].sort((a,b)=>Object.keys(categories).indexOf(a.category)-Object.keys(categories).indexOf(b.category));
    $('rows').replaceChildren(...rows.map(x=>{
      const mat = material(x);
      const quantity = theater ? span('',number(owned[x.name] || 0)) :
        step(x.name+'已有',owned[x.name] || 0,0,Number.MAX_SAFE_INTEGER,n=>stock(x,n));
      const line = el('div','line',mat,span('',number(x.need)),quantity,span('amount'),span('bar'));
      line.dataset.category = x.category; line.dataset.name = x.name; line.dataset.rank = mat.firstChild.dataset.rank;
      return line;
    }));
    $('rows').append(el('div','emptyNote',current.plan.budget?.unavailable?.join('、') ||
      (rows.length?'材料已备齐':'目标已达成')));
    filters(rows);
    progress();
  } else if (current?.plan.mode === 'stygian') {
    $('heroes').append(el('article','hero',bossArt(),el('h2','','幽境困难'),span('muted',current.tasks[0] || '当前未开放'),
      button('返回养成计划',()=>savedGrowth.length ? work(async()=>resume(await api('restore'))) : clearPlan(),'soft')));
  }
  renderTasks();
}
const serverDay = () => new Date(Date.now()+(8-4)*3600000).getUTCDay() || 7;
function refreshServerDay() {
  if (document.hidden || busy || checking || dirty || refreshStock || changed || followUp ||
      current?.plan.mode!=='grow' || current.plan.day===serverDay() || document.querySelector('dialog[open]')) return;
  work(async()=>{
    resume(await api('restore'));
    toast('秘境开放日已刷新，请重新核对今日计划。');
  },'',true);
}
function renderTasks() {
  const plan = current?.plan;
  const day = plan?.day || serverDay();
  renderResinReminder();
  $('today').textContent = '星期'+'一二三四五六日'[day-1];
  const previousCards = new Map(all('.domain').map(card=>[card.dataset.key,card]));
  const nextCards = [];
  $('task').replaceChildren();
  const budget = plan?.budget;
  $('budget').removeAttribute('aria-busy');
  const total = budget?.total;
  const unknown = budget?.unavailable?.join('、');
  $('budget').textContent = !total ? '' : !total.resin && budget.excluded.length ?
    '剩余材料暂无体力估算' : !total.resin ? '已备齐' :
    '≈ '+number(total.resin)+' 体力 · 约 '+number(total.days)+' 天'+(budget.excluded.length?'（部分材料）':'');
  if (unknown) $('budget').textContent = (total?.resin ? $('budget').textContent+' · ' : '')+unknown;
  const roundResin = condensed ? 60 : budget?.round?.resin;
  $('budget').title = budget ? [total?.resin?'按自然恢复折合 '+number(total.days)+' 天，未扣当前树脂余额':'',
    '世界等级 '+budget.worldLevel+' · 每日恢复 '+budget.dailyResin+' 点 · 自然上限 '+budget.naturalCap+' 点',
    budget.round?'本轮折合 '+roundResin+' 原粹 · 约 '+number(Math.round(roundResin*100/budget.dailyResin)/100)+' 天':'',
    budget.excluded.length?'未计入 '+budget.excluded.join('、'):'',
    ...plan.notes.filter(n=>n.includes('共用'))].filter(Boolean).join('\n') : '';
  (plan?.tasks || []).forEach((t,index)=>{
    if (t.kind === 'domain' && !plan.gaps.some(x=>x.group===t.group && x.need>(owned[x.name]||0))) return;
    $('task').add(new Option(t.kind==='domain'?t.domain+' · '+t.group:current.tasks[index],String(index)));
    if (t.kind !== 'domain') return;
    const key = day+'-'+t.domain+'-'+t.group;
    let card = previousCards.get(key);
    if (!card) {
      const days = span('days',...Array.from('一二三四五六日',(label,i)=>{
        const d = i+1;
        return span(d===day?'now':d===7||d===t.row||d===t.row+3?'open':'',label);
      }));
      card = button(domainLabel(t),()=>{
        manual = true; $('task').value = card.dataset.index; chooseTask();
      },'domain');
      card.dataset.key = key;
      card.append(el('small','reason'),days);
    }
    const reasons = t.reasons.filter(r=>r!=='今日开放').map(r=>r.replace(' 名角色',' 人'));
    const why = card.querySelector('.reason');
    why.textContent = reasons.join(' · ').replace('缺口约 ','约 ');
    if (t.priority===1) why.prepend(span('badge','首选'));
    card.title = (t.priority===1?'今日最推荐先刷 · ':'')+t.reasons.join(' · ');
    card.dataset.index = index;
    nextCards.push(card);
  });
  const list = $('domains');
  if (list.children.length!==nextCards.length || nextCards.some((card,i)=>card!==list.children[i]))
    list.replaceChildren(...nextCards);
  const options = [...$('task').options];
  if (!options.length) {
    $('task').add(new Option('暂无任务',''));
    $('domains').append(el('div','emptyNote','今天没有待刷秘境'));
    manual = false;
  } else {
    const selected = manual && options.find(o=>o.text===selection);
    if (!selected) manual = false;
    $('task').value = (selected || options[0]).value;
  }
  chooseTask();
}
function chooseTask() {
  selection = $('task').selectedOptions[0]?.text || '';
  for (const b of all('.domain')) {
    const active = b.dataset.index === $('task').value;
    b.classList.toggle('selected',active); pressed(b,active);
  }
}
const originalCost = kind => kind==='stygian'?20:40;
function planStatus(closed) {
  $('targetTitle').hidden = !$('heroes').childElementCount;
  const block = $('planBlock'), fix = $('planFix');
  block.hidden = !current;
  if (!current) return;
  let reason, action;
  if (changed) {
    reason = '目标有未预览的修改'; action = '预览修改';
    fix.onclick = ()=>$('preview').click();
  } else if (closed || !$('task').value) {
    reason = closed ? '幽境已停止排入' : '今日无待刷秘境'; action = '查看排期';
    fix.onclick = ()=>openPage('activity');
  } else if (!env || env.reason) {
    reason = env?.reason || '尚未检查游戏连接'; action = env ? '去修复' : '检查环境';
    fix.onclick = ()=>openPage('setup');
  } else {
    block.hidden = true;
    return;
  }
  $('blockReason').textContent = reason;
  fix.textContent = action;
}
// The first two resin options include artwork. Their widths and rows vary with the viewport.
function alignResinIndicator() {
  const track = $('resins'), active = track.querySelector('[aria-pressed=true]');
  if (!active || $('dock').hidden) return;
  const parent = track.getBoundingClientRect(), rect = active.getBoundingClientRect();
  track.style.setProperty('--resin-x',(rect.left-parent.left)+'px');
  track.style.setProperty('--resin-y',(rect.top-parent.top)+'px');
  track.style.setProperty('--resin-width',rect.width+'px');
  track.style.setProperty('--resin-height',rect.height+'px');
  track.classList.add('positioned');
}
function controls() {
  const ready = env && !env.reason;
  $('live').classList.toggle('ok',!!ready);
  $('live').lastElementChild.textContent = ready ? '已就绪' : env ? '未就绪' : '待检查';
  const strategy = ready && current?.plan.mode==='grow';
  $('setupLink').hidden = !!ready && !strategy;
  $('setupLink').textContent = strategy ? '查看战斗策略 ›' : '去完成准备 ›';
  for (const b of all('.move')) b.disabled = changed || b.dataset.edge==='true';
  $('condensed').disabled = !current || changed || current.plan.mode==='theater';
  $('save').disabled = !current || changed || (current.plan.mode==='theater' && !ticket);
  const closed = current?.plan.mode==='stygian' && !stygianStatus().canRun;
  planStatus(closed);
  $('task').disabled = !$('task').value || changed || closed;
  $('run').disabled = !ready || $('task').disabled || !current || refreshStock;
  const grow = current?.plan.mode==='grow' && !changed;
  if (current?.plan.mode!=='grow' || condensed) rounds = 1;
  const gaps = grow ? current.plan.gaps.filter(x=>['local-specialty','enemy'].includes(x.category) && x.gap>0) : [];
  $('collect').disabled = !gaps.length || refreshStock;
  if (!changed && !refreshStock && $('collect').disabled) $('collect').checked = false;
  $('collect').parentNode.title = gaps.length?'仅采集 '+gaps.map(x=>x.name).join('、'):'当前没有采集缺口';
  $('originalLabel').textContent = '1 次 · '+originalCost(current?.plan.mode)+' 原粹';
  const previousResin = $('resins').querySelector('[aria-pressed=true]');
  pressed($('original'),!condensed && rounds===1); pressed($('condensed'),condensed);
  for (const b of all('#resins [data-rounds]')) {
    b.disabled = !grow;
    pressed(b,!condensed && Number(b.dataset.rounds)===rounds);
  }
  if (previousResin?.getAttribute('aria-pressed')!=='true') alignResinIndicator();
  $('run').textContent = rounds>1 || $('collect').checked?'核对计划':'核对后开刷';
  $('planNext').textContent = returnToSync ? '返回角色同步' : !$('run').disabled ? '核对今日计划' : current ? '返回养成' : '选择养成角色';
  $('planNext').className = !$('run').disabled ? 'primary' : 'soft';
}
async function preview(text, inspect = false, resin = condensed) {
  ticket = null;
  const theater = /^(幻想真境)?剧诗/.test(text.trim());
  const resetOptions = theater || text!==command;
  if (resetOptions) resin = false;
  const body = {text,roster,owned:{},inspect:inspect || resin,condensed:resin,baseRevision};
  const result = await api('preview',body);
  if (resetOptions) { rounds = 1; $('collect').checked = false; }
  baseRevision = revision = result.revision;
  if (text!==command || !aiSource) dismissAI();
  if (text!==command) manual = false;
  dates = result.schedules;
  if (result.env) { env = result.env; renderChecks(); }
  if (result.plan.mode === 'theater') {
    condensed = false;
    for (const g of result.plan.goals) if (g.levelSource==='manual') roster[g.characterName] = g.levelFrom;
    $('goal').value = command; changed = false; openPage('activity'); return;
  }
  const sameGrowth = result.plan.mode==='grow' && current?.plan.mode==='grow' && text===command;
  current = result; ticket = result.ticket; condensed = resin;
  command = text; $('goal').value = aiSource || text; changed = false;
  if (result.plan.mode === 'grow') {
    savedGrowth = result.plan.goals;
    removalOrder = null;
  }
  if (sameGrowth) renderTasks(); else renderPlan();
  activities(); controls();
}

function picker(pool = false, index = -1) {
  poolMode = pool; editing = index; filter = '';
  $('pickerError').textContent = $('find').value = '';
  $('pickerTitle').textContent = pool ? '加入角色池' : '添加角色';
  $('editor').hidden = true; $('browse').hidden = false;
  if (index >= 0) edit(goalList()[index].characterName, goalList()[index]);
  else grid();
  if (!$('picker').open) $('picker').showModal();
  (index < 0 ? $('find') : $('editor').querySelector('input')).focus({preventScroll:true});
  $('picker').scrollTop = 0;
}
function grid() {
  $('filters').replaceChildren(...['',...'火水风雷草冰岩'].map(key=>{
    const b = button(key || '全部',()=>{ filter = key; grid(); $('filters').querySelector('[aria-pressed=true]').focus(); });
    if (key) b.prepend(element(key));
    pressed(b,key===filter);
    return b;
  }));
  const names = [...new Set([...accountNames(),...topPicks,...info.names])].filter(name=>
    (!filter || icons.avatars[name].element===filter) && name.includes($('find').value.trim()));
  $('grid').replaceChildren(...names.map(n=>{
    if (!tiles.has(n)) {
      const b = button(portrait(n),()=>choose(n),'tile');
      b.append(span('',n)); tiles.set(n,b);
    }
    return tiles.get(n);
  }));
  $('grid').scrollTop = 0;
  if (!names.length) $('grid').append(el('div','emptyNote','未找到角色'));
}
function choose(name) {
  if (poolMode) {
    roster[name] ??= info.workspace.accountChars[name]?.level || goalList().find(g=>g.characterName===name)?.levelFrom || 1;
    persist(); $('picker').close(); renderPool();
    all('#pool input').find(input=>input.getAttribute('aria-label')===name+'等级')?.select();
    return;
  }
  editing = goalList().findIndex(g=>g.characterName===name);
  edit(name,goalList()[editing]);
  $('editor').querySelector('input').focus({preventScroll:true});
  $('picker').scrollTop = 0;
}
const artifactSlots = ['生之花','死之羽','时之沙','空之杯','理之冠'];
const noArtifacts = '未同步圣遗物（米游社扫码或导入含圣遗物的 GOOD 文件后可查看）';
const piecesFor = name => info.workspace.accountChars[name]?.artifacts || [];
function artifactButton(name) {
  return button('圣遗物',()=>showArtifacts(name),'artifactButton');
}
function artifactCard(slot,piece) {
  const card = el('section','artifactCard');
  const head = el('div','artifactSlot',strong(slot));
  card.append(head);
  if (!piece) {
    card.append(small('无部位数据'));
    return card;
  }
  const {level,rarity,main,subs} = piece;
  if (level!=null) head.append(span('artifactLevel','+'+level));
  card.append(el('h3','',piece.name || '名称未知'),small(piece.set || '套装未知'),
    span('stars',rarity ? '★'.repeat(rarity) : '星级未知'),
    el('div','artifactMain',small(main?.name || '主词条未提供'),strong(main?.value || '—')));
  for (const stat of subs) {
    const label = span('',stat.name);
    if (stat.times>0) {
      const upgrade = span('artifactRoll','×'+stat.times);
      upgrade.title = '强化 '+stat.times+' 次';
      label.append(upgrade);
    }
    card.append(el('div','artifactSub',label,strong(stat.value)));
  }
  if (!subs.length) card.append(small('无副词条数据'));
  return card;
}
function showArtifacts(name) {
  const names = accountNames();
  const goals = goalList().map(g=>g.characterName);
  name ||= goals.find(n=>piecesFor(n).length) || names.find(n=>piecesFor(n).length) || goals[0] || names[0];
  const dialog = $('artifacts'), body = $('artifactBody'), pieces = piecesFor(name);
  $('artifactTitle').textContent = (name ? name+' · ' : '')+'圣遗物';
  const summary = el('div','artifactSummary');
  if (name) summary.append(portrait(name));
  const counts = new Map();
  for (const p of pieces) if (p.set) counts.set(p.set,(counts.get(p.set)||0)+1);
  const active = [];
  for (const [set,n] of counts) {
    const tier = /^祭[火水雷冰]之人$/.test(set) ? 1 : n>=4 ? 4 : n>=2 ? 2 : 0;
    if (tier) active.push(set+' '+tier+' 件');
  }
  if (pieces.length) summary.append(el('div','artifactSets',small('已激活套装'),
    strong(active.join('  +  ') || '未识别到激活套装')));
  else summary.append(small(noArtifacts));
  const choices = new Set([name,...goals,...names].filter(Boolean));
  if (choices.size>1 && !$('picker').open) {
    const select = el('select');
    select.setAttribute('aria-label','切换圣遗物角色');
    for (const n of choices) select.add(new Option(n,n));
    select.value = name;
    select.onchange = ()=>{ showArtifacts(select.value); body.querySelector('select').focus(); };
    summary.append(select);
  }
  body.replaceChildren(summary);
  if (pieces.length) body.append(el('div','artifactGrid',...artifactSlots.map(slot=>
    artifactCard(slot,pieces.find(p=>p.slot===slot)))));
  if (!dialog.open) {
    const origin = workOrigin || document.activeElement;
    dialog.addEventListener('close',()=>{
      if (!busy && !dialog.open && origin.isConnected) origin.focus({preventScroll:true});
    },{once:true});
    dialog.showModal();
  }
  body.scrollTop = 0;
}
function edit(name,g) {
  $('browse').hidden = true; $('editor').hidden = false;
  $('pickerTitle').textContent = g ? '编辑目标' : '设定目标';
  const a = icons.avatars[name];
  const preset = g || initialGoal(name);
  const draft = {characterName:name,levelFrom:preset?.levelFrom || 1,levelTo:preset?.levelTo || 90,
    talentFrom:[...(preset?.talentFrom || [1,1,1])],talentTo:[...(preset?.talentTo || [1,8,8])]};
  const field = (label, ...items) => el('div','field',span('',label),...items);
  function chips(items, initial, fn) {
    const group = span('chips');
    items.forEach(item=>{
      const b = button(item,()=>{
        for (const option of group.children) pressed(option,option===b);
        fn(item);
      });
      pressed(b,item===initial); group.append(b);
    });
    return group;
  }
  const talents = key => [0,1,2].map(i=>{
    const select = el('select');
    select.setAttribute('aria-label',(key==='talentFrom'?'当前':'目标')+['普通攻击','元素战技','元素爆发'][i]);
    for (let n=1;n<=10;n++) select.add(new Option(n,n));
    select.value = draft[key][i];
    select.onchange = () => {
      draft[key][i] = +select.value;
      if (key==='talentTo') for (const b of presets.children) pressed(b,b.textContent===draft.talentTo.join('/'));
    };
    return select;
  });
  const target = talents('talentTo');
  const presets = chips(['1/1/1','1/6/6','1/8/8','1/9/9','1/10/10'],draft.talentTo.join('/'),v=>{
    draft.talentTo = v.split('/').map(Number);
    target.forEach((select,i)=>select.value=draft.talentTo[i]);
  });
  const weapons = el('select');
  weapons.setAttribute('aria-label','选择武器');
  weapons.add(new Option('暂不添加',''));
  for (const [key,w] of Object.entries(icons.weapons).filter(([,w])=>w.type===a.weapon).sort((x,y)=>y[1].rank-x[1].rank))
    weapons.add(new Option(w.name+' · '+w.rank+'★',key));
  weapons.value = preset?.weapon?.weaponName.replace(/[「」]/g,'') || '';
  let wLevel = preset?.weapon?.levelTo || 90;
  const wField = field('武器目标',chips(levels,wLevel,n=>wLevel=n));
  const wIcon = span('');
  const wCurrent = small('');
  weapons.onchange = () => {
    wField.hidden = !weapons.value;
    const w = icons.weapons[weapons.value];
    wCurrent.textContent = w && weapons.value===preset?.weapon?.weaponName.replace(/[「」]/g,'') ? 'Lv. '+preset.weapon.levelFrom : '';
    wIcon.replaceChildren(...(w ? [art(icon(w),w.name,w.rank)] : []));
  };
  weapons.onchange();
  const submit = () => work(async()=>{
    if (weapons.value) draft.weapon = {weaponName:weapons.value,levelTo:wLevel,
      levelFrom:weapons.value===preset?.weapon?.weaponName.replace(/[「」]/g,'') ? preset.weapon.levelFrom : 1};
    else delete draft.weapon;
    const list = [...goalList()];
    if (editing>=0) list[editing]=draft; else list.push(draft);
    await preview(goalCommand(list),false,false);
    $('picker').close();
    focusAfterWork = $('heroes').children[editing>=0?editing:list.length-1].querySelector('.heroTools button:not(.move)');
    focusAfterWork.scrollIntoView({block:'nearest'});
  });
  const who = el('div','hero',portrait(name),el('div','identity',el('h2','',name),span('stars','★'.repeat(a.rank)),span('who',element(a.element),a.element+'元素 · '+info.profiles[name].weapon)));
  who.dataset.el = a.element;
  if (piecesFor(name).length) who.append(artifactButton(name));
  $('editor').replaceChildren(who,
    ...(piecesFor(name).length ? [] : [small(noArtifacts)]),
    field('当前等级',step('当前等级',draft.levelFrom,1,90,n=>draft.levelFrom=n)),
    field('目标等级',chips(levels,draft.levelTo,n=>draft.levelTo=n)),
    field('当前天赋',...talents('talentFrom')),
    field('快捷档',presets),field('目标天赋',...target),
    field('武器',weapons,wIcon,wCurrent),wField,
    el('div','dialogActions',button(g?'取消':'重选角色',()=>g?$('picker').close():picker()),button(g?'保存修改':'加入计划',submit,'primary')));
}
function dateLabel(s) {
  const time = Date.parse(s);
  if (!Number.isFinite(time)) return '';
  return new Date(time+8*3600000).toISOString().slice(0,16).replaceAll('-','.').replace('T',' ');
}
function countdown(d,now=Date.now()) {
  const end = Date.parse(d.end), begin = Date.parse(d.begin);
  if (!Number.isFinite(end) || !Number.isFinite(begin)) return '暂无排期';
  if (now>=end) return '已结束 · 待更新';
  const left = (begin>now?begin:end)-now;
  const minutes = Math.ceil(left/60000), hours = Math.floor(minutes/60), days = Math.floor(hours/24);
  const time = days ? days+' 天'+(hours%24?' '+hours%24+' 小时':'') :
    hours ? hours+' 小时'+(minutes%60?' '+minutes%60+' 分钟':'') : minutes+' 分钟';
  return (begin>now?'距开放 ':'剩余 ')+time;
}
function active(d,now=Date.now()) {
  return Date.parse(d.begin)<=now && now<Date.parse(d.end);
}
function stygianStatus(now=Date.now()) {
  const [,hard,outbreak] = dates;
  const end = Math.min(Date.parse(hard.end),Date.parse(outbreak.end));
  const live = active(hard,now) && active(outbreak,now);
  return {hard,outbreak,end,live,canRun:live && end-now>900000};
}
function renderResinReminder(now=Date.now()) {
  const hint = $('resinReminder');
  const {end,live,canRun} = stygianStatus(now);
  hint.hidden = !current || current.plan.mode==='theater' || !live || end-now>86400000;
  hint.textContent = hint.hidden?'':canRun?'幽境困难将在 24 小时内结束，建议先留出 20 原粹或 1 浓缩。':
    '幽境剩余不超过 15 分钟，已停止排入任务。';
}
let dateTimer;
function activities(updatePool=true) {
  clearTimeout(dateTimer);
  if (ended) return;
  const now = Date.now(), {hard,outbreak,end,live,canRun} = stygianStatus(now);
  // Refresh the selected rows at a boundary, including when a suspended window resumes.
  const boundary = Math.min(...dates.flatMap(d=>[Date.parse(d.begin),Date.parse(d.end)]).filter(t=>t>now));
  const alarm = Math.min(boundary,...[end-86400000,end-900000].filter(t=>t>now));
  dateTimer = setTimeout(async function tick(){
    if (ended) return;
    if (Date.now()>=boundary) {
      try {
        const prior = dates;
        const reply = await api('schedules');
        if (dates!==prior) return;
        dates = reply.schedules;
      } catch {
        if (current?.plan.mode==='stygian') controls();
        if (!ended) dateTimer = setTimeout(tick,2000);
        return;
      }
    }
    if (current?.plan.mode==='stygian' && Date.now()>=alarm) {
      ticket = null; controls();
    }
    activities(Date.now()>=boundary);
  },Math.min(60000,alarm-now+1));
  renderResinReminder(now);
  const limiting = Date.parse(hard.end)<Date.parse(outbreak.end)?hard:outbreak;
  $('summary').replaceChildren(...[dates[0],live?limiting:hard].map((d,i)=>{
    const upcoming = now<Date.parse(d.begin);
    const label = active(d,now)?(i && d===outbreak?'爆发期截止':'截止'):upcoming?'开放':'已结束';
    return span('',i?'幽境':'剧诗',small(d.end?dateLabel(upcoming?d.begin:d.end).slice(5)+' '+label:'暂无排期'));
  }));
  if ($('activity').hidden) return;
  $('dates').replaceChildren(...dates.map((d,i)=>{
    const urgent = i>0 && active(d,now) && (!live || d===limiting) && Date.parse(d.end)-now<=86400000;
    const range = d.end?dateLabel(d.begin)+' – '+dateLabel(d.end):'请刷新或导入排期';
    const card = el('article','date',el('h3','',['幻想真境剧诗','幽境赛季','紊乱爆发期'][i]),symbol(['theater','battle','bolt'][i]),
      strong(countdown(d,now)),small(range));
    if (urgent) card.classList.add('urgent');
    card.dataset.el = ['雷','水','岩'][i];
    return card;
  }));
  const desc = live ? (canRun?(end-now<=86400000?'24 小时内结束':'首领 1'):'剩余不超过 15 分钟，停止排入')+
    ' · '+dateLabel(limiting.end)+' 截止' :
    !hard.end?'暂无赛季排期':!active(hard,now)?(now>=Date.parse(hard.end)?'赛季已结束，请更新排期':'赛季尚未开放'):
    now>=Date.parse(outbreak.end)?'常规期 · 紊乱爆发期已结束':'常规期 · 等待紊乱爆发期';
  const hardButton = canRun ? button('排入单次任务',()=>work(async()=>{
    await preview('幽境困难一轮',true,false);
    if (current.plan.tasks.length) openPage('planner'); else toast('本期任务已结束');
  }),'primary') : button('导入排期',()=>$('file').click(),'link');
  const heading = el('h3','','幽境困难');
  if (live) heading.append(span('windowTime',(limiting===hard?'赛季':'爆发期')+countdown(limiting,now)));
  else {
    const begin = Math.max(Date.parse(hard.begin),Date.parse(outbreak.begin));
    if (now<begin && begin<end)
      heading.append(span('windowTime',countdown({begin:new Date(begin).toISOString(),end:limiting.end},now)));
  }
  $('hard').classList.toggle('urgent',live && end-now<=86400000);
  $('hard').replaceChildren(canRun?bossArt():symbol('battle'),el('div','',heading,small(desc),
    small('单次领取 · 20 原粹或 1 浓缩（等值 60 原粹）')),hardButton);
  if (updatePool) renderPool();
}
function renderPool() {
  const d = dates[0], valid = active(d);
  const list = Object.entries(roster);
  $('pool').replaceChildren(...list.map(([name,level])=>{
    const del = button(symbol('close'),()=>{ delete roster[name]; persist(); renderPool(); },'round');
    del.setAttribute('aria-label','移除'+name);
    return el('div','poolRow',portrait(name),span('',name),step(name+'等级',level,1,90,n=>{roster[name]=n; persist(); groups();}),del);
  }));
  if (!list.length) $('pool').append(el('div','emptyNote','添加角色，填写当前等级'));
  $('period').textContent = valid?'本期 · '+(d.elements || []).join(' / '):'暂无有效本期名单';
  groups();
}
let tier = 0, poolVersion = 0, poolTimer;
function groups() {
  const version = ++poolVersion;
  clearTimeout(poolTimer);
  const host = $('groups');
  if (!active(dates[0])) {
    host.replaceChildren(el('p','emptyNote',Date.now()<Date.parse(dates[0].begin)?
      '下期尚未开放，届时将按新名单核对。':'本期名单暂不可用，请刷新或导入排期。'));
    return;
  }
  host.replaceChildren(el('p','muted','正在核对角色与库存…'));
  poolTimer = setTimeout(function refreshBudget(){
    if (version!==poolVersion || $('activity').hidden || ended) return;
    // A foreground preview may have started since the budget was scheduled.
    if (busy) { poolTimer = setTimeout(refreshBudget,100); return; }
    pending = pending.then(async()=>{
      if (version!==poolVersion || $('activity').hidden) return;
      if (dirty) await writeDraft();
      const result = await api('theater_budget',{roster,target:tier});
      if (version===poolVersion) renderBudget(result);
    }).catch(err=>{ if (version===poolVersion) host.replaceChildren(el('p','warn',explain(err))); });
  },100);
}
function addTraining(names,token) {
  return work(async()=>{
    if (changed) return toast('请先预览或取消尚未保存的养成修改。');
    let result;
    try { result = await api('training_add',{names,token}); }
    catch (err) { groups(); throw err; }
    openPage('planner');
    resume(result);
    toast('已将 '+names.length+' 人加入养成计划',()=>work(async()=>{
      const restored = await api('training_undo',{token});
      if (restored.plan) resume(restored); else resetPlan();
      openPage('activity');
    }));
  });
}
function renderBudget({period:d,count,target,gap,shortage,candidates,ready,level,minimum,extra,covered,picks,offer}) {
  if (!active(d)) return;

  $('period').textContent = '本期 · '+d.elements.join(' / ');
  const choices = el('div','tierSwitch');
  [8,12,16,22].forEach((value,i)=>{
    const b = button(['轻简','普通','困难','卓越'][i]+' '+value,()=>{tier=value; groups();});
    pressed(b,value===minimum); choices.append(b);
  });
  const cheapest = candidates.find(x=>!x.plannedTo);
  const header = el('div','heading',el('h3','',gap?'优先补练':'备选角色'));
  if (picks.length) header.append(button('一键将推荐 '+picks.length+' 人加入养成',()=>addTraining(picks,offer),'primary'));
  const host = $('groups');
  const entry = count<minimum ? '入场还差 '+(minimum-count)+' 人' : '入场已达标';
  const summary = el('div','theaterCount',el('strong','','当前 ',strong(count),' / ',strong(target),' 人 · ',
    gap ? span('warn','还差 ',strong(gap),' 人') : span('ok','已达标')),
    small((target===minimum?'入场需 '+minimum+' 人':entry)+' · '+level+' 级 · 开幕试用 '+d.opening.length+' 人 + 自有达标 '+ready.length+' 人'));
  if (extra!==minimum) summary.append(button(target===minimum?'备战 '+extra+' 人':'按入场人数',()=>{
    tier=target===minimum?extra:minimum; groups();
  },'link'));
  host.replaceChildren(choices,summary,header);
  if (gap && cheapest && picks.length) {
    const note = el('div','trainingCost',span('','最低单人补练成本'),
      strong(cheapest.name+' · 约 '+number(cheapest.resin)+' 原粹'),
      small(cheapest.missing.length?'另缺 '+cheapest.missing.join('、'):cheapest.from+' → '+level+' 级'));
    header.before(note);
  }
  if (shortage) host.append(el('p','warn','全部补练后仍差 '+shortage+' 人，请补充符合条件的角色。'));
  if (gap && covered) host.append(small('已有 '+covered+' 人计划练到 '+level+' 级或以上，达标后计入。'));
  if (candidates.length) host.append(small('按单人消耗从低到高排列，合并时库存只抵扣一次。'));
  candidates.forEach(x=>{
    const cost = x.resin?'约 '+number(x.resin)+' 原粹':x.missing.length?'0 原粹 · 缺采集':'材料已备齐';
    const b = button(x.plannedTo?'已计划 '+x.plannedTo+' 级':'＋ 加入养成',()=>addTraining([x.name],offer),'link');
    b.disabled = !!x.plannedTo;
    const rank = picks.indexOf(x.name)+1;
    const row = el('div','training'+(rank?' pick':''),portrait(x.name),
      el('div','',strong(x.name),small(x.from+' 级 → '+level+(d.special.includes(x.name)?' · 特邀':''))),
      span('cost',cost,small(x.reason)),rank?span('rank','推荐 #'+rank):span(''),b);
    if (x.missing.length) row.title = '另缺 '+x.missing.join('、');
    host.append(row);
  });
  for (const [title,names] of [['本期开幕',d.opening],['自有达标',ready],['本期特邀',d.special]]) {
    const members = names.map(name=>{ const m=span('member',portrait(name)); m.title=name; return m; });
    host.append(el('div','groupRow',strong(title),el('div','',...(members.length?members:[small('暂无')]))));
  }
}
let wizardStep = 0, returnToSync = false, wizardRoute = 'offline', wizardImported = false;
const wizardPaths = {offline:[1,5],good:[1,4,5],game:[1,2,3,4,5]};
function wizardPath() {
  return wizardPaths[wizardRoute];
}
function connectionHint() {
  if (!env?.setup?.installed) return '安装后即可启动并检测连接。';
  if (env.setup.running && !env.setup.runningTarget) return '请先从系统托盘退出当前的 BetterGI。';
  return env.setup.runningTarget ? '请在增强版中确认控制服务已开启。' : '启动增强版后会自动检测连接。';
}
function wizardRow(ok,title,detail,value) {
  return el('div','wizardRow',statusMark(ok?'ok':'block'),
    el('div','',strong(title),small(detail)),span(ok?'ok':'muted',value));
}
const instructions = {
  '操作权限':'切到 BetterGI → 左侧 MCP → 权限选「部分访问」',
  '游戏连接':'切到 BetterGI → 点首页「启动」'
};
function focusButton() {
  return button('切到 BetterGI',()=>work(async()=>{ await api('mcp_focus'); }),'soft');
}
function showRouteResults(results) {
  const missing = results.some(r=>r.missing.length);
  const notice = toast(results.map(r=>r.message).join(' '),null,'',missing);
  const details = notice.querySelector('details');
  if (details) {
    details.querySelector('summary').textContent = '部分路线仍需手动处理';
    details.open = true;
  }
}
function fillButton(category) {
  const b = button('自动备齐',()=>work(async()=>{
    b.textContent = '查找中…';
    try {
      const result = await api('route_fill',{category});
      await refresh();
      showRouteResults([result]);
    } finally { b.textContent = '自动备齐'; }
  }),'soft');
  b.title = '先查找本机其他 BetterGI，再从官方脚本仓库下载缺少的路线。保留已有文件。';
  return b;
}
function wizardChecks(box) {
  for (const [name,tip] of Object.entries(instructions)) {
    const ok = env?.checks.some(r=>r.item===name && r.state==='ok');
    const row = wizardRow(ok,name,ok?'':tip,ok?'已就绪':'待设置');
    if (!ok) row.lastChild.replaceWith(focusButton());
    box.append(row);
  }
}
let observeTimer, observeRequest, observeVersion = 0;
function stopObserving() {
  clearTimeout(observeTimer);
  ++observeVersion;
  observeRequest?.abort();
  observeRequest = null;
}
function observeSetup() {
  stopObserving();
  const version = observeVersion;
  const visible = ()=>!ended && version===observeVersion &&
    (wizardStep===2 || !$('setup').hidden);
  if (!visible() || connectionWatch || !mcpConnected() || !env.reason) return;
  observeTimer = setTimeout(async()=>{
    if (!visible()) return;
    if (!busy && !connectionWatch && !document.querySelector('dialog[open]')) {
      try {
        observeRequest = new AbortController();
        const result = await api('observe',{},session,observeRequest.signal);
        if (!visible() || busy || connectionWatch || document.querySelector('dialog[open]')) return;
        if (JSON.stringify(env.checks)!==JSON.stringify(result.env.checks) ||
            JSON.stringify(env.setup)!==JSON.stringify(result.env.setup)) {
          env = result.env;
          renderChecks(); controls();
          if (wizardStep) renderWizard();
        }
      } catch { /* The next quiet interval will probe again. */ }
      finally { if (visible()) observeSetup(); }
    } else observeSetup();
  },4000);
}
function renderWizard() {
  const body = $('wizardBody'), step = wizardStep;
  const get = name=>env?.checks.find(r=>r.item===name);
  const connected = mcpConnected(), setup = env?.setup;
  const names = accountNames(), synced = names.length>0;
  const good = wizardRoute==='good';
  const titles = ['从哪里开始？','连接游戏并检查环境','设置指令解析','同步角色与背包','选择养成角色'];
  const subtitles = ['随时可在「准备」中切换方式或重开引导。','先处理未通过的项目，也可以稍后再连接。',
    '本地规则可以识别「香菱升到 80 级」。AI 模型可选。',
    '扫描角色前回到大世界，扫描背包前按 B 打开背包。',
    synced?'已同步 '+names.length+' 名角色，点头像查看升到 90 级的材料缺口。':'点头像查看从 1 级到 90 级、天赋 1/8/8 的材料缺口。'];
  if (step===4 && good) {
    titles[3] = '导入 GOOD 文件';
    subtitles[3] = '选择扫描工具导出的 JSON 文件，或查找本机最新文件。';
  }
  const path = wizardPath(), position = path.indexOf(step)+1;
  $('wizard').dataset.step = step;
  $('wizard').dataset.route = wizardRoute;
  $('wizardTitle').textContent = titles[step-1];
  $('wizardSubtitle').textContent = subtitles[step-1];
  $('stepCount').textContent = position+' / '+path.length;
  all('.wizardSteps i').forEach((e,i)=>{
    e.hidden = i>=path.length;
    e.classList.toggle('filled',i<position);
  });
  $('wizardPaths').hidden = step!==1;
  $('wizardBack').hidden = step===1;
  $('wizardRefresh').hidden = step!==2;
  const next = $('wizardNext');
  next.className = 'primary';
  next.textContent = [
    {offline:'选择角色',good:'导入 GOOD',game:'检查游戏环境'}[wizardRoute],
    returnToSync?'返回角色同步':connected?'继续':'稍后连接',
    '继续', good && !wizardImported ? '选择 GOOD 文件' : synced?'选择角色':'先选角色',
    '自定义养成目标'
  ][step-1];
  if (step===4) {
    $('account').classList.toggle('synced',synced);
    for (const id of ['accountNext','ggAction','generateGood']) $(id).classList.replace('primary','soft');
    $('accountGood').hidden = good && !wizardImported;
    if (body.firstElementChild!==$('account')) body.replaceChildren($('account'));
    return;
  }
  body.replaceChildren();
  if (step===1) return;
  if (step===2) {
    if (!setup) {
      body.append(el('p','wizardSummary',env?.reason || '正在检测 BetterGI-MCP…'));
      return;
    }
    const box = el('div','wizardBox',wizardRow(connected,'BetterGI-MCP',
      connected?'':connectionHint(),connected?'已连接':setup.installed?'待启动':'待安装'));
    body.append(box);
    const action = connectionAction();
    if (action) {
      action.id = 'wizardLaunch';
      body.append(action);
      next.className = 'soft';
    }
    if (get('.NET 8 桌面运行时')?.state==='warn')
      body.append(el('div','runtimeTip',small('缺少 .NET 8 桌面运行时'),externalLink('微软官方下载 ↗',info.dotnetUrl)));
    if (setup.canImport) {
      const b = button('导入路线与策略',()=>work(previewResources),'soft');
      b.title = '预览来自 '+(setup.source || '其他 BetterGI')+' 的路线与策略';
      body.append(el('div','wizardImport',b,small('来自 '+(setup.source || '其他 BetterGI')+' · 仅新增缺少的文件')));
    }
    if (!connected) return;
    wizardChecks(box);
    for (const item of ['游戏客户区','游戏语言','战斗策略']) {
      const row = get(item), ok = row?.state==='ok';
      const tip = item==='游戏语言'?'请将游戏语言设为简体中文。':row?.tip || '请重新检测。';
      const line = wizardRow(ok,item,ok?'':tip,row?.value || '未检测');
      if (!ok && item==='战斗策略') line.lastChild.replaceWith(subscribeButton());
      box.append(line);
    }
    if (goalList().length) {
      for (const [item,kind] of [['地方特产路线','specialty'],['敌人与魔物路线','enemy']]) {
        const status = get(item);
        if (!status || !['待补齐','已覆盖'].includes(status.value)) continue;
        const row = wizardRow(status.state==='ok',item,status.tip,status.value);
        if (status.state!=='ok') row.lastChild.replaceWith(fillButton(kind));
        box.append(row);
      }
    }
  } else if (step===3) {
    body.append($('aiSettings'));
    wizardModelAction(false);
  } else {
    const picks = el('div','wizardPicks');
    const search = el('input');
    search.type = 'search';
    search.placeholder = '搜索角色';
    search.setAttribute('aria-label','搜索养成角色');
    const show = ()=>{
      const text = search.value.trim();
      const choices = text ? info.names.filter(n=>n.includes(text)) : synced ? names : topPicks;
      picks.replaceChildren(...choices.map(name=>pickLabel(
        button(portrait(name),()=>work(()=>finishWizard(name)),'popular'),name)));
      if (!choices.length) picks.append(el('p','emptyNote','没有匹配的角色'));
    };
    search.oninput = show;
    show();
    body.append(search,picks);
  }
}
function leaveWizardStep() {
  if (wizardStep===3) {
    $('aiHome').append($('aiSettings'));
    aiFields(info.ai.provider);
    $('aiSave').className = 'primary';
  } else if (wizardStep===4) {
    loginOpen(false);
    $('accountHome').append($('account'));
    $('accountGood').hidden = false;
    for (const id of ['accountNext','ggAction','generateGood']) $(id).classList.replace('soft','primary');
    $('account').classList.remove('synced');
  }
}
function goToStep(step) {
  leaveWizardStep();
  wizardStep = step;
  stopWatching();
  observeSetup(); renderWizard();
  document.querySelector('main').scrollTo(0,0);
  focusAfterWork = $('wizardTitle');
}
function beginWizard() {
  returnToSync = wizardImported = false;
  wizardRoute = info.workspace.onboardingDone ? 'game' : 'offline';
  $('wizardPaths').querySelector('[value="'+wizardRoute+'"]').checked = true;
  loginOpen(false);
  stopWatching();
  document.querySelector('header').hidden = $('dock').hidden = true;
  for (const b of all('nav button')) $(b.dataset.page).hidden = true;
  $('wizardTheme').append($('theme'));
  $('wizard').hidden = false;
  aiFields(info.ai.provider);
  goToStep(1);
}
function showHome() {
  wizardStep = 0;
  $('wizard').hidden = true;
  $('wizardBody').replaceChildren();
  document.querySelector('.actions').prepend($('theme'));
  document.querySelector('header').hidden = false;
  openPage('planner');
}
async function finishWizard(name) {
  if (name) {
    const goals = goalList();
    if (!goals.some(g=>g.characterName===name)) {
      await preview(goalCommand(goals,quickGoal(name)),false,false);
    } else if (current?.plan.mode!=='grow') resume(await api('restore'));
  }
  await api('workspace',{onboardingDone:true});
  info.workspace.onboardingDone = true;
  leaveWizardStep();
  showHome();
  focusAfterWork = $('goal');
  if (name) all('#heroes h2').find(e=>e.textContent===name)?.scrollIntoView({block:'nearest'});
}
function bindWizard() {
  window.addEventListener('focus',()=>{
    // A native file chooser returns focus before dispatching the file change.
    if ($('account').contains(document.activeElement)) return;
    if ((wizardStep===2 || !$('setup').hidden) && !connectionWatch && !document.querySelector('dialog[open]')) work(refresh);
  });
  $('skipWizard').onclick = ()=>work(()=>finishWizard());
  $('reopenWizard').onclick = ()=>work(beginWizard);
  $('wizardPaths').onchange = e=>{
    wizardRoute = e.target.value;
    wizardImported = false;
    renderWizard();
  };
  $('wizardBack').onclick = ()=>work(()=>{
    const previous = returnToSync ? 4 : wizardPath()[wizardPath().indexOf(wizardStep)-1];
    returnToSync = false;
    goToStep(previous);
  });
  $('wizardRefresh').onclick = ()=>work(refresh);
  $('wizardNext').onclick = async()=>{
    if (wizardStep===4 && wizardRoute==='good' && !wizardImported) return $('accountFile').click();
    if (wizardStep===5) {
      await work(()=>finishWizard());
      if (!wizardStep && !ended) picker();
      return;
    }
    work(async()=>{
      const next = returnToSync ? 4 : wizardPath()[wizardPath().indexOf(wizardStep)+1];
      returnToSync = false;
      goToStep(next);
      if (next===2) await refresh();
    });
  };
  $('cancelSwitch').onclick = ()=>$('switchDialog').close();
  $('retrySwitch').onclick = ()=>{
    $('switchDialog').close();
    work(launchMcp);
  };
}
function mcpConnected() {
  return env?.setup?.runningTarget && env.checks.some(r=>r.item==='BetterGI-MCP' && r.state==='ok');
}
async function launchMcp() {
  ticket = null;
  const result = await api('mcp_launch');
  if (ended) return;
  if (result.conflict) {
    $('switchMessage').textContent = result.message;
    $('switchDialog').showModal();
    focusAfterWork = $('cancelSwitch');
    return;
  }
  toast(result.message);
  watchConnection();
}
function externalLink(text,url) {
  const link = el('a','link download',text);
  link.href = url; link.target = '_blank'; link.rel = 'noopener noreferrer';
  return link;
}
let installTimer;
function pollInstall() {
  clearTimeout(installTimer);
  if (ended) return;
  installTimer = setTimeout(async()=>{
    if (ended) return;
    if (busy) return pollInstall();
    try {
      info.install = await api('install_status');
      if (info.install.running) {
        drawInstall();
        pollInstall();
      } else {
        toast(info.install.message,null,'',info.install.stage==='error');
        await work(refresh);
      }
    } catch (err) {
      if (err.code!=='BUSY') report(err);
      pollInstall();
    }
  },450);
}
function drawInstall() {
  const s = info.install;
  for (const box of all('.installBox')) {
    const label = box.querySelector('small');
    const bar = box.querySelector('progress');
    bar.hidden = !s.running;
    bar.max = s.total; bar.value = s.downloaded;
    label.textContent = s.running ? s.message+' · '+number(s.downloaded)+' / '+number(s.total)+' B · '+s.percent+'%' :
      '安装位置　'+info.installPath;
    const b = box.querySelector('button');
    b.textContent = s.running ? '取消安装' : '一键安装 BetterGI-MCP';
    b.className = s.running ? 'soft' : 'primary';
  }
}
function bindInstall() {
  $('installBack').onclick = ()=>$('installDialog').close();
  $('installOK').onclick = ()=>{
    const path = $('destination').value.trim();
    $('installDialog').close();
    work(async()=>{
      info.install = await api('install_start',{path,confirmed:true});
      info.installPath = path;
      drawInstall(); pollInstall();
    });
  };
  if (info.install.running) pollInstall();
}
function connectionAction() {
  if (!env?.setup || mcpConnected()) return null;
  if (!env.setup.installed) {
    const b = button('一键安装 BetterGI-MCP',()=>{
      if (info.install.running) return work(async()=>{
        info.install = await api('install_cancel'); pollInstall();
      });
      $('destination').value = info.installPath;
      $('installDialog').showModal();
      $('installOK').focus();
    },'primary');
    const box = el('div','installBox',small(''),el('progress'),
      el('div','installActions',b,externalLink('手动下载 ↗',info.releaseUrl)));
    queueMicrotask(drawInstall);
    return box;
  }
  const launch = button('启动 BetterGI-MCP',()=>work(launchMcp),'primary mcpStart');
  launch.disabled = !!connectionWatch;
  if (connectionWatch) launch.textContent = '正在等待连接…';
  return launch;
}
async function subscribeFight() {
  ticket = null;
  $('subscribeFight').textContent = '正在订阅…';
  try {
    const result = await api('fight_subscribe');
    env = result.env;
    renderChecks();
    if (wizardStep) renderWizard();
    toast(result.message,null,'',!!result.failed.length);
  } finally {
    $('subscribeFight').textContent = '一键订阅通用策略';
  }
}
function subscribeButton() {
  return button('一键订阅通用策略',()=>work(subscribeFight),'soft');
}
function strategyAction() {
  if (env?.setup?.runningTarget) return button('切到 BetterGI',()=>work(()=>api('mcp_focus')),'primary');
  if (env?.setup?.canImport) return button('导入已有策略',()=>work(previewResources),'primary');
  return button('去连接 BetterGI',()=>{
    if (wizardStep) work(async()=>{ goToStep(2); await refresh(); });
    else openPage('setup','connection');
  },'primary');
}
async function selectFight(card) {
  const result = card ? await api('fight_adopt',{team:card.team,strategy:card.strategy}) : await api('fight_default');
  ticket = null;
  env = result.env;
  renderChecks();
  focusAfterWork = $('fight');
  $('fight').scrollIntoView({block:'nearest'});
  toast(!card?'已恢复默认策略选择':env.fight.selected?'已采用，请在游戏内切换到这支队伍。':env.fight.hint);
}
function renderRecommendations(fight) {
  const cards = fight.recommendations || [];
  $('afkHint').replaceChildren(fight.recommendationHint || '');
  if (!cards.length) $('afkHint').append(
    button('自动扫描全角色',()=>startScan(null,true),'primary'),
    button('导入 GOOD',()=>$('accountFile').click(),'soft'));
  $('afkCards').replaceChildren(...cards.map((card,i)=>{
    const active = fight.adopted && fight.selected===card.strategy && card.team.every((n,k)=>n===fight.team[k]);
    const faces = card.team.map((n,k)=>span('afkMember',portrait(n),span('',n),small('Lv. '+card.levels[k])));
    const tags = card.tags.map(t=>span('afkTag',t));
    const details = Object.entries(card.breakdown).filter(([,v])=>v).map(([k,v])=>k+' '+v).join(' · ');
    const score = el('details','afkScore',el('summary','',card.score+' 分'),small(details));
    const use = button(active?'已采用':card.strategy?'使用此配队':'等待匹配策略',()=>work(()=>selectFight(card)),
      active?'soft':i===0?'primary':'soft');
    use.disabled = !!active || !card.strategy;
    const source = card.kind==='exact'?'专配':card.kind==='generic'?'通用':'待匹配';
    return el('article','afkCard'+(active?' adopted':''),
      el('div','afkTop',strong('方案 '+(i+1)),...tags,score),
      el('div','afkFaces',...faces),small(card.reason),
      el('div','afkStrategy',span('',source),card.strategy || '未找到覆盖四人的策略'),use);
  }));
}
function renderFight(fight) {
  $('fight').hidden = !fight;
  if (!fight) return;
  $('fightStatus').textContent = fight.status;
  $('fightStatus').className = fight.selected || (fight.status==='通用兜底' && fight.matched.length>=4)?'ok':'warn';
  renderRecommendations(fight);
  $('fightDefault').hidden = !fight.adopted;
  const hint = fight.adopted?'使用策略 · ':fight.requested && !fight.selected ? '未匹配到「'+fight.requested+'」 · ' : '';
  const details = [fight.name || (!fight.team.length ? '在养成页添加目标或同步角色' : '')];
  if (fight.missing.length) details.push('缺少 '+fight.missing.join('、'));
  $('fightTeam').replaceChildren(...fight.team.map(n=>span('',portrait(n),n)));
  if (fight.adopted) $('fightTeam').prepend(strong(fight.selected?'当前挂机配队':'原挂机配队'));
  else if (fight.team.length) $('fightTeam').prepend(strong('匹配参考'));
  if (fight.matched.length && !fight.selected) {
    details.push('已覆盖 '+fight.matched.slice(0,4).join('、'));
  }
  $('fightName').textContent = hint + [...details, fight.adopted?fight.hint:fight.hint && '可从 BetterGI 官方仓库订阅通用策略，同名文件会保留。'].filter(Boolean).join(' · ');
  $('fightName').title = fight.hint || '';
  const action = fight.team.length ? strategyAction() : button('选择角色',()=>{ openPage('planner'); picker(); },'primary');
  action.id = 'fightAction';
  action.hidden = !!fight.selected;
  $('fightAction').replaceWith(action);
}
function showDiagnosis(d) {
  const labels = {resin_uncertain:'树脂待核对',path_stuck:'采集暂停',combat_timeout:'战斗暂停',
    env_blocked:'环境异常',ocr_transient:'画面识别',popup_blocked:'弹窗遮挡',ui_offset:'界面定位'};
  for (const id of ['runResult','lastResult']) {
    const card = $(id);
    card.hidden = !d;
    if (!d) continue;
    const title = labels[d.kind] || '执行暂停';
    const head = el('div','fightHead',strong(title),small('第 '+d.step+' / '+d.total+' 步 · '+
      (d.safe_to_retry?'可恢复':'已停止')));
    card.replaceChildren(head,el('p','',d.summary),small(d.user_action));
    if (id==='runResult') {
      card.tabIndex = -1;
      head.append(button('查看准备',()=>openPage('setup'),'soft'));
    }
    card.dataset.kind = d.kind;
  }
  if (d) $('runResult').scrollIntoView({block:'nearest'});
}
function renderChecks() {
  renderFight(env.fight);
  const rows = env.checks;
  const required = rows.filter(r=>r.required ?? (r.state!=='warn'));
  const count = required.filter(r=>r.state==='ok').length;
  const blocks = required.length-count;
  const routes = rows.filter(r=>r.item.endsWith('路线') && r.state==='warn').length;
  $('ready').textContent = blocks?'还差 '+blocks+' 项必做检查':env.reason || '已准备就绪';
  $('count').textContent = '必做检查已通过 '+count+' / '+required.length+
    (routes?'　·　另有 '+routes+' 项可选路线未配置':'');
  $('progress').replaceChildren(ring(Math.round(count*100/Math.max(1,required.length))));
  const open = $('checks').querySelector('.passed')?.open;
  const blocked = el('article','card blockers',el('div','heading',el('h3','','需要处理')));
  const optional = el('article','card optional',el('div','heading',el('h3','','可选设置')));
  const passed = el('details','card passed',el('summary',''));
  passed.open = !!open;
  for (const r of rows) {
    const ok = r.state==='ok';
    const label = el('div','checkLabel',span('',r.item));
    const line = el('div','check',statusMark(r.state),label,
      span('value',r.value || (ok?'已通过':'待检查')));
    const action = r.item==='BetterGI-MCP' && connectionAction();
    if (action) {
      if (env.setup.installed) action.id = 'launchMcp';
      line.append(action);
    }
    if (!ok) {
      const tip = r.tip || info.errorHints?.[r.code] || '请重新检查';
      line.dataset.state = r.state;
      line.tabIndex = -1;
      const detail = action?connectionHint():instructions[r.item] || tip;
      const split = detail.indexOf('可点「自动备齐」');
      if (split>0) {
        const help = el('details','routeHelp',el('summary','',detail.slice(0,split)),small(detail.slice(split)));
        help.querySelector('summary').title = '展开手动配置说明';
        label.append(help);
      } else label.append(small(detail));
      if (instructions[r.item]) line.append(focusButton());
      if (r.item==='战斗策略') line.append(subscribeButton());
    }
    const category = {'地方特产路线':'specialty','敌人与魔物路线':'enemy'}[r.item];
    if (category) {
      line.append(fillButton(category));
    }
    if (!ok && r.item==='.NET 8 桌面运行时') line.append(externalLink('微软官方下载 ↗',info.dotnetUrl));
    if (ok) passed.append(line);
    else if (r.state==='block' || r.required) blocked.append(line);
    else optional.append(line);
  }
  const tools = el('div','checkTools');
  if (env.setup) {
    tools.append(button('查看画面核对树脂',()=>work(async()=>{
      const frame = await api('mcp_frame');
      $('gameFrame').src = 'data:'+frame.mimeType+';base64,'+frame.image;
      try { await $('gameFrame').decode(); } catch { throw Error('未能读取游戏画面。'); }
      $('frameDialog').showModal(); focusAfterWork = $('closeFrame');
    }),'soft'));
    if (env.setup.canImport) tools.append(
      button('从其他 BetterGI 导入',()=>work(previewResources),'soft'));
  }
  const cards = [blocked,optional].filter(card=>card.childElementCount>1);
  if (passed.childElementCount>1) {
    passed.firstChild.textContent = '已通过 '+(passed.childElementCount-1)+' 项检查';
    cards.push(passed);
  }
  if (tools.childElementCount) {
    const head = cards[0]?.querySelector('.heading');
    if (head) head.append(tools);
    else cards.push(tools);
  }
  $('checks').replaceChildren(...cards);
  observeSetup();
}
async function previewResources() {
  const result = await api('resource_preview');
  $('importPaths').textContent = '从 '+result.source+'\n到 '+result.target;
  const row = (name,n)=>el('div','',span('',name),strong(n));
  $('counts').replaceChildren(row('地方特产路线','新增 '+result.specialty+' 条'),
    row('敌人与魔物路线','新增 '+result.enemy+' 条'),row('战斗策略','新增 '+result.fight+' 个 TXT'),
    row('已有同名文件','跳过 '+result.skipped+' 项'));
  $('confirmImport').disabled = !(result.specialty+result.enemy+result.fight);
  $('confirmImport').onclick = ()=>{
    $('resourceDialog').close();
    work(async()=>{
      ticket = null;
      const done = await api('resource_import',{token:result.token,confirmed:true});
      toast('已新增 '+done.copied+' 项，跳过 '+done.skipped+' 项');
      await refresh();
    });
  };
  $('resourceDialog').showModal(); focusAfterWork = $('cancelImport');
}
function locateCheck() {
  const line = document.querySelector('#checks .blockers .check');
  if (!line) return;
  if (busy) focusAfterWork = line;
  else line.focus({preventScroll:true});
  if (line.getBoundingClientRect().bottom>document.querySelector('main').getBoundingClientRect().bottom)
    line.scrollIntoView({block:'nearest',behavior:reducedMotion.matches?'instant':'smooth'});
}
function stopWatching() {
  if (!connectionWatch) return;
  clearInterval(connectionWatch.interval);
  clearTimeout(connectionWatch.timeout);
  connectionWatch.controller.abort();
  for (const launch of all('.mcpStart')) {
    launch.disabled = false;
    launch.textContent = '启动 BetterGI-MCP';
  }
  connectionWatch = null;
}
function watchConnection() {
  stopWatching();
  stopObserving();
  if (ended || ($('setup').hidden && wizardStep!==2)) return;
  const watch = connectionWatch = {checking:false,controller:new AbortController(),deadline:Date.now()+30000};
  for (const launch of all('.mcpStart')) {
    launch.disabled = true;
    launch.textContent = '正在等待连接…';
  }
  const expire = ()=>{
    if (watch!==connectionWatch) return;
    stopWatching();
    toast('暂未连上，请确认增强版已打开，再重新检测。');
  };
  watch.interval = setInterval(async()=>{
    if (watch!==connectionWatch) return;
    if (ended || ($('setup').hidden && wizardStep!==2)) return stopWatching();
    if (Date.now()>=watch.deadline) return expire();
    if (watch.checking || busy || document.querySelector('dialog[open]')) return;
    watch.checking = true;
    try {
      const {available} = await api('mcp_status',{},session,watch.controller.signal);
      if (available && watch===connectionWatch && !busy && !document.querySelector('dialog[open]'))
        await work(()=>refresh(watch));
    } catch {
      // A transient probe failure is retried silently until the deadline.
    } finally { watch.checking = false; }
  },2000);
  watch.timeout = setTimeout(expire,30000);
}
async function refresh(watch = null) {
  if (!watch) stopWatching();
  else if (watch!==connectionWatch) return;
  stopObserving();
  ticket = null;
  let result;
  try {
    result = await api('health',{},session,watch?.controller.signal);
  } catch (err) {
    if (ended || (watch && watch!==connectionWatch)) return;
    throw err;
  }
  if (ended || (watch && watch!==connectionWatch)) return;
  env = result.env; dates = result.schedules;
  if (watch && mcpConnected()) {
    stopWatching();
    toast('BetterGI-MCP 已连接');
  }
  renderChecks(); activities();
  if (wizardStep && wizardStep!==3) renderWizard();
}
let updateTimer, updateRequest = 0;
function renderUpdate(state) {
  info.update = state;
  const {phase,current,latest,message,notes,available,received,total} = state;
  const active = ['checking','downloading','verifying','applying'].includes(phase);
  const tab = document.querySelector('nav [data-page=setup]');
  tab.classList.toggle('hasUpdate',available && !active);
  tab.setAttribute('aria-label',available && !active?'准备，有新版本':'准备');
  $('updater').dataset.phase = phase;
  $('updateCurrent').textContent = current;
  $('updateCheck').hidden = active || phase==='ready';
  $('updateInstall').hidden = active || !available;
  $('updateCancel').hidden = !active || phase==='applying';
  $('updateRestart').hidden = phase!=='ready';
  $('updateDev').hidden = !state.development || phase==='ready';
  $('updateNotes').hidden = !notes;
  $('updateNotes').textContent = notes;
  const bar = $('updateProgress');
  bar.hidden = !active;
  let detail = '';
  if (phase==='downloading' && total) {
    bar.max = total; bar.value = received;
    detail = ' '+Math.floor(received*100/total)+'%';
  } else {
    bar.removeAttribute('value');
    if (phase==='downloading') detail = ' '+(received/1048576).toFixed(1)+' MiB';
  }
  $('updateStatus').textContent = (latest?'GitHub · '+latest+' · ':'')+message+detail;
  clearTimeout(updateTimer);
  if (active && !ended) updateTimer = setTimeout(()=>requestUpdate('status'),450);
}
async function requestUpdate(action, body = {}) {
  const request = ++updateRequest;
  clearTimeout(updateTimer);
  try {
    const state = await api('update_'+action,body);
    if (request===updateRequest && !ended) renderUpdate(state);
  } catch (err) {
    if (request!==updateRequest || ended) return;
    if (action!=='status') report(err);
    renderUpdate(info.update);
  }
}
function bindUpdate() {
  renderUpdate(info.update);
  $('updateCheck').onclick = ()=>work(()=>requestUpdate('check'));
  $('updateCancel').onclick = ()=>requestUpdate('cancel');
  $('updateInstall').onclick = ()=>{
    if (info.update.development) $('updateDialog').showModal();
    else work(()=>requestUpdate('install',{confirmed:false}));
  };
  $('updateBack').onclick = ()=>$('updateDialog').close();
  $('updateProceed').onclick = ()=>{
    $('updateDialog').close();
    work(()=>requestUpdate('install',{confirmed:true}));
  };
  $('updateRestart').onclick = ()=>work(async()=>{
    if (!canLeaveScans()) return;
    await api('update_restart');
    stopBackground();
    sessionStorage.removeItem('desk');
    $('updateStatus').textContent = '已重新启动，可以关闭此窗口。';
    window.close();
  });
}
function openPage(name, section) {
  if (section!=='connection') returnToSync = false;
  if (name!=='setup') { stopWatching(); $('aiKey').value = ''; loginOpen(false); }
  for (const [i,b] of all('nav button').entries()) {
    const active = b.dataset.page===name;
    $(b.dataset.page).hidden = !active; pressed(b,active);
    if (active) b.parentNode.style.setProperty('--slide',i*100+'%');
  }
  $('dock').hidden = name!=='planner';
  if (name==='planner' && !changed && !aiSource) $('goal').value = command;
  document.querySelector('main').scrollTo(0,0);
  if (name==='setup') {
    if (!returnToSync) syncReturn = section==='pool'?'activity':section==='command'?'command':'planner';
    renderAccount();
    controls();
    const locate = ()=>{
      let target;
      if (section==='update') target = $('updater');
      else if (['account','command','pool'].includes(section)) target = $('generateGood');
      else if (section==='connection') target = document.querySelector('#checks .mcpStart, #checks .installBox button') || $('refresh');
      else if (section==='fight' && !$('fight').hidden) target = $('fight');
      else return locateCheck();
      target.scrollIntoView({block:'center'});
      if (busy) focusAfterWork = target;
      else target.focus({preventScroll:true});
    };
    if (!busy && (!env || env.setup?.target || section==='fight' || section==='connection'))
      work(async()=>{ try { await refresh(); } finally { locate(); } });
    else locate();
  }
  if (name==='activity') activities();
  if (name==='bag') renderBagPage();
  if (name==='artifactLab') renderArtifactLab();
  observeSetup();
}
async function template() {
  $('export').disabled = true;
  const json = JSON.stringify(await api('template'),null,2);
  const nodes = json.split(/("(?:\\.|[^"\\])*"|\b(?:true|false|null|\d+)\b)/g).map((part,i,parts)=>{
    if (!(i%2)) return part;
    return span(parts[i+1].startsWith(':')?'key':part.startsWith('"')?'string':'literal',part);
  });
  $('code').replaceChildren(...nodes);
  $('export').disabled = false;
}

// A prepared token is single-use. Only a fresh preview + prepare can re-arm execution.
let reviewTimer, reviewDeadline = 0, reviewStarted = 0, submitting = false;
function invalidateReview(message) {
  clearInterval(reviewTimer);
  reviewDeadline = 0;
  $('reviewClock').textContent = '需核验';
  $('reviewClock').classList.add('warn');
  $('reviewStatus').textContent = message;
  $('agree').disabled = $('approve').disabled = true;
  $('recheck').hidden = false;
  $('approve').hidden = true;
  if (busy) focusAfterWork = $('recheck');
  else $('recheck').focus({preventScroll:true});
}
function tickReview() {
  if (!reviewDeadline || submitting || !$('review').open) return false;
  // Use wall time across sleep and monotonic time across system clock adjustments.
  const remaining = Math.ceil(Math.min(reviewDeadline-Date.now(),60000-(performance.now()-reviewStarted))/1000);
  if (remaining<=0) {
    invalidateReview('确认已过期，请重新核验');
    return false;
  }
  if (current.plan.mode==='stygian' && !stygianStatus().canRun) {
    invalidateReview('幽境已停止排入，请返回活动查看排期。');
    return false;
  }
  const clock = $('reviewClock'), seconds = clock.querySelector('b');
  if (!seconds) clock.replaceChildren(symbol('timer'),'剩余 ',strong(remaining),' 秒');
  else if (seconds.textContent!==String(remaining)) seconds.textContent = remaining;
  clock.classList.toggle('warn',remaining<=10);
  $('approve').disabled = !$('agree').checked;
  return true;
}
async function prepare() {
  const expected = selection;
  const dialog = $('review');
  if (dialog.open) $('reviewStatus').textContent = '正在重新核验任务、策略与树脂…';
  await preview(command,true);
  if (env?.reason) {
    if (dialog.open) dialog.close();
    openPage('setup'); await refresh(); locateCheck(); return;
  }
  if (current.reason || !$('task').value || selection!==expected) throw Error('今日任务有变化，请重新选择。');
  const index = current.tasks.indexOf(expected);
  if (index<0) throw Error('今日任务有变化，请重新选择。');
  const collect = $('collect').checked;
  const started = performance.now(), deadline = Date.now()+60000;
  const verified = await api('prepare',{ticket,index,rounds,collect});
  const task = current.plan.tasks[index];
  const cost = originalCost(task.kind);
  if (verified.rounds!==rounds || verified.collect!==collect ||
      verified.equivalent!==(condensed?60:cost*rounds) || current.plan.budget.round?.resin*rounds!==verified.equivalent ||
      verified.resin!==(condensed?'condensed':'original') || verified.limit!==(condensed?1:cost*rounds))
    throw Error('本次上限已变化，请重新核对。');
  if (verified.task!==expected) throw Error('今日任务有变化，请重新选择。');
  approval = verified;
  if (task.kind==='domain') {
    if (approval.task!==task.domain+' · '+task.group) throw Error('今日任务有变化，请重新选择。');
    $('reviewTask').replaceChildren(domainLabel(task));
  } else $('reviewTask').replaceChildren(bossArt(),approval.task);
  const label = '本次上限 · '+(approval.resin==='condensed'?'1 浓缩（等值 60 原粹）':approval.limit+' 点原粹树脂');
  $('reviewFight').textContent = '战斗策略 · '+(approval.strategy || '根据队伍自动选择')+
    (approval.strategyStatus?'（'+approval.strategyStatus+'）':'');
  if (approval.strategyHint) $('reviewFight').append(small(approval.strategyHint));
  if (approval.team) $('reviewFight').prepend(
    el('div','reviewTeam',strong('当前挂机配队 · '+approval.team.join('、')),small('请确认游戏内已切换到这支队伍。')));
  $('reviewSteps').replaceChildren(...approval.steps.map((step,i)=>el('li','',step+
    (i<rounds?(condensed?' · 1 浓缩（60）':' · '+cost+' 原粹'):''))));
  $('missingRoutes').textContent = approval.missing.length?'缺少路线，已跳过 '+approval.missing.join('、'):'';
  $('reviewCost').replaceChildren(art(resinIcon(approval.resin),label),label);
  $('reviewCost').title = '本次上限按自然恢复折合约 '+
    number(Math.round(approval.equivalent*100/current.plan.budget.dailyResin)/100)+' 天';
  $('agree').checked = $('agree').disabled = false;
  $('approve').disabled = $('recheck').hidden = true;
  $('approve').hidden = false;
  $('reviewStatus').textContent = '';
  if (!dialog.open) dialog.showModal();
  else focusAfterWork = $('agree');
  clearInterval(reviewTimer);
  reviewStarted = started;
  reviewDeadline = deadline;
  if (tickReview()) reviewTimer = setInterval(tickReview,250);
}
function execute() {
  if (!approval || !$('agree').checked || busy || !tickReview()) return;
  const {task,...review} = approval;
  const body = {ticket,...review,confirmed:true};
  work(async()=>{
    if (!tickReview()) return;
    submitting = true;
    clearInterval(reviewTimer);
    $('agree').disabled = $('approve').disabled = $('cancel').disabled = true;
    $('reviewClock').textContent = '执行中';
    $('reviewStatus').textContent = '正在等待执行结果，请勿重复提交。按 F12 可急停。';
    try {
      showDiagnosis(null);
      const result = await api('execute',body);
      $('review').close();
      approval = ticket = null;
      condensed = false; rounds = 1; $('collect').checked = false; env = null;
      $('budget').removeAttribute('title');
      focusAfterWork = $('setupLink');
      toast(result.message);
    } catch (err) {
      ticket = null;
      if (['APPROVAL_INVALID','STALE_PREVIEW'].includes(err.code)) {
        invalidateReview('确认已过期，请重新核验');
      } else if (err.diagnosis) {
        $('review').close();
        showDiagnosis(err.diagnosis);
        focusAfterWork = $('runResult');
        toast('第 '+err.diagnosis.step+'/'+err.diagnosis.total+' 步暂停');
      } else invalidateReview(explain(err)+' 请先核对游戏状态，再重新核验。');
    } finally {
      submitting = false;
      $('cancel').disabled = false;
      if (!$('review').open) queueProgress(0);
    }
  },'',true);
}
function importSchedule(files) {
  work(async()=>{
    const [file] = files;
    if (files.length!==1 || !/\.json$/i.test(file.name)) throw Error('请一次选择一个 JSON 排期文件。');
    if (file.size>524288) throw Error('文件不能超过 512 KiB，请精简排期后再导入。');
    let content;
    try {
      content = new TextDecoder('utf-8',{fatal:true}).decode(await file.arrayBuffer());
      JSON.parse(content);
    } catch {
      throw Error('无法读取排期，请检查 JSON 格式和 UTF-8 编码。');
    }
    const result = await api('import',{content});
    ticket = null;
    dates = result.schedules; activities();
    if (current?.plan.mode==='stygian') await preview(command,true,false);
    toast('排期已更新');
  });
}
function dismissAI() {
  aiSource = '';
  followUp = null;
  $('answer').value = '';
  $('followUp').hidden = true;
  $('interpretation').hidden = true;
  $('planOptions').replaceChildren();
  $('quickReplies').replaceChildren();
  $('empty').hidden = !!current;
}
function interpretation(summary, questions=[], error=false) {
  $('aiSummary').textContent = summary;
  $('aiQuestions').textContent = questions.join(' ');
  $('followUp').hidden = !questions.length;
  $('interpretation').dataset.error = error;
  $('aiFallback').hidden = !info.ai.ready;
  $('interpretation').hidden = false;
}
function planCard(card, index, choiceId) {
  const p = card.patch, resin = p.resinPlan;
  const label = p.mode==='theater' ? '剧诗备战'+(p.theaterTarget?' · '+p.theaterTarget+' 人':'') :
    p.mode==='stygian' ? '幽境困难 · '+(resin?.condensed?'1 浓缩 · 60 等值':'20 原粹') : (resin?.condensed?'1 浓缩 · 60 等值':(resin?.rounds || 1)*40+' 原粹')+
    (resin?.includeCollect?' + 采集':'');
  const b = button('',()=>work(async()=>{
    const result = await api('apply_option',{choiceId,index});
    displayIntent(result,card.title);
  },'预览中…'),'planCard');
  const faces = p.goals.slice(0,4).map(g=>portrait(g.name));
  b.append(span('cardTop',span('optionFaces',...faces),span('optionCost',label)),
    strong(card.title),small(card.reason),span('applyLabel','应用方案  ›'));
  return b;
}
function displayIntent(result, text, replies=[]) {
  if (result.cleared) {
    resetPlan();
    toast(result.summary);
    return;
  }
  interpretation(result.summary,result.questions);
  $('aiFallback').hidden = !info.ai.ready || !!result.fallback;
  $('answer').value = '';
  $('planOptions').replaceChildren(...(result.options || []).map((c,i)=>planCard(c,i,result.choiceId)));
  $('quickReplies').replaceChildren(...(result.quickReplies || []).map(reply=>button(reply,()=>{
    if (result.questions.length) work(()=>submitCommand(text,reply),'理解中…');
    else {
      $('goal').value = reply;
      work(()=>submitCommand(reply),'理解中…');
    }
  },'soft')));
  if (result.needsAccount) {
    const sync = button('',()=>openPage('setup','command'),'planCard');
    sync.append(strong('同步账号角色'),small('导入 GOOD 或同步账号，按已有角色筛选。'));
    const pick = button('',()=>picker(),'planCard');
    pick.append(strong('手动选择角色'),small('填写当前等级和目标，先看材料缺口。'));
    $('planOptions').append(sync,pick);
  }
  if (!result.plan) {
    $('empty').hidden = !!current || !!$('planOptions').childElementCount;
    followUp = result.questions.length ? {text,replies,questions:result.questions} : null;
    focusAfterWork = $('planOptions').firstElementChild || $('answer');
    return;
  }
  focusAfterWork = $('goal');
  followUp = null;
  aiSource = $('goal').value = text;
  current = result; ticket = result.ticket; dates = result.schedules;
  changed = manual = false;
  condensed = result.plan.resin==='condensed';
  rounds = result.resinPlan?.rounds || 1;
  $('collect').checked = !!result.resinPlan?.includeCollect;
  if (result.theaterTarget) tier = result.theaterTarget;
  if (result.teamStrategy) {
    $('quickReplies').append(button('匹配现有战斗策略 · '+result.teamStrategy,()=>openPage('setup','fight'),'soft'));
  }
  removalOrder = null;
  // Inspection reconstructs the canonical goals locally, without another model call.
  if (result.plan.mode==='grow') {
    savedGrowth = result.plan.goals;
    command = goalCommand(savedGrowth);
  } else command = result.plan.mode==='stygian' ? '幽境困难一轮' : '剧诗备战';
  renderPlan(); activities();
  if (result.plan.mode==='theater' && (result.theaterTarget || !info.ai.ready && !replies.length)) {
    for (const g of result.plan.goals) if (g.levelSource==='manual' && roster[g.characterName]!==g.levelFrom) {
      roster[g.characterName] = g.levelFrom; persist();
    }
    openPage('activity');
  }
}
async function reviewCommand(action) {
  const hard = action.type==='reviewHard';
  if (!hard && !savedGrowth.length) throw Error('请先添加养成目标，才能核对今日秘境。');
  openPage('planner');
  rounds = 1; manual = false; $('collect').checked = false;
  const goal = hard?'幽境困难一轮':goalCommand(savedGrowth);
  await preview(goal,true,false);
  if (hard && !current.plan.tasks.length) {
    openPage('activity');
    $('hard').scrollIntoView({block:'center'});
    return toast('幽境困难当前不可排入，请核对赛季和爆发期。');
  }
  if (env?.reason) { openPage('setup'); await refresh(); locateCheck(); return; }
  if (action.type==='reviewDomain') {
    const option = [...$('task').options].find(o=>current.plan.tasks[o.value]?.domain===action.domain);
    if (!option) throw Error(action.domain+'不在今日可刷的材料缺口中，请核对目标和开放日。');
    $('task').value = option.value;
    manual = true;
    chooseTask();
  }
  if (!$('task').value) throw Error('当前没有可核对的任务。');
  condensed = !!action.condensed;
  await prepare();
}
async function performAction(result,text) {
  const [action] = result.actions;
  changed = false;
  dates = result.schedules;
  $('goal').value = text;
  if (action.type==='theater' || action.type==='countdown' || action.type==='activity') {
    if (action.type==='theater') tier = action.target || (/缺|差/.test(text)?tier:0);
    openPage('activity');
    if (action.type==='theater') $('period').scrollIntoView({block:'nearest'});
    if (action.type==='countdown') $('dates').scrollIntoView({block:'nearest'});
    return;
  }
  if (action.type==='artifacts') {
    showArtifacts(action.name);
    return;
  }
  if (action.type==='checkUpdate') {
    openPage('setup','update');
    return requestUpdate('check');
  }
  if (action.type==='autoScan' || action.type==='manualScan') return startScan(null,action.type==='autoScan');
  if (['scanBag','scanMissingBag','scanAllBag'].includes(action.type))
    return startScan(null,'bag',action.type==='scanMissingBag' || (action.type==='scanBag' && $('bagMissing').checked));
  if (action.type==='dark' || action.type==='light') {
    await api('theme',{value:action.type});
    mode = action.type; theme(); return;
  }
  if (['reviewHard','reviewToday','reviewDomain'].includes(action.type)) return reviewCommand(action);
  if (action.type==='importFile' || action.type==='latestGood') {
    openPage('setup','account');
    if (action.type==='latestGood') return loadLatest(true);
    return $('accountFile').click();
  }
  if (action.type==='recommendTeam') {
    openPage('setup','fight');
    await refresh();
    $('afk').scrollIntoView({block:'center'});
    focusAfterWork = $('afk');
    return;
  }
  if (action.type==='subscribe') {
    openPage('setup','fight');
    await subscribeFight();
    $('fight').scrollIntoView({block:'center'});
    return;
  }
  if (['routes','check','setup'].includes(action.type)) {
    openPage('setup');
    if (action.type==='routes') {
      const results = [];
      for (const category of ['specialty','enemy']) results.push(await api('route_fill',{category}));
      showRouteResults(results);
    }
    await refresh();
    document.querySelector('main').scrollTo(0,0);
    if (action.type==='check') toast(env.reason || '已完成检查');
    return;
  }
  throw Error('请核对指令。');
}
async function submitCommand(text, answer = '') {
  if (!text || text.length>500) {
    dismissAI();
    return preview(text);
  }
  if (!answer) dismissAI();
  const replies = answer ? [...followUp.replies,{questions:followUp.questions,answer}] : [];
  ticket = null; changed = true;
  try {
    const body = {text};
    if (replies.length) body.replies = replies;
    if (current) body.controls = {rounds,condensed,includeCollect:$('collect').checked};
    const result = await api('parse_nl',body);
    if (result.actions) {
      try { await performAction(result,text); } catch (err) { report(err); }
      return;
    }
    if ($('planner').hidden) openPage('planner');
    displayIntent(result, text, replies);
  } catch (err) {
    if ($('planner').hidden) openPage('planner');
    interpretation(explain(err),followUp?.questions,true);
    if (followUp) focusAfterWork = $('answer');
  }
}
function wizardModelAction(modified) {
  $('aiSave').className = modified?'primary':'soft';
  $('wizardNext').textContent = modified?'跳过设置':'继续';
  $('wizardNext').className = modified?'soft':'primary';
}
function aiStatus(message,error=false) {
  $('aiStatus').textContent = message;
  $('aiStatus').dataset.error = error;
  if (wizardStep===3 && message==='保存后生效') wizardModelAction(true);
}
function modelChoices(names) {
  const menu = $('modelList');
  menu.replaceChildren(...names.map(n=>new Option(n,n)));
  menu.selectedIndex = -1;
  menu.parentElement.hidden = !names.length;
}
function selectPreset(id) {
  const [base='',...models] = info.presets[id] || [];
  $('preset').value = id;
  $('aiBase').value = base;
  $('aiModel').value = models[0] || '';
  modelChoices(models);
}
function aiFields(provider) {
  aiMode = provider;
  const cfg = info.ai, local = provider==='ollama', off = provider==='off';
  const same = cfg.provider===provider;
  for (const [i,b] of all('#aiModes button').entries()) {
    pressed(b,b.dataset.provider===provider);
    if (b.dataset.provider===provider) $('aiModes').style.setProperty('--slide',i*100+'%');
  }
  $('aiHint').textContent = off ? '使用本地规则解析短句' :
    local ? '通过本机 Ollama 生成计划' : '原话、目标、角色池、库存和排期将发送给所选服务商。';
  $('aiBase').value = same ? cfg.baseUrl : local ? cfg.ollamaDefault : '';
  $('aiBase').placeholder = local ? cfg.ollamaDefault : '填写完整接口地址，含版本路径';
  $('aiModel').value = same ? cfg.model : '';
  $('aiModel').placeholder = local ? '检测或输入模型名' : '填写服务商提供的模型名';
  modelChoices([]);
  $('aiKey').value = '';
  $('aiKey').placeholder = cfg.keyMatches ? cfg.mask+'  已保存' : '输入 API Key';
  $('aiFields').hidden = $('aiTest').hidden = off;
  $('aiDetect').hidden = off;
  $('aiDetect').textContent = local?'检测本地模型':'获取模型';
  $('presetLabel').hidden = provider!=='openai';
  if (provider==='openai') {
    const id = Object.keys(info.presets).find(k=>info.presets[k][0]===cfg.baseUrl);
    if (!same) selectPreset('deepseek');
    else {
      $('preset').value = id || 'custom';
      modelChoices(info.presets[id]?.slice(1) || []);
    }
  }
  $('aiSecret').hidden = provider!=='openai';
  $('aiClear').hidden = !cfg.hasKey;
  $('aiActions').hidden = off && same && !cfg.hasKey;
  $('aiSave').hidden = off && same;
  if (wizardStep===3) wizardModelAction(!same);
  aiStatus(!same ? '保存后生效' : off ? '已关闭，仍保留本机 Key' :
    cfg.ready ? '已启用' : '设置未完成，暂用规则解析');
}
function aiOptions() {
  const body = {provider:aiMode,baseUrl:$('aiBase').value.trim(),model:$('aiModel').value.trim()};
  if (aiMode==='openai') body.apiKey = $('aiKey').value.trim();
  return body;
}
async function saveAI() {
  const body = aiOptions();
  $('aiKey').value = '';
  info.ai = await api('ai_save',{...body,baseRevision:info.aiRevision});
  info.aiRevision++;
  if (followUp) dismissAI();
  aiFields(info.ai.provider);
}
function bindAI() {
  $('modelList').onchange = ()=>{
    $('aiModel').value = $('modelList').value;
    $('modelList').selectedIndex = -1;
    aiStatus('保存后生效');
  };
  aiFields(info.ai.provider);
  const action = fn=>()=>work(async()=>{
    try { await fn(); } catch (err) {
      if (aiMode==='ollama' && ['AI_NETWORK','AI_TIMEOUT'].includes(err.code)) {
        $('aiDetect').textContent = '重新检测';
        aiStatus('未连接 Ollama，请先在本机启动。',true);
      } else aiStatus(explain(err),true);
    }
  });
  for (const b of all('#aiModes button')) b.onclick = ()=>{
    if (aiMode!==b.dataset.provider) aiFields(b.dataset.provider);
  };
  $('preset').onchange = ()=>{
    selectPreset($('preset').value);
    $('aiKey').value = '';
    $('aiKey').placeholder = info.ai.keyMatches && info.ai.baseUrl===$('aiBase').value ? info.ai.mask+'  已保存' : '输入 API Key';
    aiStatus('保存后生效');
  };
  $('aiFields').oninput = e=>{
    if (e.target===$('aiBase')) {
      modelChoices([]);
      $('preset').value = 'custom';
      $('aiKey').value = '';
      $('aiKey').placeholder = '输入 API Key';
    }
    aiStatus('保存后生效');
  };
  $('aiSave').onclick = action(saveAI);
  $('aiTest').onclick = action(async()=>{
    aiStatus('正在测试连接…');
    const options = aiOptions();
    const pending = options.apiKey || ['provider','baseUrl','model'].some(k=>options[k]!==info.ai[k]);
    const result = await api('ai_test',options);
    aiStatus(result.message+(pending?'，保存后生效':''));
  });
  $('aiClear').onclick = action(async()=>{
    info.ai = await api('ai_clear',{baseRevision:info.aiRevision});
    info.aiRevision++;
    if (followUp) dismissAI();
    $('aiKey').value = '';
    $('aiKey').placeholder = '输入 API Key';
    $('aiClear').hidden = true;
    aiStatus('已清除本机 Key');
  });
  $('aiDetect').onclick = action(async()=>{
    const online = aiMode==='openai';
    const body = {baseUrl:$('aiBase').value.trim()};
    if (online) Object.assign(body,{provider:aiMode,apiKey:$('aiKey').value.trim()});
    const {models} = await api('ai_models',body);
    $('aiDetect').textContent = online?'获取模型':'检测本地模型';
    modelChoices(models);
    if (models.length) {
      if (!models.includes($('aiModel').value)) $('aiModel').value = models[0];
    }
    aiStatus(models.length ? '检测到 '+models.length+' 个模型，可在模型栏选择' : online?'未返回模型，请手动填写':'本机暂无模型');
  });
  $('aiEdit').onclick = ()=>{
    const input = $('goal');
    input.focus(); input.setSelectionRange(input.value.length,input.value.length);
  };
  $('reply').onclick = ()=>{
    const answer = $('answer').value.trim();
    if (!followUp || followUp.text!==$('goal').value.trim() || !answer) return;
    work(()=>submitCommand(followUp.text,answer),'理解中…');
  };
  $('aiFallback').onclick = ()=>work(async()=>{
    const text = $('goal').value.trim();
    dismissAI();
    changed = true;
    try { await preview(text,false,false); }
    catch (err) { interpretation(explain(err),[],true); }
  },'预览中…');
}
function cancelReview() {
  if (busy || submitting) return;
  $('review').close();
  $('run').focus({preventScroll:true});
}
function dialogButtons(dialog) {
  return [...dialog.querySelectorAll('button, input, select, textarea, summary, a[href], [tabindex]')]
    .filter(x=>!x.matches(':disabled, [tabindex="-1"]') && x.getClientRects().length &&
      (x.matches('summary') || !x.closest('details:not([open])')));
}
function dialogKeys(e) {
  const dialog = document.activeElement.closest('dialog[open]') || all('dialog[open]').at(-1);
  if (!dialog) return;
  if (e.key==='Enter' && dialog===$('review')) {
    e.preventDefault();
    if (!busy && !e.isComposing && e.target===$('cancel')) cancelReview();
    if (!busy && !e.isComposing && !e.repeat && e.target===$('recheck')) $('recheck').click();
    return;
  }
  if (e.isComposing) return;
  if (e.key==='Escape' || (e.key==='F12' && dialog===$('scanner') && scanSession?.running)) {
    e.preventDefault();
    if (busy) return;
    if (dialog===$('review')) cancelReview();
    else if (dialog===$('scanner')) cancelScan();
    else if (dialog===$('login')) loginOpen(false);
    else dialog.close();
  } else if (e.key==='Enter' && dialog===$('scanner') && e.target.matches('input,select')) {
    // Editing the last number must not submit the entire scan.
    e.preventDefault();
  } else if (e.key==='Tab') {
    const items = dialogButtons(dialog);
    if (!items.includes(e.target) || e.target===(e.shiftKey?items[0]:items.at(-1))) {
      e.preventDefault();
      (e.shiftKey?items.at(-1):items[0])?.focus();
    }
  }
}
function shortcuts(e) {
  if (e.defaultPrevented || e.isComposing || e.altKey || e.metaKey || e.shiftKey ||
      ended || busy || wizardStep || document.querySelector('dialog[open]')) return;
  const editing = e.target.matches('input,textarea,select') || e.target.isContentEditable;
  if (e.ctrlKey && e.key.toLowerCase()==='k' || !e.ctrlKey && e.key==='/' && !editing) {
    e.preventDefault();
    if ($('planner').hidden) openPage('planner');
    $('goal').focus();
  } else if (e.ctrlKey && ['1','2','3','4','5'].includes(e.key)) {
    e.preventDefault();
    openPage(['planner','activity','bag','artifactLab','setup'][Number(e.key)-1]);
  } else if (!e.ctrlKey && e.key==='Escape' && !$('planner').hidden && materialFilter && dragged===null) {
    e.preventDefault();
    $('categories').firstElementChild?.click();
  }
}
function bind() {
  for (const b of all('[data-glyph]')) b.prepend(symbol(b.dataset.glyph));
  const resinLayout = new ResizeObserver(alignResinIndicator);
  for (const e of all('#resins,#resins button')) resinLayout.observe(e);
  document.addEventListener('keydown',dialogKeys);
  document.addEventListener('keydown',shortcuts);
  for (const b of all('nav button')) b.onclick = ()=>openPage(b.dataset.page,b.classList.contains('hasUpdate')?'update':undefined);
  $('live').onclick = ()=>openPage('setup');
  $('subscribeFight').onclick = ()=>work(subscribeFight);
  $('fightDefault').onclick = ()=>work(()=>selectFight(null));
  $('setupLink').onclick = ()=>openPage('setup',env && !env.reason?'fight':undefined);
  $('planNext').onclick = ()=>{
    if (returnToSync) {
      returnToSync = false;
      controls();
      $('generateGood').focus();
      return;
    }
    openPage('planner');
    if (!$('run').disabled) $('run').click();
    else if (!current) picker();
    else $('goal').focus();
  };
  $('mini').onclick = ()=>openPage('activity');
  $('add').onclick = ()=>picker();
  $('poolAdd').onclick = ()=>picker(true);
  $('find').oninput = grid;
  $('artifacts').querySelector('.close').onclick = ()=>$('artifacts').close();
  $('artifactDone').onclick = ()=>$('artifacts').close();
  $('picker').querySelector('.close').onclick = ()=>$('picker').close();
  bindAccount(); bindInstall();
  $('goal').oninput = ()=>{
    if (followUp || $('planOptions').childElementCount) dismissAI();
    changed = $('goal').value!==(aiSource || command); ticket = null;
    $('interpretation').hidden = changed || !aiSource;
    controls();
  };
  for (const [field,action] of [['goal','preview'],['answer','reply']]) {
    $(field).onkeydown = e=>{
      if (e.key!=='Enter' || e.isComposing) return;
      e.preventDefault();
      if (!e.repeat && !busy) $(action).click();
    };
  }
  $('preview').onclick = event=>{
    if (event.detail>1) return;
    if (followUp) { $('answer').focus(); return; }
    const text = $('goal').value.trim();
    work(()=>submitCommand(text),info.ai.ready && text?'理解中…':'预览中…');
  };
  $('collect').onchange = controls;
  for (const b of all('#resins button')) b.onclick = ()=>{
    const want = b===$('condensed');
    if (changed) { toast('请先回车预览目标'); return; }
    if (current) work(async()=>{
      if (want!==condensed) await preview(command,true,want);
      rounds = Number(b.dataset.rounds || 1);
    });
  };
  $('clearStock').onclick = clearStock;
  $('rows').addEventListener('focusout',()=>requestAnimationFrame(()=>{
    if (materialFilter==='missing' && current?.plan.mode==='grow') filterRows();
  }));
  $('task').onchange = ()=>{ manual = true; chooseTask(); };
  $('save').onclick = ()=>work(async()=>{
    if (!ticket) await preview(command);
    const result = await api('save',{ticket});
    toast('报告已保存至 '+result.path);
  });
  $('run').onclick = ()=>work(prepare);
  $('recheck').onclick = ()=>work(prepare);
  $('review').oncancel = event=>{ event.preventDefault(); cancelReview(); };
  $('cancel').onclick = cancelReview;
  $('review').onclose = ()=>{
    if ($('review').open) return;
    clearInterval(reviewTimer);
    reviewDeadline = 0;
    approval = null; $('agree').checked = false; $('approve').disabled = true;
  };
  $('agree').onchange = tickReview;
  $('approve').onclick = execute;
  $('refresh').onclick = ()=>work(refresh);
  $('cancelImport').onclick = ()=>$('resourceDialog').close();
  $('closeFrame').onclick = ()=>$('frameDialog').close();
  $('frameDialog').onclose = ()=>$('gameFrame').removeAttribute('src');
  $('refreshDates').onclick = ()=>{
    $('scheduleDialog').showModal(); $('scheduleUrl').focus();
  };
  $('cancelDates').onclick = ()=>$('scheduleDialog').close();
  $('chooseLocal').onclick = ()=>{ $('scheduleDialog').close(); $('file').click(); };
  $('fetchDates').onclick = ()=>{
    const url = $('scheduleUrl').value.trim();
    if (!url) { $('scheduleUrl').focus(); return; }
    $('scheduleDialog').close();
    work(async()=>{
      const result = await api('schedule_refresh',{url});
      ticket = null; dates = result.schedules; activities();
      if (current?.plan.mode==='stygian') await preview(command,true,false);
      toast('排期已更新');
    });
  };
  $('importBag').onclick = ()=>$('bagFile').click();
  $('bagFile').onchange = ()=>{
    const files = [...$('bagFile').files]; $('bagFile').value = '';
    if (files.length) importBag(files);
  };
  $('template').ontoggle = ()=>{ if ($('template').open) work(template); };
  $('export').onclick = ()=>work(async()=>toast('已导出至 '+(await api('export')).path));
  for (const b of all('.import')) b.onclick = ()=>$('file').click();
  $('file').onchange = ()=>{
    const files = [...$('file').files]; $('file').value = '';
    if (files.length) importSchedule(files);
  };
  for (const type of ['dragenter','dragover','drop']) document.addEventListener(type,e=>{
    if (e.dataTransfer.types.includes('Files')) e.preventDefault();
  });
  for (const [zone,handle] of [[$('dates'),importSchedule],[$('materials'),importBag]]) {
    zone.ondragenter = zone.ondragover = e=>{
      if (!e.dataTransfer.types.includes('Files')) return;
      e.preventDefault(); e.dataTransfer.dropEffect = 'copy';
      zone.classList.add('dropTarget');
    };
    zone.ondragleave = e=>{ if (!zone.contains(e.relatedTarget)) zone.classList.remove('dropTarget'); };
    zone.ondrop = e=>{
      e.preventDefault(); zone.classList.remove('dropTarget');
      if (e.dataTransfer.files.length) handle([...e.dataTransfer.files]);
    };
  }
  $('theme').onclick = ()=>work(async()=>{
    const value = themes[(themes.indexOf(mode)+1)%3];
    await api('theme',{value});
    mode = value;
    theme();
  });
  media.onchange = theme;
  $('exit').onclick = ()=>work(async()=>{
    if (!canLeaveScans()) return;
    await api('exit'); stopBackground();
    sessionStorage.removeItem('desk'); toast('已退出 BGI Compass'); window.close();
  });
}
function stopBackground() {
  ended = true;
  keepScan(scanSession);
  clearInterval(heartbeat);
  clearInterval(reviewTimer);
  for (const id of [timer,scanTimer,labelTimer,dateTimer,poolTimer,installTimer,ggTimer,updateTimer,scanSession?.timer])
    clearTimeout(id);
  scanSession = null;
  stopObserving();
  ++poolVersion;
  stopWatching();
  loginOpen(false);
}
async function start() {
  for (const img of all('.brand img, #resins img')) {
    img.onerror = () => img.replaceWith(span('resinFallback','◒'));
    if (img.complete && !img.naturalWidth) img.onerror();
  }
  const token = new URLSearchParams(location.search).get('token');
  history.replaceState(null,'','/');
  session = token ? (await api('start',{},token)).session : sessionStorage.getItem('desk');
  if (!session) throw Error('请通过「启动 BGI Compass.cmd」打开窗口。');
  sessionStorage.setItem('desk',session);
  [info,icons] = await Promise.all([
    api('info'),fetch('/icon/manifest.json',{mode:'same-origin'}).then(response=>response.json())
  ]);
  dates = info.schedules;
  baseRevision = revision = info.workspaceRevision;
  mode = info.theme;
  Object.assign(owned,info.workspace.owned);
  Object.assign(roster,info.workspace.roster);
  theme(); bind(); bindAI(); bindWizard(); bindUpdate(); bindBagAndLab();
  if (info.recovered || info.aiRecovered) toast(
    (info.recovered?'本地草稿损坏，已安全打开空白计划。':'')+
    (info.aiRecovered?'AI 设置损坏，已恢复为关闭状态。':''));
  if (info.workspace.goals.length) {
    try { resume(await api('restore')); }
    catch (err) { report(err,'草稿恢复失败。'); }
  }
  if (!current) { renderPlan(); activities(); }
  if (info.workspace.onboardingDone!==true) beginWizard();
  else showHome();
  queueProgress(0);
  window.addEventListener('focus',()=>queueProgress());
  document.addEventListener('visibilitychange',()=>{
    if (!document.hidden) { tickReview(); queueProgress(); }
    // Opening the verification tab hides this page before the API can reply.
    else if ($('login').open && !qrSession?.verification && $('login').dataset.phase!=='syncing') loginOpen(false);
  });
  heartbeat = setInterval(()=>api('ping').then(refreshServerDay).catch(()=>{
    if (ended) return;
    stopBackground(); env = null; controls();
    toast('本地服务连接中断，请重新启动 BGI Compass。');
  }),25000);
  window.addEventListener('pageshow',e=>{ if (e.persisted) observeSetup(); });
  window.addEventListener('pagehide',e=>{
    if (ended) return;
    if (e.persisted) { loginOpen(false); stopWatching(); stopObserving(); return; }
    stopBackground();
    api('leave',dirty ? draft() : {}).catch(()=>{});
  });
}
// ===== Standalone Bag & Artifact Lab (v2.1.0) =====
const LAB_STORE = 'bgi-compass-artifacts-v1';
const LAB_MAIN_BY_SLOT = {
  '生之花':['生命值'],
  '死之羽':['攻击力'],
  '时之沙':['攻击力%','生命值%','防御力%','元素充能效率','元素精通'],
  '空之杯':['攻击力%','生命值%','防御力%','元素精通','火元素伤害加成','水元素伤害加成','雷元素伤害加成','冰元素伤害加成','风元素伤害加成','岩元素伤害加成','草元素伤害加成','物理伤害加成'],
  '理之冠':['暴击率','暴击伤害','攻击力%','生命值%','防御力%','元素精通','治疗加成'],
};
const LAB_MAIN_RANGE = {
  '生命值':[[717,4780],[645,3571]], '攻击力':[[47,311],[42,232]],
  '生命值%':[[7,46.6],[6.3,34.8]], '攻击力%':[[7,46.6],[6.3,34.8]], '防御力%':[[8.7,58.3],[7.9,43.5]],
  '元素精通':[[28,187],[25,139]], '元素充能效率':[[7.8,51.8],[7,38.7]], '治疗加成':[[5.4,35.9],[4.8,26.8]],
  '暴击率':[[4.7,31.1],[4.2,23.2]], '暴击伤害':[[9.3,62.2],[8.4,46.4]], '物理伤害加成':[[8.7,58.3],[7.9,43.5]],
  '火元素伤害加成':[[7,46.6],[6.3,34.8]], '水元素伤害加成':[[7,46.6],[6.3,34.8]], '雷元素伤害加成':[[7,46.6],[6.3,34.8]],
  '冰元素伤害加成':[[7,46.6],[6.3,34.8]], '风元素伤害加成':[[7,46.6],[6.3,34.8]], '岩元素伤害加成':[[7,46.6],[6.3,34.8]], '草元素伤害加成':[[7,46.6],[6.3,34.8]],
};
const LAB_SUB_TIERS = {
  '暴击率':[2.7,3.1,3.5,3.9], '暴击伤害':[5.4,6.2,7.0,7.8],
  '攻击力%':[4.1,4.7,5.3,5.8], '生命值%':[4.1,4.7,5.3,5.8], '防御力%':[5.1,5.8,6.6,7.3],
  '元素充能效率':[4.5,5.2,5.8,6.5], '元素精通':[16,19,21,23],
  '攻击力':[14,16,18,19], '生命值':[209,239,269,299], '防御力':[16,19,21,23],
};
const LAB_PCT = new Set(['暴击率','暴击伤害','攻击力%','生命值%','防御力%','元素充能效率','治疗加成','物理伤害加成',
  '火元素伤害加成','水元素伤害加成','雷元素伤害加成','冰元素伤害加成','风元素伤害加成','岩元素伤害加成','草元素伤害加成']);
let bagFilter = 'all', labSlotFilter = 'all', labEqChar = '', labItems = [];
function labLoad() {
  try {
    const raw = JSON.parse(localStorage.getItem(LAB_STORE) || '[]');
    if (Array.isArray(raw)) labItems = raw;
  } catch { labItems = []; }
}
function labSave() {
  try { localStorage.setItem(LAB_STORE, JSON.stringify(labItems)); } catch {}
}
function labFmt(stat, val) {
  const n = Number(val) || 0;
  return LAB_PCT.has(stat) ? n.toFixed(1)+'%' : String(Math.round(n));
}
function labMainVal(stat, rarity, level) {
  const pair = (LAB_MAIN_RANGE[stat] || [[0,0],[0,0]])[rarity===4?1:0];
  const maxLv = rarity===4 ? 16 : 20;
  return pair[0] + (pair[1]-pair[0]) * Math.min(level, maxLv) / maxLv;
}
function labCV(item) {
  let cv = 0;
  for (const s of item.subs || []) {
    if (s.name==='暴击率') cv += Number(s.value)*2;
    else if (s.name==='暴击伤害') cv += Number(s.value);
  }
  return Math.round(cv*10)/10;
}
function setOwnedExact(name, qty) {
  const n = Math.max(0, Math.min(999999999, Math.floor(Number(qty) || 0)));
  if (n) owned[name] = n; else delete owned[name];
  if (current?.plan.mode==='grow') {
    const input = all('#rows .line').find(r=>r.dataset.name===name)?.querySelector('input');
    if (input) input.value = n;
  }
  persist(true);
}
function renderBagPage() {
  const query = ($('bagSearch')?.value || '').trim().toLowerCase();
  const gaps = new Map();
  for (const g of current?.plan?.gaps || []) gaps.set(g.name, g);
  const names = new Set([...Object.keys(owned), ...gaps.keys()]);
  const rows = [...names].sort((a,b)=>{
    const ga = gaps.get(a)?.gap || 0, gb = gaps.get(b)?.gap || 0;
    if ((ga>0)!==(gb>0)) return ga>0 ? -1 : 1;
    return a.localeCompare(b, 'zh-CN');
  }).filter(name=>{
    if (query && !name.toLowerCase().includes(query)) return false;
    const qty = owned[name] || 0, gap = gaps.get(name)?.gap || 0;
    if (bagFilter==='gap') return gap>0;
    if (bagFilter==='owned') return qty>0;
    return true;
  });
  const totalGaps = [...gaps.values()].filter(g=>g.gap>0).length;
  $('bagSummary').textContent = `已记录 ${Object.keys(owned).length} 种材料 · 当前缺口 ${totalGaps} 项（修改即同步养成页）`;
  if (!rows.length) {
    $('bagRows').replaceChildren(el('div','emptyNote',query?'未找到匹配材料。':'暂无材料记录，可在上方输入材料名或点击「自动扫描背包 / 导入最新 GOOD」。'));
    return;
  }
  $('bagRows').replaceChildren(...rows.map(name=>{
    const qty = owned[name] || 0;
    const g = gaps.get(name);
    const gapText = g ? (g.gap>0 ? `缺 ${g.gap}` : '已够') : '—';
    const badge = span('bagGapBadge'+(g && g.gap<=0?' done':''), gapText);
    const input = document.createElement('input');
    input.type = 'number'; input.min = '0'; input.max = '999999999'; input.value = qty;
    input.setAttribute('aria-label', name+'数量');
    input.onchange = ()=>{ setOwnedExact(name, input.value); renderBagPage(); };
    const dec = button('−', ()=>{ setOwnedExact(name, Math.max(0, (owned[name]||0)-1)); renderBagPage(); });
    dec.setAttribute('aria-label', name+'减一');
    const inc = button('+', ()=>{ setOwnedExact(name, (owned[name]||0)+1); renderBagPage(); });
    inc.setAttribute('aria-label', name+'加一');
    const clr = button('清零', ()=>{ setOwnedExact(name, 0); renderBagPage(); }, 'link');
    return el('div','bagRow',
      el('div','bagRowName', span('', name)),
      badge,
      el('div','bagStepper', dec, input, inc),
      clr);
  }));
}
function fillLabMain() {
  const slot = $('labSlot').value || artifactSlots[0];
  const opts = LAB_MAIN_BY_SLOT[slot] || [];
  const prev = $('labMain').value;
  $('labMain').replaceChildren(...opts.map(o=>new Option(o,o)));
  if (opts.includes(prev)) $('labMain').value = prev;
}
function upgradeLabItem(item) {
  const maxLv = item.rarity===4 ? 16 : 20;
  if (item.level >= maxLv) return false;
  item.level = Math.min(maxLv, item.level + 4);
  const scale = item.rarity===4 ? 0.8 : 1;
  const subNames = Object.keys(LAB_SUB_TIERS).filter(s=>s!==item.main);
  if (item.subs.length < 4) {
    const pool = subNames.filter(s=>!item.subs.some(x=>x.name===s));
    const pick = pool[Math.floor(Math.random()*pool.length)];
    const tiers = LAB_SUB_TIERS[pick];
    const add = +(tiers[Math.floor(Math.random()*tiers.length)] * scale).toFixed(1);
    item.subs.push({name:pick, value:add, rolls:0});
    item.log = `+${item.level} 解锁新词条：${pick} ${labFmt(pick, add)}`;
  } else {
    const target = item.subs[Math.floor(Math.random()*item.subs.length)];
    const tiers = LAB_SUB_TIERS[target.name] || [1];
    const add = +(tiers[Math.floor(Math.random()*tiers.length)] * scale).toFixed(1);
    target.value = +(Number(target.value) + add).toFixed(1);
    target.rolls = (target.rolls || 0) + 1;
    item.log = `+${item.level} 强化命中：${target.name} +${labFmt(target.name, add)}`;
  }
  return true;
}
function renderArtifactLab() {
  const names = accountNames();
  if (!labEqChar || !names.includes(labEqChar)) {
    labEqChar = names.find(n=>piecesFor(n).length) || names[0] || '';
  }
  $('labEqPick').replaceChildren(...names.slice(0,24).map(n=>{
    const b = button(n, ()=>{ labEqChar = n; renderArtifactLab(); });
    pressed(b, n===labEqChar);
    return b;
  }));
  const eq = labEqChar ? piecesFor(labEqChar) : [];
  $('labEqHint').textContent = eq.length ? `${labEqChar} · 已同步 ${eq.length} 件` : (names.length?'该角色暂未同步圣遗物':'尚未同步角色圣遗物，可在「准备」页同步或用下方随刷随录');
  $('labEqGrid').replaceChildren(...(eq.length ? artifactSlots.map(slot=>artifactCard(slot, eq.find(p=>p.slot===slot))) : []));

  let shown = labItems.filter(it=>labSlotFilter==='all' || it.slot===labSlotFilter);
  if ($('labSortCV').checked) shown = [...shown].sort((a,b)=>labCV(b)-labCV(a));
  $('labCount').textContent = `已录入 ${labItems.length} 件`;
  if (!shown.length) {
    $('labList').replaceChildren(el('div','emptyNote','暂无录入的圣遗物。刷到一个就在上方录入，可一键模拟 +4 / +20 强化！'));
    return;
  }
  $('labList').replaceChildren(...shown.map(item=>{
    const maxLv = item.rarity===4 ? 16 : 20;
    const cv = labCV(item);
    const cvBadge = span('labCV'+(cv>=30?' high':''), `双暴分 ${cv}`);
    const up = button('+4 强化', ()=>{
      if (!upgradeLabItem(item)) return;
      labSave(); renderArtifactLab();
    }, 'soft');
    up.disabled = item.level >= maxLv;
    const maxBtn = button('拉满 +'+maxLv, ()=>{
      let changed = false;
      while (upgradeLabItem(item)) changed = true;
      if (changed) { labSave(); renderArtifactLab(); }
    }, 'soft');
    maxBtn.disabled = item.level >= maxLv;
    const resetBtn = button('还原 +0', ()=>{
      item.level = item.origin.level;
      item.subs = item.origin.subs.map(s=>({...s}));
      item.log = '已还原为初始词条';
      labSave(); renderArtifactLab();
    }, 'link');
    const copyBtn = button('复制', ()=>{
      const lines = [`${item.set} · ${item.slot} (${item.rarity}★ +${item.level})`, `主词条：${item.main} ${labFmt(item.main, labMainVal(item.main, item.rarity, item.level))}`];
      for (const s of item.subs) lines.push(`- ${s.name} ${labFmt(s.name, s.value)}${s.rolls?` (×${s.rolls})`:''}`);
      lines.push(`双暴分：${cv}`);
      navigator.clipboard?.writeText(lines.join('\n')).then(()=>toast('已复制圣遗物词条')).catch(()=>{});
    }, 'link');
    const delBtn = button('删除', ()=>{
      labItems = labItems.filter(x=>x.id!==item.id);
      labSave(); renderArtifactLab();
    }, 'link');
    return el('article','labItem',
      el('div','labItemHead', strong(item.set || '未命名套装'), cvBadge),
      el('div','labItemMeta', span('', `${item.slot} · ${'★'.repeat(item.rarity)}`), span('artifactLevel', `+${item.level}`)),
      el('div','labMain', small(item.main), strong(labFmt(item.main, labMainVal(item.main, item.rarity, item.level)))),
      el('div','labSubs', ...item.subs.map(s=>el('div','labSubRow',
        el('span','', s.name, ...(s.rolls>0?[span('artifactRoll','×'+s.rolls)]:[])),
        strong(labFmt(s.name, s.value))))),
      el('div','labLog', item.log || ''),
      el('div','labActions', up, maxBtn, resetBtn, copyBtn, delBtn));
  }));
}
function bindBagAndLab() {
  labLoad();
  $('bagSearch').oninput = renderBagPage;
  for (const b of all('[data-bag-filter]')) {
    b.onclick = ()=>{
      bagFilter = b.dataset.bagFilter;
      for (const x of all('[data-bag-filter]')) pressed(x, x===b);
      renderBagPage();
    };
  }
  $('bagAddForm').onsubmit = e=>{
    e.preventDefault();
    const name = $('bagAddName').value.trim();
    if (!name) return;
    setOwnedExact(name, $('bagAddQty').value);
    $('bagAddName').value = '';
    renderBagPage();
    toast(`已更新 ${name} 数量`);
  };
  $('bagQuickGood').onclick = ()=>$('latestBag').click();
  $('bagQuickScan').onclick = ()=>{ openPage('setup'); $('autoBag').click(); };

  $('labSlot').replaceChildren(...artifactSlots.map(s=>new Option(s,s)));
  $('labSlot').onchange = fillLabMain;
  fillLabMain();
  const subKeys = Object.keys(LAB_SUB_TIERS);
  $('labSubInputs').replaceChildren(...[0,1,2,3].map(i=>{
    const sel = document.createElement('select');
    sel.id = 'labSubK'+i;
    sel.setAttribute('aria-label', `副词条${i+1}`);
    sel.add(new Option('（留空）',''));
    for (const k of subKeys) sel.add(new Option(k,k));
    const val = document.createElement('input');
    val.id = 'labSubV'+i; val.type = 'number'; val.step = '0.1'; val.min = '0'; val.placeholder = '数值';
    val.setAttribute('aria-label', `副词条${i+1}数值`);
    return el('div','labSubInput', small(`副词条 ${i+1}`), el('div','labSubPair', sel, val));
  }));
  $('labQuickCrit').onclick = ()=>{
    $('labSet').value = '绝缘之旗印';
    $('labSlot').value = '生之花'; fillLabMain();
    $('labRarity').value = '5'; $('labLevel').value = '0';
    const sample = [['暴击率',3.5],['暴击伤害',7.0],['元素充能效率',5.2],['', '']];
    sample.forEach(([k,v],i)=>{ $('labSubK'+i).value = k; $('labSubV'+i).value = v; });
  };
  $('labForm').onsubmit = e=>{
    e.preventDefault();
    const set = $('labSet').value.trim() || '未命名套装';
    const slot = $('labSlot').value;
    const rarity = Number($('labRarity').value)===4 ? 4 : 5;
    const main = $('labMain').value;
    const level = Math.max(0, Math.min(rarity===4?16:20, Number($('labLevel').value) || 0));
    const subs = [];
    for (let i=0;i<4;i++) {
      const k = $('labSubK'+i).value, v = Number($('labSubV'+i).value);
      if (k && k!==main && !subs.some(s=>s.name===k) && v>0) subs.push({name:k, value:v, rolls:0});
    }
    const item = {id: Date.now().toString(36)+Math.random().toString(36).slice(2,6),
      set, slot, rarity, main, level, subs, log:'已录入',
      origin:{level, subs:subs.map(s=>({...s}))}};
    labItems.unshift(item);
    labSave(); renderArtifactLab();
    toast('已录入圣遗物');
  };
  $('labFilters').replaceChildren(...['all',...artifactSlots].map(slot=>{
    const b = button(slot==='all'?'全部':slot, ()=>{
      labSlotFilter = slot;
      for (const x of all('#labFilters button')) pressed(x, x===b);
      renderArtifactLab();
    });
    pressed(b, slot==='all');
    return b;
  }));
  $('labSortCV').onchange = renderArtifactLab;
  let clearStamp = 0;
  $('labClearAll').onclick = ()=>{
    if (!labItems.length) return;
    if (Date.now()-clearStamp<6000) { labItems = []; labSave(); renderArtifactLab(); clearStamp = 0; toast('已清空录入记录'); return; }
    clearStamp = Date.now(); toast('6 秒内再点一次确认清空所有录入圣遗物。');
  };
}
work(start);
