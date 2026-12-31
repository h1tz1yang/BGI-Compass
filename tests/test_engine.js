'use strict';
const {test}=require('node:test');
const assert=require('node:assert/strict');
const vm=require('node:vm');
const {preview,code,ipc}=require('../src/engine/engine');
const merged=require('../src/engine/engine').catalog();
const catalog={...merged,theater:[require('./test_schedule.json')]};
const patch=require('node:fs').existsSync(__dirname+'/../game_data/public.json')?require('../game_data/public.json'):require('../data/public.json');
const sample='帮我把雷神从70级升到90级，天赋166到199，武器渔获90级';
const now=Date.parse('2026-12-27T12:00:00+08:00'); // Sunday
const clone=x=>JSON.parse(JSON.stringify(x));

test('theater commands never create a spendable plan',async()=>{
    for (const text of ['我想打最新的剧诗','我要打卓越 22 人','剧诗缺几个']) {
        const {report}=await preview({text});
        assert.equal(report.plan.mode,'theater');
        assert.deepEqual(report.plan.tasks,[]);
        assert.equal(report.dispatched,false);
    }
});
test('natural language, aliases and actual target readback',async()=>{
    const x=await preview({text:sample});
    const row=JSON.parse(x.cfg.plannerCharacters)[0],g=x.report.plan.goals[0];
    assert.equal(row.bossRequireCounts,'80级');
    assert.equal(row.weaponMaterialRequireCounts,'80级');
    assert.equal(g.weapon.levelTo,90);
    assert.equal(g.levelFrom,70);
    assert.deepEqual(g.talentFrom,[1,6,6]);
    assert.deepEqual(g.talentTo,[1,9,9]);
    assert.equal(g.characterName,'雷电将军');
    assert.equal(x.report.status,'planned');
    assert.equal(x.report.dispatched,false);
});
test('breakthrough and final targets, no extra boss stage',async()=>{
    const a=await preview({text:'雷神70级突破'});
    const b=await preview({text:'雷电将军80级'});
    assert.deepEqual(a.report.plan,b.report.plan);
    assert.equal(b.report.plan.gaps.find(x=>x.name==='雷霆数珠').gap,26);
    assert.equal(b.report.plan.gaps.find(x=>x.name==='天云草实').gap,108);
});
test('complete names precede verbs and both breakthrough targets are normalized',async()=>{
    const {report:{plan}}=await preview({text:'芭芭拉90级；帮我把莱依拉90级；香菱70级突破，武器渔获80突破'});
    assert.deepEqual(plan.goals.map(g=>[g.characterName,g.levelTo]),[['芭芭拉',90],['莱依拉',90],['香菱',80]]);
    assert.equal(plan.goals[2].weapon.levelTo,90);
    await assert.rejects(preview({text:'团长90级'}),/角色名不明确/);
    await assert.rejects(preview({text:'香菱90级'+' '.repeat(500)}),/简短需求/);
});
test('multi-character inventory is subtracted once',async()=>{
    const a=await preview({text:'香菱80级；行秋80级',owned:{摩拉:30000}});
    assert.equal(a.report.plan.goals.length,2);
    const m=a.report.plan.gaps.filter(x=>x.name==='摩拉');
    assert.equal(m.length,1);
    assert.equal(m[0].gap,m[0].need-30000);
});
test('malformed/unsafe requests rejected',async()=>{
    for(const text of ['雷神91级','雷神90级天赋1199','雷神90级用脆弱','未知角色80级','雷神80级；雷电将军90级',
        '雷神从90级升到80级','雷神90级武器天空之翼90级','幽境困难耗尽']) await assert.rejects(preview({text}));
    const {input}=await preview({text:sample});
    for(const key of ['exhaust','plannerArtifactAutoUpgrade','plannerArtifactAutoRecycle','plannerExtraResinEnabled','rare','fragile','transient'])
        await assert.rejects(preview({input:{...input,[key]:true}}));
    await assert.rejects(preview({input:{...input,condensed:'true'}}));
});
test('negations and ceilings request confirmation without implying positive consent',async()=>{
    const input={mode:'grow',goals:[{name:'香菱',from:90,to:90,talents:[1,8,8]}]};
    for(const text of ['不用浓缩','别用1个浓缩','不使用浓缩树脂','别刷 5 次','不要超过 80 体力',
        '不要花120体力','最多两轮','不刷五轮，改用40原粹','雷神90，别用浓缩，刷一轮',
        '我不希望刷5次','不是200原粹','预算控制在80原粹内']) {
        const result=await preview({op:'parseResin',text});
        assert.equal(result.status,'needs-confirmation',text);
        assert.equal(result.code,'NEGATED_OR_LIMITED_BUDGET',text);
        assert.match(result.questions[0],/请确认/);
        assert.ok(!('rounds' in result || 'condensed' in result || 'report' in result));
        for(const req of [{text},{op:'parseGoals',text},{input,text}])
            await assert.rejects(preview(req),{code:result.code,message:result.questions[0]});
    }
});
test('contradictory amounts, counts, claim types and modes fail in either word order',async()=>{
    for(const text of ['40原粹，200原粹','200原粹，40原粹','40 和 200 原粹','用40，200原粹',
        '先用40，再用200原粹','今天40，200原粹','200原粹，40','40与200原粹','原粹200/40',
        '40点和200点原粹','使用200原粹或40','原粹40或200','用40原粹刷5轮','刷5轮用40原粹','用80体力，5轮','刷一轮再刷5轮',
        '今天先刷5轮，再用1个浓缩','用1个浓缩刷五轮','1个浓缩和40原粹','幽境困难40原粹',
        '剧诗用40体力','浓缩两个','刷十一轮','刷0轮','刷6次','240原粹','４０原粹，２００原粹']) {
        const result=await preview({op:'parseResin',text});
        assert.equal(result.code,'CONFLICTING_BUDGET',text);
        assert.equal(result.status,'needs-confirmation');
        assert.match(result.questions[0],/冲突.*请确认/);
        await assert.rejects(preview({text}),{code:'CONFLICTING_BUDGET'});
    }
});
test('a consistent budget is only an estimate, priced by activity with explicit limits',async()=>{
    for(const [text,rounds,condensed,resin] of [['40原粹，刷一轮',1,false,40],['刷两次，用80体力',2,false,80],
        ['预算120',3,false,120],['把体力改成160',4,false,160],['２００原粹，刷５轮',5,false,200],
        ['用1个浓缩',1,true,60],['幽境困难20原粹',1,false,20],['幽境困难用一浓缩',1,true,60],
        ['不用采集，40原粹',1,false,40],['40原粹，雷神80到90',1,false,40],['雷神80，刷5轮',5,false,200]]) {
        assert.deepEqual(clone(await preview({op:'parseResin',text})),{status:'ok',condensed,rounds,resin},text);
    }
    assert.equal((await preview({op:'parseResin',mode:'stygian',text:'刷1轮'})).resin,20);
    assert.equal((await preview({op:'parseResin',text:sample})).status,'none');
    const input={mode:'grow',goals:[{name:'香菱',from:1,to:90}],condensed:true};
    await assert.rejects(preview({text:'用40原粹',input}),/树脂类型与原话不一致/);
});
test('theater is advisory even with open domains',async()=>{
    const a=await preview({text:'剧诗备战：雷神90级天赋199',schedules:{theater:[]}});
    assert.equal(a.report.plan.tasks.length,0);
    assert.ok(a.report.plan.notes.some(n=>n.includes('备战建议')));
    await assert.rejects(preview({text:'剧诗备战',condensed:true}));
});
test('theater checks roster, guest exceptions, opening slots and stable training order',async()=>{
    const theater=[{...catalog.theater.at(-1),Begin:new Date(Date.now()-3600000).toISOString(),
        End:new Date(Date.now()+3600000).toISOString()}];
    const req={text:'剧诗备战：行秋80级；芭芭拉从50级到70级',schedules:{theater},
        roster:{香菱:80,行秋:72,夜兰:85,枫原万叶:66,雷电将军:65}};
    const result=await preview(req);
    const plan=result.report.plan;
    assert.deepEqual(plan.tasks,[]);
    assert.equal(plan.goals[0].levelFrom,72);
    assert.equal(plan.goals[0].levelSource,'local');
    assert.ok(plan.notes.some(n=>n.endsWith('达标 1 人：行秋 72级')));
    assert.ok(plan.notes.some(n=>n.endsWith('非特邀：香菱 80级')));
    assert.match(plan.notes.find(n=>n.startsWith('推荐补练')),/枫原万叶.*特邀.*雷电将军.*芭芭拉/);
    assert.deepEqual((await preview({input:result.input,schedules:{theater}})).report.plan,plan);
    for(const roster of [{香菱:91},{香菱:0},{未知:1},{芭芭拉:60},{香菱:true}])
        await assert.rejects(preview({...req,roster}));
    const unknown=await preview({text:'剧诗备战：行秋80级',schedules:{theater}});
    assert.ok(unknown.report.plan.notes.some(n=>n.includes('仅有目标等级')));
    assert.equal(unknown.report.plan.goals[0].levelSource,'default');
    const known=await preview({text:'剧诗备战：行秋从1级到80级'});
    assert.equal(known.report.plan.goals[0].levelSource,'manual');
});
test('stygian needs two live schedules and enough time in both',async()=>{
    const date=m=>new Date(Date.now()+m*60000).toISOString();
    const win={Begin:date(-10),End:date(60),WindowKind:'stygian-disorder-outbreak'};
    for(const [hard,windows,expected] of [[[win],[win],1],[[],[win],0],[[win],[],0],
        [[{...win,End:date(5)}],[win],0],[[win],[{...win,End:date(-1)}],0]]) {
        const result=await preview({text:'幽境困难',schedules:{hard,windows}});
        assert.equal(result.report.plan.tasks.length,expected);
        assert.deepEqual(result.report.plan.budget.round,expected?{resin:20,days:0.11}:null);
        if(expected) {
            const c=await preview({text:'幽境困难',condensed:true,schedules:{hard,windows}});
            assert.deepEqual(c.report.plan.budget.round,{resin:60,days:0.33});
            assert.equal(c.cfg.plannerStygianOriginalResinUseCount,'0');
            assert.equal(c.cfg.plannerStygianCondensedResinUseCount,'1');
        }
        assert.equal(result.report.dispatched,false);
    }
});
test('expired stygian schedules never dispatch',async()=>{
    const date=m=>new Date(Date.now()+m*60000).toISOString();
    const expired={Begin:date(-60),End:date(-30),WindowKind:'stygian-disorder-outbreak'};
    const a=await preview({text:'幽境困难',schedules:{hard:[expired],windows:[expired]}});
    assert.equal(a.cfg.plannerStygianResinMode,'specified');
    assert.equal(a.cfg.plannerStygianOriginalResinUseCount,'1');
    assert.equal(a.cfg.plannerStygianFragileResinUseCount,'0');
    assert.equal(a.report.plan.tasks.length,0);
});
function sunday(input,cfg,db=catalog,at=now) {
    const box={log:{info(){},warn(){}}};
    vm.runInNewContext(code.slice(0,code.indexOf('async function managedRun()')),box);
    return clone(box.Manager.plan(input,cfg,db,box.SAFE_DEFAULTS,at));
}
async function reportAt({input,cfg},db,at) {
    const files={'request.json':{id:'b'.repeat(32),action:'plan-only',input},'effective.json':cfg,'catalog.json':db};
    const file={readTextSync:p=>JSON.stringify(files[p]),writeTextSync:(p,s)=>files[p]=JSON.parse(s)};
    await vm.runInNewContext(code,{file,Date:class extends Date {static now(){return at;}}});
    return files['report.json'];
}
test('server day rolls over at 04:00 UTC+8, including both Sunday boundaries',async()=>{
    const {input,cfg}=await preview({text:'香菱90级天赋188；行秋90级天赋188；芭芭拉90级天赋188'});
    const at=s=>sunday(input,cfg,merged,Date.parse('2026-12-'+s+'+08:00'));
    for(const [time,day,rows] of [
        ['27T03:59:59',6,[3]],['27T04:00:00',7,[1,2,3]],['28T03:59:59',7,[1,2,3]],
        ['28T04:00:00',1,[1]],['29T02:00:00',1,[1]],['29T03:59:59',1,[1]],['29T04:00:00',2,[2]]
    ]) {
        const p=at(time);
        assert.equal(p.day,day);
        assert.deepEqual(p.tasks.map(t=>t.row).sort(),rows,time);
    }
});
test('expiring season takes precedence in reminders without authorizing a boss',async()=>{
    const date=m=>new Date(now+m*60000).toISOString();
    const win={WindowKind:'stygian-disorder-outbreak',Begin:date(-100),End:date(2000)};
    const grow=await preview({text:sample}), hard=await preview({text:'幽境困难'});
    for(const m of [15,16,1440,1441]) {
        const db={...merged,hard:[{Begin:date(-60),End:date(m)}],windows:[win]};
        const p=await reportAt(grow,db,now), q=sunday(hard.input,hard.cfg,db);
        assert.equal(!!p.reminder,m<=1440);
        if(m===15) assert.match(p.reminder,/停止排入/);
        assert.ok(p.plan.tasks.length && p.plan.tasks.every(t=>t.kind==='domain'));
        assert.equal(q.tasks[0]?.end,m>15?date(m):undefined);
    }
});
test('a changing stygian notice never changes a domain confirmation or its budget',async()=>{
    const grow=await preview({text:'香菱90天赋188'}), hard=await preview({text:'幽境困难'});
    const end=Date.parse('2027-01-02T04:00:00+08:00');
    const window={Begin:'2026-12-25T04:00:00+08:00',End:new Date(end).toISOString(),WindowKind:'stygian-disorder-outbreak'};
    const db={...merged,hard:[window],windows:[window]};
    for(const boundary of [end-900000,now]) {
        // Also cross the 24-hour notification threshold away from a server reset.
        if(boundary===now) window.End=new Date(now+86400000).toISOString();
        const before=await reportAt(grow,db,boundary-1), after=await reportAt(grow,db,boundary);
        assert.notEqual(before.reminder,after.reminder);
        assert.ok(after.plan.tasks.length);
        assert.deepEqual(before.plan,after.plan);
        const oldBoss=await reportAt(hard,db,boundary-1), newBoss=await reportAt(hard,db,boundary);
        assert.equal(oldBoss.plan.tasks.length,1);
        assert.equal(newBoss.plan.tasks.length,Number(boundary===now));
    }
});
test('ascending exactly at a threshold counts the phase once, including weapons',async()=>{
    for(const [from,count] of [[40,2],[50,4],[60,8],[70,12],[80,20]]) {
        const goal={name:'雷电将军',from,to:from+10,weapon:{name:'渔获',from,to:from+10}};
        const {report,cfg}=await preview({input:{mode:'grow',goals:[goal]}});
        const gaps=report.plan.gaps;
        assert.equal(gaps.find(x=>x.category==='boss').need,count);
        assert.equal(gaps.filter(x=>x.category==='weapon-material').length,1);
        assert.equal(JSON.parse(cfg.plannerCharacters)[0].weaponMaterialRequireCounts,from+'级');
        goal.from=goal.weapon.from=goal.to;
        assert.deepEqual((await preview({input:{mode:'grow',goals:[goal]}})).report.plan.gaps,[]);
    }
});
test('80/80 and 80/90 differ by only the final character and weapon ascensions',async()=>{
    const goal={name:'雷电将军',from:80,to:90,weapon:{name:'渔获',from:80,to:90}};
    const at=(character,weapon)=>single({...goal,ascension:character,weapon:{...goal.weapon,ascension:weapon}});
    const before=await at(5,5), after=await at(6,6);
    const legacy=await single(goal);
    assert.deepEqual(before.gaps,legacy.gaps);
    const saved={最胜紫晶:6,雷霆数珠:20,天云草实:60,名刀镡:24,'今昔剧画·金色':4,混沌真眼:18,浮游晶化核:12,摩拉:165000};
    for(const [item,n] of Object.entries(saved)) assert.equal(need(before,item)-need(after,item),n,item);
    assert.deepEqual([before,await at(6,5),await at(5,6),after].map(p=>need(p,'摩拉')),
        [1097448,977448,1052448,932448]);
    assert.deepEqual(after.gaps.filter(x=>x.category!=='character-exp').map(x=>x.name),['摩拉','精锻用魔矿']);
    assert.equal(need(after,'精锻用魔矿'),248);
    assert.deepEqual([before,after].map(p=>p.budget.total.resin),[1700,880]);
});
test('explicit stages cover all six boundaries, including public cost tables and unchanged levels',async()=>{
    const caps=[20,40,50,60,70,80,90];
    for(const [name,weapon] of [['雷电将军','渔获'],['雷电将军','寒息'],['安娜丝塔夏',null]]) {
        for(const [stage,from] of caps.slice(0,-1).entries()) {
            const goal={name,from,to:caps[stage+1],ascension:stage+1};
            if(weapon) goal.weapon={name:weapon,from,to:goal.to,ascension:stage+1};
            const p=await single(goal);
            assert.ok(p.gaps.every(x=>['mora','character-exp','weapon-exp'].includes(x.category)),name+' '+from);
            assert.equal(p.goals[0].ascension,stage+1);
            goal.to=from;
            if(weapon) goal.weapon.to=from;
            assert.deepEqual((await single(goal)).gaps,[]);
        }
    }
    assert.equal((await single({name:'香菱',from:20,to:40,ascension:0})).goals[0].ascension,0);
    for(const ascension of [-1,0,4,7,5.5,true,null,'6']) {
        const goal={name:'香菱',from:80,to:90};
        await assert.rejects(single({...goal,ascension}),/突破阶段/);
        await assert.rejects(single({...goal,weapon:{name:'渔获',from:80,to:90,ascension}}),/突破阶段/);
    }
});
test('account starts survive configuration readback and never override a different manual start',async()=>{
    const accountChars={雷电将军:{level:80,ascension:6,weapon:{name:'渔获',level:80,ascension:6}},香菱:{level:50}};
    const {input,cfg,report}=await preview({text:'雷神90武器渔获90',accountChars});
    assert.deepEqual(clone(input.goals),[{name:'雷电将军',from:80,to:90,ascension:6,weapon:{name:'渔获',from:80,to:90,ascension:6}}]);
    assert.ok(!('accountChars' in input));
    const [row]=JSON.parse(cfg.plannerCharacters);
    assert.deepEqual([row.characterAscension,row.weaponAscension],[6,6]);
    assert.deepEqual((await preview({input})).report.plan,report.plan);
    for(const key of ['characterAscension','weaponAscension'])
        assert.throws(()=>sunday(input,{...cfg,plannerCharacters:JSON.stringify([{...row,[key]:5}])}),/授权/);
    const manual=await preview({text:'雷神70→90武器渔获从1→90',accountChars});
    assert.deepEqual(clone(manual.input.goals),[{name:'雷电将军',from:70,to:90,weapon:{name:'渔获',from:1,to:90}}]);
    const separate=await preview({input:{mode:'grow',goals:[{name:'雷电将军',to:90}],
        accountChars:{雷电将军:{level:80}},ascensions:{雷电将军:6}}});
    assert.equal(need(separate.report.plan,'雷霆数珠'),0);
    const other=await preview({text:'雷神90武器西风长枪90',accountChars});
    assert.deepEqual(clone(other.input.goals[0].weapon),{name:'西风长枪',from:1,to:90});
});
test('desktop and goal parser retain partial starts across mixed separators',async()=>{
    const text='雷神90天赋1/6/6到1/9/9，香菱90武器渔获从60→90';
    const desktop=await preview({text}), parsed=await preview({op:'parseGoals',text});
    for(const {goals} of [desktop.input,parsed]) {
        assert.deepEqual(Array.from(goals[0].currentTalents),[1,6,6]);
        assert.equal(goals[1].weapon.from,60);
    }
    assert.equal((await preview({text:'雷神70级。先把雷神升到90'})).input.goals[0].from,70);
});
test('shared weapon phases, enemy chains, and pooled stock are accounted for once',async()=>{
    const text='香菱90级武器西风长枪80级；钟离90级武器西风长枪90级';
    const multi=await preview({text,owned:{史莱姆原浆:19,'狮牙斗士·蓝色':4},breakdown:true});
    const solo=await preview({text:'香菱90级武器西风长枪90级'});
    const plain=await preview({text:'钟离90级'});
    const count=(p,name)=>p.report.plan.gaps.find(x=>x.name===name)?.need||0;
    for(const row of multi.report.plan.gaps) {
        assert.equal(row.need,count(solo,row.name)+count(plain,row.name),row.name);
        const parts=multi.breakdown.flat().filter(x=>x.name===row.name);
        assert.equal(parts.reduce((s,x)=>s+x.gap,0),row.gap);
    }
    assert.equal(count(multi,'狮牙斗士·金色'),4);
    assert.ok(count(solo,'史莱姆原浆')>count(plain,'史莱姆原浆'));
    assert.equal(multi.report.plan.gaps.find(x=>x.name==='史莱姆原浆').gap,count(multi,'史莱姆原浆')-19);
    assert.ok(multi.breakdown[1].some(x=>x.name==='狮牙斗士·金色'));
});
test('shared weapon XP and mora have one payer and every beneficiary, even for unequal targets',async()=>{
    const goal=(name,from,to,ascension)=>({name,from:90,to:90,weapon:{name:'西风长枪',from,to,ascension}});
    const pair=async goals=>(await preview({input:{mode:'grow',goals},breakdown:true})).report.plan;
    const same=await pair([goal('香菱',89,90),goal('钟离',89,90)]);
    assert.deepEqual(same.gaps.map(x=>[x.name,x.need]),[['精锻用魔矿',40],['摩拉',39578]]);
    for(const x of same.gaps) assert.deepEqual(x.allocations,[{priority:0,roles:[0,1],need:x.need,owned:0,gap:x.need}]);
    const low=goal('钟离',20,80), high=goal('香菱',20,90);
    const lower=await single(low), higher=await single(high);
    for(const goals of [[high,low],[low,high]]) {
        const plan=await pair(goals);
        for(const name of ['精锻用魔矿','摩拉']) {
            const item=plan.gaps.find(x=>x.name===name);
            assert.equal(item.need,need(higher,name));
            const attributed=i=>item.allocations.filter(a=>a.roles.includes(i)).reduce((sum,a)=>sum+a.need,0);
            assert.equal(attributed(goals.indexOf(low)),need(lower,name));
            assert.equal(attributed(goals.indexOf(high)),need(higher,name));
        }
    }
    const known=goal('钟离',80,90,6), unknown=goal('香菱',80,90);
    for(const goals of [[known,unknown],[unknown,known]]) {
        const plan=await pair(goals);
        assert.deepEqual(plan.gaps.map(x=>x.name),['精锻用魔矿','摩拉']);
        assert.deepEqual(plan.goals.map(g=>g.weapon.ascension),[6,6]);
    }
    await assert.rejects(pair([known,goal('香菱',80,90,5)]),/突破阶段不一致/);
});
test('stable role order, family ranking, reallocation and manual alternatives',async()=>{
    const a=await preview({text:'香菱90级天赋188武器西风长枪90级；胡桃90级天赋188；行秋90级天赋199'});
    const p=sunday(a.input,a.cfg);
    assert.deepEqual(p.tasks.map(t=>t.group),['勤劳','狮牙斗士','黄金']);
    assert.deepEqual(p.tasks.map(t=>t.priority),[1,2,3]);
    assert.ok(p.tasks[0].reasons.includes('服务 2 名角色'));
    assert.equal(p.gaps.find(x=>x.name==='勤劳·紫色').need,40);
    const owned=Object.fromEntries(p.gaps.filter(x=>x.group==='勤劳').map(x=>[x.name,x.need/2]));
    const b=await preview({input:{...a.input,owned}});
    const q=sunday(b.input,b.cfg);
    assert.deepEqual(q.tasks.map(t=>t.group),['狮牙斗士','黄金','勤劳']);
    assert.deepEqual(q.tasks[2].roles,[1]);
    assert.equal(q.tasks[2].gapRatio,0.5);
    const c=await preview({input:{...a.input,goals:[...a.input.goals].reverse()}});
    assert.deepEqual(JSON.parse(c.cfg.plannerCharacters).map(x=>x.characterName),['行秋','胡桃','香菱']);
    assert.equal(sunday(c.input,c.cfg).tasks[0].group,'勤劳');
});
test('shared weapon family outranks solo goals, fully stocked tiers count in the denominator',async()=>{
    const {input,cfg}=await preview({text:'雷神90级天赋199；香菱90级武器西风长枪90级；行秋90级武器祭礼剑90级'});
    const p=sunday(input,cfg,merged);
    assert.equal(p.tasks[0].group,'狮牙斗士');
    assert.ok(p.tasks[0].reasons.includes('2 把武器共用'));
    const owned=Object.fromEntries(p.gaps.filter(x=>x.group==='狮牙斗士').map(x=>[x.name,x.need]));
    owned['狮牙斗士·金色']--;
    const q=sunday({...input,owned},cfg,merged);
    assert.equal(q.tasks[0].group,'天光');
    assert.deepEqual(q.tasks[1].roles,[2]);
    assert.ok(q.tasks[1].gapRatio>0 && q.tasks[1].gapRatio<0.2);
});
test('recovery days are calculated once on total costs, including a partial day and overstock',async()=>{
    const {input,cfg}=await preview({text:'雷神90→90天赋199'});
    const p=sunday(input,cfg,merged);
    assert.equal(p.budget.dailyResin,180);
    assert.equal(p.budget.naturalCap,200);
    const owned=Object.fromEntries(p.gaps.map(x=>[x.name,x.need+500]));
    for(const cost of [0,20,160,180,200,220]) {
        owned['摩拉']=p.gaps.find(x=>x.name==='摩拉').need-cost/20*60000;
        const q=sunday({...input,owned},cfg,merged);
        assert.deepEqual(q.budget.total,{resin:cost,days:Math.round(cost*100/180)/100});
        assert.equal(q.budget.round,null);
    }
});
test('budget uses grouped yields and only outstanding quantities',async()=>{
    const a=await preview({text:sample});
    const p=sunday(a.input,a.cfg,merged);
    assert.deepEqual(p.budget.round,{resin:40,days:0.22});
    assert.equal(p.budget.items.find(x=>x.category==='talent-book').runs,26);
    assert.equal(p.budget.items.find(x=>x.category==='weapon-material').runs,18);
    assert.equal(p.budget.items.find(x=>x.category==='boss').runs,15);
    // Character books + ascension, two 6→9 talents, four-star ascension and actual XP.
    const mora=1007000+220000+2*830000+150000+604265;
    assert.equal(p.gaps.find(x=>x.category==='mora').need,mora);
    assert.equal(p.budget.items.find(x=>x.category==='mora').runs,Math.ceil(mora/60000));
    assert.equal(p.budget.items.find(x=>x.category==='character-exp').runs,Math.ceil((251*20000+3*5000)/122500));
    assert.ok(p.budget.excluded.includes('熔毁之刻'));
    const paid=Object.fromEntries(p.gaps.map(x=>[x.name,x.need]));
    const b=await preview({text:sample,owned:paid});
    assert.deepEqual(b.report.plan.budget.total,{resin:0,days:0});
    assert.equal(b.report.plan.budget.round,null);
    const c=await preview({text:sample,condensed:true});
    const q=sunday(c.input,c.cfg,merged);
    assert.deepEqual(q.budget.round,{resin:60,days:0.33});
    for(const [plan,cost,books,weapon] of [[p,40,26,18],[q,60,18,12]]) {
        for(const [group,runs] of [['天光',books],['今昔剧画',weapon]]) {
            const task=plan.tasks.find(t=>t.group===group);
            assert.equal(task.estimatedRuns,runs);
            assert.equal(task.estimatedResin,runs*cost);
            assert.ok(task.reasons.includes('缺口约 '+runs+' 轮'));
            assert.equal(plan.budget.items.find(i=>i.group===group).cost,cost);
        }
    }
    // The last condensed claim rounds the talent family up to 1080 instead of 1040.
    assert.equal(q.budget.total.resin,p.budget.total.resin+40);
});
test('experience inventory is shared, but each character consumes whole books',async()=>{
    const text='香菱从89级到90级';
    const books=p=>p.gaps.filter(x=>x.category==='character-exp');
    const required=547200, yieldXP=122500;
    const xp={大英雄的经验:20000,冒险家的经验:5000,流浪者的经验:1000};
    for(const owned of [{大英雄的经验:28},{冒险家的经验:110},{流浪者的经验:548},{大英雄的经验:27,冒险家的经验:1,流浪者的经验:3}]) {
        const {report:{plan}}=await preview({text,owned:{摩拉:200000,...owned}});
        assert.ok(books(plan).every(x=>x.gap===0));
        assert.equal(plan.budget.total.resin,0);
    }
    const multi=await preview({text:text+'；行秋从89级到90级',inventory:{大英雄的经验:28},breakdown:true});
    const plan=multi.report.plan, missing=required;
    assert.equal(plan.budget.items.find(x=>x.category==='character-exp').runs,Math.ceil(missing/yieldXP));
    assert.equal(books(plan).reduce((sum,x)=>sum+x.gap*xp[x.name],0),Math.ceil(missing/1000)*1000);
    assert.ok(multi.breakdown[0].filter(x=>x.category==='character-exp').every(x=>!x.gap));
    for(const row of books(plan))
        assert.equal(row.gap,row.allocations.reduce((sum,a)=>sum+a.gap,0));
    const saved=await preview({text:'雷神从70级到90级',inventory:{流浪者的经验:5035}});
    assert.ok(books(saved.report.plan).every(x=>!x.gap));
});
test('55 large books cannot finish two 89→90 characters, even with 220000 mora',async()=>{
    const text='香菱89→90；行秋89→90';
    const {report:{plan},breakdown}=await preview({text,owned:{大英雄的经验:55,摩拉:220000},breakdown:true});
    assert.deepEqual(plan.goals.map(g=>g.experience),[
        {requiredXp:547200,appliedXp:547200,wastedXp:12800,missingXp:0},
        {requiredXp:547200,appliedXp:540000,wastedXp:0,missingXp:7200}
    ]);
    assert.deepEqual(Array.from(breakdown,rows=>rows.find(x=>x.name==='大英雄的经验').owned),[28,27]);
    assert.deepEqual(breakdown[1].filter(x=>x.gap).map(x=>[x.name,x.gap]),
        [['冒险家的经验',1],['流浪者的经验',3],['摩拉',1600]]);
    assert.equal(plan.budget.total.resin,40);
    const enough=await preview({text,owned:{大英雄的经验:56,摩拉:224000}});
    assert.equal(enough.report.plan.budget.total.resin,0);
    const empty=(await preview({text})).report.plan;
    assert.equal(need(empty,'流浪者的经验'),6);
    assert.equal(need(empty,'摩拉'),219200);
});
test('spare large books never displace a less wasteful whole-book combination',async()=>{
    for(const n of [27,28,Number.MAX_SAFE_INTEGER]) {
        const owned={大英雄的经验:n,冒险家的经验:1,流浪者的经验:3,摩拉:109600};
        const {report:{plan}}=await preview({text:'香菱89→90',owned});
        assert.deepEqual(plan.gaps.map(x=>x.need),[27,1,3,109600]);
        assert.equal(plan.goals[0].experience.wastedXp,800);
        assert.equal(plan.budget.total.resin,0);
    }
});
test('whole-book allocation matches an exhaustive search over 1056 bounded inventories',()=>{
    const box={};
    vm.runInNewContext(code.slice(0,code.indexOf('async function managedRun()')),box);
    for(const from of [17,18,19]) {
        const required=merged.exp.avatar.slice(from-1,19).reduce((a,b)=>a+b,0);
        const input={mode:'grow',goals:[{name:'香菱',from,to:20}]};
        const cfg=box.Manager.convert(input,merged,box.SAFE_DEFAULTS);
        for(let l=0;l<=3;l++) for(let m=0;m<=7;m++) for(let s=0;s<=10;s++) {
            input.owned={大英雄的经验:l,冒险家的经验:m,流浪者的经验:s};
            let least=Infinity;
            for(let a=0;a<=l;a++) for(let b=0;b<=m;b++) for(let c=0;c<=s;c++) {
                const xp=a*20000+b*5000+c*1000;
                if(xp>=required) least=Math.min(least,xp);
            }
            const expected=Number.isFinite(least)?least:l*20000+m*5000+s*1000;
            const p=box.Manager.plan(input,cfg,merged,box.SAFE_DEFAULTS,now);
            const {appliedXp,wastedXp,missingXp}=p.goals[0].experience;
            assert.equal(appliedXp+wastedXp,expected);
            assert.equal(missingXp,Math.max(0,required-expected));
            assert.equal(need(p,'摩拉'),Math.max(expected,Math.ceil(required/1000)*1000)/5);
        }
    }
});
const need=(plan,name)=>plan.gaps.find(x=>x.name===name)?.need??0;
const single=async goal=>(await preview({input:{mode:'grow',goals:[goal]}})).report.plan;
test('all caps stop before ascension, crossing a cap counts it once',async()=>{
    const caps=[20,40,50,60,70,80,90];
    for(const name of ['雷电将军','安娜丝塔夏']) {
        const [gem,boss,local]=merged.chars[name].items;
        for(const [i,to] of caps.entries()) {
            const p=await single({name,from:1,to});
            assert.equal(need(p,boss),[0,0,2,6,14,26,46][i]);
            assert.equal(need(p,local),[0,3,13,33,63,108,168][i]);
            assert.equal(need(p,gem),i===6?6:0);
            assert.deepEqual((await single({name,from:to,to})).gaps,[]);
            if(i===6) continue;
            const next=caps[i+1];
            assert.equal(need(await single({name,from:to,to:next}),local),[3,10,20,30,45,60][i]);
            assert.equal(need(await single({name,from:to+1,to:next}),local),0);
        }
    }
    assert.equal((await preview({text:'雷神20级突破'})).input.goals[0].to,40);
});
test('talents 1→10, including 9→10 and a completed crown',async()=>{
    for(const name of ['香菱','达妮卡']) {
        const goal={name,from:90,to:90,talents:[10,10,10]};
        const p=await single(goal), items=merged.chars[name].items, book=items[4].split('」')[0].slice(1);
        assert.deepEqual(['绿色','蓝色','紫色'].map(t=>need(p,book+'·'+t)),[9,63,114]);
        assert.deepEqual([items[5],'智识之冕','摩拉'].map(n=>need(p,n)),[18,3,4957500]);
        const q=await single({...goal,currentTalents:[10,9,10]});
        assert.deepEqual([items[5],'智识之冕','摩拉'].map(n=>need(q,n)),[2,1,700000]);
        assert.deepEqual((await single({...goal,currentTalents:goal.talents})).gaps,[]);
    }
});
test('weapon tiers, exact ascension and XP even inside the last phase',async()=>{
    for(const [name,materials,elite,common,mora,xp] of [
        ['黑缨枪',[2,6,6,3],24,16,105000,3988200],
        ['渔获',[3,9,9,4],35,25,150000,6042650],
        ['薙草之稻光',[5,14,14,6],53,37,225000,9064450]]) {
        const weapon=merged.weapons[name], [base,a,b]=weapon.items;
        const calc=from=>single({name:'香菱',from:90,to:90,weapon:{name,from,to:90}});
        const p=await calc(1);
        assert.deepEqual(['绿色','蓝色','紫色','金色'].map(t=>need(p,base.slice(0,4)+'·'+t)),materials);
        assert.deepEqual([a,b,'摩拉','精锻用魔矿'].map(n=>need(p,n)),[elite,common,mora+Math.ceil(xp/10),Math.ceil(xp/10000)]);
        const last=await calc(89);
        assert.equal(need(last,'摩拉'),Math.ceil(patch.exp.weapon[88][weapon.star-1]/10));
        assert.deepEqual(last.gaps.map(x=>x.name),['精锻用魔矿','摩拉']);
    }
});
test('shared resources, safe stock and conflicting goals',async()=>{
    const text='香菱90级；钟离90级；瑶瑶90级';
    const p=(await preview({text,owned:{史莱姆原浆:70,绝云椒椒:210}})).report.plan;
    assert.equal(p.gaps.find(x=>x.name==='绝云椒椒').gap,126);
    assert.equal(p.gaps.find(x=>x.name==='史莱姆原浆').gap,3*48-70);
    const owned=Object.fromEntries(p.gaps.map(x=>[x.name,Number.MAX_SAFE_INTEGER]));
    const full=(await preview({text,owned})).report.plan;
    assert.ok(full.gaps.every(x=>Number.isSafeInteger(x.need)&&x.gap===0));
    assert.equal(full.budget.total.resin,0);
    for(const n of [-1,NaN,Infinity,null,0.5,Number.MAX_SAFE_INTEGER+1])
        await assert.rejects(preview({text,owned:{摩拉:n}}),/库存/);
    await assert.rejects(preview({text:'香菱90武器渔获从20→90；雷神90武器渔获从40→90'}),/当前等级不一致/);
    await assert.rejects(preview({text:'雷神80；雷电将军90'}),/重复/);
    assert.deepEqual((await preview({text:'雷神90；雷电将军90'})).report.plan,
        (await preview({text:'雷神90'})).report.plan);
    const a='香菱90→90武器西风长枪从20→80', b='钟离90→90武器西风长枪从20→90';
    const totals=async text=>Object.fromEntries((await preview({text})).report.plan.gaps.map(x=>[x.name,x.need]));
    assert.deepEqual(await totals(a+'；'+b),await totals(b));
    assert.deepEqual(await totals(b+'；'+a),await totals(b));
});
test('all public characters and weapons resolve to safe, complete Sunday plans',()=>{
    const box={log:{info(){},warn(){}}};
    vm.runInNewContext(code.slice(0,code.indexOf('async function managedRun()')),box);
    const m=box.Manager;
    const run=goal=>{
        const input={mode:'grow',goals:[goal]};
        const plan=m.plan(input,m.convert(input,merged,box.SAFE_DEFAULTS),merged,box.SAFE_DEFAULTS,now);
        assert.ok(plan.gaps.every(x=>Number.isSafeInteger(x.need)&&x.need>=0&&x.need===x.gap));
        assert.ok(plan.budget.items.every(x=>Number.isSafeInteger(x.runs)&&x.runs>0));
        assert.ok(!plan.notes.some(n=>n.includes('缺少秘境')),goal.name);
        return plan;
    };
    for(const [key,name] of Object.entries({...require('../data/good_keys.json').characters,...patch.good.characters})) {
        assert.equal(m.parse(key+'90',merged).goals[0].name,name);
        const p=run({name,from:1,to:90,talents:[10,10,10]});
        assert.equal(need(p,'智识之冕'),3,name);
        assert.equal(need(p,'摩拉'),7050100,name);
    }
    for(const [name,w] of Object.entries(merged.weapons)) {
        const user=Object.keys(merged.chars).find(n=>merged.chars[n].weapon===w.type);
        const p=run({name:user,from:90,to:90,weapon:{name,from:1,to:90}});
        if(!w.items.length) assert.ok(p.budget.unavailable.length,name);
        else {
            assert.equal(need(p,'摩拉'),[503820,754265,1131445][w.star-3],name);
            assert.equal(p.tasks.length,1,name);
        }
    }
});
test('7.3 aliases, travelers and explicit partial budgets',async()=>{
    for(const [alias,name] of [['冰神','安娜丝塔夏'],['冰之女皇','安娜丝塔夏'],['达尼卡','达妮卡'],['Nicole','尼可'],['Raiden Shogun','雷电将军']])
        assert.equal((await preview({text:alias+'90'})).input.goals[0].name,name);
    for(const name of ['旅行者','空','荧','TravelerM','TravelerF'])
        await assert.rejects(preview({text:name+'90'}),/旅行者/);
    const p=(await preview({text:'行秋90→90武器星锋剑90'})).report.plan;
    assert.deepEqual(p.budget.unavailable,['星锋剑暂无公开消耗数据']);
    assert.ok(p.notes.includes(p.budget.unavailable[0]) && p.budget.excluded.includes(p.budget.unavailable[0]));
    assert.ok(p.goals[0].weapon.unavailable);
    assert.deepEqual(p.tasks,[]);
    assert.equal(need((await preview({text:'行秋90武器星锋剑90'})).report.plan,'霓裳花'),168);
});
async function fixture({condensed=false,hard=false,behavior='',before=100,stock=2,charge=hard?20:40,group='天光',
        text=hard?'幽境困难':sample}={}) {
    const db=clone(catalog);
    const window={Begin:'2026-12-26T00:00:00+08:00',End:'2026-12-28T00:00:00+08:00',WindowKind:'stygian-disorder-outbreak'};
    if(behavior==='reminder') window.End=new Date(now+900001).toISOString();
    db.windows=[window]; db.hard=[window];
    const {input,cfg}=await preview({text,condensed});
    const task=hard?{kind:'stygian',boss:1,end:window.End}:sunday(input,cfg).tasks.find(x=>x.group===group);
    const began=behavior==='rollover'?Date.parse('2026-12-28T03:59:59+08:00'):now;
    const files={'request.json':{id:'a'.repeat(32),approved:true,approvedResin:condensed?'condensed':'original',expires:began+60000,action:'single',task,input},
        'catalog.json':db,'effective.json':cfg};
    let calls=[],scans=0;
    class Param {
        constructor(){this.FragileResinUseCount=5;this.AutoArtifactSalvage=true;}
        SetResinPriorityList(...v){this.priority=v;}
        SetCombatStrategyPath(name){this.strategy=name; return 'auto';}
    }
    async function dispatch(p) {
        calls.push(clone(p));
        if(behavior==='throw') throw Error('fake failure');
        if(behavior.startsWith('stuck')) throw Error('路线卡住');
        if(behavior==='uncertain') throw Error('路线卡住且树脂差额不符');
        if(behavior==='false') return false;
    }
    const fake={Date:class extends Date {static now(){return began+(scans && ['rollover','reminder'].includes(behavior)?1000:0);}},log:{info(){},warn(){}},
        file:{readTextSync:p=>JSON.stringify(files[p]),writeTextSync:(p,v)=>files[p]=JSON.parse(v)},
        AutoDomainParam:Param,AutoStygianOnslaughtParam:Param,
        dispatcher:{runAutoDomainTask:dispatch,runAutoStygianOnslaughtTask:dispatch},
        pathingScript:{runFile:dispatch},
        snapshot:async()=>{
            const spent=scans++>0&&behavior!=='noop'&&behavior!=='stuck';
            if(behavior==='badBefore' || (spent&&['badAfter','stuckOCR'].includes(behavior))) throw Error('private OCR error');
            return {original:before-(spent&&!condensed?charge:0)+(spent&&behavior==='regen'?1:0),condensed:stock-(spent&&condensed?1:0),
                    fragile:spent&&behavior==='unexpected'?0:1,transient:0};
        }};
    const run=()=>vm.runInNewContext(code.replace('async function managedRun()',
        'readResin=snapshot;\nasync function managedRun()'),{...fake});
    return {files,calls,run,scans:()=>scans};
}
for(const hard of [false,true]) for(const condensed of [false,true])
    test('one verified claim '+JSON.stringify({hard,condensed}),async()=>{
        const f=await fixture({condensed,hard,before:condensed?0:hard?20:40,stock:1});
        const r=await f.run();
        assert.equal(r.status,'verified-spend');
        assert.equal(f.calls.length,1);
        const p=f.calls[0];
        assert.equal(p.SpecifyResinUse,true);
        assert.equal(p.OriginalResinUseCount,hard&&!condensed?1:0);
        assert.equal(p.OriginalResin20UseCount,hard?undefined:0);
        assert.equal(p.OriginalResin40UseCount,hard?undefined:condensed?0:1);
        assert.deepEqual(clone(r.delta),{original:condensed?0:hard?20:40,condensed:condensed?1:0,fragile:0,transient:0});
        assert.equal(p.CondensedResinUseCount,condensed?1:0);
        assert.equal(p.AutoArtifactSalvage,false);
        assert.equal(p.FragileResinUseCount+p.TransientResinUseCount,0);
        assert.deepEqual(p.priority,[condensed?'浓缩树脂':'原粹树脂']);
        await assert.rejects(f.run());
        assert.equal(f.calls.length,1);
    });
