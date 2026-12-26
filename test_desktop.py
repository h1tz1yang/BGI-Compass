"""Serial HTTP regression tests. Never contact a game, MCP or a real export directory."""
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import re
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

import desktop
import offline
import service


class Web(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.enterContext(patch.object(Path, 'home', return_value=self.root))
        self.enterContext(patch.object(offline, 'local_dir', side_effect=lambda name: self.root/name))
        self.health = self.enterContext(patch.object(service, 'health', return_value={
            'checks':[], 'blocks':[], 'sid':'never-send-this', 'root':'not-for-browser'}))
        self.single = self.enterContext(patch.object(service, 'single', return_value={
            'id':'a'*32, 'status':'verified-spend', 'resin':'condensed',
            'delta':dict(original=0,condensed=1,fragile=0,transient=0)}))
        self.record = self.enterContext(patch.object(service, 'record'))
        self.srv = desktop.Server()
        self.start = self.srv.start_token
        self.thread = threading.Thread(target=self.srv.run)
        self.thread.start()
        self.addCleanup(self.stop)
        self.key = desktop.request(self.srv, 'start', self.start)[1]['session']

    def stop(self):
        if self.thread.is_alive():
            self.srv.stop = True
        self.thread.join(3)
        self.srv.server_close()
        self.assertFalse(self.thread.is_alive())

    def api(self, name, body=None, expected=200, **headers):
        code, data = desktop.request(self.srv, name, self.key, body, **headers)
        self.assertEqual(code, expected, data)
        return data

    def preview(self, expected=200, **changes):
        body = dict(text=desktop.EXAMPLE, owned={}, roster={}, inspect=True, condensed=False)
        return self.api('preview', {**body, **changes}, expected)

    def test_loopback_and_authentication(self):
        self.assertEqual(self.srv.server_address[0], '127.0.0.1')
        self.assertNotEqual(self.start, self.key)
        for name,key in [('start',self.start),('info',self.start),('info',''),('info','invalid')]:
            self.assertEqual(desktop.request(self.srv, name, key)[0], 403)
        for headers in [{'Origin':'null'}, {'Origin':'http://localhost'}, {'Origin':''},
                        {'Host':'evil.invalid'}, {'Sec-Fetch-Site':'cross-site'}, {'Content-Type':'text/plain'}]:
            self.api('info', expected=403, **headers)
        for path in ['/../service.py','/Pro/catalog.json','/api/execute','/output/','/ui/desk.js']:
            self.assertEqual(desktop.request(self.srv,path)[0],404)
        self.assertEqual(desktop.request(self.srv,'/',Host='other')[0],404)
        self.api('preview',b'{"text":"one","text":"two"}',400)
        self.api('preview',b' '*65537,400)
        self.single.assert_not_called()

    def test_public_image_allowlist(self):
        status, raw = desktop.request(self.srv, '/icon/manifest.json')
        self.assertEqual(status, 200)
        public = json.loads(raw)
        self.assertEqual(set(public), {'avatars','weapons','materials','elements'})
        self.assertEqual(set(public['avatars']), set(self.api('info')['names']))
        self.assertNotIn('hutao_cache', str(public))
        allowed = ['/asset/resin_inventory/original_resin.png', '/asset/resin_inventory/condensed_resin.png']
        name = public['avatars']['雷电将军']['file']
        if name:
            allowed.append('/icon/'+name)
        for path in allowed:
            code, png = desktop.request(self.srv, path)
            self.assertEqual(code, 200)
            self.assertTrue(png.startswith(b'\x89PNG\r\n\x1a\n'))
            self.assertEqual(desktop.request(self.srv, path, **{'Sec-Fetch-Site':'cross-site'})[0], 404)
        for path in ['/asset/resin_inventory/fragile_resin.png','/asset/boss/../box.png',
                     '/icon/../Pro/data/run_data/', '/asset/%2e%2e%2fdata%2fhutao_cache/CHS/Material.json',
                     '/icon/%2E%2E%5CPro%5Ccatalog.json', '/icon/UI_ItemIcon_999999999.png',
                     '/icon/manifest.json/..','/icon/manifest.json%00.png','/asset/box.png',
                     '/icon/../desktop.py','/asset//boss/wolf.png','/icon/theme.txt']:
            self.assertEqual(desktop.request(self.srv, path)[0],404,path)
        fake = self.root/'public.png'
        fake.write_bytes(b'not a png')
        with patch.dict(desktop.PUBLIC_ICONS, {'/icon/test.png':fake}):
            self.assertEqual(desktop.request(self.srv, '/icon/test.png')[0], 404)
            fake.write_bytes(b'\x89PNG\r\n\x1a\n')
            (self.root/'link.png').hardlink_to(fake)
            self.assertEqual(desktop.request(self.srv, '/icon/test.png')[0], 404)

    def test_workspace_restart_order_and_safety(self):
        first = self.preview(text=desktop.EXAMPLE+'；香菱80级',owned={'天云草实':12},
                             roster={'行秋':75},condensed=True)
        self.api('theme', {'value':'dark'})
        path = self.root/'state/workspace.json'
        self.assertEqual(self.srv.desk.workspace.path,path)
        saved = desktop.load(path)
        self.assertEqual(set(saved),{'version','goals','owned','roster','theme','onboardingDone','accountChars','lastSync','goodStamp'})
        self.assertEqual(saved['goals'][0]['weapon']['name'],'渔获')
        for key in ('condensed','approval','ticket','session','sid','cfg','text'):
            self.assertNotIn(key,path.read_text('utf8'))
        self.srv.desk = desktop.Desk()
        self.assertEqual(self.api('info')['workspace'],saved)
        restored = self.api('restore')
        self.assertEqual(restored['plan']['resin'],'original')
        self.assertTrue(restored['reason'])
        self.assertNotEqual(restored['ticket'],first['ticket'])
        self.assertEqual(next(r['owned'] for r in restored['plan']['gaps'] if r['name']=='天云草实'),12)
        self.api('workspace',{'owned':{'天云草实':18},'roster':{'行秋':76}})
        self.assertEqual(self.api('save',{'ticket':restored['ticket']},400)['code'],'STALE_PREVIEW')
        order = ['香菱','雷电将军']
        for bad in [['香菱'],['香菱','香菱'],['香菱',True],['香菱','未知']]:
            self.api('reorder',{'order':bad},400)
        result = self.api('reorder',{'order':order})
        self.assertEqual(result['plan']['resin'],'original')
        self.assertEqual([g['priority'] for g in result['plan']['goals']],[0,1])
        rows = json.loads(self.srv.desk.data['cfg']['plannerCharacters'])
        self.assertEqual([r['characterName'] for r in rows],order)
        self.assertEqual([g['name'] for g in desktop.load(path)['goals']],order)
        self.api('clear')
        self.assertEqual(desktop.load(path)['goals'],[])
        self.assertEqual(desktop.load(path)['owned'],{'天云草实':18})
        self.assertEqual(desktop.load(path)['roster'],{'行秋':76})
        self.single.assert_not_called()

    def test_onboarding_legacy_and_strict_boolean(self):
        self.assertIs(self.api('info')['workspace']['onboardingDone'], False)
        self.api('workspace',dict(owned={'摩拉':123}))
        path = self.srv.desk.workspace.path
        saved = desktop.load(path)
        del saved['onboardingDone']
        path.write_text(json.dumps(saved), encoding='utf8')
        self.srv.desk = desktop.Desk()
        self.assertFalse(self.srv.desk.workspace.recovered)
        self.assertIs(self.api('info')['workspace']['onboardingDone'],False)
        self.api('workspace',dict(onboardingDone=True))
        self.srv.desk = desktop.Desk()
        self.assertIs(self.api('info')['workspace']['onboardingDone'],True)
        self.assertEqual(self.api('info')['workspace']['owned'],{'摩拉':123})
        for value in (0,1,'true',None,[],{}):
            self.api('workspace',dict(onboardingDone=value),400)
            with self.assertRaises(ValueError):
                self.srv.desk.workspace.validate(dict(saved,onboardingDone=value))
        self.api('workspace',dict(onboardingDone=True,owned={}),400)
        self.assertIs(desktop.load(path)['onboardingDone'],True)

    def test_workspace_corruption_and_atomic_write(self):
        self.preview(inspect=False)
        path = self.root/'state/workspace.json'
        original = path.read_bytes()
        for bad in [{'owned':{'假材料':1}}, {'owned':{'摩拉':True}}, {'roster':{'行秋':0}},
                    {'roster':{'未收录':1}}, {'condensed':True}, {'goals':[]}, {'token':'bad'}]:
            self.api('workspace',bad,400)
        self.api('theme',{'value':'invalid'},400)
        self.assertEqual(path.read_bytes(),original)
        with patch.object(Path,'replace',side_effect=OSError('private')):
            error = self.api('theme',{'value':'dark'},500)
            self.assertEqual(error['code'],'IO_FAILURE')
            self.assertNotIn('private',str(error))
        self.assertEqual(path.read_bytes(),original)
        self.assertEqual(list(path.parent.glob('*.tmp')),[])
        self.assertEqual(self.api('info')['theme'],'system')
        data = json.loads(original)
        goal = data['goals'][0]
        for bad in [b'{',b'{"version":1,"version":1}',b'\xff',
                    json.dumps(dict(data,condensed=True)).encode(),
                    json.dumps(dict(data,goals=[dict(goal,token='bad')])).encode(),
                    json.dumps(dict(data,goals=[dict(goal,weapon={**goal['weapon'],'from':True})])).encode(),
                    json.dumps(dict(data,goals=[dict(goal,talents=[1,1,False])])).encode()]:
            path.write_bytes(bad)
            self.srv.desk = desktop.Desk()
            info = self.api('info')
            self.assertTrue(info['recovered'])
            self.assertEqual(info['workspace'],dict(version=1,goals=[],owned={},roster={},accountChars={},theme='system',onboardingDone=False,lastSync=0,goodStamp=0))
            self.assertEqual(path.read_bytes(),bad)
        self.api('theme',{'value':'dark'})
        self.assertEqual(desktop.load(path)['theme'],'dark')
        self.assertFalse(self.api('info')['recovered'])

    def test_smoke_uses_its_own_temporary_workspace(self):
        self.api('theme',{'value':'dark'})
        path = self.srv.desk.workspace.path
        before = path.read_bytes()
        with desktop.Server(smoke=True) as probe:
            isolated = probe.desk.workspace.path
            self.assertNotEqual(isolated,path)
            self.assertEqual(probe.desk.workspace.data['theme'],'system')
            probe.desk.preview(dict(text=desktop.EXAMPLE,owned={},roster={},inspect=True,condensed=False))
            self.assertTrue(isolated.is_file())
            self.health.assert_not_called()
        self.assertFalse(isolated.exists())
        self.assertEqual(path.read_bytes(),before)

    def test_multicharacter_display_breakdown(self):
        result = self.preview(text='雷神90级；香菱80级',inspect=False)
        self.assertEqual(len(result['breakdown']),2)
        for row in result['plan']['gaps']:
            self.assertEqual(row['need'],sum(item['need'] for group in result['breakdown']
                                            for item in group if item['name']==row['name']))

    def test_setup_routes_enforce_session_and_schema(self):
        with patch.object(service,'windows',side_effect=AssertionError('no real installs')), \
                patch.object(offline,'refresh_schedule',side_effect=AssertionError('no network')):
            for action in ('mcp_launch','mcp_status','mcp_frame','resource_preview','resource_import','good','schedule_refresh'):
                self.api(action,{},403,Origin='null')
                self.assertEqual(desktop.request(self.srv,action,self.start)[0],403)
            for action in ('mcp_launch','mcp_status','mcp_frame','resource_preview','good','schedule_refresh'):
                self.api(action,dict(path='../bad'),400)
            content = '{"format":"GOOD","materials":{"Mora":7}}'
            self.assertEqual(self.api('good',dict(content=content+' '*70000))['items'],{'摩拉':7})
            self.api('good',dict(content=content+' '*(2*1024*1024)),400)
            self.assertEqual(self.api('info')['workspace']['owned'],{})

    def test_pipe_probe_is_local_and_does_not_reset_preview(self):
        ticket = self.preview(inspect=False)['ticket']
        self.assertEqual(self.api('mcp_status'), {'available': False})
        self.api('mcp_status', dict(sid='S-1-0-0'),400)
        self.assertEqual(self.srv.desk.ticket,ticket)
        self.health.assert_not_called()
        with patch.object(service.ctypes.windll.kernel32,'WaitNamedPipeW',return_value=1) as probe:
            self.assertFalse(service.pipe_available('../fake'))
            self.assertTrue(service.pipe_available('S-1-0-0'))
            probe.assert_called_once_with(r'\\.\pipe\BetterGI.v2.user-S-1-0-0.control',1)

    def test_static_ids_and_lifecycle(self):
        html, css, js = [desktop.request(self.srv,path)[1].decode() for path in desktop.FILES]
        ids = re.findall(r' id="([^"]+)"', html)
        self.assertEqual(len(set(ids)),len(ids))
        self.assertFalse(set(re.findall(r"\$\('([^']+)'\)",js))-set(ids))
        self.assertNotRegex(html+css+js,r'https?://|\.innerHTML|(?:alert|confirm)\(')
        self.api('leave')
        self.assertLess(self.srv.deadline-time.monotonic(),11)
        self.api('ping')
        self.assertGreater(self.srv.deadline-time.monotonic(),150)
        self.api('exit')
        self.thread.join(2)
        self.assertFalse(self.thread.is_alive())

    def test_offline_and_stock(self):
        info = self.api('info')
        self.assertIn('行秋',info['names'])
        self.assertEqual(len(info['schedules']),3)
        result = self.preview(inspect=False,owned={'天云草实':20})
        self.health.assert_not_called()
        self.assertEqual(result['plan']['resin'],'original')
        self.assertTrue(result['reason'])
        row = next(x for x in result['plan']['gaps'] if x['name']=='天云草实')
        self.assertEqual(row['gap'],row['need']-20)
        self.api('save',dict(ticket=result['ticket']))
        self.record.assert_called_once()
        self.api('prepare',dict(ticket=result['ticket'],index=0),400)
        for bad in [dict(condensed=1),dict(op='ipc'),dict(input={}),dict(owned={'天云草实':-1}),
                    dict(owned={'天云草实':True}),dict(condensed=True,inspect=False),dict(owned={'假材料':1})]:
            self.preview(400,**bad)
        self.api('save',dict(ticket=result['ticket']),400)

    def test_environment_blocks_and_privacy(self):
        self.health.return_value.update(blocks=['未连接'],checks=[dict(item='BetterGI-MCP',state='block')])
        result = self.preview()
        self.assertEqual(result['reason'],'未连接 BetterGI-MCP')
        self.assertNotIn('never-send-this',str(result))
        self.assertNotIn('not-for-browser',str(result))
        self.assertNotIn('cfg',result)
        self.api('prepare',dict(ticket=result['ticket'],index=0),400)
        self.health.side_effect = OSError('private')
        result = self.preview()
        self.assertTrue(result['reason'])
        self.assertNotIn('private',str(result))
        self.single.assert_not_called()

    def test_stygian_single_claim_limits(self):
        now=datetime.now(timezone.utc).replace(microsecond=0)
        dates=dict(Begin=(now-timedelta(hours=1)).isoformat(),End=(now+timedelta(hours=1)).isoformat())
        db=desktop.load(service.PRO/'catalog.json')
        schedules={k:[dict(db[k][-1],**dates)] for k in ('hard','windows')}
        with patch.object(offline,'overrides',return_value=schedules):
            for condensed,limit in [(False,20),(True,1)]:
                ticket=self.preview(text='幽境困难',condensed=condensed)['ticket']
                body=dict(ticket=ticket,index=0,rounds=1,collect=False)
                review=self.api('prepare',body)
                self.assertEqual((review['limit'],review['equivalent']),(limit,60 if condensed else 20))
                self.api('prepare',dict(body,rounds=2),400)
        self.single.assert_not_called()

    def test_domain_approval_binds_exact_cost_and_remaining_rounds(self):
        text='香菱90级天赋188；行秋90级天赋188；芭芭拉90级天赋188'
        for n,condensed,limit,equivalent in [(1,False,40,40),(2,False,80,80),(3,False,120,120),
                                             (4,False,160,160),(1,True,1,60)]:
            result=self.preview(text=text,condensed=condensed)
            ticket=result['ticket']
            prepare=dict(ticket=ticket,index=0,rounds=n,collect=False)
            review=self.api('prepare',prepare)
            self.assertEqual((review['limit'],review['equivalent']),(limit,equivalent))
            self.assertEqual(result['plan']['budget']['round']['resin']*n,equivalent)
            review.pop('task')
            self.api('execute',dict(review,ticket=ticket,confirmed=True,equivalent=999),400)
            if condensed:
                self.api('prepare',dict(prepare,rounds=2),400)
            review=self.api('prepare',prepare)
            review.pop('task')
            self.single.reset_mock()
            self.single.side_effect=[dict(id=str(i),status='verified-spend',resin=review['resin'],
                delta=dict(original=0 if condensed else 40,condensed=int(condensed),fragile=0,transient=0))
                for i in range(n)]
            self.api('execute',dict(review,ticket=ticket,confirmed=True))
            self.assertEqual([c.kwargs['remaining_rounds'] for c in self.single.call_args_list],list(range(n,0,-1)))

    def test_one_use_confirmation(self):
        # Pin task availability to avoid a weekday dependency. Dispatch is always mocked.
        with patch.object(service,'engine') as engine:
            def fake(**kwargs):
                plan = dict(mode='grow',resin='condensed' if kwargs['condensed'] else 'original',
                            tasks=[dict(kind='domain',domain='测试',group='材料')])
                return dict(input={'mode':'grow','goals':[{'name':'香菱','from':1,'to':80}]},
                            report=dict(plan=plan),cfg={'locked':True})
            engine.side_effect = fake
            first = self.preview()['ticket']
            self.assertEqual(self.api('prepare',dict(ticket=first,index=0))['limit'],40)
            ticket = self.preview(condensed=True)['ticket']
            self.api('prepare',dict(ticket=first,index=0),400)
            for bad in [True, -1, 1, '0']:
                self.api('prepare',dict(ticket=ticket,index=bad),400)
            def prepare():
                review = self.api('prepare',dict(ticket=ticket,index=0))
                self.assertEqual(review['resin'],'condensed')
                self.assertEqual(review['limit'],1)
                return dict(ticket=ticket,approval=review['approval'],resin='condensed',confirmed=True)
            self.api('execute',dict(ticket=ticket,confirmed=True),400)
            for bad in [dict(confirmed=1),dict(confirmed=False),dict(resin='original'),dict(index=0),dict(approval='fake')]:
                body = prepare()
                self.api('execute',{**body,**bad},400)
                self.api('execute',body,400)
            body = prepare()
            self.srv.desk.approval = (body['approval'],0,0)
            self.api('execute',body,400)
            self.single.assert_not_called()
            valid = prepare()
            self.api('execute',valid)
            self.api('execute',valid,400)
            self.single.assert_called_once()
            self.assertEqual(self.single.call_args.args[0]['cfg'],{'locked':True})
            ticket = self.preview(condensed=True)['ticket']
            failed = prepare()
            self.single.side_effect = service.Failure('PIPE_TIMEOUT',request_id='b'*32)
            error = self.api('execute',failed,400)
            self.assertEqual((error['code'],error['requestId']),('PIPE_TIMEOUT','b'*32))
            self.assertEqual(self.api('execute',failed,400)['code'],'STALE_PREVIEW')
            self.assertEqual(self.single.call_count,2)
            ticket = self.preview()['ticket']
            self.api('health')
            self.api('prepare',dict(ticket=ticket,index=0),400)

    def test_import_strict_and_theater(self):
        now = datetime.now(timezone.utc).replace(microsecond=0)
        source = desktop.load(service.PRO/'catalog.json')['theater'][-1]
        row = dict(source,Begin=(now-timedelta(hours=1)).isoformat(),End=(now+timedelta(hours=1)).isoformat())
        data = self.api('import',dict(content=json.dumps([row])))
        self.assertEqual(data['schedules'][0]['state'],'有效')
        for bad in ['{"version":3,"version":3}',json.dumps([row,row]),json.dumps([dict(row,extra=1)]),
                    json.dumps([dict(row,Begin='2026-01-01')]),' '*524289]:
            self.api('import',dict(content=bad),400)
        self.api('import',dict(path='C:/not-allowed.json'),400)
        self.assertEqual(offline.overrides()['theater'],[row])
        result = self.preview(text='剧诗备战',roster={'香菱':80,'行秋':65})
        self.assertIn('行秋 65级 → 70级',' '.join(result['plan']['notes']))
        self.assertEqual(result['plan']['tasks'],[])
        self.api('prepare',dict(ticket=result['ticket'],index=0),400)
        self.preview(400,text='剧诗备战',condensed=True)
        self.single.assert_not_called()

    def test_schedule_reset_hides_past_and_future_cast(self):
        db = desktop.load(service.PRO/'catalog.json')
        boundary = datetime.fromisoformat('2026-12-28T04:00:00+08:00')
        row = dict(db['theater'][-1],Begin='2026-12-01T04:00:00+08:00',End='2026-12-27T20:00:00Z')
        future = dict(row,Id=row['Id']+1,Begin='2027-01-01T04:00:00+08:00',End='2027-02-01T04:00:00+08:00')
        with patch.object(offline,'overrides',return_value={'theater':[row,future]}):
            self.assertEqual(len(desktop.schedule_status(boundary-timedelta(milliseconds=1))[0]['opening']),6)
            upcoming=desktop.schedule_status(boundary)[0]
            self.assertNotIn('opening',upcoming)
            self.assertEqual(upcoming['begin'],future['Begin'])
        with patch.object(offline,'overrides',return_value={'theater':[row]}):
            expired=desktop.schedule_status(boundary)[0]
            self.assertEqual(expired['state'],'已过期')
            self.assertNotIn('opening',expired)

    def test_import_and_refresh_keep_all_previous_files_on_failure(self):
        db = desktop.load(service.PRO/'catalog.json')
        now = datetime.now(timezone.utc).replace(microsecond=0)
        times = dict(Begin=(now-timedelta(hours=1)).isoformat(),End=(now+timedelta(days=2)).isoformat())
        rows = {k:dict(db[k][-1],**times) for k in offline.LABELS}
        for row in rows.values():
            self.api('import',dict(content=json.dumps([row])))
        folder = self.root/'schedules'
        def snapshot():
            return {p.name:p.read_bytes() for p in folder.iterdir()}
        before = snapshot()
        clash = dict(rows['theater'],SpecialAvatars=rows['theater']['InitialAvatars'][:4])
        self.api('import',dict(content=json.dumps([clash])),400)
        with patch.object(Path,'replace',side_effect=OSError('模拟写入失败')):
            failure = self.api('import',dict(content=json.dumps([dict(rows['hard'],Id=123)])),500)
            self.assertEqual(failure['code'],'IO_FAILURE')
        with patch.object(offline.urllib.request,'build_opener') as opener:
            response = opener.return_value.open.return_value.__enter__.return_value
            response.status = 200
            response.length = 0
            response.read1.side_effect = [b'[{"Id":12,"Id":34}]',b'']
            self.api('schedule_refresh',dict(url='https://example.invalid/data.json'),400)
            response.length = 100
            response.read1.side_effect = [json.dumps([dict(rows['hard'],Id=456)]).encode(),b'']
            self.api('schedule_refresh',dict(url='https://example.invalid/data.json'),400)
        self.assertEqual(snapshot(),before)
        self.assertEqual(offline.overrides(),{k:[v] for k,v in rows.items()})

    def test_export_only_disabled(self):
        self.api('export',expected=400)
        template = self.api('template')
        self.api('export',dict(template={}),400)
        path = Path(self.api('export')['path'])
        self.assertEqual(path.parent,self.root/'output')
        self.assertEqual(desktop.load(path),template)
        self.assertEqual(template['projects'][0]['status'],'Disabled')

    def test_latest_draft_waits_for_recalculation_and_rejects_stale_overwrite(self):
        def draft(revision, count):
            return dict(revision=revision, owned={'摩拉':count}, roster={})
        self.api('workspace',draft(1,100))
        replies = []
        with self.srv.operation:
            writer = threading.Thread(target=lambda: replies.append(
                desktop.request(self.srv,'workspace',self.key,draft(3,300))))
            writer.start()
            self.api('leave')
            self.api('execute',expected=409)
            writer.join(0.2)
            self.assertTrue(writer.is_alive())
        writer.join(3)
        self.assertEqual(replies,[(200,{})])
        self.api('workspace',draft(2,200))
        self.api('workspace',draft(3,100))
        self.api('workspace',draft(True,1),400)
        self.api('workspace',draft(4,-1),400)
        info = self.api('info')
        self.assertEqual(info['workspaceRevision'],3)
        self.assertEqual(desktop.load(self.srv.desk.workspace.path)['owned'],{'摩拉':300})
        self.single.assert_not_called()

    def test_operation_lock(self):
        with self.srv.operation:
            self.api('ping')
            self.api('preview',expected=409)
            self.api('exit',expected=409)
        self.assertFalse(self.srv.stop)
        self.single.assert_not_called()


class BrowserSelection(unittest.TestCase):
    def test_app_window_then_default(self):
        url = 'http://127.0.0.1:1/?token=example'
        with tempfile.TemporaryDirectory() as tmp, patch.object(desktop.os,'getenv',return_value=tmp), \
                patch.object(desktop.subprocess,'Popen') as popen, patch.object(desktop.webbrowser,'open') as fallback:
            desktop.launch(url)
            fallback.assert_called_once_with(url)
            for path in ['Google/Chrome/Application/chrome.exe','Microsoft/Edge/Application/msedge.exe']:
                exe = Path(tmp)/path
                exe.parent.mkdir(parents=True)
                exe.touch()
                desktop.launch(url)
                args = popen.call_args.args[0]
                self.assertEqual(args[0],str(exe))
                self.assertIn('--app='+url,args)
            fallback.assert_called_once()


if __name__ == '__main__':
    unittest.main()
