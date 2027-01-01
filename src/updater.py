"""Fixed-source updater. The installed version alone decides which files may change."""
import ast
from collections.abc import Callable, Iterable
import http.client
import io
import json
import os
from pathlib import Path
import re
import shutil
import stat
import threading
import time
import urllib.error
import urllib.request
import zipfile
from typing import BinaryIO

from src.resources import ROOT, VERSION

LATEST = 'https://api.github.com/repos/h1tz1yang/BGI-Compass/releases/latest'
RELEASE_PAGE = 'https://github.com/h1tz1yang/BGI-Compass/releases/latest'
RELEASE_TAG_PREFIX = 'https://github.com/h1tz1yang/BGI-Compass/releases/tag/'
ARCHIVE = 'https://codeload.github.com/h1tz1yang/BGI-Compass/zip/refs/tags/'
CURRENT = 'v' + VERSION
MIB = 1024 * 1024
MAX_ZIP = 32 * MIB
VERSION_FILE = 'src/resources.py'
RUNTIME_FILES = frozenset({
    'desktop.py', 'src/__init__.py', 'src/ai_planner.py', 'src/app.py', 'src/desktop_app.py',
    'src/fight_config.py', 'src/game_data.py', 'src/ggscanner.py', 'src/good.py',
    'src/good_import.py', 'src/good_scanner.py', 'src/healer.py', 'src/icon_assets.py',
    'src/installer.py', 'src/mhy_sync.py', 'src/mhy_verify.py', 'src/offline.py',
    'src/onboarding.py', 'src/passport_qr.py', 'src/qr_svg.py', VERSION_FILE,
    'src/script_repo.py', 'src/service.py', 'src/updater.py',
    'src/engine/core.js', 'src/engine/engine.js', 'src/engine/host.js',
    'data/catalog.json', 'data/public.json', 'data/defaults.json', 'data/good_keys.json',
    'data/route_pins.json', 'ui/index.html', 'ui/desk.js', 'ui/desk.css',
    'ui/original_resin.svg', 'ui/condensed_resin.svg',
})
# Older archives may omit project metadata. Never expand this to a root-level glob.
ALLOWED = RUNTIME_FILES | {
    '.editorconfig', 'pyproject.toml', 'package.json',
    'README.md', 'docs/CHANGELOG.md', 'docs/使用说明.md', 'docs/功能总览.md',
    'docs/assets/compass.svg', 'docs/assets/afk-team-dark.png', 'docs/assets/afk-team-light.png',
    'docs/assets/artifacts-dark.png', 'docs/assets/autoscan-dark.png', 'docs/assets/bag-scan-dark.png',
    'docs/assets/clean-clone-dark.png', 'docs/assets/growth-dark.png', 'docs/assets/growth-light.png',
    'docs/assets/nl-options-dark.png', 'docs/assets/theater.png', 'docs/assets/today.png',
    'docs/assets/updater-dark.png', 'docs/assets/wizard.png',
}
DEV_WARNING = '当前为开发仓库，建议用 git pull 更新。仅更新运行文件会覆盖本地修改，是否继续？'


class UpdateError(ValueError):
    def __init__(self, message: str, code: str = 'UPDATE_REJECTED') -> None:
        super().__init__(message)
        self.code = code


class Cancelled(Exception):
    pass


class RecoveryRequired(UpdateError):
    def __init__(self, message: str) -> None:
        super().__init__(message, 'UPDATE_RECOVERY_REQUIRED')


def version(tag: str) -> tuple[int, ...]:
    if not isinstance(tag, str) or not re.fullmatch(r'v(?:0|[1-9][0-9]{0,8})(?:\.(?:0|[1-9][0-9]{0,8})){2}', tag):
        raise UpdateError('GitHub 版本标签无效。')
    return tuple(map(int, tag[1:].split('.')))


class DirectOnly(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl) -> None:
        return None


