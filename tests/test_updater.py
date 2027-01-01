"""Offline update tests. All writes, including synthetic account data, stay under temp."""
import io
import json
import os
from pathlib import Path
import stat
import tempfile
import threading
import unittest
from unittest.mock import patch
import urllib.error
import zipfile

from src import desktop_app as desktop
from src import offline
from src import service
from src import updater as u


TAG = 'v2.2.0'
PREFIX = 'BGI-Compass-' + TAG[1:] + '/'


class Response(io.BytesIO):
    status = 200

    def __init__(self, data, url=u.LATEST):
        super().__init__(data)
        self.headers = {'Content-Length': str(len(data))}
        self.url = url

    def geturl(self):
        return self.url


def release(tag=TAG):
    return Response(json.dumps(dict(tag_name=tag, body='说明\n<script>bad()</script>',
                                    zipball_url='https://invalid.example/evil')).encode())


def archive(extra=(), missing=None, version=TAG, files=u.ALLOWED, replacements=None):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as z:
        z.writestr(PREFIX, '')
        for name in sorted(files - {missing}):
            content = (u.ROOT/name).read_bytes()
            if name == u.VERSION_FILE:
                content = content.replace(u.VERSION.encode(), version[1:].encode())
            if replacements and name in replacements:
                content = replacements[name]
            z.writestr(PREFIX + name, content)
        for name in extra:
            z.writestr(name if isinstance(name, zipfile.ZipInfo) else PREFIX + name, 'bad')
    return Response(buf.getvalue(), u.ARCHIVE + TAG)


