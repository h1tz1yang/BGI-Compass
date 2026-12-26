"""Isolated installer, account/DPAPI and desktop integration tests."""
import ctypes
import os
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
import zipfile

import desktop
import good_import
import installer
import mhy_sync
import offline
import service


COOKIE = 'test=' + os.urandom(12).hex()
UID = '100' + '0' * 3 + '789'


def package(extra=None):
    raw = io.BytesIO()
    with zipfile.ZipFile(raw,'w') as z:
        z.writestr('release/BetterGI.exe', b'inert'*100000)
        z.writestr('release/BGI_MCP/server/control.mjs', b'// fixture')
        if extra:
            z.writestr(extra, b'bad')
    return raw.getvalue()


def sample():
    return dict(format='GOOD', characters=[
        dict(key=key, level=level, ascension=6 if level>=80 else 5, talent=dict(auto=5,skill=8,burst=9))
        for key, level in [('Columbina',90),('Furina',85),('Skirk',82),('Mavuika',80),
                           ('RaidenShogun',78),('Zibai',75)]],
        weapons=[dict(key='TheCatch',level=70,location='RaidenShogun')],
        materials=dict(Mora=300, HerosWit=20))


class Local(BaseHTTPRequestHandler):
    def log_message(self,*args):
        pass

    def do_GET(self):
        self.server.calls.append(self.path)
        if self.path.startswith('/zip'):
            raw = self.server.raw
            self.send_response(200)
            self.send_header('Content-Length', str(len(raw)))
            self.end_headers()
            try:
                self.wfile.write(raw[:50000])
                self.server.resume.wait(3)
                self.wfile.write(raw[50000:])
            except OSError:
                pass
            return
        if self.path == '/redirect':
            self.send_response(302)
            self.send_header('Location','/leak')
            self.end_headers()
            return
        if self.path != '/bind':
            self.send_error(404)
            return
        self.reply([dict(game_uid=UID,region='cn_gf01')])

    def do_POST(self):
        self.server.calls.append(self.path)
        data = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        if data.get('role_id') != UID or 'DS' not in self.headers:
            return self.send_error(400)
        if self.path == '/list':
            self.reply([dict(id=10000052)])
        elif self.path == '/detail' and data['character_ids']==[10000052]:
            self.reply([dict(base=dict(id=10000052,level=79),
                             skills=[dict(skill_type=i,level=i+5) for i in [3,1,2]],
                             weapon=dict(name='「渔获」', level=69))])
        else:
            self.send_error(404)

    def reply(self, rows):
        if self.headers.get('Cookie') != COOKIE:
            self.send_error(403)
            return
        raw = json.dumps(dict(retcode=self.server.retcode, message=COOKIE+UID, data=dict(list=rows))).encode()
        self.send_response(200)
        self.send_header('Content-Length',str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


class Isolated(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.object(Path, 'home', return_value=self.root))
        self.enterContext(patch.object(offline,'local_dir', side_effect=lambda k:self.root/k))
        self.enterContext(patch.object(service,'windows',return_value=dict(installs=[])))
        self.enterContext(patch.object(service,'single',side_effect=AssertionError('no execution')))
        self.enterContext(patch.object(service,'record',side_effect=AssertionError('no report')))
        self.mock = self.enterContext(ThreadingHTTPServer(('127.0.0.1',0),Local))
        self.mock.calls, self.mock.raw, self.mock.retcode = [], package(), 0
        self.mock.resume = threading.Event()
        self.mock.resume.set()
        self.url = f'http://127.0.0.1:{self.mock.server_port}/'
        self.enterContext(patch.object(mhy_sync,'BIND',self.url+'bind'))
        self.enterContext(patch.object(mhy_sync,'RECORD',self.url))
        threading.Thread(target=self.mock.serve_forever,args=(.03,),daemon=True).start()
        self.addCleanup(self.mock.shutdown)
        self.srv = self.enterContext(desktop.Server())
        self.srv.timeout = .03
        self.desk = self.srv.desk
        self.target = self.root/'new'
        remember = self.desk.installer.remember
        self.desk.installer = self.job()
        self.desk.installer.remember = remember
        thread = threading.Thread(target=self.srv.run)
        thread.start()
        self.addCleanup(thread.join, 4)
        self.addCleanup(setattr, self.srv, 'stop', True)
        if self._testMethodName not in ('browser','interactive'):
            self.key = desktop.request(self.srv,'start',self.srv.start_token)[1]['session']

    def job(self, offset=0, fallback=False):
        sources = ([self.url+'missing'] if fallback else []) + [self.url+'zip']
        return installer.Installer(sources,len(self.mock.raw)+offset,hashlib.sha256(self.mock.raw).hexdigest())

    def api(self, name, body=None, status=200, **kwargs):
        code, result = desktop.request(self.srv,name,self.key,body,**kwargs)
        self.assertEqual(code,status,result)
        for secret in (COOKIE,UID,COOKIE.split('=')[1]):
            self.assertNotIn(secret,json.dumps(result))
        return result

    def test_progress_cancel_fallback_size_and_hash(self):
        self.mock.resume.clear()
        job = self.desk.installer
        self.api('install_start',dict(path=str(self.target),confirmed=False),400)
        self.api('install_start',dict(path=str(self.target),confirmed=True))
        for _ in range(100):
            state = self.api('install_status')
            if state['downloaded']:
                break
            time.sleep(.01)
        self.assertTrue(0 < state['downloaded'] < state['total'])
        self.assertEqual(state['percent'],round(100*state['downloaded']/state['total'],2))
        self.api('install_cancel')
        self.mock.resume.set()
        job.thread.join(4)
        self.assertEqual(job.status()['stage'],'cancelled')
        self.assertFalse(self.target.exists())
        for size in (1,-1,0):
            job = self.job(size)
            if not size:
                job.digest = '0'*64
            job.run(self.target)
            self.assertEqual(job.status()['stage'],'error')
            self.assertFalse(self.target.exists())
        job = self.job(fallback=True)
        job.run(self.target)
        self.assertEqual(job.status()['stage'],'done',job.status())
        self.assertTrue((self.target/installer.MARKER).is_file())
        self.assertEqual(self.mock.calls[-2:],['/missing','/zip'])

    def test_mirror_priority_and_discovery(self):
        for drives,expected in [(('E:','D:'),'E:'),(('D:',),'D:'),((),self.root.drive)]:
            with patch.object(installer.Path,'is_dir',lambda p:p.drive in drives), \
                    patch.dict(installer.os.environ,LOCALAPPDATA=str(self.root)):
                self.assertEqual(installer.default_path().drive, expected)
        self.desk.installer.run(self.target)
        self.assertEqual(self.desk.installer.status()['stage'],'done')
        self.assertEqual(offline.read_json(self.root/'state/mcp-install.json')['path'],str(self.target))

    def test_space_and_ordinary_install(self):
        self.target.mkdir()
        exe = self.target/'BetterGI.exe'
        exe.write_bytes(b'unmodified')
        for p in [self.target,self.target/'another']:
            with self.assertRaises(ValueError):
                self.job().start(str(p))
        self.assertEqual(exe.read_bytes(),b'unmodified')
        with patch.object(installer.shutil,'disk_usage') as usage:
            usage.return_value.free = 0
            job = self.job()
            job.run(self.root/'other')
            self.assertIn('空间不足',job.status()['message'])
        self.assertEqual(self.mock.calls,[])

    def test_zip_slip(self):
        link = zipfile.ZipInfo('link')
        link.external_attr = 0o120777 << 16
        for extra in ['../escaped','/escaped','..\\escaped','C:/test','a/.','dir/.. /bad','a:b','CON.txt',link]:
            with self.subTest(extra=extra):
                self.mock.raw = package(extra)
                job = self.job()
                job.run(self.target)
                self.assertEqual(job.status()['stage'],'error')
                self.assertFalse(self.target.exists())
                self.assertEqual(list(self.root.iterdir()),[])

    def test_good_undo_and_persistence(self):
        data = sample()
        parsed = good_import.parse(json.dumps(data).encode(),self.desk.workspace)
        self.assertEqual(parsed['ascensions']['雷电将军'],5)
        self.desk.workspace.update(owned={'摩拉':5},roster={'琴':70})
        result = self.api('good',dict(content=json.dumps(data),scope='account'))
        self.assertEqual(result['materialCount'],2)
        self.assertEqual(result['characterCount'],6)
        self.assertEqual(result['roster']['雷电将军'],78)
        self.assertEqual(result['accountChars']['雷电将军'],dict(level=78,talents=[5,8,9],weapon=dict(name='渔获',level=70)))
        self.assertEqual(offline.Workspace(self.root/'state').data['accountChars'],result['accountChars'])
        self.api('workspace',dict(roster={**result['roster'],'琴':71}))
        state = self.api('sync_undo',dict(token=result['undo']))
        self.assertEqual((state['accountChars'],state['roster'],state['owned']),({}, {'琴':71}, {'摩拉':5}))
        self.api('sync_undo',dict(token=result['undo']),400)
        del data['materials']
        result = self.api('good',dict(content=json.dumps(data),scope='account'))
        self.assertEqual(result['materialCount'],0)
        self.assertEqual(result['owned'],{'摩拉':5})
        with patch.object(desktop.time,'monotonic',return_value=time.monotonic()+6):
            with self.assertRaises(ValueError):
                self.desk.revert_sync(result['undo'])

    def test_schema_and_exact_keys(self):
        ws = self.desk.workspace
        self.assertEqual(set(good_import.KEYS['characters'].values()), set(ws.chars))
        self.assertEqual(set(good_import.KEYS['weapons'].values()), set(ws.weapons))
        for name in '哥伦比娅 兹白 玛薇卡 丝柯克 芙宁娜 雷电将军'.split():
            ident = ws.chars[name]['id']
            self.assertEqual(desktop.load(service.PRO/f'data/hutao_cache/CHS/Avatar/{ident}.json')['Name'],name)
            self.assertTrue((desktop.ROOT/'ui/icons'/desktop.fetch_icons.index()['avatars'][name]['file']).is_file())
        for key,bad in [('level',True),('level',0),('level',91),('level','1'),('ascension',7),
                        ('talent',None),('talent',dict(auto=1,skill=11,burst=3)),('key',[])]:
            data=sample()
            data['characters'][0][key]=bad
            with self.assertRaises(ValueError):
                good_import.parse(json.dumps(data).encode(),ws)
        for raw in [b'\xff',b' '*2097153,b'{"format":"GOOD","characters":{}}',b'{"format":"GOOD","weapons":true}']:
            with self.assertRaises(ValueError):
                good_import.parse(raw,ws)
        data = sample()
        data['characters'][0]['key']='columbina'
        data['weapons'][0]['key']='TheCatchFake'
        result = good_import.parse(json.dumps(data).encode(),ws)
        self.assertNotIn('哥伦比娅',result['accountChars'])
        self.assertNotIn('weapon',result['accountChars']['雷电将军'])
        with self.assertRaises(ValueError):
            ws.update(accountChars={'琴':dict(level=40,talents=[1,2,3],uid=UID)})

    def test_cookie_privacy_dpapi_clear_and_no_redirect(self):
        self.api('mhy_sync',dict(cookie=COOKIE),403,Origin='null')
        self.assertEqual(self.mock.calls,[])
        result = self.api('mhy_sync',dict(cookie=COOKIE))
        self.assertEqual(result['mhy'],dict(hasCookie=True,uid='100***789'))
        self.assertEqual(result['accountChars']['雷电将军'],dict(level=79,talents=[6,7,8],weapon=dict(name='渔获',level=69)))
        self.assertEqual(self.mock.calls,['/bind','/list','/detail'])
        for path in (self.root/'state').iterdir():
            self.assertNotIn(COOKIE.encode(),path.read_bytes())
            self.assertNotIn(UID.encode(),path.read_bytes())
        saved = self.desk.account.path
        self.assertEqual(set(desktop.load(saved)),{'dpapi'})
        self.assertNotIn('Cookie',self.desk.workspace.path.read_text('utf8'))
        self.api('mhy_sync',dict(cookie=''))
        self.api('info')
        self.mock.retcode = 1034
        self.api('mhy_sync',dict(cookie=COOKIE),400)
        with patch.object(mhy_sync,'BIND',self.url+'redirect'):
            self.api('mhy_sync',dict(cookie=COOKIE),400)
        self.assertNotIn('/leak',self.mock.calls)
        self.assertFalse(self.api('mhy_clear')['hasCookie'])
        self.assertFalse(saved.exists())
        self.assertTrue(self.api('info')['workspace']['accountChars'])

    def test_dpi_and_resolution(self):
        def rect(hwnd, ptr):
            ptr._obj.right, ptr._obj.bottom = 3840,2160
            return True
        with patch.object(service.winreg,'OpenKey',side_effect=OSError), patch.object(ctypes.windll,'user32') as user:
            user.GetClientRect.side_effect = rect
            for error in [None,AttributeError,OSError]:
                user.SetProcessDpiAwarenessContext.side_effect=error
                size,_=service.game_info(1)
                self.assertEqual(size,(3840,2160))
                self.assertTrue(service.valid_client(1,size))
            self.assertEqual(user.SetProcessDPIAware.call_count,2)
        for size in [(1600,900),(1920,1200)]:
            self.assertFalse(service.valid_client(1,size))

    def fixture(self):
        installed = self.target.is_dir()
        return dict(setup=dict(installed=installed,target=str(self.target) if installed else '',
                               running=False,runningTarget=False,canImport=False),
                    checks=[dict(item=name,state=state,required=required,value=value,tip=tip)
                            for name,state,required,value,tip in [
                                ('规划引擎','ok',True,'已就绪',''),
                                ('.NET 8 桌面运行时','warn',False,'未安装','启动增强版前请安装桌面运行时。'),
                                ('BetterGI-MCP','block',True,'未连接','请连接增强版'),
                                ('游戏客户区','ok',True,'3840×2160',''),
                                ('游戏语言','ok',True,'简体中文',''),
                                ('战斗策略','warn',False,'0 个','可在 BetterGI 中添加。')]],blocks=['未连接'])

    def browser(self):
        with patch.object(service,'health',side_effect=self.fixture), \
                patch.object(desktop.ai_planner.Planner,'online_models',return_value=dict(models=['deepseek-flash','deepseek-chat'])):
            data = dict(url=self.srv.origin+'/?token='+self.srv.start_token, target=str(self.target),
                        good=sample(),cookie=COOKIE,shots='--shots' in sys.argv)
            subprocess.run(['node','test_accounts.js'],input=json.dumps(data),text=True,check=True,timeout=80)
            self.assertTrue((self.target/installer.MARKER).is_file())

    def interactive(self):
        with patch.object(service,'health',side_effect=self.fixture),patch.object(installer,'default_path',return_value=self.target):
            print(self.srv.origin+'/?token='+self.srv.start_token, flush=True)
            self.srv.deadline=time.monotonic()+150
            while not self.srv.stop and time.monotonic()<self.srv.deadline:
                time.sleep(.25)


if __name__ == '__main__':
    if '--browser' in sys.argv or '--interactive' in sys.argv:
        mode='interactive' if '--interactive' in sys.argv else 'browser'
        sys.exit(not unittest.TextTestRunner().run(Isolated(mode)).wasSuccessful())
    unittest.main()