test('only a strategy basename is passed to the native combat APIs',async()=>{
    for (const hard of [false,true]) {
        const f=await fixture({hard});
        f.files['request.json'].strategy='Compass-行秋';
        await f.run();
        assert.equal(f.calls[0].strategy,'Compass-行秋');
        const unsafe=await fixture({hard});
        unsafe.files['request.json'].strategy='../outside';
        await assert.rejects(unsafe.run());
        assert.equal(unsafe.calls.length,0);
    }
});
test('a domain closing during the balance scan cannot dispatch',async()=>{
    const f=await fixture({behavior:'rollover'});
    await assert.rejects(f.run());
    assert.equal(f.files['report.json'].code,'APPROVAL_INVALID');
    assert.equal(f.scans(),1);
    assert.equal(f.calls.length,0);
});
test('04:00 invalidates a confirmation even if the same domain is open on both days',async()=>{
    const f=await fixture({behavior:'rollover',text:'芭芭拉90天赋188',group:'自由'});
    const req=f.files['request.json'], cfg=f.files['effective.json'];
    assert.deepEqual(sunday(req.input,cfg,merged,Date.parse('2026-12-28T04:00:00+08:00')).tasks[0],req.task);
    await assert.rejects(f.run());
    assert.equal(f.files['report.json'].code,'APPROVAL_INVALID');
    assert.equal(f.scans(),1);
    assert.equal(f.calls.length,0);
});
test('crossing the warning cutoff during OCR blocks only the boss claim',async()=>{
    const domain=await fixture({behavior:'reminder'});
    assert.equal((await domain.run()).status,'verified-spend');
    assert.equal(domain.calls.length,1);
    const boss=await fixture({behavior:'reminder',hard:true});
    await assert.rejects(boss.run());
    assert.equal(boss.files['report.json'].code,'APPROVAL_INVALID');
    assert.equal(boss.scans(),1);
    assert.equal(boss.calls.length,0);
});
test('manual selection may run the second open domain without expanding consent',async()=>{
    const f=await fixture({group:'今昔剧画'});
    assert.equal(f.files['request.json'].task.priority,2);
    const report=await f.run();
    assert.equal(report.task.group,'今昔剧画');
    assert.equal(f.calls.length,1);
    assert.equal(f.calls[0].DomainName,'砂流之庭');
    assert.equal(f.calls[0].OriginalResin20UseCount,0);
    assert.equal(f.calls[0].OriginalResin40UseCount,1);
    assert.equal(f.calls[0].CondensedResinUseCount,0);
    await assert.rejects(f.run());
    assert.equal(f.calls.length,1);
});
for(const behavior of ['throw','false','noop','unexpected'])
    test('no false success '+behavior,async()=>{
        const f=await fixture({behavior});
        await assert.rejects(f.run());
        assert.equal(f.files['report.json'].status,'failed');
        assert.equal(f.calls.length,1);
    });
