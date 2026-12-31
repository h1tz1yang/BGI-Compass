'use strict';
const fs=require('node:fs'), path=require('node:path'), vm=require('node:vm');
const net=require('node:net'), {randomUUID}=require('node:crypto');
const {isDeepStrictEqual}=require('node:util');
const root=path.resolve(__dirname,'../..');
const dataDir=path.join(root,'data');
const read=(p,dir=__dirname)=>fs.readFileSync(path.join(dir,p),'utf8');
const library='var SAFE_DEFAULTS='+JSON.stringify(JSON.parse(read('defaults.json',dataDir)))+';\n'+read('core.js');
const code=library+'\n'+read('host.js');
const log={info(){},warn(){},error(){}};

// Preserve current talent 10 and partially levelled weapons when the desktop
// re-opens a validated goal. Core still parses names and checks the final input.
function parseDesktop(text,m,db) {
    if (typeof text!=='string' || text.length>2048 || !/天赋\d+\/\d+\/\d+到|武器.+从\d+→/.test(text))
        return m.parse(text,db);
    const extras=[];
    const normalized=text.split(/[;；、]/).map(part=>{
        const row={};
        extras.push(row);
        return part.replace(/天赋((?:10|[1-9])\/(?:10|[1-9])\/(?:10|[1-9]))到/,(_,v)=>{
            row.currentTalents=v.split('/').map(Number);
            return '天赋';
        }).replace(/武器(.+?)从(\d{1,2})→(\d{2})$/,(_,name,from,to)=>{
            row.weaponFrom=Number(from);
            return '武器'+name+to;
        });
    }).join('；');
    const input=m.parse(normalized,db);
    input.goals.forEach((g,i)=>{
        const row=extras[i];
        if (row.currentTalents) g.currentTalents=row.currentTalents;
        if (row.weaponFrom!==undefined) g.weapon.from=row.weaponFrom;
    });
    return input;
}

function catalog() {
    const db=JSON.parse(read('catalog.json',dataDir));
    delete db.materials;
    Object.assign(db,{hard:[],theater:[],windows:[]});
    const local=path.join(root,'game_data','public.json');
    const filePath=fs.existsSync(local)?local:path.join(dataDir,'public.json');
    const stat=fs.statSync(filePath);
    if(fs.realpathSync(filePath)!==filePath || stat.nlink!==1 || stat.size>8000000) throw Error('公共数据路径异常');
    const patch=JSON.parse(fs.readFileSync(filePath,'utf8'));
    if(patch.schema!==1) throw Error('公共数据版本无效');
    const valid=n=>Number.isSafeInteger(n) && n>0 && n<=2147483647;
    if(patch.exp?.avatar?.length!==89 || !patch.exp.avatar.every(valid) ||
        patch.exp.weapon?.length!==89 || !patch.exp.weapon.every(row=>Array.isArray(row) &&
            row.length===5 && row.every(valid))) throw Error('公共等级经验表不完整');
    for(const key of ['chars','weapons']) db[key]={...db[key],...patch[key]};
    Object.assign(db.domains,patch.domains);
    for(const key of ['costItems','exp']) db[key]=patch[key];
    for(const key of ['theater','hard','windows'])
        if(patch.schedules[key]) db[key]=patch.schedules[key];
    return db;
}

async function preview(req) {
    const db=catalog();
    for(const key of ['theater','hard','windows'])
        if(req.schedules?.[key]) db[key]=req.schedules[key];
    const box={log};
    vm.runInNewContext(library,box);
    const m=box.Manager;
    if(req.op==='parseGoals') return m.parse(req.text,db,true);
    if(req.op==='bookDays') return {days:m.bookDays(db)};
    if(req.op==='theaterBudget')
        return m.theaterBudget(req.roster,req.inventory,req.period,req.target,db,box.SAFE_DEFAULTS,Date.now(),req.goals,req.missing);
    const input=req.input?{...req.input}:{...parseDesktop(req.text,m,db),condensed:req.condensed??false,owned:req.owned===undefined?{}:req.owned};
    // Normalize only identical requests before approval. Conflicting targets still
    // reach convert's duplicate check, and host readback never rewrites the request.
    if(Array.isArray(input.goals) && input.goals.length<=32)
        input.goals=input.goals.filter((goal,i,all)=>all.findIndex(other=>isDeepStrictEqual(other,goal))===i);
    if(!req.input && input.mode==='theater' && req.roster) input.roster=req.roster;
    const cfg=m.convert(input,db,box.SAFE_DEFAULTS);
    // A saved inventory may include materials from goals since removed.
    if(req.inventory && Object.keys(req.inventory).length && ['grow','theater'].includes(input.mode)) {
        const rows=m.plan(input,cfg,db,box.SAFE_DEFAULTS,Date.now()).gaps;
        input.owned={...Object.fromEntries(rows.filter(x=>Object.hasOwn(req.inventory,x.name))
            .map(x=>[x.name,req.inventory[x.name]])),...input.owned};
    }
    const id=randomUUID().replaceAll('-','');
    const files={'request.json':JSON.stringify({id,action:'plan-only',input}),
        'effective.json':JSON.stringify(cfg),'catalog.json':JSON.stringify(db)};
    // No game, networking or legacy filesystem bindings in the offline environment.
    const file={
        readTextSync(p){if(!Object.hasOwn(files,p)) throw Error('拒绝读取');return files[p];},
        writeTextSync(p,value){if(p!=='report.json') throw Error('拒绝写入');files[p]=value;}
    };
    await vm.runInNewContext(code,{file,log},{timeout:3000});
    const report=JSON.parse(files['report.json']);
    if(report.id!==id||report.status!=='planned'||report.dispatched) throw Error('规划回读失败');
    // Separate display-only quantities. The signed-off report and task list stay untouched.
    if (req.breakdown && input.mode === 'grow' && input.goals.length > 1) {
        const breakdown=input.goals.map((_,i)=>report.plan.gaps.flatMap(x=>{
            const assigned=x.allocations.filter(a=>a.priority===i);
            const sum=k=>assigned.reduce((s,a)=>s+a[k],0);
            return sum('need')?[{name:x.name,category:x.category,group:x.group,need:sum('need'),
                owned:sum('owned'),gap:sum('gap')}]:[];
        }));
        return {input,cfg,report,breakdown};
    }
    return {input,cfg,report};
}