def transfer(url: str, out: BinaryIO, limit: int, stop: threading.Event,
             progress: Callable[[int, int], None]) -> None:
    opener = urllib.request.build_opener(DirectOnly())
    req = urllib.request.Request(url, headers={'User-Agent': 'BGI-Compass/' + VERSION,
                                               'Accept': 'application/vnd.github+json' if url == LATEST else 'application/zip'})
    deadline = time.monotonic() + (15 if url == LATEST else 150)
    try:
        with opener.open(req, timeout=8) as response:
            if response.status != 200 or response.geturl() != url:
                raise UpdateError('GitHub 返回了异常响应。')
            header = response.headers.get('Content-Length')
            if header is not None and not re.fullmatch('[0-9]{1,10}', header):
                raise UpdateError('下载长度无效。')
            total = int(header or 0)
            if total > limit:
                raise UpdateError('GitHub 返回的文件过大。')
            size = 0
            while True:
                if stop.is_set():
                    raise Cancelled
                if time.monotonic() >= deadline:
                    raise TimeoutError
                block = response.read1(65536)
                if not block:
                    break
                size += len(block)
                if size > limit:
                    raise UpdateError('GitHub 返回的文件过大。')
                out.write(block)
                progress(size, total)
            if not size or (header is not None and size != total):
                raise UpdateError('下载不完整，请重试。')
    except urllib.error.HTTPError as exc:
        exc.close()
        if exc.code in (403, 429):
            raise UpdateError('GitHub 访问受限或请求次数已达上限，请稍后再试。') from None
        if exc.code == 404 and url == LATEST:
            raise UpdateError('GitHub 暂未提供正式版本。') from None
        raise UpdateError(f'GitHub 请求失败（HTTP {exc.code}），请稍后再试。') from None
    except (OSError, http.client.HTTPException):
        raise UpdateError('无法完成 GitHub 下载，请检查网络连接和磁盘空间后重试。') from None


def unique(pairs: list[tuple[str, object]]) -> dict:
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError
    return obj


def _latest_via_redirect(stop: threading.Event) -> str:
    """Zero-API-quota fallback: read only the 302 Location header from the official release page."""
    if stop.is_set():
        raise Cancelled
    opener = urllib.request.build_opener(DirectOnly())
    req = urllib.request.Request(RELEASE_PAGE, method='HEAD',
                                 headers={'User-Agent': 'BGI-Compass/' + VERSION})
    location = ''
    try:
        with opener.open(req, timeout=8) as response:
            location = response.headers.get('Location') or ''
    except urllib.error.HTTPError as exc:
        if exc.code in (301, 302, 303, 307, 308):
            location = exc.headers.get('Location') or ''
        exc.close()
    except (OSError, http.client.HTTPException):
        raise UpdateError('GitHub 访问受限或请求次数已达上限，请稍后再试。') from None
    if not location.startswith(RELEASE_TAG_PREFIX):
        raise UpdateError('GitHub 访问受限或请求次数已达上限，请稍后再试。')
    tag = location[len(RELEASE_TAG_PREFIX):].split('?', 1)[0].split('#', 1)[0].strip()
    version(tag)  # Strict semver validation.
    return tag


def latest(stop: threading.Event) -> dict:
    data = io.BytesIO()
    try:
        transfer(LATEST, data, MIB, stop, lambda *_: None)
    except UpdateError as exc:
        if '已达上限' in str(exc) or '访问受限' in str(exc):
            tag = _latest_via_redirect(stop)
            return dict(latest=tag, available=version(tag) > version(CURRENT),
                        notes='GitHub 接口限流，已通过发布页确认最新版本号。')
        raise
    try:
        release = json.loads(data.getvalue().decode('utf-8'), object_pairs_hook=unique)
        if (not isinstance(release, dict) or release.get('draft', False) is not False
                or release.get('prerelease', False) is not False):
            raise ValueError
        tag = release.get('tag_name')
        notes = release.get('body')
        if notes is None:
            notes = ''
        if not isinstance(notes, str):
            raise ValueError
        notes = re.sub(r'[\x00-\x1f\x7f\u202a-\u202e\u2066-\u2069\ud800-\udfff]', ' ', notes)
        notes = ' '.join(notes.split())
    except (ValueError, RecursionError):
        raise UpdateError('GitHub 发布信息格式异常。') from None
    return dict(latest=tag, available=version(tag) > version(CURRENT),
                notes=notes[:240] + ('…' if len(notes) > 240 else ''))