test('typed failure evidence stays private and regeneration never counts as success',async()=>{
    for(const [behavior,code] of Object.entries({badBefore:'OCR_BEFORE',badAfter:'OCR_AFTER',regen:'RESIN_REGEN_POSSIBLE',
        unexpected:'SPEND_MISMATCH',noop:'SPEND_MISMATCH',throw:'DISPATCH_FAILED'})) {
        const f=await fixture({behavior});
        await assert.rejects(f.run());
        const report=f.files['report.json'];
        assert.equal(report.code,code);
        assert.equal(report.status,'failed');
        assert.ok(!JSON.stringify(report).includes('private'));
        assert.equal(f.calls.length,behavior==='badBefore'?0:1);
    }
});
test('insufficient resin never dispatches',async()=>{
    for(const opts of [{before:39},{hard:true,before:19},{condensed:true,stock:0}]) {
        const f=await fixture(opts);
        await assert.rejects(f.run());
        assert.equal(f.files['report.json'].code,'RESIN_LOW');
        assert.equal(f.calls.length,0);
    }
});
test('remaining budget is checked before each one-claim dispatch, including manual condensed',async()=>{
    for(const n of [1,2,3,4,5]) {
        for(const before of [n*40-1,n*40]) {
            const f=await fixture({before});
            f.files['request.json'].remainingRounds=n;
            if(before<n*40) {
                await assert.rejects(f.run());
                assert.equal(f.files['report.json'].code,'RESIN_LOW');
                assert.equal(f.calls.length,0);
            } else {
                assert.equal((await f.run()).delta.original,40);
                assert.equal(f.calls.length,1);
            }
        }
    }
    for(const [opts,n] of [[{},0],[{},6],[{},true],[{condensed:true},2],[{hard:true},2]]) {
        const f=await fixture(opts);
        f.files['request.json'].remainingRounds=n;
        await assert.rejects(f.run());
        assert.equal(f.calls.length,0);
    }
});
test('a five-round approval reserves 200 without treating that as the OCR ceiling',async()=>{
    for(const [before,code] of [[199,'RESIN_LOW'],[200,null],[201,null],[2000,null],[2001,'OCR_BEFORE']]) {
        const f=await fixture({before});
        f.files['request.json'].remainingRounds=5;
        if(code) {
            await assert.rejects(f.run());
            assert.equal(f.files['report.json'].code,code);
            assert.equal(f.calls.length,0);
        } else {
            assert.equal((await f.run()).delta.original,40);
            assert.equal(f.calls.length,1);
        }
    }
});
test('rejects the other activity’s original resin charge',async()=>{
    for(const opts of [{charge:20},{hard:true,charge:40}]) {
        const f=await fixture(opts);
        await assert.rejects(f.run());
        assert.equal(f.files['report.json'].code,'SPEND_MISMATCH');
        assert.equal(f.calls.length,1);
    }
});
test('stale or changed approvals and effective settings fail before OCR',async()=>{
    for(const change of [r=>r.approved=false,r=>r.expires=now,r=>r.task.kind='artifact',
        r=>r.task.runs=2,r=>r.input.condensed=true,(_,c)=>c.plannerStygianResinMode='exhaust',
        (_,c)=>c.plannerArtifactAutoUpgrade=true,(_,c)=>c.plannerCharacters='[]']){
        const f=await fixture();
        change(f.files['request.json'],f.files['effective.json']);
        await assert.rejects(f.run());
        assert.equal(f.calls.length+f.scans(),0);
    }
});
test('no arbitrary script accepted over IPC',()=>{
    assert.throws(()=>ipc('S-1-5-1','other'));
    assert.throws(()=>ipc('invalid'));
    assert.throws(()=>ipc('S-1-5-1',['GIManager_'+'b'.repeat(32)]));
    assert.throws(()=>ipc(['S-1-5-1']));
});

