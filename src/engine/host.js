// BetterGI owns item recognition. Never infer a zero from an absent, unreadable row.
async function readResin() {
    const param=new CountInventoryItemParam();
    const names=param.ItemNames??param.itemNames;
    for(const name of ['浓缩树脂','脆弱树脂','须臾树脂']) {
        if(typeof names.Add==='function') names.Add(name);
        else names.add(name);
    }
    const bag=await dispatcher.runCountInventoryItemTask(param);
    const balance={condensed:bag['浓缩树脂'],fragile:bag['脆弱树脂'],transient:bag['须臾树脂']};
    if(!Object.values(balance).every(n=>Number.isSafeInteger(n)&&n>=0)) throw Error('背包树脂数量不完整');
    await genshin.returnMainUi();
    keyPress('M');
    try {
        await sleep(1400);
        // The map uses a fixed /200 denominator at 16:9. Require two independent frames.
        for(let i=0;i<2;i++) {
            if(i) await sleep(300);
            const frame=captureGameRegion();
            try {
                const lines=frame.findMulti(RecognitionObject.ocr(1200,15,660,85));
                const readings=[];
                for(let j=0;j<(lines.count??lines.length);j++) {
                    const m=String(lines[j].text).replace(/\s/g,'').match(/^(\d{1,4})[\/／]200$/);
                    if(m) readings.push(Number(m[1]));
                }
                if(readings.length!==1 || (i && balance.original!==readings[0])) throw Error('原粹树脂识别不一致');
                balance.original=readings[0];
            } finally { frame.dispose(); }
        }
    } finally { await genshin.returnMainUi(); }
    return balance;
}