class Updates(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.job = u.Updater(self.root)
        self.http = self.enterContext(patch('urllib.request.OpenerDirector.open'))

    def run_job(self, response, **args):
        self.http.side_effect = [response]
        self.job.start(**args)
        self.job.thread.join(4)
        self.assertFalse(self.job.thread.is_alive())
        return self.job.status()

    def test_semver(self):
        self.assertGreater(u.version('v1.10.0'), u.version('v1.9.99'))
        for tag in ('1.2.0','v1.02.0','v2.0','v2.0.0-beta','v3.0.0/../x','v3.0.0\n','v４.0.0',None,7):
            with self.assertRaises(u.UpdateError):
                u.version(tag)

    def test_latest_and_older_releases(self):
        for tag, newer in ((TAG,True), (u.CURRENT,False), ('v1.1.2',False)):
            result = self.run_job(release(tag))
            self.assertEqual(result['phase'], 'checked', result)
            self.assertEqual((result['current'],result['latest'],result['available']), (u.CURRENT,tag,newer))
            self.assertEqual(self.http.call_args.args[0].full_url,u.LATEST)
            self.assertLessEqual(len(result['notes']),241)
        with self.assertRaises(u.UpdateError):
            self.job.start(install=True)

    def test_rate_limit_fallback_to_release_redirect(self):
        class Redirect(io.BytesIO):
            status = 302
            def __init__(self, location):
                super().__init__(b'')
                self.headers = {'Location': location}
        self.http.side_effect = [
            urllib.error.HTTPError(u.LATEST, 403, '', {}, None),
            Redirect(u.RELEASE_TAG_PREFIX + TAG),
        ]
        self.job.start()
        self.job.thread.join(4)
        result = self.job.status()
        self.assertEqual(result['phase'], 'checked', result)
        self.assertEqual((result['latest'], result['available']), (TAG, True))
        self.assertIn('限流', result['notes'])

    def test_rate_limit_offline_and_invalid_response(self):
        for reply, hint in [
                (urllib.error.HTTPError(u.LATEST,429,'',{},None),'上限'),
                (urllib.error.HTTPError(u.LATEST,403,'',{},None),'受限'),
                (TimeoutError(),'网络'), (release('v2.0.0?evil'),'标签'),
                (Response(b'{"tag_name":"v1.2.3","tag_name":"v1.2.4"}'),'格式'),
                (Response(b'{"tag_name":"v3.2.1","prerelease":true}'),'格式'),
                (Response(b'{}','https://evil.example/'),'异常'),
                (Response(b'x'*(u.MIB+1)),'过大')]:
            if isinstance(reply, urllib.error.HTTPError) and reply.code in (403, 429):
                self.http.side_effect = [reply, TimeoutError()]
                self.job.start()
                self.job.thread.join(4)
                result = self.job.status()
            else:
                result = self.run_job(reply)
            self.assertEqual(result['phase'],'error')
            self.assertFalse(result['available'])
            self.assertEqual(result['current'],u.CURRENT)
            self.assertIn(hint,result['message'])
        self.assertIsNone(u.DirectOnly().redirect_request(None,None,302,'',{},'https://evil.example/'))

    def test_project_metadata_is_optional(self):
        metadata = {'.editorconfig', 'pyproject.toml', 'package.json'}
        self.assertLessEqual(metadata, u.ALLOWED - u.RUNTIME_FILES)
        self.run_job(release())
        result = self.run_job(archive(files=u.RUNTIME_FILES), install=True)
        self.assertEqual(result['phase'], 'ready', result)
        self.assertTrue(all(not (self.root/name).exists() for name in metadata))

    def test_incompatible_split_is_rejected_before_publication(self):
        original = self.root/'desktop.py'
        original.write_bytes(b'old')
        source = (u.ROOT/'src/updater.py').read_text('utf8')
        for new in (source.replace("'desktop.py',", "'desktop.py', 'src/extra.py',", 1),
                    'RUNTIME_FILES = get_files_from_server()',
                    'RUNTIME_FILES = frozenset({private_credential})',
                    'invalid = ('):
            self.run_job(release())
            with patch.object(u,'publish') as publish:
                result = self.run_job(archive(['src/extra.py'],replacements={'src/updater.py':new}),install=True)
            publish.assert_not_called()
            self.assertEqual(result['code'],'UPDATE_LAYOUT_INCOMPATIBLE')
            self.assertIn('完整版本', result['message'])
            self.assertNotIn('private_credential',str(result))
            self.assertEqual(original.read_bytes(),b'old')
            self.assertEqual(list(self.root.iterdir()),[original])

    def test_publish_independently_restricts_write_and_removal(self):
        work = self.root/'.compass-update'
        for names, remove in [(['state/workspace.json'],[]), ([],['state/mhy_secret.json']),
                              (['../desktop.py'],[]), (['desktop.py'],['desktop.py']), ([],['src/service.py'])]:
            with self.subTest(names=names, remove=remove), self.assertRaises(u.UpdateError) as failure:
                u.publish(self.root, work, names, remove=remove)
            self.assertEqual(failure.exception.code,'UPDATE_NOT_ALLOWED')
        self.assertFalse(list(self.root.iterdir()))

    def test_exact_allowlist_and_development_confirmation(self):
        (self.root/'.git').mkdir()
        protected = ['state/draft.json','state/mhy_secret.dpapi','state/ai_secret.py','runtime/python.exe',
                     'runtime/bootstrap.py','tools/test.js','ui/icons/icon.svg','ui/icons/a.js','.git/config',
                     'dist/a.py','_preview/a.js','_portable_cache/a.py','Pro/a.js','data/draft.json',
                     'data/ai_secret.json','data/mhy_secret.json','ui/draft.json','draft.json',
                     '.github/workflows/ci.yml','.gitignore','.npmrc','local.toml','package-lock.json',
                     'defaults.json','scripts/update_data.py','src/extra.py','docs/notes.md',
                     'src/engine/unlisted.js','tools/ggscanner/tool.exe','mhy_secret.py','ai_secret.js','BGI Compass.exe','启动.cmd','ui/run.exe']
        def signature(path):
            return path.read_bytes(),path.stat().st_mtime_ns
        originals = {}
        for name in protected:
            path = self.root/name
            path.parent.mkdir(parents=True,exist_ok=True)
            path.write_bytes(b'local')
            originals[path] = signature(path)
        self.assertTrue(self.run_job(release())['development'])
        with self.assertRaisesRegex(u.UpdateError,'git pull'):
            self.job.start(install=True)
        with patch.object(desktop.subprocess,'Popen') as spawn:
            result = self.run_job(archive(protected),install=True,confirmed=True)
            spawn.assert_not_called()
        self.assertEqual(result['phase'],'ready',result)
        self.assertEqual(result['received'],result['total'])
        self.assertEqual(self.http.call_args.args[0].full_url,u.ARCHIVE+TAG)
        self.assertTrue(all((self.root/name).is_file() for name in u.ALLOWED))
        self.assertEqual(originals,{p:signature(p) for p in originals})
        self.assertFalse((self.root/'.compass-update').exists())

    def test_zip_slip_symlinks_missing_or_invalid_package(self):
        link = zipfile.ZipInfo(PREFIX + 'ui/alias')
        link.external_attr = (stat.S_IFLNK | 0o777) << 16
        for package in [archive([name]) for name in
                        ('../escape.py','ui/../../escape.py','ui\\..\\bad.py','C:/escape','/abs','UI/DESK.JS',link)] + [
                            archive(missing='desktop.py'),archive(missing='src/engine/core.js'),
                            archive(missing='data/defaults.json'),archive(version='v2.0.0'),
                            Response(b'corrupt',u.ARCHIVE+TAG)]:
            self.run_job(release())
            result = self.run_job(package,install=True)
            self.assertEqual(result['phase'],'error',result)
            self.assertEqual(list(self.root.iterdir()),[])

    def test_nested_engine_parent_cannot_redirect_to_workspace(self):
        import _winapi
        outside = self.root/'state'
        (outside/'engine').mkdir(parents=True)
        _winapi.CreateJunction(str(outside), str(self.root/'src'))
        with self.assertRaises(u.UpdateError):
            u.safe_target(self.root, 'src/engine/core.js')
        self.assertFalse((outside/'engine/core.js').exists())

    def test_local_hardlink_and_oversize_stream(self):
        original = self.root/'draft.json'
        original.write_text('private')
        (self.root/'desktop.py').hardlink_to(original)
        self.run_job(release())
        self.assertEqual(self.run_job(archive(),install=True)['phase'],'error')
        self.assertEqual(original.read_text(),'private')
        self.assertFalse((self.root/'src/ai_planner.py').exists())
        package = archive()
        package.headers = {}
        with patch.object(u,'MAX_ZIP',64):
            self.assertIn('过大',self.run_job(package,install=True)['message'])

    def test_late_write_failure_rolls_back_and_removes_new_files(self):
        (self.root/'src').mkdir()
        for name in ('desktop.py','src/service.py','README.md'):
            (self.root/name).write_bytes(b'old')
        self.run_job(release())
        replace = os.replace
        def fail(src,dest):
            if dest == self.root/'src/resources.py':
                raise PermissionError
            replace(src,dest)
        with patch.object(u.os,'replace',side_effect=fail):
            result = self.run_job(archive(),install=True)
        self.assertEqual(result['code'],'UPDATE_ROLLED_BACK')
        self.assertIn('已回滚',result['message'])
        self.assertEqual({p.relative_to(self.root).as_posix():p.read_bytes() for p in self.root.rglob('*') if p.is_file()},
                         {'desktop.py':b'old','src/service.py':b'old','README.md':b'old'})

    def test_failed_rollback_keeps_backup_and_sanitizes_failure(self):
        (self.root/'desktop.py').write_bytes(b'original')
        self.run_job(release())
        replace = os.replace
        def fail(src, dest):
            if dest == self.root/u.VERSION_FILE or ('backup' in Path(src).parts and dest == self.root/'desktop.py'):
                raise PermissionError('private_credential')
            replace(src,dest)
        with patch.object(u.os,'replace',side_effect=fail):
            result = self.run_job(archive(),install=True)
        self.assertEqual(result['code'],'UPDATE_RECOVERY_REQUIRED')
        self.assertNotIn('private_credential',str(result))
        self.assertIn('手动恢复',result['message'])
        self.assertEqual((self.root/'.compass-update/backup/desktop.py').read_bytes(),b'original')

    def test_cleanup_warning_does_not_hide_primary_error_or_report_false_failure(self):
        self.run_job(release())
        with patch.object(u.shutil,'rmtree',side_effect=PermissionError('private_credential')):
            result = self.run_job(archive(),install=True)
        self.assertEqual(result['phase'],'ready')
        self.assertEqual(result['cleanupCode'],'UPDATE_CLEANUP_FAILED')
        self.assertNotIn('private_credential',str(result))
        self.assertTrue((self.root/u.VERSION_FILE).is_file())

    def test_error_code_is_reset_and_transport_details_stay_private(self):
        result = self.run_job(RuntimeError('private_credential'))
        self.assertEqual(result['code'],'UPDATE_FAILED')
        self.assertNotIn('private_credential',str(result))
        self.assertNotIn('code',self.run_job(release()))

    def test_cancel_download(self):
        self.run_job(release())
        package = archive()
        read = package.read1
        def cancel(length):
            self.job.cancel()
            return read(length)
        package.read1 = cancel
        self.assertEqual(self.run_job(package,install=True)['phase'],'cancelled')
        self.assertEqual(list(self.root.iterdir()),[])

    def test_loopback_commands_and_explicit_restart(self):
        with patch.object(offline,'local_dir',side_effect=lambda name:self.root/name), \
                patch.object(service,'ROOT',self.root), desktop.Server() as srv, \
                patch.object(desktop.subprocess,'Popen') as spawn:
            self.job = srv.desk.updater = u.Updater(self.root, srv.operation)
            (self.root/'BGI Compass.exe').touch()
            srv.timeout = .03
            thread = threading.Thread(target=srv.run)
            thread.start()
            try:
                key = desktop.request(srv,'start',srv.start_token)[1]['session']
                def api(name,body=None,code=200):
                    status,data = desktop.request(srv,name,key,body)
                    self.assertEqual(status,code,data)
                    return data
                for text in ('检查更新','更新到最新版','有没有新版本'):
                    self.assertEqual(api('parse_nl',dict(text=text))['actions'],[dict(type='checkUpdate')])
                api('update_restart',code=400)
                api('update_check',dict(url='https://evil.example'),400)
                api('update_install',dict(confirmed=1),400)
                self.http.side_effect = [release(),archive()]
                api('update_check')
                self.job.thread.join(4)
                self.assertTrue(api('update_status')['available'])
                api('update_install',dict(confirmed=False))
                self.job.thread.join(4)
                self.assertEqual(api('update_status')['phase'],'ready')
                api('update_restart',dict(path='bad.exe'),400)
                spawn.assert_not_called()
                self.assertTrue(api('update_restart')['relaunched'])
                spawn.assert_called_once_with([str(self.root/'BGI Compass.exe')],cwd=desktop.ROOT)
                thread.join(2)
                self.assertFalse(thread.is_alive())
            finally:
                srv.stop = True
                thread.join(2)


if __name__ == '__main__':
    unittest.main()