test('Windows IPC v2 fragmented replies and scoped project.run',async t=>{
    const net=require('node:net');
    const sid='S-1-5-999999-'+process.pid;
    const seen=[];
    let mismatch=false;
    const server=net.createServer(socket=>{
        let buffer=Buffer.alloc(0);
        socket.on('data',b=>{
            buffer=Buffer.concat([buffer,b]);
            if(buffer.length<5 || buffer.length<5+buffer.readUInt32LE()) return;
            assert.equal(buffer[4],1);
            const msg=JSON.parse(buffer.subarray(5));
            seen.push(msg.operation);
            assert.equal(msg.version,2);
            if(msg.operation==='project.run') assert.deepEqual(msg.data,{script:'GIManager_'+'b'.repeat(32)});
            if(msg.operation==='frame') assert.deepEqual(msg.data,{grid:false,maxWidth:1280,frames:1,seconds:0});
            const data=msg.operation==='frame'?{image:'YWJj',mimeType:'image/png',state:{blank:false},private:'hidden'}:
                msg.operation==='status'?{gameAttached:true,processId:4}:{kind:'javascript',id:6,running:true};
            const payload=Buffer.from(JSON.stringify({version:2,requestId:mismatch?'stale':msg.requestId,operation:'response',success:true,data}));
            const head=Buffer.alloc(5);
            head[4]=1;head.writeUInt32LE(payload.length);
            socket.write(head.subarray(0,3));
            setImmediate(()=>socket.end(Buffer.concat([head.subarray(3),payload])));
        });
    });
    await new Promise((ok,no)=>server.once('error',no).listen('\\\\.\\pipe\\BetterGI.v2.user-'+sid+'.control',ok));
    t.after(()=>server.close());
    assert.equal((await ipc(sid)).processId,4);
    assert.equal((await ipc(sid,'GIManager_'+'b'.repeat(32))).job.id,6);
    assert.deepEqual(await ipc(sid,undefined,true),{image:'YWJj',mimeType:'image/png'});
    assert.throws(()=>ipc(sid,'GIManager_'+'b'.repeat(32),true));
    mismatch=true;
    await assert.rejects(ipc(sid),{code:'REQUEST_MISMATCH'});
    assert.deepEqual(seen,['status','project.run','frame','status']);
});