def check_runtime_layout(source: str) -> None:
    """Read the candidate's static inventory as data only. It cannot grant write access."""
    incompatible = UpdateError('新版运行文件结构已变化或无法确认，请下载完整版本后再更新。',
                               'UPDATE_LAYOUT_INCOMPATIBLE')
    if len(source) > 512 * 1024:
        raise incompatible
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError, RecursionError):
        raise incompatible from None
    declarations = [node.value for node in tree.body if isinstance(node, ast.Assign)
                    and any(isinstance(t, ast.Name) and t.id == 'RUNTIME_FILES' for t in node.targets)]
    if len(declarations) != 1:
        raise incompatible
    expr = declarations[0]
    if not (isinstance(expr, ast.Call) and isinstance(expr.func, ast.Name) and expr.func.id == 'frozenset'
            and not expr.keywords and len(expr.args) == 1 and isinstance(expr.args[0], (ast.Set, ast.List, ast.Tuple))):
        raise incompatible
    required = set()
    for item in expr.args[0].elts:
        if isinstance(item, ast.Name) and item.id == 'VERSION_FILE':
            required.add(VERSION_FILE)
        elif isinstance(item, ast.Constant) and type(item.value) is str:
            required.add(item.value)
        else:
            raise incompatible
    if required != RUNTIME_FILES:
        raise incompatible


def stage(archive: Path, folder: Path, tag: str, stop: threading.Event) -> list[str]:
    """Never use an archive-supplied path for extraction outside our fixed list."""
    prefix = 'BGI-Compass-' + tag[1:]
    names, selected, size = set(), {}, 0
    with zipfile.ZipFile(archive) as bundle:
        if len(bundle.infolist()) > 4096:
            raise UpdateError('更新包文件过多。')
        for item in bundle.infolist():
            raw = item.orig_filename
            parts = raw.removesuffix('/').split('/')
            kind = stat.S_IFMT(item.external_attr >> 16)
            if (raw != item.filename or '\\' in raw or ':' in raw or len(raw) > 512
                    or parts[0] != prefix or (len(parts) < 2 and not item.is_dir())
                    or any(not p or p.endswith(('.', ' ')) for p in parts)
                    or raw.casefold() in names or item.flag_bits & 1
                    or item.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)
                    or kind not in (0, stat.S_IFDIR if item.is_dir() else stat.S_IFREG)
                    or item.external_attr & stat.FILE_ATTRIBUTE_REPARSE_POINT):
                raise UpdateError('更新包包含不安全的路径、链接或重复文件。', 'UPDATE_UNSAFE_ARCHIVE')
            names.add(raw.casefold())
            size += item.file_size
            if size > 128 * MIB or item.file_size > 16 * MIB:
                raise UpdateError('更新包解压后过大。')
            name = '/'.join(parts[1:])
            if name in ALLOWED and not item.is_dir():
                selected[name] = item
        if not RUNTIME_FILES <= selected.keys():
            raise UpdateError('更新包缺少必要的运行文件，请下载完整版本。', 'UPDATE_RUNTIME_MISSING')
        for name, item in selected.items():
            target = safe_target(folder.parent, folder.name + '/' + name)
            target.parent.mkdir(parents=True, exist_ok=True)
            with bundle.open(item) as src, target.open('xb') as dst:
                while block := src.read(65536):
                    if stop.is_set():
                        raise Cancelled
                    dst.write(block)
            if not item.file_size or target.stat().st_size != item.file_size:
                raise UpdateError('更新包文件不完整。')
            if name.endswith('.png'):
                with target.open('rb') as image:
                    if image.read(8) != b'\x89PNG\r\n\x1a\n':
                        raise UpdateError('更新包图片格式无效。')
                continue
            text = target.read_text('utf-8-sig')
            if name == 'src/updater.py':
                check_runtime_layout(text)
            if name.endswith('.json') and not isinstance(json.loads(text, object_pairs_hook=unique), dict):
                raise UpdateError('更新包数据格式无效。')
            if name == VERSION_FILE and not re.search(
                    rf"""^VERSION = ['"]{re.escape(tag[1:])}['"]$""", text, re.M):
                raise UpdateError('更新包版本与发布标签不符。')
    return sorted(selected, key=lambda name: (name == VERSION_FILE, name))


