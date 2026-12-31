"""Isolated desktop setup tests. Only temporary installs and a loopback HTTP fixture."""
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from src import desktop_app as desktop
from src import good
from src import offline
from src import onboarding
from src import service


class Setup(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.object(offline, 'local_dir', side_effect=lambda name:self.root/name))
        self.desk = desktop.Desk()
        self.target, self.src = self.root/'enhanced', self.root/'other'
        self.info = dict(installs=[str(p/'BetterGI.exe') for p in (self.target,self.src)], pid=None)
        self.windows = self.enterContext(patch.object(service, 'windows', return_value=self.info))
        for name in self.info['installs']:
            self.write(Path(name), b'exe')
        self.write(self.target/'BGI_MCP/server/control.mjs')
        self.launch = self.enterContext(patch.object(onboarding.subprocess,'run',
                                                    side_effect=AssertionError('unexpected launch')))

    @staticmethod
    def write(path, value=b'abc'):
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_bytes(value)

    def test_preview_copy_once(self):
        paths = ['User/AutoPathing/地方特产/璃月/材料.json','User/AutoPathing/敌人与魔物/route.JSON',
                 'User/AutoFight/队伍/一.txt','User/AutoFight/二.txt','User/AutoFight/skip.js',
                 'User/AutoPathing/其他/ignore.json']
        for name in paths:
            self.write(self.src/name)
        self.write(self.target/paths[3],b'keep')
        def snapshot(root):
            return {p.relative_to(root):(p.read_bytes(),p.stat().st_mtime_ns) for p in root.rglob('*') if p.is_file()}
        src, dst = snapshot(self.src), snapshot(self.target)
        result = self.desk.action('resource_preview',{})
        self.assertEqual([result[k] for k in ('specialty','enemy','fight','skipped')],[1,1,1,1])
        self.assertEqual(snapshot(self.target),dst)
        body = dict(token=result['token'],confirmed=True)
        self.assertEqual(self.desk.action('resource_import',body),dict(copied=3,skipped=1))
        with self.assertRaises(ValueError):
            self.desk.action('resource_import',body)
        self.assertEqual(src,snapshot(self.src))
        self.assertEqual((self.target/paths[3]).read_bytes(),b'keep')
        self.assertEqual(set(snapshot(self.target))-set(dst),{Path(p) for p in paths[:3]})
        self.assertEqual(self.desk.action('resource_preview',{})['skipped'],4)

    def test_partial_copy_and_race(self):
        relative = 'User/AutoFight/new.txt'
        self.write(self.src/relative)
        destination = self.target/relative
        def copy():
            result = self.desk.action('resource_preview',{})
            return self.desk.action('resource_import',dict(token=result['token'],confirmed=True))
        original = onboarding.shutil.copyfileobj
        def race(reader, writer):
            original(reader,writer)
            self.write(destination,b'arrived')
        with patch.object(onboarding.shutil,'copyfileobj',side_effect=OSError('disk full')):
            with self.assertRaises(OSError):
                copy()
            self.assertEqual(list(destination.parent.iterdir()),[])
        with patch.object(onboarding.shutil,'copyfileobj',side_effect=race):
            self.assertEqual(copy(),dict(copied=0,skipped=1))
        self.assertEqual(destination.read_bytes(),b'arrived')

    def test_unsafe_paths_and_changed_preview(self):
        for name in ('../a.json','User/../../a.json',r'C:\elsewhere\a.txt','x.json:evil','a./b.txt'):
            with self.assertRaises(ValueError):
                onboarding.checked(self.target,Path(name))
        path = 'User/AutoFight/a.txt'
        self.write(self.src/path)
        result = self.desk.action('resource_preview',{})
        with self.assertRaises(ValueError):
            self.desk.action('resource_import',dict(token=result['token'],confirmed=True,target='../bad'))
        result = self.desk.action('resource_preview',{})
        self.write(self.target/path,b'new')
        with self.assertRaisesRegex(ValueError,'文件已变化'):
            self.desk.action('resource_import',dict(token=result['token'],confirmed=True))
        self.assertEqual((self.target/path).read_bytes(),b'new')
        with patch.object(onboarding, 'PROTECTED', self.target):
            self.assertFalse(onboarding.options(self.info)['installed'])
        self.assertFalse(onboarding.options(dict(installs=[self.info['installs'][0]]*2))['canImport'])

    def test_reparse_points(self):
        outside = self.root/'outside'
        self.write(outside/'private.txt')
        # A junction exercises directory reparse-point handling without symbolic-link privileges.
        import _winapi
        folder = self.src/'User/AutoFight'
        folder.mkdir(parents=True)
        _winapi.CreateJunction(str(outside),str(folder/'redirect'))
        self.assertEqual(self.desk.action('resource_preview',{})['fight'],0)
        self.write(folder/'new.txt')
        (self.target/'User').mkdir()
        _winapi.CreateJunction(str(outside),str(self.target/'User/AutoFight'))
        with self.assertRaises(ValueError):
            self.desk.action('resource_preview',{})
        self.assertEqual([p.name for p in outside.iterdir()],['private.txt'])

    def test_launch_and_cancel(self):
        self.launch.side_effect = None
        self.launch.return_value.returncode = 1223
        with self.assertRaisesRegex(ValueError,'取消 Windows 授权'):
            self.desk.action('mcp_launch',{})
        cmd = self.launch.call_args.args[0][-1]
        self.assertIn('Start-Process',cmd)
        self.assertIn('-Verb RunAs',cmd)
        self.assertEqual(self.launch.call_args.kwargs['env']['GI_MCP_EXE'],self.info['installs'][0])
        self.launch.return_value.returncode = 0
        self.assertIn('已请求启动',self.desk.action('mcp_launch',{})['message'])
        self.info['pid']=123
        with self.assertRaisesRegex(ValueError,'已在运行'):
            self.desk.action('mcp_launch',{})
        self.info['installs']=self.info['installs'][1:]
        with self.assertRaisesRegex(ValueError,'未找到'):
            self.desk.action('mcp_launch',{})
        self.assertEqual(self.launch.call_count,2)

    def test_running_standard_and_running_enhanced(self):
        self.info.update(pid=12, runningPath=self.info['installs'][1], sid='mock')
        self.assertTrue(self.desk.action('mcp_launch',{})['conflict'])
        self.info['runningPath'] = self.info['installs'][0]
        self.assertIn('等待连接',self.desk.action('mcp_launch',{})['message'])
        self.assertEqual(self.desk.launch_sid,'mock')
        self.info['runningPath'] = self.info['installs'][1]
        self.assertTrue(self.desk.action('mcp_launch',{})['conflict'])
        self.assertIsNone(self.desk.launch_sid)
        self.launch.assert_not_called()

    def test_health_requires_verified_running_target_and_matching_pid(self):
        enhanced, standard = self.info['installs']
        self.info.update(pid=7,hwnd=0,version='test',sid='mock',exe=standard,runningPath=standard)
        self.write(self.src/'使用说明.html')
        def status():
            env = service.health()
            return next(r for r in env['checks'] if r['item']=='BetterGI-MCP')['state']
        with patch.object(service,'engine',return_value=dict(processId=7)) as engine, \
                patch.object(service,'game_info',return_value=(None,2)),patch.object(service,'command',return_value=''):
            self.assertEqual(status(),'block')
            engine.assert_not_called()
            self.info.update(runningPath=enhanced, installs=[standard])
            self.assertEqual(status(),'ok')
            engine.return_value = dict(processId=8)
            self.assertEqual(status(),'block')
            self.info.update(pid=None)
            self.assertFalse(onboarding.options(self.info)['runningTarget'])
            self.assertEqual(status(),'block')

    def test_missing_materials_and_protected_route_target(self):
        plan = dict(gaps=[dict(category='enemy',name=name,gap=1) for name in ('名刀镡','史莱姆原浆')])
        with patch('src.script_repo.download', side_effect=ValueError):
            result = onboarding.fill(self.info,plan,'enemy')
        self.assertEqual(set(result['missing']),{'名刀镡','史莱姆原浆'})
        for text in ['名刀镡（野伏众）','史莱姆原浆','脚本仓库 → 地图追踪 → 敌人与魔物','订阅']:
            self.assertIn(text,result['message'])
        with patch.object(onboarding,'PROTECTED',self.target):
            with self.assertRaisesRegex(ValueError,'脚本仓库'):
                onboarding.fill(self.info,plan,'enemy')
            with self.assertRaisesRegex(ValueError,'独立'):
                onboarding.Resources.publish((self.target,self.src,[]),{})
        self.assertFalse((self.target/'User').exists())
        for path in ('User/AutoPathing/地方特产/NUL.json','User/AutoPathing/地方特产/a.json:stream'):
            with self.assertRaises(ValueError):
                onboarding.checked(self.target,Path(path))

    def test_read_only(self):
        with self.assertRaisesRegex(service.Failure,'未连接'):
            self.desk.action('mcp_frame',{})
        self.info.update(pid=10,runningPath=self.info['installs'][0],sid='mock',hwnd=1)
        state = dict(processId=10,gameAttached=True)
        frame = dict(image='YWJj',mimeType='image/png')
        with patch.object(service,'engine',side_effect=[state,frame]) as engine, \
                patch.object(service,'game_info',return_value=((1920,1080),2)), \
                patch.object(service.ctypes.windll.user32,'IsIconic',return_value=0):
            self.assertEqual(self.desk.action('mcp_frame',{}),frame)
            self.assertEqual([c.kwargs for c in engine.call_args_list],
                             [dict(op='ipc',sid='mock'),dict(op='ipc',sid='mock',frame=True)])

    def test_good(self):
        self.assertLessEqual(set(good.mapping().values()),self.desk.workspace.materials)
        valid = dict(format='GOOD',materials=dict(amakumoFruit=72,StormBeads=0,FamedHandguard=6,
                    TeachingsOfLight=3,guideToLight=2,PhilosophiesOfLight=1,MaskOfTheKijin=8,
                    HerosWit=100,Mora=500,AmakumoFruitPlus=9,OldHandguard=99))
        result = self.desk.action('good',dict(content=json.dumps(valid)))
        self.assertEqual(result['items'],{'天云草实':72,'雷霆数珠':0,'名刀镡':6,'天光·绿色':3,
                        '天光·蓝色':2,'天光·紫色':1,'今昔剧画·金色':8,'大英雄的经验':100,'摩拉':500})
        for raw in [b'{}',b'\xff',b'{"format":"GOOD","materials":[]}',b' '* (good.MAX_BYTES+1),
                    b'{"format":"GOOD","materials":{"Mora":1,"Mora":2}}',
                    b'{"format":"GOOD","materials":{"Mora":1,"mora":2}}',
                    b'{"format":"GOOD","materials":{"mORa":1}}',
                    *[json.dumps(dict(format='GOOD',materials=dict(Mora=q))).encode()
                      for q in (-1,True,'1',1.5,2**53,None)]]:
            with self.assertRaises(ValueError):
                good.parse(raw,self.desk.workspace.materials)
        self.assertEqual(self.desk.workspace.data['owned'],{})

    def test_schedule_refresh(self):
        now = datetime.now(timezone.utc).replace(microsecond=0)
        row = dict(Id=3,Name='本地模拟',Begin=now.isoformat(),End=(now+timedelta(days=1)).isoformat())
        class Source(BaseHTTPRequestHandler):
            def log_message(self,*args):
                pass
            def do_GET(self):
                if self.path == '/slow':
                    time.sleep(.2)
                    return
                if self.path == '/redirect':
                    self.send_response(302)
                    self.send_header('Location','/ok')
                    self.end_headers()
                    return
                data = {'/bad':b'{','/large':b' '*(offline.MAX_BYTES+1),'/badutf':b'\xff',
                        '/date':json.dumps([dict(row,Begin='2026-12-26T03:00:00')]).encode(),
                        '/old':json.dumps([dict(row,Begin=(now-timedelta(days=1)).isoformat(),End=now.isoformat())]).encode()
                        }.get(self.path,json.dumps([row]).encode())
                self.send_response(200)
                self.send_header('Content-Length',str(len(data)))
                self.end_headers()
                self.wfile.write(data)
        server = self.enterContext(ThreadingHTTPServer(('127.0.0.1',0),Source))
        thread = threading.Thread(target=server.serve_forever,daemon=True)
        thread.start()
        self.addCleanup(server.shutdown)
        base = 'http://127.0.0.1:'+str(server.server_port)
        def refresh(path):
            return self.desk.action('schedule_refresh',dict(url=base+path))
        self.assertIn('已导入',refresh('/ok')['message'])
        path = self.root/'schedules/hard.json'
        self.assertEqual(json.loads(path.read_bytes()),[row])
        initial = path.read_bytes(),path.stat().st_mtime_ns
        for url in ['/bad','/large','/badutf','/date','/old','/redirect','/slow']:
            with self.subTest(url=url), patch.object(offline,'FETCH_TIMEOUT',.05 if url=='/slow' else 5):
                with self.assertRaises(ValueError):
                    refresh(url)
                self.assertEqual((path.read_bytes(),path.stat().st_mtime_ns),initial)
        for url in ['file:///foo.json','ftp://127.0.0.1/','http://user@127.0.0.1/','']:
            with self.assertRaises(ValueError):
                offline.refresh_schedule(url)


if __name__ == '__main__':
    unittest.main()
