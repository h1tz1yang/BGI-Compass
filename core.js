// Shared by the offline planner and the isolated BetterGI entry point.
var Manager = (function () {
    function check(ok, reason) { if (!ok) throw new Error(reason); }
    function keys(obj, allowed) {
        check(obj && typeof obj === 'object' && !Array.isArray(obj) &&
            Object.keys(obj).every(k => allowed.includes(k)), '含未知字段，已拒绝');
    }
    function same(a,b) { return JSON.stringify(a) === JSON.stringify(b); }
    function number(n,max) { return Number.isInteger(n) && n > 0 && n <= max; }
    function talents(v) {
        check(Array.isArray(v) && v.length === 3 && v.every(n => number(n,10)), '天赋需填三项 1–10');
        return v.join('-');
    }
    function level(n,from) {
        check([20,40,50,60,70,80,90].includes(n) && number(from,n), '目标支持 20、40、50、60、70、80、90 级，当前等级不能超过目标');
        return (n-10)+'级';
    }
    function parse(text,db,keepUnknown=false) {
        check(typeof text === 'string' && text.length <= 2048 && (text.length <= 500 || text.split(/[;；、]/).length>12),'请输入简短需求');
        const s=text.replace(/\s+/g,'').replace(/[。！!？?]$/,'');
        if (/^(?:今天)?(?:能|可以|帮我)?(?:刷|打)?幽境(?:危战)?(?:困难)?(?:刷取|一轮|一次|吗)?$/.test(s))
            return {mode:'stygian',goals:[]};
        if (/^(?:我想|我要|帮我)?(?:打|看|查看|打开|参加)?(?:最新的?|本期|这期)?(?:幻想真境)?剧诗(?:还?[缺差]几[个人]|缺口|推荐)?$/.test(s)
            || /^(?:我想|我要)?打卓越(?:22人)?$/.test(s))
            return {mode:'theater',goals:[]};
        const theater=/^(?:本期|这期)?(?:幻想真境)?剧诗/.test(s);
        const rest=s.replace(/^(?:本期|这期)?(?:幻想真境)?剧诗(?:备战|规划)?[：:,，]?/,'');
        if (theater && !rest) return {mode:'theater',goals:[]};
        const triple='((?:10|[1-9])[-/，,](?:10|[1-9])[-/，,](?:10|[1-9])|[1-9]{3})';
        const change='(?:拉到|升到|练到|升至|拉至|养到|补到|到|拉|升|练|养|→|至)';
        const spec=new RegExp('^(?:从?(\\d{1,2})级?)?'+change+'?(\\d{2})级?'+
            '(?:[，,]?天赋(?:从)?(?:'+triple+change+')?'+change+'?'+triple+')?'+
            '(?:[，,]?(?:武器|配上|带上)(.+?)(?:从?(\\d{1,2})级?'+change+'|'+change+')?(\\d{2})级?)?$');
        const talentRow=t=>(t.length===3?t.split(''):t.split(/[-/，,]/)).map(Number);
        const parts=rest.replace(/(\d级?)(?:和|跟|以及|还有|然后|再把)(?=[^\d])/g,'$1；')
            .replace(/(20|40|50|60|70|80)级?突破/g,(_,n)=>(n==='20'?40:Number(n)+10)+'级')
            .replace(/(天赋(?:10|[1-9]))[,，]((?:10|[1-9]))[,，]((?:10|[1-9]))/g,'$1/$2/$3')
            .split(/[;；、。]|[，,](?!(?:天赋|武器|配上|带上))/);
        const goals=[], pending=[];
        // A separate opening sentence may state current levels before the targets.
        const intro=keepUnknown && rest.match(/^([^。]+级)。(?:先|再|把|帮我)/);
        const starts=new Map();
        while (parts.length) {
            let part=parts.shift();
            part=part.replace(/^(?:请|帮我|我想|想要|想)?(?:先|再|然后|顺便)?(?:把|给|练一下|练)?/,'');
            // Match the name before verbs so the final 拉 in 芭芭拉 stays in the name.
            const chars=Object.keys(db.chars);
            check(!/^(?:旅行者|主角|空|荧|Traveler[MF]?)(?=从|拉|升|练|养|到|→|至|\d|$)/i.test(part),
                '旅行者的天赋消耗随元素变化，暂不支持规划');
            const aliases=n=>db.chars[n].aliases.map(a=>a.replace(/\s+/g,'').toLowerCase());
            const normalized=part.toLowerCase();
            const name=chars.flatMap(n=>[n,...aliases(n)])
                .filter(n=>normalized.startsWith(n)).sort((a,b)=>b.length-a.length)[0];
            check(name,'角色名不明确，请填写游戏内全名');
            const names=chars.includes(name)?[name]:chars.filter(n=>aliases(n).includes(name));
            check(names.length===1,'角色名不明确，请填写游戏内全名');
            pending.push(names[0]);
            if (part.length===name.length) continue;
            const tail=part.slice(name.length);
            if (/^(?:和|跟|以及|还有)/.test(tail)) {
                parts.unshift(tail.replace(/^(?:和|跟|以及|还有)/,''));
                continue;
            }
            const m=tail.replace(/^(?:一起|全都|都)/,'').match(spec);
            check(m,'示例：雷神从70级升到90级，天赋1/9/9；香菱80级');
            const [,from,to,before,target,weapon,weaponFrom,weaponTo]=m;
            check(pending.length===1||(!weapon&&!from&&!before),'请分别填写每个角色的当前等级、天赋和武器');
            for (const member of pending.splice(0)) {
                const g={name:member,to:Number(to)};
                if(from||(!theater&&!keepUnknown)) g.from=Number(from||1);
                if(before) g.currentTalents=talentRow(before);
                if(target) g.talents=talentRow(target);
                if(weapon) g.weapon={name:weapon.replace(/[「」]/g,''),from:Number(weaponFrom||1),to:Number(weaponTo)};
                goals.push(g);
            }
        }
        check(!pending.length,'请补充目标等级');
        if (intro) {
            const count=intro[1].split(/[，,、；;]/).length;
            const facts=goals.slice(0,count);
            if(facts.every(g=>Object.keys(g).length===2 && goals.slice(count).some(t=>t.name===g.name && !t.from))) {
                for (const g of facts) starts.set(g.name,g.to);
                check(starts.size===count,'当前等级重复，请核对角色。');
                goals.splice(0,count);
                for(const g of goals) if(starts.has(g.name)) g.from=starts.get(g.name);
            }
        }
        return {mode:theater?'theater':'grow',goals};
    }
    function bookDays(db) {
        const days={};
        for(const [name,ch] of Object.entries(db.chars)) {
            const group=ch.items[4]?.match(/「(.+?)」/)?.[1];
            const pos=Constants.bookToPosition[group==='诤言'?'净言':group];
            const row=pos?pos.row+1:db.domains?.[group]?.row;
            if(row) days[name]=row;
        }
        return days;
    }
    function convert(input,db,defaults) {
        keys(input,['mode','goals','condensed','owned','roster']);
        check(['grow','theater','stygian'].includes(input.mode) && Array.isArray(input.goals)
            && input.goals.length<=32 && (input.mode!=='grow'||input.goals.length)
            && (input.mode!=='stygian'||!input.goals.length),'目标类型或角色数不符');
        check(input.condensed===undefined||typeof input.condensed==='boolean','浓缩树脂须单独授权');
        check(!input.condensed||input.mode!=='theater','剧诗只排期，不消费树脂');
        if(input.roster!==undefined) {
            check(input.mode==='theater','仅剧诗支持角色池');
            keys(input.roster,Object.keys(db.chars));
            for(const [name,lv] of Object.entries(input.roster)) {
                check(number(lv,90),'角色池请填写 1–90 的当前等级');
                const goal=input.goals.find(g=>g?.name===name);
                check(goal?.from===undefined||goal.from===lv,'角色池与目标的当前等级不一致：'+name);
            }
        }
        const used=new Set();
        const rows=input.goals.map(g=>{
            keys(g,['name','from','to','currentTalents','talents','weapon']);
            check(typeof g.name==='string'&&Object.hasOwnProperty.call(db.chars,g.name)&&!used.has(g.name),'角色未知或重复');
            used.add(g.name);
            const from=g.from??input.roster?.[g.name]??1, current=g.currentTalents??[1,1,1], target=g.talents??current;
            const row={characterName:g.name, characterLevel:String(from), bossRequireCounts:level(g.to,from),
                talentLevel:talents(current),talentBookRequireCounts:talents(target)};
            check(target.every((t,i)=>t>=current[i]),'目标天赋不能低于当前天赋');
            if (g.weapon!==undefined) {
                const w=g.weapon;
                keys(w,['name','from','to']);
                const item=db.weapons[w.name];
                check(typeof w.name==='string' && Object.hasOwnProperty.call(db.weapons,w.name) && item &&
                    item.type===db.chars[g.name].weapon && [3,4,5].includes(item.star) &&
                    Array.isArray(item.items) && [0,3].includes(item.items.length),'武器与角色不匹配或资料缺失');
                Object.assign(row,{weaponName:item.name,weaponStar:['三星','四星','五星'][item.star-3],
                    weaponLevel:String(w.from??1),weaponMaterialRequireCounts:level(w.to,w.from??1)});
            }
            return row;
        });
        const cfg={...defaults,plannerCharacters:JSON.stringify(rows)};
        if (input.mode==='stygian') {
            cfg.plannerStygianOriginalResinUseCount=input.condensed?'0':'1';
            cfg.plannerStygianCondensedResinUseCount=input.condensed?'1':'0';
        }
        return cfg;
    }
    function windowAt(list,now) {
        return list.find(r=>Date.parse(r.Begin)<=now && now<Date.parse(r.End));
    }
    function schedule(list,now) {
        const active=windowAt(list,now);
        const next=list.filter(r=>Date.parse(r.Begin)>now).sort((a,b)=>Date.parse(a.Begin)-Date.parse(b.Begin))[0];
        const beijing=s=>new Date(Date.parse(s)+8*3600000).toISOString().slice(0,16).replace('T',' ');
        return active?'进行中，截止 '+beijing(active.End):next?'下期 '+beijing(next.Begin):
            list.length?'已过期，请更新排期':'暂无排期';
    }
    function theaterNotes(input,db,r,notes) {
        const elements={1:'火元素',2:'水元素',3:'草元素',4:'雷元素',5:'冰元素',7:'风元素',8:'岩元素'};
        const allowed=r.Elements.map(i=>elements[i]);
        const names=ids=>Object.keys(db.chars).filter(n=>ids.includes(db.chars[n].id));
        const opening=names(r.InitialAvatars), special=names(r.SpecialAvatars);
        notes.push('可用元素：'+allowed.join('、'),'开幕角色（免费试用）：'+opening.join('、'),'特邀角色：'+special.join('、'));
        const pool={...input.roster};
        for(const g of input.goals) if(g.from!==undefined) pool[g.name]=g.from;
        if(!Object.keys(pool).length) {
            notes.push('请填写剧诗角色池或当前等级。仅有目标等级不能核对资格。');
            return;
        }
        const ready=[], train=[], excluded=[];
        for(const [name,lv] of Object.entries(pool).sort(([a,x],[b,y])=>y-x||db.chars[a].id-db.chars[b].id)) {
            if(opening.includes(name)) continue;
            const label=name+' '+lv+'级'+(special.includes(name)?'（特邀）':'');
            if(!special.includes(name)&&!allowed.includes(db.chars[name].element)) excluded.push(label);
            else if(lv>=70) ready.push(label);
            else train.push(label+' → 70级');
        }
        const eligible=Object.keys(pool).filter(n=>!opening.includes(n)&&(special.includes(n)||allowed.includes(db.chars[n].element)));
        const tiers=theaterTiers.map(([min,,level],i)=>['轻简','普通','困难','卓越'][i]+' '+
            (opening.length+eligible.filter(n=>pool[n]>=level).length)+'/'+min+'（'+level+'级）');
        notes.push('含开幕试用 '+opening.length+' 人 · '+tiers.join(' · '),
            '以下按自有角色 70 级备战线估算，开幕角色不重复计入。',
            '符合元素或特邀且达标 '+ready.length+' 人：'+(ready.join('、')||'无'),
            '推荐补练（按差距从小到大）：'+(train.join('、')||'无'),
            '本期元素不符且非特邀：'+(excluded.join('、')||'无'));
    }
    const DAILY_RESIN=180, NATURAL_CAP=200;
    // PlannerEngine.makeDomainTask uses hundredths of a purple item. Round once per family.
    function estimate(gaps,exp,domainCost) {
        const costs=PlannerContract.RESIN_PER_RUN, yields=PlannerContract.YIELD_PER_RUN;
        const families=new Map(), items=[], excluded=[];
        for(const x of gaps) {
            if(x.category==='character-exp') continue;
            const talent=x.category==='talent-book';
            if(talent || x.category==='weapon-material') {
                const key=x.category+':'+x.group;
                if(!families.has(key)) families.set(key,{category:x.category,group:x.group,units:0,required:0,roles:new Set()});
                const f=families.get(key);
                const weight={'绿色':12,'蓝色':36,'紫色':100,'金色':300}[x.name.split('·').pop()];
                check(x.group && Number.isSafeInteger(weight),'秘境材料品质异常');
                f.required+=x.need*weight;
                f.units+=x.gap*weight;
                for(const a of x.allocations) if(a.gap) for(const i of a.roles) f.roles.add(i);
            } else if(!x.gap) continue;
            else if(x.category==='boss') {
                // Same high-world-level estimate as Pro makeBossTask.
                items.push({category:x.category,name:x.name,runs:Math.ceil(x.gap*10/22),cost:costs.boss});
            } else if(x.category==='mora') {
                items.push({category:x.category,runs:Math.ceil(x.gap/resinCalculation.WORLD_LEVEL_MORA_DROP[8]),cost:costs.leylineBase});
            } else excluded.push(x.name);
        }
        if(exp) items.push({category:'character-exp',runs:Math.ceil(exp/resinCalculation.calculateSingleRunExp(8).expectedExp),cost:costs.leylineBase});
        for(const [key,f] of families) {
            if(!f.units) { families.delete(key); continue; }
            const talent=f.category==='talent-book';
            // Pro gives yields per 20 resin. Round only after scaling to a full claim.
            const baseCost=talent?costs.talentDomain:costs.weaponDomain;
            const baseYield=Math.round(100*(talent?yields.talentBookPurpleEq:yields.weaponMaterialPurpleEq));
            f.cost=domainCost;
            f.runs=Math.ceil(f.units*baseCost/(baseYield*f.cost));
            items.push({category:f.category,group:f.group,runs:f.runs,cost:f.cost});
        }
        const resin=items.reduce((sum,x)=>sum+x.runs*x.cost,0);
        check(Number.isSafeInteger(resin) && resin>=0,'体力预算超出有效范围');
        return {families,items,resin,excluded};
    }
    function duration(resin) {
        return {resin,days:Math.round(resin*100/DAILY_RESIN)/100};
    }
    // WeaponPromoteExcelConfigData, in phase order. The two enemy chains are
    // elite then common, in lowest-tier units (1/3/9), matching catalog.items.
    const weaponCosts={
        3:{mora:[5000,10000,15000,20000,25000,30000],elite:[2,8,12,24,54,108],common:[1,5,12,18,36,72]},
        4:{mora:[5000,15000,20000,30000,35000,45000],elite:[3,12,18,36,81,162],common:[2,8,18,27,54,108]},
        5:{mora:[10000,20000,30000,45000,55000,65000],elite:[5,18,27,54,126,243],common:[3,12,27,42,81,162]}
    };
    function plan(input,cfg,db,defaults,now) {
        check(same(cfg,convert(input,db,defaults)),'最终配置与授权不一致');
        const goals=PlannerRunner._createGoalsFromSettings(cfg).characters;
        check(goals.length===input.goals.length,'Pro 目标数量不一致');
        const total=new Map(), tasks=[], notes=[], unavailable=[];
        const owned=input.owned===undefined?{}:input.owned;
        check(owned && typeof owned==='object' && !Array.isArray(owned) &&
            Object.values(owned).every(n=>Number.isSafeInteger(n)&&n>=0),'库存请填非负整数');
        const bookTypes=Object.entries(expCalculator.EXP_BOOKS);
        const stock=bookTypes.map(([,b])=>owned[b.name]??0);
        let expGap=0, credit=0, rounding=0;
        // One named weapon at the same current level is a shared upgrade, up to the highest target.
        const shared=new Map();
        for(const [i,g] of goals.entries()) if(g.weapon) {
            const w=g.weapon, key=w.weaponName;
            if(!shared.has(key)) shared.set(key,{...w,roles:[]});
            const joint=shared.get(key);
            check(joint.levelFrom===w.levelFrom,'同名武器的当前等级不一致，请核对共用武器');
            joint.roles.push(i);
            joint.levelTo=Math.max(joint.levelTo,w.levelTo);
            joint.promoteTo=Math.max(joint.promoteTo,w.promoteTo);
        }
        goals.forEach((g,i)=>{
            const wanted=input.goals[i], ch=db.chars[g.characterName];
            check(g.priority===i && g.characterName===wanted.name && g.levelTo===wanted.to && g.levelFrom===(wanted.from??input.roster?.[wanted.name]??1)
                && same(g.talentFrom,wanted.currentTalents??[1,1,1])
                && same(g.talentTo,wanted.talents??g.talentFrom)
                && (!wanted.weapon || (g.weapon && g.weapon.levelTo===wanted.weapon.to &&
                    g.weapon.levelFrom===(wanted.weapon.from??1) && g.weapon.weaponName===db.weapons[wanted.weapon.name].name)),
                'Pro 回读等级或天赋不一致');
            // Pro's numeric fallback is not evidence of a manually entered theater level.
            if(input.mode==='theater' && wanted.from===undefined)
                g.levelSource=input.roster?.[wanted.name]===undefined?'default':'local';
            const [gem,boss,special,mob,book,weekly]=ch.items;
            const group=(book.match(/「(.+?)」/)||[])[1];
            check(gem&&boss&&special&&mob&&group&&weekly,'角色资料不完整');
            g.materials={bossMaterialName:boss,localSpecialtyName:special,talentMobName:mob,
                talentBookName:group,weeklyBossMaterialName:weekly};
            if(g.weapon) {
                const item=db.weapons[wanted.weapon.name];
                if(item.items.length) {
                    const [mat,a,b]=item.items;
                    Object.assign(g.materials,{weaponDomainName:mat.slice(0,4),weapons1MobName:a,weapons2MobName:b});
                } else if(g.weapon.levelFrom<g.weapon.levelTo) g.weapon.unavailable=true;
            }
            const add=(name,need,category,group,roles=[i])=>{
                check(name && Number.isSafeInteger(need) && need>=0,'材料资料异常，请核对目标');
                // Keep all book qualities editable even if the suggested mix uses none.
                if(!need && category!=='character-exp') return;
                if(!total.has(name)) total.set(name,{name,need:0,group,category,allocations:[]});
                const row=total.get(name);
                check(row.category===category && row.group===group && Number.isSafeInteger(row.need+need),'材料合并异常');
                row.need+=need;
                row.allocations.push({priority:i,roles,need});
            };
            // Public tables specify actual tiers per stage. Legacy enemies use
            // ninths of a top-tier item, so each exact item contributes nine units.
            const addStage=(phase,roles)=>{
                check(phase?.items && Object.keys(phase.items).length && number(phase.mora,2147483647),'突破或天赋消耗不完整');
                for(const [id,count] of Object.entries(phase.items)) {
                    const mat=db.costItems?.[id];
                    check(mat?.name && number(count,2147483647),'材料引用或数量异常');
                    add(mat.name,mat.category==='enemy'?9*count:count,mat.category,mat.group||undefined,roles);
                }
                add('摩拉',phase.mora,'mora',undefined,roles);
            };
            const first=CultivationPlanner.ascensionPhaseOf(g.levelFrom), last=CultivationPlanner.ascensionPhaseOf(g.levelTo);
            const threshold=Constants.charLevels[last-1]??0;
            if(ch.promote) {
                check(ch.promote.length===6 && ch.talent?.length===9,'角色突破或天赋阶段不完整');
                ch.promote.slice(first,last).forEach(p=>addStage(p));
                g.talentFrom.forEach((from,j)=>ch.talent.slice(from-1,g.talentTo[j]-1).forEach(p=>addStage(p)));
            } else {
                CultivationMaterialCalculator.calculateTalentBookCounts(g.talentFrom,g.talentTo)
                    .forEach((n,q)=>add(group+'·'+['绿色','蓝色','紫色'][q],n,'talent-book',group));
                add(weekly,CultivationPlanner.calculateWeeklyBossNeed(g.talentFrom,g.talentTo),'weekly-boss');
                add('智识之冕',CultivationPlanner.calculateCrownNeed(g.talentFrom,g.talentTo),'talent-crown');
                const stages=Constants.charLevels.slice(first,last);
                for(let p=first;p<last;p++)
                    add(gem+['碎屑','断片','断片','块','块',''][p],[1,3,6,3,6,6][p],'gem');
                add(boss,stages.reduce((n,l)=>n+Constants.charBossMaterialRules[l],0),'boss');
                add(special,Utils.calcCharBreakLocal(g.levelFrom,threshold),'local-specialty');
                const units=m=>m.star1+3*m.star2+9*m.star3;
                add(mob,units(Utils.calcCharBreakMonster(g.levelFrom,threshold))+
                    units(Utils.calcTalentMonster(g.talentFrom,g.talentTo)),'enemy');
            }
            const required=db.exp?.avatar?db.exp.avatar.slice(g.levelFrom-1,g.levelTo-1).reduce((a,b)=>a+b,0):
                g.levelFrom===g.levelTo?0:expCalculator.calculateExpRequired(g.levelFrom,0,g.levelTo);
            check(Number.isSafeInteger(required) && required>=0,'角色经验资料异常');
            let bookMora=0;
            if(required) {
                // Spend pooled stock once, in character priority order. Carry excess XP
                // across goals and round only the book mix, never the ley line budget.
                let left=required-credit;
                const used=bookTypes.map(([,book],j)=>{
                    const count=Math.min(stock[j],Math.ceil(Math.max(0,left)/book.experience));
                    stock[j]-=count;
                    left-=count*book.experience;
                    return count;
                });
                credit=Math.max(0,-left);
                expGap+=Math.max(0,left);
                rounding+=Math.max(0,left);
                const missing=expCalculator.convertExpToBooks(Math.max(0,rounding));
                bookTypes.forEach(([key,book],j)=>{
                    const count=missing[key.toLowerCase()];
                    rounding-=count*book.experience;
                    bookMora+=(used[j]+count)*(book.experience/5);
                    add(book.name,used[j]+count,'character-exp');
                });
            }
            const mc=moraCalculation;
            const legacyMora=ch.promote?0:mc.calculateCharacterAscensionMora(g.levelFrom,threshold)+
                g.talentFrom.reduce((sum,t,j)=>sum+mc.calculateTalentUpgradeMora(t,g.talentTo[j]),0);
            add('摩拉',legacyMora+bookMora,'mora');
            const w=g.weapon;
            if(!w) return;
            const joint=shared.get(w.weaponName);
            if(joint.roles[0]===i && joint.roles.length>1)
                notes.push(w.weaponName+' 按共用一把估算，计至 '+joint.levelTo+' 级');
            const from=joint.covered??w.levelFrom;
            if(from>=w.levelTo) return;
            joint.covered=w.levelTo;
            const {weaponDomainName:family,weapons1MobName:a,weapons2MobName:b}=g.materials;
            const weapon=db.weapons[wanted.weapon.name];
            if(!weapon.items.length) {
                const message=w.weaponName+'暂无公开消耗数据';
                if(!unavailable.includes(message)) unavailable.push(message);
                return;
            }
            const costs=weaponCosts[weapon.star];
            if(weapon.promote) check(weapon.promote.length===6,'武器突破阶段不完整');
            // Charge each phase to its first user, keeping all beneficiaries for ranking.
            for(let p=CultivationPlanner.ascensionPhaseOf(from)+1;p<=w.promoteTo;p++) {
                const roles=joint.roles.filter(j=>goals[j].weapon.promoteTo>=p);
                if(weapon.promote) {
                    addStage(weapon.promote[p-1],roles);
                    continue;
                }
                const counts=CultivationPlanner.calculateWeaponMaterialCounts(p-1,p,w.starLevel);
                counts.forEach((n,q)=>add(family+'·'+['绿色','蓝色','紫色','金色'][q],n,'weapon-material',family,roles));
                add(a,costs.elite[p-1],'enemy',undefined,roles);
                add(b,costs.common[p-1],'enemy',undefined,roles);
                add('摩拉',costs.mora[p-1],'mora',undefined,roles);
            }
            if(db.exp?.weapon) {
                const xp=level=>db.exp.weapon.slice(joint.levelFrom-1,level-1)
                    .reduce((sum,tiers)=>sum+tiers[weapon.star-1],0);
                const end=xp(w.levelTo), start=xp(from);
                add('精锻用魔矿',Math.ceil(end/10000)-Math.ceil(start/10000),'weapon-exp');
                add('摩拉',Math.ceil(end/10)-Math.ceil(start/10),'mora');
                return;
            }
            const message=w.weaponName+'升级经验与对应摩拉暂无公开消耗数据';
            if(!unavailable.includes(message)) unavailable.push(message);
        });
        keys(owned,Array.from(total.keys()));
        const gaps=Array.from(total.values()).map(x=>{
            const n=owned[x.name]??0;
            let remaining=n, units=0;
            for(const a of x.allocations) {
                // Enemy chains use lowest-tier units internally. Round only the cumulative requirement.
                if(x.category==='enemy') {
                    const prev=Math.ceil(units/9);
                    units+=a.need;
                    a.need=Math.ceil(units/9)-prev;
                }
                a.owned=Math.min(remaining,a.need);
                a.gap=a.need-a.owned;
                remaining-=a.owned;
            }
            if(x.category==='enemy') x.need=Math.ceil(units/9);
            return {...x,owned:n,gap:Math.max(0,x.need-n)};
        });
        // China server reset is 04:00 UTC+8.
        const day=new Date(now+(8-4)*3600000).getUTCDay() || 7;
        const domainCost=input.condensed?60:40;
        const estimateData=estimate(gaps,expGap,domainCost);
        for(const x of estimateData.families.values()) {
            const alias={'诤言':'净言','今昔剧画':'今昔剧话','悠古弦音':'幽谷弦音'};
            const pos=(x.category==='talent-book'?Constants.bookToPosition:Constants.weaponMaterialToPosition)[alias[x.group]||x.group];
            const extra=db.domains?.[x.group];
            if(!pos && !extra) { notes.push(x.group+' 缺少秘境资料，需手动核对'); continue; }
            const domain=pos?Constants.domainNameByCountry[pos.country]:extra.name, row=pos?pos.row+1:extra.row;
            const open=day===7||day===row||day===row+3;
            const line=x.group+' · '+domain+' · 周'+['一/四','二/五','三/六'][row-1]+'/日'+(open?'，今日开放':'');
            if(!notes.includes(line)) notes.push(line);
            if(input.mode==='grow'&&open&&domain) {
                const roles=Array.from(x.roles).sort((a,b)=>a-b);
                const weapons=x.category==='weapon-material'?
                    new Set(roles.map(i=>goals[i].weapon.weaponName)).size:0;
                const gapRatio=x.units/x.required;
                const reasons=['今日开放'];
                if(weapons>1) reasons.push(weapons+' 把武器共用');
                else if(roles.length>1) reasons.push('服务 '+roles.length+' 名角色');
                else reasons.push(roles[0]===0?'主练':'第 '+(roles[0]+1)+' 顺位');
                reasons.push('还缺 '+Math.ceil(gapRatio*100)+'%','缺口约 '+x.runs+' 轮');
                tasks.push({kind:'domain',group:x.group,domain,row,roles,gapRatio,estimatedRuns:x.runs,
                    estimatedResin:x.runs*x.cost,reasons});
            }
        }
        // Count beneficiaries only after allocating stock to goals in user order.
        tasks.sort((a,b)=>b.roles.length-a.roles.length || b.gapRatio-a.gapRatio || a.roles[0]-b.roles[0] ||
            b.estimatedResin-a.estimatedResin || (a.group<b.group?-1:a.group>b.group?1:0));
        tasks.forEach((task,i)=>task.priority=i+1);
        if(input.mode==='theater') {
            const r=windowAt(db.theater,now);
            notes.push('剧诗备战 · '+schedule(db.theater,now));
            if(!r && goals.length) {
                const order=goals.slice().sort((a,b)=>b.levelFrom-a.levelFrom||a.priority-b.priority);
                notes.push('备战建议：先补齐接近目标的角色，再练低等级角色。'+order.map(g=>g.characterName+'（'+db.chars[g.characterName].element+'）').join(' → '));
            }
            if(r) {
                theaterNotes(input,db,r,notes);
            } else notes.push('当前无有效名单，无法核对资格。请导入新排期或等待开放。');
        }
        // Time-limited bosses require a separate approval, even during a growth plan.
        const outbreaks=db.windows.filter(w=>w.WindowKind==='stygian-disorder-outbreak');
        const win=windowAt(outbreaks,now), season=windowAt(db.hard,now);
        const end=win && season && (Date.parse(win.End)<Date.parse(season.End)?win.End:season.End);
        const left=Date.parse(end)-now;
        const urgent=left>0 && left<=86400000 && input.mode!=='theater';
        const reminder=!urgent?'':left<=15*60000?'幽境爆发期或赛季剩余不超过 15 分钟，已停止排入任务。':
            '幽境困难将在 24 小时内结束，建议先留出 20 原粹或 1 浓缩。';
        if(reminder) notes.unshift(reminder);
        if(input.mode==='stygian') {
            notes.push('幽境赛季 · '+schedule(db.hard,now),'紊乱爆发期 · '+schedule(outbreaks,now), '仅领取一次，使用 20 原粹或 1 浓缩（等值 60 原粹）。');
            if(left>15*60000) tasks.push({kind:'stygian',boss:1,end});
            else notes.push('缺少有效赛季与爆发期交集，或剩余不超过 15 分钟，已禁止执行。');
        }
        const roundCost=input.mode==='stygian'&&!input.condensed?20:domainCost;
        notes.push(...unavailable);
        const budget={dailyResin:DAILY_RESIN,naturalCap:NATURAL_CAP,worldLevel:8,round:tasks.length?duration(roundCost):null,
            total:input.mode==='stygian'?null:duration(estimateData.resin),
            items:estimateData.items,excluded:[...estimateData.excluded,...unavailable],unavailable};
        return {goals,gaps,tasks,notes,budget,day,reminder,mode:input.mode,resin:input.condensed?'condensed':'original'};
    }
    // Minimum cast (including trials), optional preparation goal and required level.
    const theaterTiers=[[8,10,60],[12,14,60],[16,18,70],[22,22,70]];
    function theaterBudget(roster,inventory,period,target,db,defaults,now,goals=[],missing=0) {
        const known=name=>Object.hasOwnProperty.call(db.chars,name);
        const opening=new Set(period.opening.filter(known));
        const special=new Set(period.special.filter(name=>known(name)&&!opening.has(name)));
        const eligible=[];
        for(const [name,from] of Object.entries(roster)) {
            check(known(name)&&number(from,90),'角色池等级无效');
            if(!opening.has(name)&&(special.has(name)||period.elements.includes(db.chars[name].element)))
                eligible.push([name,from]);
        }
        const countAt=lv=>opening.size+eligible.filter(([,from])=>from>=lv).length;
        if(target===0&&missing) {
            const tier=theaterTiers.find(([,extra,lv])=>extra-countAt(lv)>=missing)||theaterTiers[3];
            target=tier[0]-countAt(tier[2])>=missing?tier[0]:tier[1];
        }
        const tier=target===0?theaterTiers.find(([min,,lv])=>countAt(lv)<min)||theaterTiers[3]:
            theaterTiers.find(([min,extra])=>target===min||target===extra);
        check(tier,'剧诗难度无效');
        const [minimum,extra,level]=tier;
        target=target||minimum;
        const planned=new Map(goals.map(g=>[g.name,g.to]));
        // Compare each candidate against the same stock. Only the merged plan allocates stock once.
        function estimateGrowth(list) {
            const input={mode:'grow',goals:list}, cfg=convert(input,db,defaults);
            const base=plan(input,cfg,db,defaults,now);
            if(!Object.keys(inventory).length) return base;
            input.owned=Object.fromEntries(base.gaps.filter(x=>Object.hasOwnProperty.call(inventory,x.name))
                .map(x=>[x.name,inventory[x.name]]));
            return plan(input,cfg,db,defaults,now);
        }
        const materials=new Map(), books=new Map();
        if(goals.length) for(const row of estimateGrowth(goals).gaps) {
            if(!row.gap) continue;
            const name=goals[row.allocations.find(a=>a.gap).priority].name;
            if(row.category==='talent-book') books.set(row.group,name);
            if(['boss','local-specialty','enemy','gem'].includes(row.category)) materials.set(row.name,name);
        }
        const ready=[], candidates=[];
        for(const [name,from] of eligible) {
            if(from>=level) { ready.push(name); continue; }
            const result=estimateGrowth([{name,from,to:level}]);
            const common=result.gaps.find(x=>x.gap&&materials.has(x.name)&&materials.get(x.name)!==name);
            const peer=books.get(result.goals[0].materials.talentBookName);
            const shared=common?'与'+materials.get(common.name)+'共用'+common.name:
                peer&&peer!==name?'后续天赋可与'+peer+'共刷':'';
            const reason=shared||((level-from<=5?'只差 ':'还差 ')+(level-from)+' 级');
            candidates.push({name,from,resin:result.budget.total.resin,missing:result.budget.excluded,
                shared,reason,plannedTo:planned.get(name)||0});
        }
        candidates.sort((a,b)=>a.resin-b.resin||b.from-a.from||Number(!!b.shared)-Number(!!a.shared)||
            db.chars[a.name].id-db.chars[b.name].id);
        const count=opening.size+ready.length, gap=Math.max(0,target-count);
        const covered=candidates.filter(x=>x.plannedTo>=level).length;
        const picks=candidates.filter(x=>!x.plannedTo).slice(0,Math.max(0,gap-covered)).map(x=>x.name);
        return {ready,candidates,count,target,gap,minimum,extra,level,covered,picks,
            shortage:Math.max(0,gap-candidates.length)};
    }
    return {parse,convert,plan,check,same,schedule,theaterBudget,bookDays};
})();