def safe_target(root: Path, name: str) -> Path:
    # Check every ancestor, including src/ above src/engine/ and docs/ above assets/.
    if not name or Path(name).anchor or '..' in Path(name).parts or ':' in name:
        raise UpdateError('本地更新路径异常，已停止。', 'UPDATE_UNSAFE_TARGET')
    target = root/name
    path = root
    for part in Path(name).parts:
        path /= part
        try:
            meta = path.lstat()
        except FileNotFoundError:
            continue
        if (getattr(meta, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
                or (path == target and (not stat.S_ISREG(meta.st_mode) or meta.st_nlink != 1))
                or (path != target and not stat.S_ISDIR(meta.st_mode))):
            raise UpdateError('本地更新路径存在链接或异常文件，已停止。', 'UPDATE_UNSAFE_TARGET')
    return target


def publish(root: Path, work: Path, names: Iterable[str], *, remove: Iterable[str] = ()) -> None:
    # All paths are on the installation volume. Save every original before the first swap.
    names, remove = tuple(names), tuple(remove)
    paths = names + remove
    if (not set(paths) <= ALLOWED or len(paths) != len(set(paths)) or RUNTIME_FILES.intersection(remove)):
        raise UpdateError('更新文件不在本机允许范围内，已停止。', 'UPDATE_NOT_ALLOWED')
    backups, written = {}, []
    for name in paths:
        target = safe_target(root, name)
        if target.exists():
            backup = safe_target(work, 'backup/' + name)
            backup.parent.mkdir(parents=True, exist_ok=True)
            if backup.exists():
                raise UpdateError('更新备份目录存在冲突，已停止。', 'UPDATE_UNSAFE_TARGET')
            shutil.copy2(target, backup)
            backups[name] = backup
    try:
        for name in names:
            target = safe_target(root, name)
            target.parent.mkdir(parents=True, exist_ok=True)
            os.replace(safe_target(work, 'new/' + name), target)
            written.append(name)
        for name in remove:
            if name in backups:
                safe_target(root, name).unlink()
                written.append(name)
    except Exception:
        failed = False
        for name in reversed(written):
            try:
                target = safe_target(root, name)
                if name in backups:
                    os.replace(safe_target(work, 'backup/' + name), target)
                else:
                    target.unlink()
            except (OSError, UpdateError):
                failed = True
        if failed:
            raise RecoveryRequired('回滚未完成，请保留安装目录下的 .compass-update/backup 并手动恢复。') from None
        raise UpdateError('写入失败，已回滚。请检查权限或文件占用。', 'UPDATE_ROLLED_BACK') from None


class Updater:
    def __init__(self, root=ROOT, operation=None):
        self.root = Path(root).resolve()
        self.operation = operation or threading.Lock()
        self.lock = threading.RLock()
        self.stop = threading.Event()
        self.thread = None
        self.state = dict(current=CURRENT, latest='', available=False, notes='',
                          phase='idle', message='从 GitHub 检查正式版本。')

    def status(self) -> dict:
        with self.lock:
            return dict(self.state, development=os.path.lexists(self.root/'.git'))

    def _set(self, phase: str, message: str, **fields) -> None:
        with self.lock:
            self.state.update(phase=phase, message=message, **fields)

    def start(self, install: bool = False, confirmed: bool = False) -> dict:
        with self.lock:
            if self.state['phase'] == 'ready':
                return self.status()
            if self.thread and self.thread.is_alive():
                return self.status()
            if install:
                if not self.state['available']:
                    raise UpdateError('请先检查更新。')
                if self.status()['development'] and confirmed is not True:
                    raise UpdateError(DEV_WARNING)
                self._set('downloading', '正在下载更新包…', received=0, total=0)
            else:
                self._set('checking', '正在检查 GitHub 最新版本…', available=False, latest='', notes='')
            self.state.pop('code', None)
            self.state.pop('cleanupCode', None)
            self.stop.clear()
            self.thread = threading.Thread(target=self._run, args=(install,), daemon=not install)
            try:
                self.thread.start()
            except RuntimeError:
                self.thread = None
                self._set('error', '无法启动更新线程，请稍后重试。', code='UPDATE_THREAD_FAILED')
            return self.status()

    def cancel(self) -> dict:
        with self.lock:
            if self.state['phase'] in ('checking', 'downloading', 'verifying'):
                self.stop.set()
                self.state['message'] = '正在取消…'
            return self.status()

    def _run(self, install: bool) -> None:
        try:
            if install:
                self._install()
                warning = '临时文件未清理，请检查安装目录。' if self.state.get('cleanupCode') else ''
                self._set('ready', '更新完成，重启生效。' + warning, available=False)
            else:
                result = latest(self.stop)
                with self.lock:
                    if self.stop.is_set():
                        raise Cancelled
                    message = ('发现新版本' if result['available'] else '已是最新版本'
                               if result['latest'] == CURRENT else '当前版本高于 GitHub 正式版，无需更新。')
                    self._set('checked', message, **result)
        except Cancelled:
            self._set('cancelled', '已取消，当前版本未更改。')
        except UpdateError as exc:
            self._set('error', str(exc), code=exc.code)
        except OSError:
            self._set('error', '无法读写更新文件，请检查安装目录权限和可用空间。', code='UPDATE_IO')
        except (zipfile.BadZipFile, ValueError, RecursionError):
            self._set('error', '更新包校验失败，请重新检查更新。', code='UPDATE_INVALID_PACKAGE')
        except Exception:
            self._set('error', '更新中断，请检查安装目录或重新下载完整版本。', code='UPDATE_FAILED')

    def _progress(self, received: int, total: int) -> None:
        with self.lock:
            self.state.update(received=received, total=total)

    def _install(self) -> None:
        tag = self.state['latest']
        if version(tag) <= version(CURRENT):
            raise UpdateError('目标版本无效。')
        work = self.root/'.compass-update'
        try:
            work.mkdir()
        except FileExistsError:
            raise UpdateError('更新目录已存在，请检查其他窗口的更新进度或上次备份。') from None
        keep = False
        try:
            with (work/'source.zip').open('xb') as dst:
                transfer(ARCHIVE + tag, dst, MAX_ZIP, self.stop, self._progress)
            self._set('verifying', '正在校验更新包…')
            names = stage(work/'source.zip', work/'new', tag, self.stop)
            # Serialize the swaps with plan execution, without locking out the UI during download.
            with self.operation:
                with self.lock:
                    if self.stop.is_set():
                        raise Cancelled
                    self._set('applying', '正在替换运行文件，请勿关闭…')
                publish(self.root, work, names)
        except RecoveryRequired:
            keep = True
            raise
        finally:
            if not keep:
                try:
                    shutil.rmtree(work)
                except OSError:
                    with self.lock:
                        self.state['cleanupCode'] = 'UPDATE_CLEANUP_FAILED'
