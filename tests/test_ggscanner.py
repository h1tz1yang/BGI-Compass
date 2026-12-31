"""Isolated GGScanner release, watch, import and undo tests. No UAC/network/game."""
import hashlib
import io
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
import zipfile

from src import desktop_app as desktop
from src import ggscanner as gg
from src import good_import


def export(version=3, level=80):
    return json.dumps(dict(format='GOOD', version=version, source='yas-GOODScanner',
        metadata={'uid':'123456789','nickname':'Test'}, artifacts=[], achievements=[100],
        characters=[dict(key='Furina', level=level, ascension=6, constellation=1, element='hydro',
                         talent=dict(auto=6, skill=8, burst=9))],
        weapons=[dict(key='FavoniusSword', level=70, ascension=5, refinement=3, lock=True,
                      location='Furina')])).encode()


class Scanner(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.object(Path, 'home', return_value=self.root))
        self.enterContext(patch.object(gg, 'ROOT', self.root))
        self.enterContext(patch.object(gg, 'TOOLS_DIR', self.root/'tools'))
        self.enterContext(patch.object(gg, 'SCANNER_DIR', self.root/'tools/ggscanner'))
        self.data = b'MZ' + bytes(256)
        self.enterContext(patch.object(gg, 'SIZE', len(self.data)))
        self.enterContext(patch.object(gg, 'SHA256', hashlib.sha256(self.data).hexdigest()))
        self.dest = self.root/'tools/ggscanner'/gg.EXE
        self.stop = threading.Event()
        self.opener = self.enterContext(patch.object(gg.urllib.request,'build_opener')).return_value
        self.launch = self.enterContext(patch.object(gg.os,'startfile'))

    def response(self, data, url=gg.URL):
        stream = io.BytesIO(data)
        stream.headers = {'Content-Length':str(len(data))}
        stream.geturl = lambda: url
        self.opener.open.return_value = stream
        return stream

    def test_official_only_and_precedence(self):
        other = self.root/'Downloads'/gg.EXE
        other.parent.mkdir()
        (other.parent/'GGScanner.exe').write_bytes(self.data)
        other.write_bytes(b'bad')
        self.assertIsNone(gg.detect())
        other.write_bytes(self.data)
        self.assertEqual(gg.detect(), other)
        self.dest.parent.mkdir(parents=True)
        self.dest.write_bytes(self.data)
        self.assertEqual(gg.detect(), self.dest)
        self.launch.assert_not_called()

    def test_download_progress_and_hash(self):
        progress = []
        for data in (b'MZ', b'X'*len(self.data)):
            self.response(data)
            with self.assertRaisesRegex(ValueError,'校验'):
                gg.download(self.stop, progress.append)
            self.assertFalse(self.dest.exists())
        self.response(self.data, 'https://release-assets.githubusercontent.com/asset')
        job = gg.Session()
        job.get()
        job.thread.join(3)
        self.assertEqual(job.status()['phase'], 'idle')
        self.assertIn('大世界',job.status()['message'])
        self.assertTrue(job.installed)
        self.assertEqual(job.downloaded,len(self.data))
        self.assertEqual(gg.detect(), self.dest)
        self.assertEqual(self.opener.open.call_args.args[0],gg.URL)
        self.launch.assert_not_called()

    def test_limits_cancel_and_redirect(self):
        for url in ('http://release-assets.githubusercontent.com/x',
                    'https://objects.githubusercontent.com.example.net/file',
                    'https://github.com/other/release', 'https://evil.invalid'):
            with self.assertRaises(ValueError):
                gg.ReleaseRedirect().redirect_request(None,None,302,'',{},url)
            self.response(self.data,url)
            with self.assertRaises(ValueError):
                gg.download(self.stop, lambda _: None)
        self.response(self.data).headers = {}
        with patch.object(gg,'LIMIT',4), self.assertRaises(ValueError):
            gg.download(self.stop,lambda _: None)
        self.response(self.data)
        with self.assertRaises(InterruptedError):
            gg.download(self.stop,lambda _: self.stop.set())
        self.assertEqual(list(self.dest.parent.iterdir()),[])

    def test_zip_slip_and_zip_validation(self):
        link = zipfile.ZipInfo(gg.EXE)
        link.external_attr = 0o120777 << 16
        for member in ('../bad.exe', '..\\bad.exe', 'C:/bad.exe', '/bad.exe',link,'GGScanner.exe',gg.EXE):
            payload = io.BytesIO()
            with zipfile.ZipFile(payload, 'w') as bundle:
                bundle.writestr(member, self.data)
            self.response(payload.getvalue())
            if member == gg.EXE:
                self.assertEqual(gg.download(self.stop,lambda _: None), self.dest)
            else:
                with self.assertRaises(ValueError):
                    gg.download(self.stop,lambda _: None)
                self.assertFalse(self.dest.exists())
                self.assertFalse(list(self.root.rglob('bad.exe')))

    def test_good_versions_and_limits(self):
        desk = desktop.Desk(state_dir=self.root/'draft')
        for version in (1,2,3):
            data = good_import.parse(export(version),desk.workspace)
            self.assertEqual(data['accountChars']['芙宁娜']['weapon']['name'],'西风剑')
            self.assertNotIn('metadata',data)
        for version in (0,True,'3',4):
            with self.assertRaises(ValueError):
                good_import.parse(export(version),desk.workspace)
        material = dict(format='GOOD',version=3,materials={'Mora':123})
        self.assertEqual(good_import.parse(json.dumps(material).encode(),desk.workspace)['items'],{'摩拉':123})
        data = good_import.parse(export(3,100),desk.workspace)
        self.assertEqual(data['accountChars']['芙宁娜']['level'],90)
        self.assertEqual(data['capped'],1)

    def test_watch_autosync_and_undo(self):
        desk = desktop.Desk(state_dir=self.root/'draft')
        self.dest.parent.mkdir(parents=True)
        self.dest.write_bytes(self.data)
        folder = self.dest.parent
        (folder/'good_export_2026-12-29_00-00-00.json').write_bytes(export())
        desk.workspace.update(owned={'摩拉':500},accountChars={'琴':dict(level=70,talents=[1,2,3])})
        status = desk.action('gg_launch',{})
        self.assertEqual(status['phase'],'watch')
        for hint in ('大世界','自动按 C','Esc','鼠标右键'):
            self.assertIn(hint,status['message'])
        self.launch.assert_called_once_with(str(self.dest),cwd=str(folder))
        for name in ('good_export_partial_2026-12-29_00-00-01.json','settings.json','genshin_export_2026-12-29_00-00-02.json'):
            (folder/name).write_bytes(export())
        path = folder/'good_export_2026-12-29_00-00-03.json'
        path.write_bytes(export()[:24])
        self.assertEqual(desk.action('gg_status',{})['phase'],'watch')
        path.write_bytes(export())
        self.assertEqual(desk.action('gg_status',{})['phase'],'ready')
        sync = desk.action('gg_import',{})
        self.assertEqual(sync['owned'],{'摩拉':500})
        self.assertEqual(set(sync['accountChars']),{'琴','芙宁娜'})
        self.assertEqual(desk.action('gg_status',{})['phase'],'idle')
        with self.assertRaises(ValueError):
            desk.action('gg_import',{})
        restored = desk.action('sync_undo',dict(token=sync['undo']))
        self.assertEqual(set(restored['accountChars']),{'琴'})
        imported = desk.action('good_latest',dict(scope='account',baseRevision=restored['revision']))
        self.assertEqual(imported['accountChars'],sync['accountChars'])

    def test_watch_retries_corrupt_and_incomplete_export_in_place(self):
        watch = gg.Watch(self.root)
        path = self.root/'good_export_2026-12-29_00-00-01.json'
        damaged = json.loads(export())
        del damaged['characters'][0]['talent']['skill']
        for raw in (b'', b'\xff', export()[:75], b'{"format":"GOOD","format":"GOOD"}',
                    b'['*1200+b']'*1200, json.dumps(damaged).encode()):
            path.write_bytes(raw)
            self.assertFalse(watch.poll())
            self.assertIn('重试', watch.warning)
            self.assertIsNone(watch.pending)
        path.write_bytes(export())
        self.assertTrue(watch.poll())
        self.assertEqual(watch.pending[1],export())
        self.assertFalse(watch.warning)
        path.write_bytes(b'corrupt')
        self.assertTrue(watch.poll())
        self.assertEqual(watch.pending[1],export())

    def test_watch_wrong_version_source_size_and_timeout(self):
        session = gg.Session()
        self.assertIn(gg.VERSION,session.launch(1)['message'])
        self.launch.assert_not_called()
        session.watch = watch = gg.Watch(self.root)
        path = self.root/'good_export_2026-12-29_00-00-02.json'
        for raw, hint in [(export(True),'版本'), (export(4),'版本'), (export('3'),'版本'),
                          (export().replace(b'yas-GOODScanner',b'untrusted'),'来源'),
                          (bytes(gg.good.MAX_BYTES+1),'2 MiB')]:
            path.write_bytes(raw)
            status = session.status()
            self.assertEqual(status['phase'],'watch')
            self.assertIn(hint,status['message'])
            self.assertIsNone(watch.pending)
        with patch.object(gg.time,'monotonic',return_value=watch.deadline):
            status = session.status()
        self.assertEqual(status['phase'],'idle')
        self.assertIn('超时',status['message'])
        self.assertIn('30 分钟',status['message'])
        self.assertIsNone(session.watch)

    def test_watch_directory_replacement_and_unsafe_files(self):
        folder = self.root/'exports'
        folder.mkdir()
        watch = gg.Watch(folder)
        name = 'good_export_2026-12-29_00-00-01.json'
        (folder/name).mkdir()
        self.assertFalse(watch.poll())
        original = self.root/'elsewhere.json'
        original.write_bytes(export())
        os.link(original,folder/'good_export_2026-12-29_00-00-02.json')
        self.assertFalse(watch.poll())
        folder.rename(self.root/'old')
        folder.mkdir()
        (folder/name).write_bytes(export())
        with self.assertRaisesRegex(ValueError,'目录已被替换'):
            watch.poll()
        self.assertIsNone(watch.pending)

    def test_watch_file_swapped_after_read_and_bad_sibling_do_not_win(self):
        watch = gg.Watch(self.root)
        path = self.root/'good_export_2026-12-29_00-00-02.json'
        path.write_bytes(export())
        regular = gg.regular
        def swap(candidate):
            if candidate == path and check.call_count == 2:
                candidate.rename(self.root/'old.json')
                candidate.write_bytes(export(3,90))
            return regular(candidate)
        with patch.object(gg,'regular',side_effect=swap) as check:
            self.assertFalse(watch.poll())
        self.assertIsNone(watch.pending)
        (self.root/'good_export_2026-12-29_00-00-03.json').write_bytes(b'{')
        self.assertTrue(watch.poll())
        self.assertEqual(watch.pending[1],export(3,90))

    def test_cancel_during_poll_never_publishes_ready(self):
        session = gg.Session()
        session.watch = watch = gg.Watch(self.root)
        def cancel():
            session.cancel()
            return True
        with patch.object(watch,'poll',side_effect=cancel):
            status = session.status()
        self.assertEqual(status['phase'],'idle')
        self.assertIn('已停止监听',status['message'])
        self.assertIsNone(session.watch)

    def test_cancel_and_changed_revision(self):
        desk = desktop.Desk(state_dir=self.root/'draft')
        self.dest.parent.mkdir(parents=True)
        self.dest.write_bytes(self.data)
        for op in ('gg_launch','gg_get','gg_import','gg_status','gg_cancel'):
            with self.assertRaises(ValueError):
                desk.action(op,{'path':'bad'})
        desk.action('gg_launch',{})
        self.assertEqual(desk.action('gg_cancel',{})['phase'],'idle')
        desk.action('gg_launch',{})
        (self.dest.parent/'good_export_2026-12-29_12-00-02.json').write_bytes(export())
        self.assertEqual(desk.action('gg_status',{})['phase'],'ready')
        desk.advance_revision()
        with self.assertRaisesRegex(ValueError,'库存已更改'):
            desk.action('gg_import',{})
        self.assertFalse(desk.workspace.data['accountChars'])