test('theater counts six unique trials, eligibility, tiers, shortages and stock-adjusted cost',async()=>{
    const names=ids=>Object.keys(catalog.chars).filter(n=>ids.includes(catalog.chars[n].id));
    const row=catalog.theater.at(-1);
    const period={opening:names(row.InitialAvatars),special:names(row.SpecialAvatars),elements:['水元素','冰元素','雷元素']};
    const ready='雷电将军 芙宁娜 行秋 神里绫华 甘雨 八重神子 菲谢尔 那维莱特 刻晴 神里绫人 申鹤 莫娜 久岐忍'.split(' ');
    const trials=Object.fromEntries(period.opening.map((name,i)=>[name,i%2?1:90]));
    const calc=(n,target=0,inventory={})=>preview({op:'theaterBudget',period,target,inventory,
        roster:{...trials,...Object.fromEntries(ready.slice(0,n).map(n=>[n,70])),芭芭拉:68,北斗:60,枫原万叶:50,香菱:90}});
    for(const [n,t] of [[0,12],[4,16],[8,16],[12,22],[13,22]]) {
        const r=await calc(n);
        const easy=t<=14;
        assert.equal(r.count,6+n+(easy?2:0));
        assert.equal(r.target,t);
        assert.equal(r.gap,t-r.count);
        assert.equal(r.shortage,Math.max(0,r.gap-(easy?1:3)));
        assert.deepEqual(Array.from(r.candidates,x=>x.name),easy?['枫原万叶']:['芭芭拉','北斗','枫原万叶']);
    }
    for(const t of [10,14,18,22]) assert.equal((await calc(13,t)).gap,Math.max(0,t-19));
    const one=(await preview({text:'北斗从60级到70级'})).report.plan;
    assert.equal(one.gaps.find(x=>x.category==='boss').need,8);
    assert.equal((await calc(13)).candidates[1].resin,one.budget.total.resin);
    const stock=Object.fromEntries(one.gaps.map(x=>[x.name,x.need]));
    const result=await calc(13,22,stock);
    assert.equal(result.candidates.find(x=>x.name==='北斗').resin,0);
    assert.equal(result.candidates.find(x=>x.name==='北斗').missing.length,0);
    await assert.rejects(calc(0,15));
});
test('theater uses the selected minimum level, counting each eligible name only once',async()=>{
    const period={opening:['夜兰','夜兰','无此人'],special:['夜兰','枫原万叶','枫原万叶','行秋','可莉'],elements:['水元素']};
    const roster={夜兰:1,行秋:70,芭芭拉:60,枫原万叶:69,香菱:90};
    for(const [target,minimum,level] of [[8,8,60],[10,8,60],[12,12,60],[14,12,60],[16,16,70],[18,16,70],[22,22,70]]) {
        const result=await preview({op:'theaterBudget',period,target,inventory:{},roster});
        assert.equal(result.level,level);
        assert.equal(result.minimum,minimum);
        assert.equal(result.count,level===60?4:2);
        assert.equal(result.shortage,target-4);
        assert.deepEqual(Array.from(result.candidates,x=>x.name),level===60?[]:['枫原万叶','芭芭拉']);
    }
});
test('theater candidate estimates use only an account stage matching the roster level',async()=>{
    const req={op:'theaterBudget',period:{opening:[],special:[],elements:['雷元素']},target:22,
        inventory:{},roster:{北斗:60}};
    const candidate=async accountChars=>(await preview({...req,accountChars})).candidates[0];
    const initial=await candidate(), after=await candidate({北斗:{level:60,ascension:4}});
    assert.equal(after.resin,(await single({name:'北斗',from:60,to:70,ascension:4})).budget.total.resin);
    assert.ok(after.resin<initial.resin);
    assert.equal((await candidate({北斗:{level:80,ascension:6}})).resin,initial.resin);
});
test('theater compares resin, then level, then unmet shared resources and skips planned picks',async()=>{
    const period={opening:[],special:[],elements:['水元素','雷元素','冰元素']};
    const roster={芭芭拉:65,八重神子:65,凯亚:66,北斗:60};
    const calc=goals=>preview({op:'theaterBudget',period,target:22,inventory:{},roster,goals});
    const plain=await calc([]);
    assert.deepEqual(Array.from(plain.candidates,x=>x.name),['凯亚','芭芭拉','八重神子','北斗']);
    const goals=[{name:'雷电将军',from:80,to:90,talents:[1,8,8]},{name:'凯亚',from:66,to:70},{name:'北斗',from:60,to:60}];
    const r=await calc(goals);
    assert.equal(r.covered,1);
    assert.deepEqual(Array.from(r.picks),['八重神子','芭芭拉']);
    assert.match(r.candidates[1].reason,/雷电将军.*共刷/);
    const materials=await calc([{name:'雷泽',from:60,to:70}]);
    assert.match(materials.candidates.at(-1).reason,/与雷泽共用/);
});
test('stygian UTC boundaries follow Beijing 04:00, including normal season and the final minute',async()=>{
    const {input,cfg}=await preview({text:'幽境困难'});
    const reset=Date.parse('2026-12-28T04:00:00+08:00');
    const win={Begin:'2026-12-25T20:00:00Z',End:'2026-12-27T20:00:00Z',WindowKind:'stygian-disorder-outbreak'};
    const db={...merged,hard:[{...win,End:'2027-01-30T04:00:00+08:00'}],windows:[win]};
    for(const [ms,urgent,canRun] of [[86400001,false,true],[86400000,true,true],[900001,true,true],
            [900000,true,false],[1,true,false],[0,false,false],[-1,false,false]]) {
        const {plan,reminder}=await reportAt({input,cfg},db,reset-ms);
        assert.equal(!!reminder,urgent);
        assert.equal(plan.tasks.length,Number(canRun));
        if(ms>0) assert.match(plan.notes.join(' '),/2026-12-28 04:00/);
        else assert.match(plan.notes.join(' '),/爆发期 · 已过期/);
    }
    assert.equal(sunday(input,cfg,db,Date.parse(win.Begin)-1).tasks.length,0);
    assert.equal(sunday(input,cfg,db,Date.parse(win.Begin)).tasks.length,1);
});
test('only a zero-cost route with an unambiguous failure can signal PATH_STUCK',async()=>{
    for (const [behavior,expected] of Object.entries({stuck:'PATH_STUCK',uncertain:'SPEND_MISMATCH',
            stuckSpent:'SPEND_MISMATCH',stuckOCR:'OCR_AFTER'})) {
        const f=await fixture({behavior});
        const req=f.files['request.json'];
        req.approvedResin='none';
        req.task={kind:'collection',material:'天云草实',category:'specialty'};
        await assert.rejects(f.run());
        assert.equal(f.files['report.json'].code,expected);
        if(behavior==='stuck') assert.deepEqual(f.files['report.json'].delta,
            {original:0,condensed:0,fragile:0,transient:0});
        assert.deepEqual(f.calls,['collection.json']);
    }
});
test('only a real gap may dispatch the fixed collection file and all four deltas must be zero',async()=>{
    for(const behavior of ['noop','unexpected','other']) {
        const f=await fixture({behavior});
        const req=f.files['request.json'];
        req.approvedResin='none';
        req.task={kind:'collection',material:behavior==='other'?'无关材料':'天云草实',category:'specialty'};
        if(behavior==='noop') {
            const result=await f.run();
            assert.equal(result.resin,'none');
            assert.deepEqual(clone(result.delta),{original:0,condensed:0,fragile:0,transient:0});
            await assert.rejects(f.run());
        } else await assert.rejects(f.run());
        assert.deepEqual(f.calls,behavior==='other'?[]:['collection.json']);
    }
});

