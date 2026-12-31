"""Isolated installer, account/DPAPI and desktop integration tests."""
import ctypes
import errno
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

from src.resources import TESTS_DIR, load
from src import desktop_app as desktop
from src import good_import
from src import installer
from src import mhy_sync
from src import mhy_verify
from src import passport_qr
from src import offline
from src import service


COOKIE = 'test=' + os.urandom(12).hex()
AID, MID, L_TOKEN = '8347793351', 'm_'+os.urandom(12).hex(), 'v2_'+os.urandom(16).hex()+'=='
QR_COOKIE = f'ltuid_v2={AID}; ltmid_v2={MID}; ltoken_v2={L_TOKEN}'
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
            if self.path == '/zip-corrupt':
                raw = bytes([raw[0] ^ 1]) + raw[1:]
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
        if hasattr(self.server,'bound'):
            self.server.bound.set()
            self.server.resume.wait(4)
        if getattr(self.server,'slow',False):
            time.sleep(.8)
        self.reply([dict(game_uid=UID,region='cn_gf01')])

    def do_POST(self):
        self.server.calls.append(self.path)
        data = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        if self.path in ('/createQRLogin','/queryQRLoginStatus'):
            return self.passport(data)
        if data.get('role_id') != UID or 'DS' not in self.headers:
            return self.send_error(400)
        if self.path == '/list':
            if hasattr(self.server, 'listing'):
                self.server.listing.set()
                self.server.resume.wait(4)
            self.reply([dict(id=10000052)])
        elif self.path == '/detail' and data['character_ids']==[10000052]:
            self.reply([dict(base=dict(id=10000052,level=79),
                             skills=[dict(skill_type=i,level=i+5) for i in [3,1,2]],
                             weapon=dict(name='「渔获」', level=69))])
        else:
            self.send_error(404)

    def passport(self, data):
        server = self.server
        device = self.headers.get('x-rpc-device_id')
        if (not device or self.headers.get('x-rpc-app_id') != 'bll8iq97cem8'
                or self.headers.get('Cookie')):
            return self.send_error(403)
        cookies, code = [], 0
        if self.path == '/createQRLogin':
            server.device = device
            ticket = 'isolated-demo-' + os.urandom(8).hex()
            server.ticket = ticket
            url = (f'https://user.mihoyo.com/login-platform/mobile.html?expire={int(time.time())+120}'
                   f'&tk={ticket}&token_types=4#/login/qr')
            payload = dict(ticket=ticket, url=getattr(server, 'qr_url', url))
        else:
            if device != server.device or data != dict(ticket=server.ticket):
                return self.send_error(400)
            step = server.steps.pop(0) if server.steps else 'Created'
            payload = dict(status=step, tokens=[])
            if type(step) is int:
                code, payload = step, None
            elif step == 'Confirmed':
                payload['user_info'] = dict(aid=AID, mid=MID)
                cookies = getattr(server, 'qr_cookies', QR_COOKIE.split('; ') + ['stoken=DROP_SECRET',
                                  'cookie_token=DROP_SECRET', 'game_token=DROP_SECRET'])
        raw = json.dumps(dict(retcode=code, data=payload, message=QR_COOKIE)).encode()
        self.send_response(200)
        for cookie in cookies:
            self.send_header('Set-Cookie', cookie+'; Path=/; Secure; HttpOnly')
        self.send_header('Content-Length',str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def reply(self, rows):
        if self.headers.get('Cookie') not in (self.server.cookie, QR_COOKIE):
            self.send_error(403)
            return
        self.server.sync_headers[self.path] = self.headers
        code = self.server.retcodes.get(self.path, 0)
        raw = json.dumps(dict(retcode=code, message=COOKIE+UID, data=dict(list=rows))).encode()
        self.send_response(200)
        self.send_header('Content-Length',str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


class AccountFixture(unittest.TestCase):
    handler = Local

    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.object(Path, 'home', return_value=self.root))
        self.enterContext(patch.object(offline,'local_dir', side_effect=lambda k:self.root/k))
        self.enterContext(patch.object(service,'windows',return_value=dict(installs=[])))
        self.enterContext(patch.object(service,'single',side_effect=AssertionError('no execution')))
        self.enterContext(patch.object(service,'record',side_effect=AssertionError('no report')))
        self.mock = self.enterContext(ThreadingHTTPServer(('127.0.0.1',0),self.handler))
        self.mock.calls, self.mock.raw, self.mock.cookie = [], package(), COOKIE
        self.mock.sync_headers, self.mock.retcodes = {}, {}
        self.mock.resume = threading.Event()
        self.mock.resume.set()
        self.url = f'http://127.0.0.1:{self.mock.server_port}/'
        self.mock.steps = []
        self.enterContext(patch.object(passport_qr,'PASSPORT',self.url))
        self.enterContext(patch.object(mhy_sync,'BIND',self.url+'bind'))
        self.enterContext(patch.object(mhy_sync,'RECORD',self.url))
        self.enterContext(patch.object(mhy_verify,'CARD',self.url))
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
            self.assertTrue(secret not in json.dumps(result))
        for secret in (MID, AID, L_TOKEN, 'DROP_SECRET', 'ltoken_v2', 'cookie_token', 'stoken', 'game_token'):
            self.assertTrue(secret not in json.dumps(result))
        return result


class Isolated(AccountFixture):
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
        self.assertEqual(list(self.root.glob('.bgi-*')),[])
        for size in (1,-1,0):
            job = self.job(size)
            if not size:
                job.digest = '0'*64
            job.run(self.target)
            self.assertEqual(job.status()['stage'],'error')
            if not size:
                self.assertIn('SHA-256',job.status()['message'])
            self.assertEqual(list(self.root.glob('.bgi-*')),[])
            self.assertFalse(self.target.exists())
        job = self.job(fallback=True)
        job.run(self.target)
        self.assertEqual(job.status()['stage'],'done',job.status())
        self.assertTrue((self.target/installer.MARKER).is_file())
        self.assertEqual(self.mock.calls[-2:],['/missing','/zip'])

    def test_hash_fallback_cancel_extraction_and_disk_full(self):
        job = self.job()
        job.sources.insert(0,self.url+'zip-corrupt')
        read = zipfile.ZipExtFile.read
        def cancel_after_read(src, size):
            chunk = read(src,size)
            job.cancel()
            return chunk
        with patch.object(zipfile.ZipExtFile,'read',cancel_after_read):
            job.run(self.target)
        self.assertEqual(self.mock.calls,['/zip-corrupt','/zip'])
        self.assertEqual(job.status()['stage'],'cancelled')
        self.assertEqual(list(self.root.iterdir()),[])
        job = self.job(fallback=True)
        job.sources = [self.url+'zip']*2
        with patch.object(Path,'open',side_effect=OSError(errno.ENOSPC,'disk full')):
            job.run(self.target)
        self.assertIn('磁盘空间不足',job.status()['message'])
        self.assertEqual(len(self.mock.calls),3)
        self.assertEqual(list(self.root.iterdir()),[])

    def test_protected_destination_before_staging_and_at_publish(self):
        job = self.job()
        with patch.object(installer.onboarding,'PROTECTED',self.root):
            with self.assertRaisesRegex(ValueError,'受保护'):
                job.start(self.target)
            job.run(self.target)
            self.assertIn('受保护',job.status()['message'])
            self.assertFalse(self.mock.calls)
        unpack = job.unpack
        def other_install(*args):
            result = unpack(*args)
            self.target.mkdir()
            (self.target/'existing').write_bytes(b'original')
            return result
        with patch.object(job,'unpack',side_effect=other_install):
            job.run(self.target)
        self.assertEqual(job.status()['stage'],'error')
        self.assertEqual((self.target/'existing').read_bytes(),b'original')
        self.assertEqual(list(self.root.glob('.bgi-*')),[])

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

    def test_scan_is_local_partial_and_reversible(self):
        self.api('good_scan',status=400)
        self.api('good_scan',{'path':'forbidden'},400)
        self.api('good_generate',{'rows':[]},400)
        base = self.api('good',dict(content=json.dumps(sample()),scope='account'))
        rows = [dict(name='雷电将军',level=80,cap=90,constellation=1,talents=[5,8,10]),
                dict(name='摩拉',quantity=15)]
        result = self.api('good_generate',dict(rows=rows,baseRevision=base['revision']))
        self.assertEqual(result['characterCount'],1)
        self.assertEqual(len(result['accountChars']),6)
        self.assertEqual(result['accountChars']['雷电将军']['weapon']['name'],'渔获')
        self.assertEqual(result['owned']['摩拉'],15)
        self.assertEqual(result['snapshot']['characters'][0]['key'],'RaidenShogun')
        reverted = self.api('sync_undo',dict(token=result['undo']))
        for key in ('accountChars','owned','roster'):
            self.assertEqual(reverted[key],base[key])
        reloaded = self.api('good',dict(content=json.dumps(result['snapshot']),scope='account',
                                        baseRevision=reverted['revision']))
        self.assertEqual(reloaded['accountChars'],result['accountChars'])
        with patch.object(desktop.time,'monotonic',return_value=time.monotonic()+6):
            with self.assertRaises(ValueError):
                self.desk.revert_sync(reloaded['undo'])

    def test_relic_property_map_and_malformed_pieces(self):
        ws = self.desk.workspace
        valid = dict(pos=3, name='雷云之笼', set=dict(name='绝缘之旗印'), rarity=5, level='20',
                     main_property=dict(property_type=23, value='51.8%'),
                     sub_property_list=[None, {}, dict(property_type=20,value='7.8%',times=1),
                                        dict(name='攻击力', value=33),dict(name='x',value=[]),True])
        row = dict(base=dict(id=10000052, level=86), relics=[
            None, [], 3, dict(pos=[],name='坏数据'), dict(pos=1,rarity=True,name='明威之镡',
                level=21,set=[],main_property=[],sub_property_list=True),
            dict(pos_name='死之羽',name='切落之羽',level=0,main_property=dict(name='攻击力',value='47')),
            valid, valid, dict(pos=4,name='绯花之壶'),dict(pos=5,name='华饰之兜')])
        detail = dict(list=[row],property_map={'23':dict(name='元素充能效率'),'20':dict(name='暴击率')})
        with patch.object(mhy_sync,'request_data',side_effect=[
                dict(list=[dict(game_uid=UID,region='cn_gf01')]),dict(list=[dict(id=10000052)]),detail]):
            chars,_ = mhy_sync.collect(COOKIE,ws)
        pieces = chars['雷电将军']['artifacts']
        self.assertEqual([p['slot'] for p in pieces],list(offline.ARTIFACT_SLOTS))
        self.assertIsNone(pieces[0]['level'])
        self.assertIsNone(pieces[0]['rarity'])
        self.assertEqual(pieces[1]['level'],0)
        self.assertEqual(pieces[2]['main'],dict(name='元素充能效率',value='51.8%'))
        self.assertEqual(pieces[2]['subs'],[dict(name='暴击率',value='7.8%',times=1),dict(name='攻击力',value='33')])
        self.assertEqual(mhy_sync.equipped_relics('bad'),[])
        ws.update(accountChars=chars)
        for bad in [pieces*2, [pieces[0]]*2, [dict(pieces[0],level=True)], [dict(pieces[0],level=21)],
                    [dict(pieces[0],name='<svg>')], [dict(pieces[2],subs=[dict(name='x',value='1%',times=True)])],
                    [dict(pieces[0],main=dict(name='x',value='nan'))], [dict(pieces[0],extra='private')]]:
            with self.assertRaises(ValueError):
                ws.update(accountChars={'雷电将军':dict(chars['雷电将军'],artifacts=bad)})

    def test_good_equipment_persistence_undo_and_legacy_draft(self):
        ws = self.desk.workspace
        legacy = dict(ws.data,accountChars={'雷电将军':dict(level=60,talents=[1,2,3])})
        ws.path.parent.mkdir(exist_ok=True)
        (ws.path.parent/'draft.json').write_text(json.dumps(legacy),encoding='utf8')
        old = offline.Workspace(ws.path.parent)
        self.assertFalse(old.recovered)
        self.assertEqual(old.data,legacy)
        ws.update(accountChars=legacy['accountChars'])
        data = sample()
        flower = dict(location='RaidenShogun',slotKey='flower',setKey='EmblemOfSeveredFate',
                      rarity=5,level=20,mainStatKey='hp',substats=[dict(key='critDMG_',value=14.8,rolls=1)])
        data['artifacts'] = [None,dict(flower,location=''),dict(flower,location=[]),dict(flower,slotKey={}),
                             dict(flower,slotKey='sands',mainStatKey='enerRech_',setKey='FutureSet'),
                             flower,flower,dict(flower,slotKey='circlet',mainStatKey='critRate_',level=0)]
        result = self.api('good',dict(content=json.dumps(data),scope='account'))
        saved = offline.Workspace(ws.path.parent)
        self.assertFalse(saved.recovered)
        self.assertEqual(saved.data['accountChars'],result['accountChars'])
        pieces = result['accountChars']['雷电将军']['artifacts']
        self.assertEqual([p['slot'] for p in pieces],['生之花','时之沙','理之冠'])
        self.assertEqual((pieces[0]['name'],pieces[0]['set']),('明威之镡','绝缘之旗印'))
        self.assertEqual(pieces[0]['main'],dict(name='生命值',value='4780'))
        self.assertEqual(pieces[0]['subs'],[dict(name='暴击伤害',value='14.8%',times=1)])
        self.assertEqual((pieces[1]['set'],pieces[1]['main']['value']),('FutureSet','51.8%'))
        self.assertEqual(pieces[2]['main']['value'],'4.7%')
        self.assertEqual(result['accountChars']['芙宁娜']['artifacts'],[])
        undone = self.api('sync_undo',dict(token=result['undo']))
        self.assertEqual(undone['accountChars'],legacy['accountChars'])
        update = good_import.parse(json.dumps(dict(format='GOOD',artifacts=[flower])).encode(),ws)
        self.assertTrue(update['partial'])
        self.assertEqual(update['accountChars']['雷电将军']['level'],60)
        self.assertEqual(update['accountChars']['雷电将军']['artifacts'],pieces[:1])

    def test_good_undo_and_persistence(self):
        data = sample()
        parsed = good_import.parse(json.dumps(data).encode(),self.desk.workspace)
        self.assertEqual(parsed['ascensions']['雷电将军'],5)
        self.desk.workspace.update(owned={'摩拉':5},roster={'琴':70})
        result = self.api('good',dict(content=json.dumps(data),scope='account'))
        self.assertEqual(result['materialCount'],2)
        self.assertEqual(result['characterCount'],6)
        self.assertEqual(result['roster']['雷电将军'],78)
        self.assertEqual(result['accountChars']['雷电将军'],
                         dict(level=78,ascension=5,talents=[5,8,9],weapon=dict(name='渔获',level=70)))
        self.assertEqual(offline.Workspace(self.root/'state').data['accountChars'],result['accountChars'])
        self.api('workspace',dict(roster={**result['roster'],'琴':71},baseRevision=result['revision']))
        state = self.api('sync_undo',dict(token=result['undo']))
        self.assertEqual((state['accountChars'],state['roster'],state['owned']),({}, {'琴':71}, {'摩拉':5}))
        self.api('sync_undo',dict(token=result['undo']),400)
        del data['materials']
        result = self.api('good',dict(content=json.dumps(data),scope='account',baseRevision=state['revision']))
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
            self.assertEqual(ws.chars[name]['name'],name)
            self.assertTrue(ident>10000000)
            icon=desktop.icon_assets.index()['avatars'][name]['file']
            self.assertTrue(desktop.icon_assets.NAME.fullmatch(icon))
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

    def test_stage_persistence_validation_preview_and_undo(self):
        ws = self.desk.workspace
        data = sample()
        data['characters'][4].update(level=80, ascension=5)
        data['weapons'][0].update(level=80, ascension=5)
        first = self.api('good', dict(content=json.dumps(data), scope='account'))
        def stages(row):
            return row['ascension'], row['weapon']['ascension']
        self.assertEqual(stages(first['accountChars']['雷电将军']), (5,5))
        def preview(revision):
            return self.api('preview', dict(text='雷电将军从80级升到90级，武器渔获从80→90',
                owned={}, roster=ws.data['roster'], condensed=False, inspect=False, baseRevision=revision))
        before = preview(first['revision'])
        self.assertEqual(stages(ws.data['goals'][0]), (5,5))
        self.assertNotIn('accountChars', self.desk.data['input'])
        data['characters'][4]['ascension'] = data['weapons'][0]['ascension'] = 6
        second = self.api('good', dict(content=json.dumps(data), scope='account', baseRevision=before['revision']))
        saved = offline.Workspace(ws.path.parent)
        self.assertFalse(saved.recovered)
        self.assertEqual(stages(saved.data['accountChars']['雷电将军']), (6,6))
        self.assertEqual(stages(saved.data['goals'][0]), (6,6))
        after = self.api('restore')
        self.assertEqual(stages(self.desk.data['input']['goals'][0]), (6,6))
        self.assertNotEqual(before['plan']['gaps'], after['plan']['gaps'])
        self.api('parse_nl', dict(text='沿用当前计划'))
        self.assertEqual(stages(ws.data['goals'][0]), (6,6))
        self.api('sync_undo', dict(token=second['undo']))
        self.assertEqual(stages(ws.data['accountChars']['雷电将军']), (5,5))
        self.assertEqual(stages(ws.data['goals'][0]), (5,5))
        for field in ('goals','accountChars'):
            for equipment in (False,True):
                for invalid in (None, True, '5', 5.0, -1, 7, 4):
                    with self.subTest(field=field, weapon=equipment, stage=invalid):
                        values = json.loads(json.dumps(ws.data[field]))
                        row = values[0] if field=='goals' else values['雷电将军']
                        (row['weapon'] if equipment else row)['ascension'] = invalid
                        with self.assertRaises(ValueError):
                            ws.update(**{field:values})

    def test_partial_import_keeps_only_matching_known_stages(self):
        ws = self.desk.workspace
        row = dict(level=80, ascension=6, talents=[1,2,3], weapon=dict(name='渔获',level=80,ascension=6))
        ws.update(accountChars={'雷电将军':row})
        updated = dict(level=80, talents=[1,2,3], weapon=dict(name='渔获',level=80))
        self.desk.apply_sync({'雷电将军':updated}, {}, partial=True)
        self.assertEqual(ws.data['accountChars']['雷电将军'],row)
        updated['level'] = updated['weapon']['level'] = 79
        self.desk.apply_sync({'雷电将军':updated}, {}, partial=True)
        self.assertEqual(ws.data['accountChars']['雷电将军'],updated)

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
        self.assertEqual(set(load(saved)),{'dpapi'})
        self.assertNotIn('Cookie',self.desk.workspace.path.read_text('utf8'))
        self.api('mhy_sync',dict(cookie=''))
        self.api('info')
        self.mock.retcodes['/bind'] = 1034
        self.api('mhy_sync',dict(cookie=COOKIE),400)
        with patch.object(mhy_sync,'BIND',self.url+'redirect'):
            self.api('mhy_sync',dict(cookie=COOKIE),400)
        self.assertNotIn('/leak',self.mock.calls)
        self.assertFalse(self.api('mhy_clear')['hasCookie'])
        self.assertFalse(saved.exists())
        self.assertTrue(self.api('info')['workspace']['accountChars'])

    def test_record_headers(self):
        for suffix, expected in [('', None), ('; DEVICEFP=', None), ('; DEVICEFP=local-test', 'local-test')]:
            with self.subTest(suffix=suffix):
                self.mock.cookie = COOKIE + suffix
                self.mock.sync_headers.clear()
                self.api('mhy_sync', dict(cookie=self.mock.cookie))
                for path in ('/list', '/detail'):
                    headers = self.mock.sync_headers[path]
                    self.assertEqual(headers.get('x-rpc-device_fp'), expected)
                    _, nonce, _ = headers['DS'].split(',')
                    self.assertRegex(nonce, r'^[0-9]{6}$')
                    self.assertTrue(100001 <= int(nonce) <= 199999)

    def test_qr_record_security_verification(self):
        for step in ('list', 'detail'):
            with self.subTest(step=step):
                self.mock.steps = ['Confirmed']
                self.mock.retcodes = {'/'+step: 1034}
                body = dict(qrId=self.api('mhy_qr_start')['qrId'])
                reply = self.api('mhy_qr_poll', body)
                self.assertEqual(reply['status'], 'verification_required')
                self.assertEqual((reply['code'], reply['step']), ('CAPTCHA_1034', step))
                self.assertIn('手动', reply['message'])
                self.assertTrue(0 < reply['expiresIn'] <= passport_qr.VERIFY_TTL)
                self.assertEqual(self.api('mhy_qr_poll', body)['status'], 'verification_required')
                self.assertEqual(self.mock.calls[-1], '/'+step)
                self.assertFalse(self.desk.account.path.exists())
                self.assertFalse(self.desk.workspace.data['accountChars'])
                self.api('mhy_qr_cancel', body)
                self.assertIsNone(self.desk.qr.current)
                self.assertEqual(self.api('mhy_qr_poll', body)['status'], 'expired')

    def test_qr_private_login_and_refresh(self):
        for name in ('mhy_qr_start', 'mhy_qr_poll', 'mhy_qr_cancel'):
            self.api(name, {}, 403, Origin='null')
            self.assertEqual(desktop.request(self.srv, name, 'bad-key')[0], 403)
        self.assertEqual(self.mock.calls, [])
        self.mock.steps = ['Created', 'Scanned', 'Confirmed']
        started = self.api('mhy_qr_start')
        self.assertTrue(started['image'].startswith('data:image/svg+xml;base64,'))
        self.assertTrue(0 < started['expiresIn'] <= 120)
        self.assertNotIn(self.mock.ticket, json.dumps(started))
        body = dict(qrId=started['qrId'])
        for phase in ('waiting', 'scanned', 'confirmed'):
            result = self.api('mhy_qr_poll', body)
            self.assertEqual(result['status'], phase)
        self.assertEqual(result['uid'], '100***789')
        self.assertEqual(result['characterCount'], 1)
        self.assertEqual(result['accountChars']['雷电将军'],
                         dict(level=79,talents=[6,7,8],weapon=dict(name='渔获',level=69)))
        self.assertEqual(self.mock.calls, ['/createQRLogin']+['/queryQRLoginStatus']*3+['/bind','/list','/detail'])
        for path in ('/bind', '/list', '/detail'):
            self.assertEqual(self.mock.sync_headers[path]['x-rpc-device_id'], self.mock.device)
        self.assertIsNone(self.desk.qr.current)
        self.assertEqual(self.api('mhy_qr_poll', body)['status'], 'expired')
        self.assertEqual(set(load(self.desk.account.path)), {'dpapi'})
        self.assertTrue(self.desk.account._read()['cookie'] == QR_COOKIE)
        self.api('mhy_sync', dict(cookie=''))
        for path in (self.root/'state').iterdir():
            for secret in (UID, AID, MID, L_TOKEN, 'DROP_SECRET', self.mock.ticket, 'ltoken_v2'):
                self.assertTrue(secret.encode() not in path.read_bytes())
        self.api('mhy_clear')
        self.assertFalse(self.desk.account.path.exists())

    def test_qr_expiration_failure_and_cancellation(self):
        def start():
            return dict(qrId=self.api('mhy_qr_start')['qrId'])
        first, second = start(), start()
        self.assertEqual(self.api('mhy_qr_poll', first)['status'], 'expired')
        self.api('mhy_qr_cancel', first)
        self.assertEqual(self.api('mhy_qr_poll', second)['status'], 'waiting')
        self.api('mhy_qr_cancel', second)
        self.assertIsNone(self.desk.qr.current)
        self.assertEqual(self.api('mhy_qr_poll', second)['status'], 'expired')
        for step in (-3501, -3505, -3001, 'Unexpected', 'Confirmed'):
            self.mock.steps = [step]
            self.mock.qr_cookies = ['ltoken_v2=invalid with spaces']
            reply = self.api('mhy_qr_poll', start())
            self.assertEqual(reply['status'], 'expired' if step==-3501 else 'error')
            self.assertIsNone(self.desk.qr.current)
        del self.mock.qr_cookies
        self.mock.retcodes['/bind'], self.mock.steps = 1034, ['Confirmed']
        reply = self.api('mhy_qr_poll', start())
        self.assertEqual(reply['status'], 'error')
        self.assertIn('1034', reply['message'])
        self.assertIn('绑定角色', reply['message'])
        self.assertNotIn('登录已确认', reply['message'])
        self.assertNotIn(UID, reply['message'])
        self.assertNotIn(QR_COOKIE, reply['message'])
        self.assertIsNone(self.desk.qr.current)
        self.assertFalse(self.desk.account.path.exists())
        self.assertFalse(self.desk.workspace.data['accountChars'])
        self.mock.retcodes.clear()
        self.mock.steps = ['Confirmed']
        self.mock.qr_cookies = ['ltoken_v2=', f'ltuid_v2={AID}', f'ltmid_v2={MID}',
                                f'ltoken_v2={L_TOKEN}', f'ltoken_v2={L_TOKEN}']
        reply = self.api('mhy_qr_poll', start())
        self.assertEqual(reply['status'], 'confirmed')
        del self.mock.qr_cookies
        self.api('mhy_clear')
        self.mock.steps = [-3001]
        reply = self.api('mhy_qr_poll', start())
        self.assertEqual(reply['status'], 'error')
        self.assertIn('-3001', reply['message'])
        body = start()
        self.desk.qr.current['deadline'] = 0
        self.assertEqual(self.api('mhy_qr_poll', body)['status'], 'expired')
        self.mock.qr_url = 'https://example.invalid/?tk=DROP_SECRET'
        self.assertEqual(self.api('mhy_qr_start')['status'], 'error')
        self.assertIsNone(self.desk.qr.current)

    def test_cancel_never_publishes_pending_login(self):
        self.api('mhy_sync', dict(cookie=COOKIE))
        previous = self.desk.account.path.read_bytes()
        self.mock.steps = ['Confirmed']
        self.mock.listing = threading.Event()
        self.mock.resume.clear()
        body = dict(qrId=self.api('mhy_qr_start')['qrId'])
        result = []
        worker = threading.Thread(target=lambda:result.append(self.api('mhy_qr_poll', body)))
        worker.start()
        try:
            self.assertTrue(self.mock.listing.wait(3))
            self.assertTrue(self.desk.account.path.read_bytes() == previous)
            self.assertTrue(self.desk.account._read()['cookie'] == COOKIE)
            self.assertTrue(L_TOKEN.encode() not in self.desk.account.path.read_bytes())
            self.api('mhy_qr_cancel', body)
            self.assertTrue(self.desk.account.path.read_bytes() == previous)
        finally:
            self.mock.resume.set()
            worker.join(4)
        self.assertNotEqual(result[0]['status'], 'confirmed')
        self.assertEqual(self.mock.calls.count('/detail'), 1)
        self.mock.steps = ['Confirmed']
        body = dict(qrId=self.api('mhy_qr_start')['qrId'])
        with patch.object(self.desk,'apply_sync',side_effect=ValueError(QR_COOKIE)):
            self.assertEqual(self.api('mhy_qr_poll',body)['status'],'error')
        self.assertTrue(self.desk.account.path.read_bytes() == previous)
        self.assertIsNone(self.desk.qr.current)

    def test_manual_and_qr_switch_undo_restore_login_and_refresh_source(self):
        first = self.api('mhy_sync', dict(cookie=COOKIE))
        account = self.desk.account
        original = account.path.read_bytes()
        other = {'琴':dict(level=80, ascension=6, talents=[1,2,3])}
        for qr in (False, True):
            with self.subTest(qr=qr), patch.object(mhy_sync,'collect',return_value=(other,'111***222')):
                if qr:
                    self.mock.steps = ['Confirmed']
                    result = self.api('mhy_qr_poll', dict(qrId=self.api('mhy_qr_start')['qrId']))
                    self.assertEqual(result['status'],'confirmed')
                else:
                    result = self.api('mhy_sync',dict(cookie=QR_COOKIE))
                self.assertEqual(result['accountChars'],other)
                self.assertEqual(result['mhy']['uid'],'111***222')
                self.assertTrue(account._read()['cookie'] == QR_COOKIE)
                self.assertTrue(self.desk.undo_sync.previous_ciphertext == original)
                pending = self.desk.progress(manual=True)
                restored = self.api('sync_undo',dict(token=result['undo']))
                self.assertEqual(restored['accountChars'],first['accountChars'])
                self.assertEqual(restored['mhy'],first['mhy'])
                self.assertTrue(account.path.read_bytes() == original)
                self.assertTrue(self.desk.mhy_selected)
                self.api('progress_apply',dict(refresh=pending['refresh'],revision=restored['revision']),400)
            self.assertEqual(self.desk.progress(manual=True)['status'],'ready')
            self.assertTrue(self.mock.sync_headers['/bind'].get('Cookie') == COOKIE)

    def test_first_login_undo_and_clear_cannot_resurrect_credentials(self):
        login = self.api('mhy_sync',dict(cookie=COOKIE))
        self.api('sync_undo',dict(token=login['undo']))
        self.assertFalse(self.desk.account.path.exists() or self.desk.mhy_selected)
        self.api('mhy_sync',dict(cookie=COOKIE))
        login = self.api('mhy_sync',dict(cookie=QR_COOKIE))
        self.api('mhy_clear')
        self.api('sync_undo',dict(token=login['undo']),400)
        self.assertFalse(self.desk.account.path.exists() or self.desk.mhy_selected)

    def test_workspace_failure_never_publishes_credentials_for_either_login(self):
        self.api('mhy_sync',dict(cookie=COOKIE))
        account, ws = self.desk.account, self.desk.workspace
        old = account.path.read_bytes(), ws.path.read_bytes(), self.desk.workspace_revision
        for qr in (False, True):
            with self.subTest(qr=qr), patch.object(account,'save') as save, \
                    patch.object(ws,'update',side_effect=ValueError(QR_COOKIE)):
                if qr:
                    self.mock.steps = ['Confirmed']
                    reply = self.api('mhy_qr_poll',dict(qrId=self.api('mhy_qr_start')['qrId']))
                    self.assertEqual(reply['status'],'error')
                else:
                    reply = self.api('mhy_sync',dict(cookie=QR_COOKIE),400)
                self.assertEqual(reply['code'],'ACCOUNT_SAVE_FAILED')
                save.assert_not_called()
                self.assertTrue(old == (account.path.read_bytes(), ws.path.read_bytes(), self.desk.workspace_revision))

    def test_credential_failure_compensates_workspace_and_allows_retry(self):
        account, ws = self.desk.account, self.desk.workspace
        with patch.object(account, 'save', side_effect=OSError(COOKIE)):
            self.api('mhy_sync',dict(cookie=COOKIE),400)
        self.assertFalse(ws.path.exists() or account.path.exists() or ws.data['accountChars'])
        self.api('mhy_sync',dict(cookie=COOKIE))
        old = account.path.read_bytes(), ws.path.read_bytes(), self.desk.workspace_revision
        other = {'琴':dict(level=80, ascension=6, talents=[1,2,3])}
        observed = []
        def fail(*_):
            observed.append(load(ws.path)['accountChars'])
            raise OSError(QR_COOKIE)
        with patch.object(mhy_sync,'collect',return_value=(other,'111***222')):
            with patch.object(account,'save',side_effect=fail):
                self.api('mhy_sync',dict(cookie=QR_COOKIE),400)
            self.assertEqual(observed,[other])
            self.assertTrue(old == (account.path.read_bytes(), ws.path.read_bytes(), self.desk.workspace_revision))
            self.assertEqual(ws.data,load(ws.path))
            result = self.api('mhy_sync',dict(cookie=QR_COOKIE))
        current = account.path.read_bytes(), ws.path.read_bytes(), self.desk.workspace_revision
        with patch.object(account,'restore',side_effect=OSError(COOKIE)):
            failure = self.api('sync_undo',dict(token=result['undo']),400)
            self.assertEqual(failure['code'],'ACCOUNT_UNDO_FAILED')
        self.assertTrue(current == (account.path.read_bytes(), ws.path.read_bytes(), self.desk.workspace_revision))
        self.assertEqual(ws.data,load(ws.path))
        self.api('sync_undo',dict(token=result['undo']))
        self.assertTrue(account.path.read_bytes() == old[0])
        self.assertFalse(list(ws.path.parent.glob('*.bak')))
        self.assertFalse(list(ws.path.parent.glob('*.lock')))

    def test_double_failure_preserves_backup_and_disables_background_refresh(self):
        account, ws = self.desk.account, self.desk.workspace
        self.api('mhy_sync',dict(cookie=COOKIE))
        previous, original = account.path.read_bytes(), ws.path.read_bytes()
        other = {'琴':dict(level=80, ascension=6, talents=[1,2,3])}
        replace = Path.replace
        def fail_restore(path, target):
            if path.suffix == '.bak':
                raise PermissionError(QR_COOKIE)
            return replace(path, target)
        with patch.object(mhy_sync,'collect',return_value=(other,'111***222')), \
                patch.object(account,'save',side_effect=OSError(COOKIE)), patch.object(Path,'replace',fail_restore):
            result = self.api('mhy_sync',dict(cookie=QR_COOKIE),400)
        self.assertEqual(result['code'],'ACCOUNT_RECOVERY_REQUIRED')
        self.assertIn('已停用后台刷新',result['error'])
        self.assertFalse(self.desk.mhy_selected)
        self.assertIsNone(self.desk.undo_sync)
        self.assertTrue(account.path.read_bytes() == previous)
        self.assertEqual([path.read_bytes() for path in ws.path.parent.glob('*.bak')],[original])
        with patch.object(account,'refresh') as refresh:
            self.assertEqual(self.desk.progress(manual=True)['status'],'local')
            refresh.assert_not_called()

    def test_another_window_clear_wins_over_old_undo_and_refresh(self):
        self.api('mhy_sync',dict(cookie=COOKIE))
        login = self.api('mhy_sync',dict(cookie=QR_COOKIE))
        account, ws = self.desk.account, self.desk.workspace
        other = desktop.Desk(state_dir=ws.path.parent)
        other.action('mhy_clear',{})
        original = ws.path.read_bytes()
        self.api('sync_undo',dict(token=login['undo']),400)
        self.assertFalse(account.path.exists())
        self.assertFalse(account.status()['hasCookie'])
        self.assertEqual(ws.path.read_bytes(),original)
        self.assertEqual(self.desk.progress(manual=True)['status'],'local')

    def test_mhy_stages_are_optional_and_validated_before_publication(self):
        for stage in (5,6,True,7):
            details = dict(base=dict(id=10000052,level=80,ascension=stage),
                           weapon=dict(name='「渔获」',level=80,ascension=stage))
            with self.subTest(stage=stage), patch.object(mhy_sync,'read_list',side_effect=[
                    [dict(game_uid=UID,region='cn_gf01')],[dict(id=10000052)],[details]]):
                if type(stage) is int and stage in (5,6):
                    result = self.api('mhy_sync',dict(cookie=COOKIE))
                    row = result['accountChars']['雷电将军']
                    self.assertEqual((row['ascension'],row['weapon']['ascension']),(stage,stage))
                else:
                    previous = self.desk.account.path.read_bytes()
                    self.api('mhy_sync',dict(cookie=QR_COOKIE),400)
                    self.assertTrue(self.desk.account.path.read_bytes() == previous)

    def test_cancel_during_sync(self):
        self.mock.steps = ['Confirmed']
        self.mock.resume.clear()
        self.mock.bound = threading.Event()
        body = dict(qrId=self.api('mhy_qr_start')['qrId'])
        result = []
        worker = threading.Thread(target=lambda:result.append(self.api('mhy_qr_poll',body)))
        worker.start()
        try:
            self.assertTrue(self.mock.bound.wait(3))
            self.assertEqual(self.api('mhy_qr_poll',dict(body,phaseOnly=True))['status'],'syncing')
            self.api('mhy_qr_cancel',body)
            self.assertIsNone(self.desk.qr.current)
        finally:
            self.mock.resume.set()
            worker.join(4)
        self.assertNotEqual(result[0]['status'],'confirmed')
        self.assertNotIn('/list', self.mock.calls)
        self.assertFalse(self.desk.account.path.exists())
        self.assertFalse(self.desk.workspace.data['accountChars'])

    def test_dpi_and_resolution(self):
        def rect(hwnd, ptr):
            ptr._obj.right, ptr._obj.bottom = 3840,2160
            return True
        with patch.object(service.winreg,'OpenKey',side_effect=OSError), patch.object(ctypes.windll,'user32') as user, \
                patch.object(ctypes.windll,'shcore') as shcore:
            user.GetClientRect.side_effect = rect
            user.SetThreadDpiAwarenessContext.side_effect = AttributeError
            user.SetProcessDpiAwarenessContext.side_effect = [1,0,AttributeError,OSError]
            shcore.SetProcessDpiAwareness.side_effect = [0,-1,AttributeError]
            for _ in range(4):
                size,_=service.game_info(1)
                self.assertEqual(size,(3840,2160))
                self.assertTrue(service.valid_client(1,size))
            self.assertEqual(shcore.SetProcessDpiAwareness.call_count,3)
            shcore.SetProcessDpiAwareness.assert_called_with(2)
            self.assertEqual(user.SetProcessDPIAware.call_count,2)
        for size in [(1600,900),(1920,1200)]:
            self.assertFalse(service.valid_client(1,size))

    def test_per_monitor_context_restored_even_on_failure(self):
        with patch.object(ctypes.windll,'user32') as user:
            previous = 0x123456789
            user.SetThreadDpiAwarenessContext.side_effect = [0,previous,1,previous,1]
            def rect(hwnd,ptr):
                ptr._obj.right,ptr._obj.bottom = 2560,1440
                return True
            user.GetClientRect.side_effect = rect
            self.assertEqual(service.client_size(1),(2560,1440))
            user.GetClientRect.side_effect = OSError
            with self.assertRaises(OSError):
                service.client_size(1)
            self.assertEqual([c.args[0].value for c in user.SetThreadDpiAwarenessContext.call_args_list],
                             [ctypes.c_void_p(v).value for v in (-4,-3,previous,-4,previous)])
            user.SetProcessDpiAwarenessContext.assert_not_called()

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
        self.mock.steps = [-3501, 'Created', 'Scanned', 'Confirmed']
        self.mock.slow = True
        with patch.object(service,'health',side_effect=self.fixture), \
                patch.object(desktop.ai_planner.Planner,'online_models',return_value=dict(models=['deepseek-flash','deepseek-chat'])):
            data = dict(url=self.srv.origin+'/?token='+self.srv.start_token, target=str(self.target),
                        good=sample(),cookie=COOKIE,shots='--shots' in sys.argv)
            subprocess.run(['node',str(TESTS_DIR/'test_accounts.js')],input=json.dumps(data),text=True,check=True,timeout=80)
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