// Single-use entry point for the temporary BetterGI project.
async function managedRun() {
    const read = p => JSON.parse(file.readTextSync(p));
    const write = (p,v) => file.writeTextSync(p,JSON.stringify(v));
    const result={version:1,status:'failed',stage:'request',dispatched:false};
    const check=(ok,message,code)=>{
        if(!ok) throw Object.assign(Error(message),{managerCode:code});
    };
    try {
        const req=read('request.json');
        check(typeof req.id==='string' && /^[a-f0-9]{32}$/.test(req.id) && ['plan-only','single'].includes(req.action),'未授权请求');
        result.id=req.id;
        result.action=req.action;
        const db=read('catalog.json');
        const cfg=read('effective.json');
        result.stage='readback';
        const now=Date.now();
        const plan=Manager.plan(req.input,cfg,db,SAFE_DEFAULTS,now);
        if(req.action==='plan-only') {
            result.plan=plan;
            result.reminder=Manager.stygianStatus(db,now,plan.mode).reminder;
            result.status='planned';
        } else {
            result.stage='approval';
            const valid=()=>Number.isSafeInteger(req.expires)&&req.expires>Date.now()&&req.expires<=Date.now()+120000;
            const collect=req.task?.kind==='collection';
            const allowed=plan=>collect ? plan.mode==='grow' && req.approvedResin==='none' &&
                plan.gaps.some(x=>x.gap>0 && x.name===req.task.material &&
                    (x.category==='local-specialty' && req.task.category==='specialty' ||
                     x.category==='enemy' && req.task.category==='enemy')) :
                req.approvedResin===plan.resin && plan.tasks.some(t=>Manager.same(t,req.task));
            check(valid() && req.approved===true && allowed(plan),'任务与确认内容不符或已过期');
            write('request.json',{used:req.id});
            check(read('request.json').used===req.id,'无法锁定单次请求');
            const task=req.task, domain=task.kind==='domain', condensed=!collect && plan.resin==='condensed';
            const ledger=Manager.resinLedger(task.kind,condensed);
            const remaining=req.remainingRounds===undefined?1:req.remainingRounds;
            check(Number.isInteger(remaining) && remaining>=1 && remaining<=ledger.maxRounds,
                '剩余轮次与授权不符','APPROVAL_INVALID');
            result.task=task;
            result.resin=collect?'none':plan.resin;
            const p=collect?null:domain?new AutoDomainParam(1):new AutoStygianOnslaughtParam();
            const locked={SpecifyResinUse:true,AutoArtifactSalvage:false,OriginalResinUseCount:0,
                CondensedResinUseCount:ledger.condensed,TransientResinUseCount:0,FragileResinUseCount:0};
            if(!collect) {
                const strategy=req.strategy ?? '根据队伍自动选择';
                check(typeof strategy==='string' && strategy.length>0 && strategy.length<=100 &&
                    strategy===strategy.trim() && !/[<>:"/\\|?*\x00-\x1f]|\.\.|\.$/.test(strategy),
                    '战斗策略名无效','APPROVAL_INVALID');
                if(domain) {
                    Object.assign(locked,{DomainRoundNum:1,OriginalResin20UseCount:0,
                        OriginalResin40UseCount:condensed?0:1,DomainName:task.domain,PartyName:'',
                        SundaySelectedValue:String(task.row),RewardRecognitionEnabled:true,
                        TrainingGuideCalculateRunsEnabled:false,TrainingTargetsJson:null});
                    p.CombatStrategyPath=p.SetCombatStrategyPath(strategy);
                } else {
                    check(task.kind==='stygian'&&task.boss===1,'不支持该任务');
                    Object.assign(locked,{BossNum:1,FightTeamName:'',OriginalResinUseCount:condensed?0:1});
                    p.SetCombatStrategyPath(strategy);
                }
                for (const k of Object.keys(locked)) p[k]=locked[k];
                p.SetResinPriorityList(condensed?'浓缩树脂':'原粹树脂');
            }
            const fields=['original','condensed','fragile','transient'];
            const snapshot=async()=>{
                const v=await readResin();
                for(const k of fields)
                    check(Number.isSafeInteger(v[k])&&v[k]>=0,'树脂识别失败');
                // OCR sanity limits are separate from the natural cap and the approval limit.
                check(v.original<=2000 && v.condensed<=5,'树脂识别异常');
                return {...v};
            };
            result.stage='before';
            const began=Date.now();
            const before=await snapshot();
            check(before.original>=ledger.original*remaining && before.condensed>=ledger.condensed,
                '树脂不足','RESIN_LOW');
            result.stage='recheck';
            const current=Manager.plan(req.input,read('effective.json'),db,SAFE_DEFAULTS,Date.now());
            check(valid() && current.day===plan.day && allowed(current),'确认或开放时间已过期');
            if(!collect) for(const k of Object.keys(locked)) check(p[k]===locked[k],'原生消费参数回读失败','PARAM_MISMATCH');
            result.stage='dispatch';
            result.dispatched=true;
            let ret, stuck=false;
            if(collect) {
                try { ret=await pathingScript.runFile('collection.json'); }
                catch(e) {
                    const detail=String(e?.message || e);
                    if(/树脂|原粹|体力|领奖|RESIN|SPEND|OCR_AFTER/i.test(detail) ||
                        !/路径点执行超时|疑似卡死|路线卡住|传送失败|传送点未激活/.test(detail)) throw e;
                    stuck=true;
                }
            } else ret=domain?await dispatcher.runAutoDomainTask(p):await dispatcher.runAutoStygianOnslaughtTask(p);
            check(ret!==false,'执行器拒绝');
            result.stage='evidence';
            const after=await snapshot();
            const delta={};
            for(const k of fields) delta[k]=before[k]-after[k];
            result.delta=delta;
            const recovered=ledger.original-delta.original;
            const possible=Math.ceil(Math.max(1,Date.now()-began)/480000);
            check(delta.fragile===0&&delta.transient===0&&delta.condensed===ledger.condensed,
                '其他树脂变化与授权不符','SPEND_MISMATCH');
            check(delta.original===ledger.original,'原粹差额未能核实',
                recovered>0 && recovered<=possible?'RESIN_REGEN_POSSIBLE':'SPEND_MISMATCH');
            check(!stuck,'采集路线卡住','PATH_STUCK');
            result.status='verified-spend';
        }
        result.stage='done';
        write('report.json',result);
        return result;
    } catch(e) {
        result.status='failed';
        const detail=String(e?.message || e);
        const uncertain=result.stage==='dispatch' && /树脂|原粹|体力|领奖|RESIN|SPEND|OCR_AFTER/i.test(detail);
        result.code=(uncertain?'SPEND_MISMATCH':e?.managerCode) || ({request:'REQUEST_INVALID',readback:'PLAN_MISMATCH',
            approval:'APPROVAL_INVALID',before:'OCR_BEFORE',recheck:'APPROVAL_INVALID',
            dispatch:'DISPATCH_FAILED',evidence:'OCR_AFTER',done:'REPORT_WRITE'})[result.stage];
        write('report.json',result);
        throw e;
    }
}
managedRun();

