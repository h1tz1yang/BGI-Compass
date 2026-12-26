import json, tempfile, unittest, zipfile
from pathlib import Path
from unittest.mock import patch
import build, service, app
import offline
from datetime import datetime, timezone, timedelta


class Packaging(unittest.TestCase):
    def test_whitelist_and_reproducibility(self):
        real=zipfile.ZipFile.open
        opened=[]
        def guarded(z,name,*a,**kw):
            self.assertIn(name[len(build.PREFIX):],build.PUBLIC)
            self.assertFalse(build.FORBIDDEN.search(name))
            opened.append(name)
            return real(z,name,*a,**kw)
        with tempfile.TemporaryDirectory() as folder, patch.object(zipfile.ZipFile,'open',guarded):
            dest=Path(folder)/'test'
            build.build(dest)
            self.assertEqual(len(opened),529)
            self.assertEqual(len(set(opened)),529)
            self.assertEqual(list((dest/'data/run_data').iterdir()),[])
            files=build.PUBLIC|{'manager.js','catalog.json','manager-defaults.json'}
            build.verify(dest,files)
            build.verify(service.PRO,files)
            for p in files:
                self.assertEqual((dest/p).read_bytes(),(service.PRO/p).read_bytes(),p)
            with self.assertRaises(FileExistsError):
                build.build(dest)
            (dest/'data/run_data/unexpected').touch()
            with self.assertRaises(ValueError):
                build.verify(dest,files)

    def test_local_planner_is_reproducible(self):
        # Verify the installed public data and rebuild the entry without the source archive.
        self.assertEqual(build.catalog(service.PRO), build.load(service.PRO/'catalog.json'))
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder)
            (target/'lib').mkdir()
            for name in ('constants','utils','calculator','plannerContract','cultivationPlanner',
                         'plannerRunner','resinInventory'):
                library = Path('lib')/(name+'.js')
                (target/library).write_bytes((service.PRO/library).read_bytes())
            build.bundle(target)
            self.assertEqual((target/'manager.js').read_bytes(), (service.PRO/'manager.js').read_bytes())

    def test_injected_archive_member_never_opened(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'fake.zip'
            with zipfile.ZipFile(path,'w') as z:
                z.writestr(build.PREFIX+'../outside.txt','fake')
            with self.assertRaises(ValueError):
                build.export(Path(folder)/'copy',path)
            self.assertFalse((Path(folder)/'outside.txt').exists())

    def test_defaults(self):
        cfg=build.load(service.PRO/'manager-defaults.json')
        self.assertEqual(cfg['plannerStygianResinMode'],'specified')
        for k in ('plannerArtifactAutoUpgrade','plannerArtifactAutoRecycle','plannerArtifactRuntimeEnabled',
                  'plannerNetworkEnabled','plannerExtraResinEnabled','plannerStygianExhaustUseTransientResin',
                  'plannerStygianExhaustUseFragileResin','plannerStygianAutoArtifactSalvage'):
            self.assertIs(cfg[k],False)
        self.assertEqual(build.load(service.PRO/'manifest.json')['main'],'manager.js')

    def test_no_protected_members(self):
        for s in ['data/mhy_device_fp.json','data/mhy_device_id.json','data/mhy_example.json',
                  'data/user_settings.json','data/run_data/example','DATA/RUN_DATA/x']:
            self.assertTrue(build.FORBIDDEN.search(s))
            self.assertNotIn(s,build.PUBLIC)


class Flow(unittest.TestCase):
    def test_queue_stops_on_missing_conflicting_or_replayed_receipt(self):
        data=dict(report=dict(plan=dict(mode='grow',resin='original')))
        good=dict(id='first',status='verified-spend',resin='original',
                  delta=dict(original=40,condensed=0,fragile=0,transient=0))
        for bad in [good,dict(good,id='second',delta={}),dict(good,id='second',resin='condensed'),
                    dict(good,id='second',resin_uncertain=True),
                    dict(good,id='second',delta=dict(good['delta'],original=39)),
                    dict(good,id='second',delta=dict(good['delta'],fragile=True)),
                    *[service.Failure(k) for k in ('RESIN_UNCERTAIN','SPEND_MISMATCH','OCR_AFTER','RESIN_REGEN_POSSIBLE')]]:
            with patch.object(service,'single',side_effect=[good,bad]) as run, \
                 patch.object(service.ctypes.windll.user32,'GetAsyncKeyState',return_value=0), \
                 self.assertRaises(service.Failure) as error:
                service.run_steps(data,0,4,[dict(kind='collection')])
            diagnosis=error.exception.diagnosis
            self.assertEqual((diagnosis['kind'],diagnosis['step']),('resin_uncertain',2))
            self.assertFalse(diagnosis['safe_to_retry'])
            self.assertEqual((run.call_count,diagnosis['max_retries']),(2,0))

    def test_collection_cannot_retry_without_zero_delta(self):
        route=dict(kind='collection',material='天云草实')
        for delta in [None,{},dict(original=1,condensed=0,fragile=0,transient=0)]:
            error=service.Failure('PATH_STUCK')
            error.evidence=dict(stage='evidence',task=route,dispatched=True,delta=delta)
            result=service.failure_diagnosis(error,route)
            self.assertEqual(result['kind'],'resin_uncertain')
            self.assertFalse(result['safe_to_retry'])

    def test_manual_stock(self):
        self.assertEqual(app.inventory('天云草实=4，摩拉=200'),{'天云草实':4,'摩拉':200})
        for text in ['摩拉=-4','摩拉=1，摩拉=2','摩拉:假']:
            with self.assertRaises(ValueError):
                app.inventory(text)

    def test_disconnected(self):
        with patch.object(service,'health',return_value={'blocks':['未连接']}),\
             patch.object(service,'record') as sink,patch.object(service,'engine') as api:
            with self.assertRaisesRegex(ValueError,'未连接'):
                service.single({},0)
            api.assert_not_called()
            report=sink.call_args.args[0]
            self.assertEqual(report['status'],'blocked')
            self.assertFalse(report['dispatched'])

    def test_transport_and_report_both_required(self):
        req=dict(id='unique',task={'kind':'domain'},input={'condensed':False})
        report=dict(id='unique',task=req['task'],status='verified-spend',action='single',stage='done',
                    dispatched=True,resin='original',delta=dict(original=40,condensed=0,fragile=0,transient=0))
        job=dict(id=7,kind='javascript',running=False,cancelled=False,problem=False,results=[{'status':'succeeded'}])
        self.assertEqual(service.validate_result(report,job,7,req),report)
        for kind,cost,wrong in [('domain',40,20),('stygian',20,40)]:
            request=dict(req,task=dict(kind=kind))
            receipt=dict(report,task=request['task'],delta=dict(report['delta'],original=cost))
            self.assertEqual(service.validate_result(receipt,job,7,request),receipt)
            with self.assertRaises(service.Failure):
                service.validate_result(dict(receipt,delta=dict(receipt['delta'],original=wrong)),job,7,request)
        for bad in [{},dict(report,id='old'),dict(report,delta={}),dict(report,status='planned')]:
            with self.assertRaises(ValueError):
                service.validate_result(bad,job,7,req)
        for bad in [None,dict(job,id=3),dict(job,cancelled=True),dict(job,results=[]),dict(job,problem=True)]:
            with self.assertRaises(ValueError):
                service.validate_result(report,bad,7,req)

    def test_error_mapping_and_strict_receipts(self):
        req=dict(id='current',task={'kind':'domain'},input={'condensed':True})
        job=dict(id=7,kind='javascript',running=False,cancelled=False,problem=False,results=[{'status':'succeeded'}])
        result=dict(id='current',action='single',task=req['task'],stage='done',status='verified-spend',
                    dispatched=True,resin='condensed',delta=dict(original=0,condensed=1,fragile=0,transient=0))
        for code,changes in [('REQUEST_MISMATCH',dict(id='other')),
                             ('RESIN_UNCERTAIN',dict(code='resin_uncertain')),
                             ('REPORT_INVALID',dict(delta=dict(result['delta'],condensed=True))),
                             ('OCR_AFTER',dict(status='failed',code='OCR_AFTER')),
                             ('RESIN_REGEN_POSSIBLE',dict(status='failed',code='RESIN_REGEN_POSSIBLE')),
                             ('JOB_FAILED',dict(status='failed',code='private'))]:
            with self.assertRaises(service.Failure) as error:
                service.validate_result(dict(result,**changes),job,7,req)
            self.assertEqual(error.exception.code,code)
            self.assertNotIn('private',str(error.exception))
        with patch.object(service,'command',side_effect=service.subprocess.TimeoutExpired('node',8)):
            with self.assertRaises(service.Failure) as error:
                service.engine(op='ipc',sid='fake')
            self.assertEqual(error.exception.code,'PIPE_TIMEOUT')
        with patch.object(service,'command',return_value='{"error":"private","code":"PIPE_DISCONNECTED"}'):
            with self.assertRaises(service.Failure) as error:
                service.engine(op='ipc',sid='fake')
            self.assertEqual(error.exception.code,'PIPE_DISCONNECTED')
            self.assertNotIn('private',str(error.exception))

    def test_ambiguous_dispatch_never_retries_or_claims_success(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp).resolve()
            scripts=root/'User/JsScript'
            scripts.mkdir(parents=True)
            task=dict(kind='domain',domain='堇色之庭',row=3,group='天光')
            preview=dict(input={'condensed':False},cfg={},report=dict(plan=dict(tasks=[task],resin='original')))
            env=dict(root=root,pid=14,sid='fake',blocks=[])
            for code in ['JOB_INVALID','PIPE_TIMEOUT','JOB_CHANGED','REPORT_INVALID','JOB_TIMEOUT']:
                calls=[]
                def fake(**kw):
                    if 'input' in kw:
                        return preview
                    if 'script' in kw:
                        calls.append(kw['script'])
                        if code=='PIPE_TIMEOUT':
                            raise service.Failure(code)
                        return {'job':{'id':True if code=='JOB_INVALID' else 7}}
                    return dict(processId=14,job=dict(id=8 if code=='JOB_CHANGED' else 7,running=False))
                with patch.object(service,'health',return_value=env), patch.object(service,'record') as sink, \
                     patch.object(service,'engine',side_effect=fake), patch.object(service.time,'sleep'), \
                     patch.object(service.time,'monotonic',side_effect=[0,901] if code=='JOB_TIMEOUT' else [0,1,2]):
                    with self.assertRaises(service.Failure) as error:
                        service.single(preview,0)
                    self.assertEqual(error.exception.code,code)
                    self.assertEqual(len(calls),1)
                    report=sink.call_args.args[0]
                    self.assertEqual(report['id'],error.exception.request_id)
                    self.assertEqual(calls,['GIManager_'+report['id']])
                    self.assertEqual(report['status'],'unconfirmed')
                    self.assertEqual(report['code'],code)
                    self.assertEqual(list(scripts.iterdir()),[])

    def test_offline_health_and_examples(self):
        with patch.object(service,'windows',return_value=dict(exe=None,pid=None,hwnd=0,sid='invalid',version='')), \
             patch.object(service,'game_info',return_value=(None,None)), patch.object(service,'engine',return_value={}), \
             patch.object(service,'command',return_value=''):
            self.assertTrue(service.health()['blocks'])
        for text in ['雷神从70级升到90级，天赋166到199，武器渔获90级',
                     '剧诗备战：香菱从60级到80级天赋188；行秋80级天赋188','幽境困难一轮']:
            result=service.engine(text=text)
            self.assertTrue(app.summary(result['report']['plan']))
            self.assertEqual(result['report']['status'],'planned')

    def test_one_shot_deployment_in_sandbox(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp).resolve()
            scripts=root/'User/JsScript'
            scripts.mkdir(parents=True)
            task={'kind':'domain','domain':'堇色之庭','row':3,'group':'天光'}
            preview={'input':{'condensed':False},'cfg':{},'report':{'plan':{'tasks':[task],'resin':'original'}}}
            env={'root':root,'pid':14,'sid':'fake','blocks':[]}
            calls=[]
            def engine(**kw):
                if 'input' in kw:
                    return preview
                if 'script' in kw:
                    path=scripts/kw['script']
                    calls.append(path)
                    self.assertFalse((path/'main.js').exists())
                    self.assertFalse((path/'data').exists())
                    req=build.load(path/'request.json')
                    self.assertEqual(req['approvedResin'],'original')
                    self.assertEqual(req['task'],task)
                    build.save(path/'report.json',dict(id=req['id'],action='single',status='verified-spend',
                        stage='done',task=task,resin='original',dispatched=True,
                        delta=dict(original=40,condensed=0,fragile=0,transient=0)))
                    return {'job':{'id':7}}
                return {'processId':14,'job':dict(id=7,kind='javascript',running=False,cancelled=False,
                        problem=False,results=[{'status':'succeeded'}])}
            with patch.object(service,'health',return_value=env), patch.object(service,'record'), \
                 patch.object(service,'engine',side_effect=engine), patch.object(service.time,'sleep'):
                self.assertEqual(service.single(preview,0)['status'],'verified-spend')
                self.assertEqual(len(calls),1)
                self.assertEqual(list(scripts.iterdir()),[])

    def test_gui_preview_and_consent_reset(self):
        w=app.tk.Tk()
        w.withdraw()
        self.addCleanup(w.destroy)
        with patch.object(service,'health',return_value={'lines':['未连接'],'blocks':['未连接']}):
            ui=app.App(w)
            ui.preview()
            self.assertTrue(ui.go_btn.instate(['disabled']))
            with patch.object(app.messagebox,'askokcancel',return_value=True), patch.object(service,'record') as sink:
                ui.save()
                self.assertEqual(sink.call_args.args[0]['status'],'planned')
            self.assertEqual(ui.cost.get(),'1 次 · 40 原粹')
            ui.condensed.set(True)
            self.assertIn('等值 60 原粹',ui.cost.get())
            self.assertIsNone(ui.data)
            self.assertTrue(ui.save_btn.instate(['disabled']))


class Offline(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
        directory=patch.object(offline,'local_dir',side_effect=lambda name:self.root/name)
        directory.start()
        self.addCleanup(directory.stop)
        self.db=build.load(service.PRO/'catalog.json')
        self.now=datetime.now(timezone.utc).replace(microsecond=0)
        self.dates=dict(Begin=(self.now-timedelta(hours=1)).isoformat(),End=(self.now+timedelta(days=1)).isoformat())
        self.row=dict(self.db['theater'][-1],**self.dates)
        self.src=self.root/'import.json'

    def test_group_is_disabled_and_separate(self):
        group=offline.group_template()
        path=offline.export_group(group)
        self.assertEqual(path.parent,self.root/'output')
        self.assertEqual(build.load(path),group)
        self.assertFalse(group['config']['enableShellConfig'])
        project=group['projects'][0]
        self.assertEqual((project['type'],project['status'],project['runNum']),('Javascript','Disabled',1))
        self.assertEqual(project['allowJsHTTPHash'],'')
        self.assertEqual(project['jsScriptSettingsObject'],build.load(service.PRO/'manager-defaults.json'))
        project['status']='Enabled'
        with self.assertRaises(ValueError):
            offline.export_group(group)

    def test_import_and_recheck(self):
        build.save(self.src,[self.row])
        offline.import_schedule(self.src)
        data=service.engine(text='剧诗备战',roster={'香菱':80,'行秋':65})
        self.assertIn('行秋 65级 → 70级',' '.join(data['report']['plan']['notes']))
        with patch.object(service,'record') as record:
            service.save_plan(data)
            record.assert_called_once()
        build.save(self.root/'schedules/theater.json',[dict(self.row,Elements=[1,2,99])])
        warnings=[]
        self.assertEqual(offline.overrides(warnings)['theater'],[])
        self.assertIn('无效',warnings[0])
        with patch.object(service,'record'), self.assertRaisesRegex(ValueError,'计划已变化'):
            service.save_plan(data)

    def test_invalid_import_preserves_previous(self):
        build.save(self.src,[self.row])
        offline.import_schedule(self.src)
        for changes in [dict(End=self.now.isoformat()),dict(End=self.row['Begin']),dict(Id=True),
                        dict(Begin='2025-02-29T12:00:00Z'),dict(Begin='2026-01-01T00:00:00'),
                        dict(Elements=[True,4,5]),dict(Elements=[1,4,5]),dict(Elements=[2,2,5]),
                        dict(InitialAvatars=[1]*6),dict(SpecialAvatars=[1,2,3,4]),dict(extra=True)]:
            build.save(self.src,[dict(self.row,**changes)])
            with self.subTest(changes=changes),self.assertRaises(ValueError):
                offline.import_schedule(self.src)
        build.save(self.src,[self.row,dict(self.row,Id=39)])
        with self.assertRaisesRegex(ValueError,'重叠'):
            offline.import_schedule(self.src)
        self.src.write_text('[{"Id":1,"Id":2}]',encoding='utf8')
        with self.assertRaisesRegex(ValueError,'重复'):
            offline.import_schedule(self.src)
        self.assertEqual(offline.overrides(),{'theater':[self.row]})

    def test_hard_import_requires_outbreak(self):
        build.save(self.src,[dict(self.db['hard'][-1],**self.dates)])
        offline.import_schedule(self.src)
        # Keep the no-outbreak case independent of the current public calendar.
        build.save(self.root/'schedules/windows.json',self.db['windows'][-1:])
        self.assertFalse(service.engine(text='幽境困难')['report']['plan']['tasks'])
        wrapper=build.load(service.PRO/'data/HardChallengeSchedule.json')
        window=dict(self.db['windows'][-1],**self.dates)
        wrapper['schedules']=[dict(window,WindowKind='other')]
        build.save(self.src,wrapper)
        with self.assertRaises(ValueError):
            offline.import_schedule(self.src)
        wrapper['schedules']=[window]
        build.save(self.src,wrapper)
        offline.import_schedule(self.src)
        data=service.engine(text='幽境困难')
        self.assertEqual(len(data['report']['plan']['tasks']),1)
        self.assertEqual(data['report']['plan']['budget']['round']['resin'],20)
        self.assertFalse(data['report']['dispatched'])

    def test_health_client_and_resources(self):
        self.root = self.root.resolve()
        (self.root/'BetterGI.exe').touch()
        marker = self.root/'BGI_MCP/server/control.mjs'
        marker.parent.mkdir(parents=True)
        marker.touch()
        info=dict(exe=str(self.root/'BetterGI.exe'),runningPath=str(self.root/'BetterGI.exe'),
                  pid=7,hwnd=1,sid='fake',version='test')
        state=dict(processId=7,gameAttached=True,elevated=True,inputBlocked=False,taskRunning=False,
                   actionsAllowed=True,accessLevel='full')
        def health(size):
            with patch.object(service,'windows',return_value=info),patch.object(service,'engine',return_value=state), \
                 patch.object(service,'game_info',return_value=(size,2)),patch.object(service.shutil,'which',return_value=True), \
                 patch.object(service,'command',return_value='v22.0.0'):
                return service.health()
        missing=health((1920,1080))
        for name in ['地方特产','敌人与魔物','战斗策略']:
            self.assertIn('缺少'+name,' '.join(missing['lines']))
        self.assertEqual(len(missing['blocks']),1)
        for row in missing['checks']:
            self.assertEqual(row['required'],row['item'] not in
                ('本机环境','.NET 8 桌面运行时','地方特产路线','敌人与魔物路线'))
        for name in ['AutoFight/team.txt','AutoPathing/地方特产/a.json','AutoPathing/敌人与魔物/b.json']:
            path=self.root/'User'/name
            path.parent.mkdir(parents=True,exist_ok=True)
            path.touch()
        for size in [(1920,1080),(2560,1440),(3840,2160)]:
            result=health(size)
            self.assertFalse(result['blocks'])
            self.assertEqual('无边框' in ' '.join(result['lines']),size[1]>1080)
        for size in [None,(0,0),(1280,720),(1920,1200),(3840,2159)]:
            self.assertTrue(health(size)['blocks'])
        with patch.object(service.ctypes.windll.user32,'IsIconic',return_value=1):
            result=health((1920,1080))
            self.assertIn('WINDOW_MINIMIZED',[r.get('code') for r in result['checks']])
        result=health((1920,1200))
        self.assertIn('RESOLUTION_INVALID',[r.get('code') for r in result['checks']])
        info['hwnd']=0
        self.assertTrue(health((3840,2160))['blocks'])

    def test_ui_nonblocking_warning_and_roster_invalidation(self):
        w=app.tk.Tk()
        w.withdraw()
        self.addCleanup(w.destroy)
        ui=app.App(w)
        plan=dict(mode='grow',goals=[],gaps=[],notes=[],tasks=[dict(kind='domain',domain='测试',group='测试')])
        with patch.object(service,'engine',return_value={'report':{'plan':plan}}), \
             patch.object(service,'health',return_value={'lines':['高分辨率兼容性提示'],'blocks':[]}) as health:
            ui.preview()
            self.assertFalse(ui.go_btn.instate(['disabled']))
            health.return_value['blocks']=['无有效客户区']
            ui.preview()
            self.assertTrue(ui.go_btn.instate(['disabled']))
            self.assertIsNotNone(ui.data)
            with patch.object(app.simpledialog,'askstring',return_value='行秋=75'):
                ui.edit_roster()
            self.assertIsNone(ui.data)
            self.assertEqual(ui.roster,'行秋=75')
            ui.preview_group()
            dialog=next(child for child in w.winfo_children() if isinstance(child,app.tk.Toplevel))
            self.assertIn('配置组',dialog.title())
            dialog.destroy()


if __name__=='__main__':
    unittest.main()

