"""All filesystem, network and account inputs are isolated fixtures."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from src.resources import TESTS_DIR
from src import desktop_app as desktop
from src import good
from src import service


GOOD = b'{"format":"GOOD","materials":{"Mora":42}}'


class Discovery(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()

    def put(self, name, stamp, raw=GOOD):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(raw)
        os.utime(path, (stamp, stamp))
        return path

    def test_only_newest_valid_snapshot(self):
        self.put('Desktop/export.json', 101)
        self.put('Documents/game/bag.JSON', 103)
        self.put('Downloads/older.json', 102)
        for i, raw in enumerate([b'[]', b'{"format":"good"}', b'{"format":"GOOD","format":"GOOD"}',
                                 b'{"format":"GOOD"', b'\xff', GOOD.ljust(good.MAX_BYTES+1)]):
            self.put('Downloads/bad%d.json' % i, 110+i, raw)
        self.assertEqual(good.latest(self.root), (103_000_000_000, GOOD))
        boundary = GOOD.ljust(good.MAX_BYTES)
        path = self.put('Downloads/one/exact.json', 150, boundary)
        before = path.stat().st_mtime_ns
        self.assertEqual(good.latest(self.root), (before, boundary))
        self.assertEqual(path.read_bytes(), boundary)
        self.assertEqual(path.stat().st_mtime_ns, before)

    def test_depth_extensions_and_links(self):
        external = self.put('Outside/bag.json', 100)
        self.put('Desktop/dir/deeper/bag.json', 110)
        self.put('Downloads/bag.json.txt', 120)
        self.put('Documents/.hidden/bag.json', 130)
        (self.root/'Downloads/link.json').hardlink_to(external)
        try:
            (self.root/'Desktop/link').symlink_to(external.parent, target_is_directory=True)
        except OSError:  # Creating symlinks may require Developer Mode on Windows.
            pass
        with patch.object(Path, 'open', side_effect=AssertionError('out of scope')):
            self.assertIsNone(good.latest(self.root))

    def test_reparse_root_skipped(self):
        self.put('Desktop/bag.json', 140)
        real = Path.lstat
        def metadata(path):
            if path.name == 'Desktop':
                return Mock(st_mode=real(path).st_mode, st_file_attributes=1024)
            return real(path)
        with patch.object(Path, 'lstat', metadata):
            self.assertIsNone(good.latest(self.root))


class Progress(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.object(Path, 'home', return_value=self.root))
        for name in ('single', 'focus_bettergi', 'windows', 'read_frame'):
            self.enterContext(patch.object(service, name, side_effect=AssertionError('no game access')))
        self.desk = desktop.Desk(state_dir=self.root/'draft')
        self.account = self.desk.account = Mock()
        self.account.status.return_value = dict(hasCookie=False, uid='')
        self.account.refresh.return_value = {'雷电将军':dict(level=76, talents=[3, 7, 8])}

    def test_local_only_import_restart_undo_and_scope(self):
        path = self.root/'Downloads/example.json'
        path.parent.mkdir()
        path.write_bytes(GOOD)
        probe = self.desk.progress()
        self.assertTrue(probe['available'])
        self.assertNotIn(path.name, json.dumps(probe))
        self.assertFalse(self.desk.workspace.data['owned'])
        with self.assertRaises(ValueError):
            self.desk.action('good_latest', dict(scope='account', path='bad'))
        imported = self.desk.action('good_latest', dict(scope=['摩拉']))
        self.assertEqual(imported['owned'], {'摩拉':42})
        self.assertFalse(self.desk.progress()['available'])
        reopened = desktop.Desk(state_dir=self.root/'draft')
        reopened.account = self.account
        self.assertFalse(reopened.progress()['available'])
        reverted = self.desk.action('sync_undo', dict(token=imported['undo']))
        self.assertTrue(self.desk.progress()['available'])
        self.desk.action('good',dict(content=GOOD.decode(),scope='account',modified=probe['stamp'],
                                     baseRevision=reverted['revision']))
        self.assertFalse(self.desk.progress()['available'])
        stamp = path.stat().st_mtime + 5
        os.utime(path,(stamp,stamp))
        self.assertTrue(self.desk.progress()['available'])
        self.account.refresh.assert_not_called()

    def test_saved_cookie_does_not_override_good(self):
        self.account.status.return_value['hasCookie'] = True
        self.assertEqual(self.desk.progress(True)['status'],'local')
        self.desk.mhy_selected = True
        path = self.root/'Downloads/new.json'
        path.parent.mkdir()
        path.write_bytes(GOOD)
        self.assertTrue(self.desk.progress(True)['available'])
        self.desk.action('good_latest',dict(scope='account'))
        self.assertEqual(self.desk.progress(True)['status'],'local')
        self.account.refresh.assert_not_called()

    def test_verified_steps_keep_one_pending_update(self):
        self.desk.mhy_selected = True
        self.account.status.return_value['hasCookie'] = True
        for _ in range(3):
            self.desk.after_step()
            self.desk.step_worker.join(2)
        with patch.object(desktop.time, 'monotonic', return_value=self.desk.next_refresh - 120):
            result = self.desk.poll_progress(False)
            self.assertEqual(result['status'], 'ready')
            self.desk.action('progress_apply', dict(refresh=result['refresh'],revision=0))
            self.assertEqual(self.desk.poll_progress(False)['status'], 'cooldown')
        self.account.refresh.assert_called_once()

    def test_after_task_throttle_and_safe_failure(self):
        self.desk.mhy_selected = True
        self.account.status.return_value['hasCookie'] = True
        self.account.refresh.side_effect = RuntimeError('private transport detail')
        with patch.object(desktop.time,'monotonic',return_value=50) as clock:
            result = self.desk.progress()
            self.assertEqual(result['status'], 'failed')
            self.assertNotIn('private', str(result))
            clock.return_value = 649
            self.assertEqual(self.desk.progress()['status'], 'cooldown')
            self.account.refresh.assert_called_once()
            clock.return_value = 650
            self.desk.progress()
            self.desk.progress(manual=True)
            self.assertEqual(self.account.refresh.call_count, 3)
        self.assertEqual(self.desk.workspace.data['lastSync'], 0)

    def test_refresh_advances_only_matching_goals_and_is_one_use(self):
        self.desk.mhy_selected = True
        self.account.status.return_value['hasCookie'] = True
        goal = {'name':'雷电将军','from':70,'to':80,'currentTalents':[1,8,6],'talents':[1,9,9]}
        self.desk.workspace.update(goals=[goal],owned={'摩拉':13})
        request = dict(refresh=self.desk.progress()['refresh'], revision=0)
        result = self.desk.action('progress_apply',request)
        self.assertTrue(result['goalsChanged'])
        self.assertEqual(self.desk.workspace.data['goals'],[{**goal, 'from':76, 'currentTalents':[1,8,8]}])
        self.assertEqual(result['owned'], {'摩拉':13})
        self.assertNotIn('undo', result)
        with self.assertRaises(ValueError):
            self.desk.action('progress_apply',request)

    def test_clear_or_edit_invalidates_pending_fetch(self):
        self.desk.mhy_selected = True
        self.account.status.return_value['hasCookie'] = True
        request = dict(refresh=self.desk.progress()['refresh'], revision=0)
        self.desk.action('workspace',dict(owned={'摩拉':17},roster={},revision=1))
        with self.assertRaises(ValueError):
            self.desk.action('progress_apply',request)
        self.desk.action('mhy_clear',{})
        with self.assertRaises(ValueError):
            self.desk.action('progress_apply',dict(request,revision=1))
        self.assertEqual(self.desk.workspace.data['owned'],{'摩拉':17})


def browser():
    from contextlib import ExitStack
    import subprocess
    import threading
    from tests.test_accounts import sample
    from tests.test_compass import sandbox, write

    with ExitStack() as stack:
        target, _, _ = sandbox(stack)
        root = target.parent
        export = root/'Downloads/sample.json'
        write(export, sample())
        stack.enter_context(patch.object(service, 'single', side_effect=AssertionError('no dispatch')))
        server = stack.enter_context(desktop.Server())
        goals = [{'name':'雷电将军','from':70,'to':90,'currentTalents':[1,6,6],'talents':[6,9,10],
                  'weapon':{'name':'渔获','from':60,'to':90}},
                 {'name':'香菱','from':60,'to':80,'currentTalents':[1,4,4],'talents':[1,8,8]}]
        server.desk.workspace.update(goals=goals, onboardingDone=True, owned={
            '天光·紫色':14, '天光·蓝色':12, '雷霆数珠':21, '天云草实':105, '绝云椒椒':52,
            '常燃火种':7, '勤劳·蓝色':9,'勤劳·紫色':12})
        thread = threading.Thread(target=server.run)
        thread.start()
        try:
            url = server.origin + '/?token=' + server.start_token
            subprocess.run(['node',str(TESTS_DIR/'test_progress.js')], input=json.dumps(dict(url=url)),
                           cwd=desktop.ROOT, text=True, check=True, timeout=60)
        finally:
            server.stop = True
            thread.join(5)


if __name__ == '__main__':
    import sys
    if sys.argv[1:] == ['--browser']:
        browser()
    else:
        unittest.main()
