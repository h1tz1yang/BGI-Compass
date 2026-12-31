"""Offline release layout and in-place migration checks, with synthetic user data."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts import build_portable as build
from src import resources, updater


class Portable(unittest.TestCase):
    def setUp(self):
        base = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.target = base/'BGI Compass'
        self.target.mkdir()
        self.stage = base/'release'
        self.allowed = build.application(self.stage)
        build.audit(self.stage, self.allowed)

    def test_release_covers_all_runtime_sources(self):
        for folder in (resources.SRC_DIR, resources.DATA_DIR, resources.UI_DIR):
            for path in folder.rglob('*'):
                if path.is_file() and path.suffix in {'.py', '.js', '.json', '.svg', '.html', '.css'}:
                    if not path.is_relative_to(resources.ICONS_DIR):
                        self.assertIn(path.relative_to(resources.ROOT).as_posix(), updater.RUNTIME_FILES)
        self.assertFalse(any(name.startswith(('runtime/', 'scripts/', 'tools/', 'ui/icons/',
                                              'state/', '.git/')) for name in updater.ALLOWED))

    def test_sync_migrates_old_files_only(self):
        # A matching installed file must not even be replaced with identical bytes.
        current = self.target/'LICENSE'
        current.write_bytes((self.stage/'LICENSE').read_bytes())
        identity = current.stat().st_ino
        protected = {}
        for name in ('state/workspace.json', 'state/ai-settings.json', 'state/ai-key.dpapi',
                     'tools/ggscanner/local.exe', 'ui/icons/art.png', 'game_data/public.json',
                     'reports/local.json', 'notes.py'):
            path = self.target/name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b'private')
            protected[path] = path.stat().st_mtime_ns
        for name in build.LEGACY_FILES:
            (self.target/name).write_bytes(b'old')
        build.sync_install(self.target, self.stage, self.allowed)
        self.assertEqual(current.stat().st_ino, identity)
        self.assertFalse(any((self.target/name).exists() for name in build.LEGACY_FILES))
        self.assertTrue(all((self.target/name).is_file() for name in self.allowed))
        for path, stamp in protected.items():
            self.assertEqual((path.read_bytes(), path.stat().st_mtime_ns), (b'private', stamp))

    def test_failed_cleanup_restores_old_layout(self):
        for name in ('desktop.py', 'ai_planner.py', 'app.py'):
            (self.target/name).write_bytes(b'old')
        unlink = Path.unlink
        def locked(path, *args, **kwargs):
            if path == self.target/'app.py':
                raise PermissionError
            unlink(path, *args, **kwargs)
        with patch.object(Path, 'unlink', locked), self.assertRaises(updater.UpdateError):
            build.sync_install(self.target, self.stage, self.allowed)
        self.assertEqual({p.relative_to(self.target).as_posix():p.read_bytes()
                          for p in self.target.rglob('*') if p.is_file()},
                         {'desktop.py':b'old', 'ai_planner.py':b'old', 'app.py':b'old'})