def browser():
    """Real Chrome and loopback API, with only release transport and UAC mocked."""
    from contextlib import ExitStack
    import subprocess
    from src import offline
    from src import service
    from tests.test_compass import sandbox

    script = r"""
const {chromium} = require('playwright'), assert = require('node:assert/strict');
(async()=>{
  const browser = await chromium.launch({channel:'chrome', headless:true});
  try {
    const page = await browser.newPage({viewport:{width:1180,height:840},reducedMotion:'reduce'});
    const errors = [];
    page.on('pageerror',e=>errors.push(e.message));
    page.on('response',r=>{if(r.status()>=400) errors.push([r.status(),r.url()])});
    page.setDefaultTimeout(8000);
    await page.goto(process.argv[1]);
    const click = async sel=>{await page.locator(sel).click();await page.waitForSelector('main:not([inert])')};
    for(let i=0;i<3;i++) await click('#wizardNext');
    await page.locator('#wizard #ggAction:has-text("一键获取")').waitFor();
    await page.setViewportSize({width:375,height:720});
    assert(await page.evaluate(()=>document.querySelector('main').scrollWidth<=375));
    await page.setViewportSize({width:1180,height:840});
    await click('#ggAction');
    await page.locator('#ggAction:has-text("启动 GGScanner 并自动导入")').waitFor();
    const guide = page.locator('#ggGuide');
    assert(await guide.isVisible());
    for(const text of ['大世界','不要提前按 C','简体中文','16:9','昵称','HDR','Esc','右键','打开界面'])
      assert((await guide.innerText()).includes(text));
    await page.setViewportSize({width:375,height:720});
    assert(await page.evaluate(()=>document.querySelector('main').scrollWidth<=375));
    await page.setViewportSize({width:1180,height:840});
    await click('#ggAction');
    await page.locator('#accountHint:has-text("已同步 1 名角色")').waitFor();
    await click('#toast button:has-text("撤回")');
    await page.locator('#toast:has-text("已撤回同步")').waitFor();
    await click('#skipWizard');
    await click('#emptyAction');
    await page.locator('#setup #ggAction:has-text("启动 GGScanner 并自动导入")').waitFor();
    assert.deepEqual(errors,[]);
    console.log('Chrome GGScanner · 第 4 步、下载、启动、监听、自动导入、撤回、准备页和窄屏通过');
  } finally { await browser.close() }
})().catch(e=>{console.error(e);process.exitCode=1});
"""
    with ExitStack() as stack:
        target, _, _ = sandbox(stack)
        root = target.parent
        data = b'MZfixture'
        stack.enter_context(patch.object(gg,'ROOT',root))
        stack.enter_context(patch.object(gg,'TOOLS_DIR',root/'tools'))
        stack.enter_context(patch.object(gg,'SCANNER_DIR',root/'tools/ggscanner'))
        stack.enter_context(patch.object(gg,'SIZE',len(data)))
        stack.enter_context(patch.object(gg,'SHA256',hashlib.sha256(data).hexdigest()))
        transport = stack.enter_context(patch.object(gg.urllib.request,'build_opener'))
        stream = io.BytesIO(data)
        stream.headers = {}
        stream.geturl = lambda: gg.URL
        transport.return_value.open.return_value = stream

        def launch(exe, cwd):
            assert Path(exe) == root/'tools/ggscanner'/gg.EXE
            (Path(cwd)/'good_export_2026-12-29_00-00-00.json').write_bytes(export())

        stack.enter_context(patch.object(gg.os,'startfile',side_effect=launch))
        stack.enter_context(patch.object(service,'single',side_effect=AssertionError('no dispatch')))
        stack.enter_context(patch.object(offline,'local_dir',side_effect=lambda name:root/name))
        server = stack.enter_context(desktop.Server())
        thread = threading.Thread(target=server.run)
        thread.start()
        try:
            url = server.origin+'/?token='+server.start_token
            subprocess.run(['node','-e',script,url],check=True,timeout=45)
            assert not server.desk.workspace.data['accountChars']
        finally:
            server.stop = True
            thread.join(5)


if __name__ == '__main__':
    import sys
    if sys.argv[1:] == ['--browser']:
        browser()
    else:
        unittest.main()