test('native inventory and map OCR require explicit amounts and two matching frames',async()=>{
    const read=code.slice(0,code.indexOf('async function managedRun()'))+'\nreadResin()';
    const scan=async (frames,transient=0)=>{
        const names=[],events=[];
        const context={
            CountInventoryItemParam:class {constructor(){this.ItemNames={Add:n=>names.push(n)};}},
            dispatcher:{runCountInventoryItemTask:async()=>({浓缩树脂:1,脆弱树脂:4,须臾树脂:transient})},
            genshin:{returnMainUi:async()=>events.push('home')},
            keyPress:k=>events.push(k),sleep:async()=>{},RecognitionObject:{ocr:()=>({})},
            captureGameRegion:()=>({findMulti:()=>({count:1,0:{text:frames.shift()}}),dispose:()=>events.push('dispose')})
        };
        try {return clone(await vm.runInNewContext(read,context));}
        finally {
            assert.deepEqual(names,['浓缩树脂','脆弱树脂','须臾树脂']);
            if(events.length) assert.equal(events.at(-1),'home');
        }
    };
    assert.deepEqual(await scan(['160/200','160 / 200']),{original:160,condensed:1,fragile:4,transient:0});
    await assert.rejects(scan(['160/200','161/200']));
    await assert.rejects(scan(['160/200','160/200'],null));
    await assert.rejects(scan(['160','160']));
});