function ipc(sid,script,frame=false) {
    if(typeof frame!=='boolean'||(frame && script!==undefined)) throw Error('无效的管道请求');
    if(typeof sid!=='string'||!/^S-1-[0-9]+(?:-[0-9]+)*$/.test(sid)||
        (script!==undefined && (typeof script!=='string'||!/^GIManager_[a-f0-9]{32}$/.test(script))))
        throw Error('无效的管道请求');
    const msg={version:2,requestId:randomUUID(),operation:frame?'frame':script?'project.run':'status',
        data:frame?{grid:false,maxWidth:1280,frames:1,seconds:0}:script?{script}:{}};
    const body=Buffer.from(JSON.stringify(msg)), h=Buffer.alloc(5);
    h.writeUInt32LE(body.length);h[4]=1;
    return new Promise((resolve,reject)=>{
        const s=net.connect('\\\\.\\pipe\\BetterGI.v2.user-'+sid+'.control');
        let b=Buffer.alloc(0);
        const fail=(code='PIPE_DISCONNECTED')=>{
            clearTimeout(timer);
            s.destroy();
            reject(Object.assign(Error('BetterGI-MCP 连接异常，请检查增强版及任务状态。'),{code}));
        };
        const timer=setTimeout(()=>fail('PIPE_TIMEOUT'),4000);
        s.on('error',()=>fail()).on('end',()=>fail());
        s.on('connect',()=>s.write(Buffer.concat([h,body])));
        s.on('data',chunk=>{
            b=Buffer.concat([b,chunk]);
            if(b.length<5) return;
            const len=b.readUInt32LE();
            if(!len||len>1048576||b[4]!==1||b.length>len+5) return fail('PIPE_PROTOCOL');
            if(b.length<len+5) return;
            try {
                const r=JSON.parse(b.subarray(5,len+5));
                if(r.requestId!==msg.requestId) return fail('REQUEST_MISMATCH');
                if(r.version!==2||r.operation!=='response') return fail('PIPE_PROTOCOL');
                if(r.success!==true) return fail('PIPE_REJECTED');
                if(!r.data||typeof r.data!=='object'||Array.isArray(r.data)) return fail('PIPE_PROTOCOL');
                if(frame) {
                    const {image,mimeType,state}=r.data;
                    if(!['image/jpeg','image/png'].includes(mimeType)||typeof image!=='string'||
                        !/^[A-Za-z0-9+/]+={0,2}$/.test(image)||state?.blank!==false)
                        return fail('PIPE_PROTOCOL');
                    clearTimeout(timer);
                    s.destroy();
                    return resolve({image,mimeType});
                }
                const {gameAttached,taskRunning,inputBlocked,elevated,actionsAllowed,accessLevel,processId,run}=r.data;
                const job=script?r.data:run;
                resolve({gameAttached,taskRunning,inputBlocked,elevated,actionsAllowed,accessLevel,processId,
                    job:job&&{id:job.id,kind:job.kind,running:job.running,cancelled:job.cancelled,
                        problem:!!job.problem,results:job.results?.map(x=>({status:x.status}))}});
                clearTimeout(timer);
                s.destroy();
            } catch {fail('PIPE_PROTOCOL');}
        });
    });
}
module.exports={preview,ipc,code,catalog};
if(require.main===module) (async()=>{
    const req=JSON.parse(fs.readFileSync(0,'utf8').replace(/^\uFEFF/,''));
    const out=req.op==='ipc'?await ipc(req.sid,req.script,req.frame):await preview(req);
    process.stdout.write(JSON.stringify(out));
})().catch(e=>{process.stdout.write(JSON.stringify({error:e.message,code:e.code||'INVALID_PLAN'}));process.exitCode=1;});

