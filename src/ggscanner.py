"""Only the pinned upstream OCR build. No browser-supplied paths or URLs."""
import hashlib
import os
from pathlib import Path
import re
import stat
import tempfile
import threading
import time
from types import SimpleNamespace
from urllib.parse import urlsplit
import urllib.request
import zipfile

from src import good, good_import
from src.game_data import catalog
from src.resources import ROOT, SCANNER_DIR, TOOLS_DIR

VERSION = 'v2026.12.29'
EXE = 'GGScannerOCR.exe'
URL = f'https://github.com/Anyrainel/GGScanner/releases/download/{VERSION}/{EXE}'
SIZE = 52_691_968
SHA256 = '9ba1eb071fd457ce97051da3e68330f0423eea227b4919df4f71060dfc83d37c'
LIMIT = 64 * 1024 * 1024
EXPORT = re.compile(r'good_export_\d{4}-\d\d-\d\d_\d\d-\d\d-\d\d\.json', re.ASCII)


def trusted(url):
    parsed = urlsplit(url)
    if url != URL and not (parsed.scheme == 'https' and parsed.netloc in
                           {'release-assets.githubusercontent.com', 'objects.githubusercontent.com'}):
        raise ValueError('已拒绝非 GitHub 官方发布地址。')


class ReleaseRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        trusted(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def regular(path):
    meta = good._ordinary(path)
    if not stat.S_ISREG(meta.st_mode) or meta.st_nlink != 1 or path.resolve(strict=True) != path:
        raise ValueError('文件路径异常。')
    return meta


def verified(path):
    try:
        meta = regular(path)
        if meta.st_size == SIZE:
            with path.open('rb') as stream:
                return (os.path.samestat(meta, os.fstat(stream.fileno())) and
                        hashlib.file_digest(stream, 'sha256').hexdigest() == SHA256)
    except (OSError, ValueError, RuntimeError):
        pass
    return False


def detect():
    home = Path.home()
    folders = [SCANNER_DIR, TOOLS_DIR, ROOT]
    for base in (home/'Downloads', home/'Desktop', home/'Documents', home/'AppData/Local/Programs'):
        folders.extend((base, base/'GGScanner', base/'GGScannerOCR'))
    return next((folder/EXE for folder in folders if verified(folder/EXE)), None)


def copy_limited(stream, path, stop, progress):
    count = 0
    with path.open('xb') as out:
        while not stop.is_set():
            block = stream.read(256 * 1024)
            if not block:
                return
            count += len(block)
            if count > LIMIT:
                raise ValueError('GGScanner 下载超出大小限制。')
            out.write(block)
            progress(count)
    raise InterruptedError()


def unpack(archive, target, stop):
    # The release is a standalone PE. Never use member names as filesystem paths.
    with zipfile.ZipFile(archive) as bundle:
        entries = bundle.infolist()
        if len(entries) != 1:
            raise ValueError('压缩包必须仅包含 GGScannerOCR.exe。')
        member = entries[0]
        if (member.orig_filename != EXE or member.file_size != SIZE or member.file_size > LIMIT
                or stat.S_ISLNK(member.external_attr >> 16)):
            raise ValueError('压缩包路径或大小异常。')
        with bundle.open(member) as src:
            copy_limited(src, target, stop, lambda _: None)


def download(stop, progress):
    trusted(URL)
    if stop.is_set():
        raise InterruptedError()
    folder = SCANNER_DIR
    for directory in (folder.parent, folder):
        if directory.resolve() != directory:
            raise ValueError('GGScanner 安装目录被重定向。')
        directory.mkdir(exist_ok=True)
        good._ordinary(directory)
    dest = folder/EXE
    if os.path.lexists(dest):
        raise ValueError(f'安装目录已有同名文件。请先核对并移走原文件，再获取 GGScannerOCR {VERSION}。')
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        part = Path(tmp)/'release.tmp'
        opener = urllib.request.build_opener(ReleaseRedirect())
        with opener.open(URL, timeout=12) as response:
            trusted(response.geturl())
            size = int(response.headers.get('Content-Length', 0))
            if size < 0 or size > LIMIT:
                raise ValueError('GGScanner 下载超出大小限制。')
            copy_limited(response, part, stop, progress)
            if size and part.stat().st_size != size:
                raise ValueError('GGScanner 下载不完整。')
        with part.open('rb') as stream:
            zipped = stream.read(4) == b'PK\x03\x04'
        if zipped:
            unpack(part, Path(tmp)/EXE, stop)
            part = Path(tmp)/EXE
        if not verified(part):
            raise ValueError(f'GGScannerOCR {VERSION} 文件大小或 SHA-256 校验失败，请重新获取官方 OCR 版。')
        if stop.is_set():
            raise InterruptedError()
        # Windows rename refuses to overwrite an existing program.
        part.rename(dest)
    return dest


class Watch:
    """Snapshot before launch. Never ingest partial, packet or Star Rail exports."""
    def __init__(self, folder, *, include_existing=False):
        self.folder = folder
        self.directory = self._directory()
        self.before = set() if include_existing else set(self.files())
        self.deadline = time.monotonic() + 30*60
        self.pending = None
        self._public = None
        self.warning = ''

    def _directory(self):
        try:
            meta = good._ordinary(self.folder)
            if stat.S_ISDIR(meta.st_mode) and self.folder.resolve(strict=True) == self.folder:
                return meta
        except (OSError, ValueError, RuntimeError):
            pass
        raise ValueError('无法安全访问 GGScanner 导出目录，请检查目录权限和重定向。')

    def _check_directory(self):
        if not os.path.samestat(self.directory, self._directory()):
            raise ValueError('GGScanner 导出目录已被替换，已停止监听。请核对目录后重新启动。')

    def files(self):
        self._check_directory()
        try:
            return [p for p in self.folder.iterdir() if EXPORT.fullmatch(p.name)]
        except OSError:
            raise ValueError('无法读取 GGScanner 导出目录，请检查目录权限或手动选择 GOOD 文件。') from None

    @staticmethod
    def _same_file(meta, current):
        return (os.path.samestat(meta, current) and current.st_nlink == 1 and
                current.st_size == meta.st_size and current.st_mtime_ns == meta.st_mtime_ns)

    def _read(self, path):
        meta = regular(path)
        if meta.st_size > good.MAX_BYTES:
            self.warning = '导出超过 2 MiB。请在 GGScanner 仅勾选角色和武器，重新导出。'
            return None
        if not meta.st_size:
            raise ValueError
        with path.open('rb') as stream:
            if not self._same_file(meta, os.fstat(stream.fileno())):
                raise ValueError
            raw = stream.read(good.MAX_BYTES+1)
            if len(raw) != meta.st_size or not self._same_file(meta, os.fstat(stream.fileno())):
                raise ValueError
        # A rename during the read can leave a perfectly valid, obsolete handle.
        if not self._same_file(meta, regular(path)):
            raise ValueError
        data = good.decode(raw)
        if data.get('source') != 'yas-GOODScanner':
            self.warning = f'已忽略来源不匹配的导出，请使用 GGScannerOCR {VERSION} 的原神 GOOD 导出。'
            return None
        version = data.get('version', 1)
        if type(version) is not int or version not in (1, 2, 3):
            self.warning = f'GOOD 版本不兼容，仅支持 v1、v2、v3。请使用 GGScannerOCR {VERSION} 重新导出。'
            return None
        # Use the same schema checks as import, without opening any user workspace.
        if self._public is None:
            db = catalog()
            self._public = SimpleNamespace(chars=db['chars'], weapons=db['weapons'],
                                           materials=set(good.mapping().values()), data={'accountChars':{}})
        good_import.parse(raw, self._public)
        return meta.st_mtime_ns, raw

    def poll(self):
        if self.pending:
            return True
        if time.monotonic() >= self.deadline:
            raise ValueError('等待 GGScanner 导出已超时（30 分钟），已停止监听。请重新启动监听或手动选择 GOOD 文件。')
        self.warning = ''
        for path in sorted(set(self.files()) - self.before, reverse=True):
            try:
                snapshot = self._read(path)
            except (ValueError, OSError, RuntimeError, TypeError, KeyError, OverflowError):
                self.warning = '导出文件正在写入、内容损坏或路径异常，已跳过并将自动重试。若持续出现，请重新导出。'
                continue
            if snapshot:
                self._check_directory()
                self.pending = snapshot
                self.warning = ''
                return True
        self._check_directory()
        return False


def latest():
    """Include exports beside our managed executable in the manual fallback."""
    found = good.latest()
    try:
        watch = Watch(SCANNER_DIR, include_existing=True)
        if watch.poll() and (not found or watch.pending[0] > found[0]):
            return watch.pending
    except (OSError, ValueError, RuntimeError):
        pass
    return found


class Session:
    def __init__(self):
        self.stop = threading.Event()
        self.thread = self.watch = None
        self.downloaded = 0
        self.message = ''
        self.installed = False

    def status(self):
        watch = self.watch
        if watch:
            try:
                ready = watch.poll()
            except (OSError, ValueError, RuntimeError) as exc:
                if self.watch is watch:
                    self.watch = None
                    self.message = str(exc) if isinstance(exc, ValueError) else '无法监听导出目录，请手动选择 GOOD 文件。'
            else:
                if self.watch is watch:
                    return dict(installed=True, phase='ready' if ready else 'watch',
                                message='发现新导出，返回本窗口后自动导入。' if ready else
                                watch.warning or '正在监听程序目录。请从大世界开始扫描，GGScanner 会自动按 C。'
                                '识别不到角色名或派蒙图标时会按 Esc 重试，按鼠标右键可中止扫描。')
        active = self.thread and self.thread.is_alive()
        return dict(installed=self.installed, phase='download' if active else 'idle',
                    downloaded=self.downloaded, total=SIZE, message=self.message)

    def get(self):
        if self.watch or (self.thread and self.thread.is_alive()):
            raise ValueError('GGScanner 任务正在进行。')
        self.stop.clear()
        self.message = ''
        self.downloaded = 0
        self.thread = threading.Thread(target=self._install, daemon=True)
        self.thread.start()
        return self.status()

    def _install(self):
        try:
            download(self.stop, lambda n: setattr(self, 'downloaded', n))
            self.installed = True
            self.message = '已校验 GGScannerOCR。请先回到大世界，启动后确认 Windows 管理员授权。'
        except InterruptedError:
            self.message = '已取消下载。'
        except ValueError as exc:
            self.message = str(exc)
        except Exception:
            self.message = '获取失败，请检查 GitHub 连接和目录权限，或手动下载官方 OCR 版。'

    def launch(self, revision):
        if self.watch or (self.thread and self.thread.is_alive()):
            raise ValueError('GGScanner 任务正在进行。')
        exe = detect()
        self.installed = bool(exe)
        if not exe:
            return dict(self.status(), message=f'未检测到匹配的 GGScannerOCR {VERSION}，文件可能缺失或校验失败。请重新获取官方 OCR 版。')
        watch = Watch(exe.parent)
        try:
            os.startfile(str(exe), cwd=str(exe.parent))
        except OSError:
            raise ValueError('未能启动 GGScannerOCR，请检查 Windows 授权。') from None
        self.watch = watch
        self.revision = revision
        self.message = ''
        return self.status()

    def cancel(self):
        self.stop.set()
        if self.watch:
            self.message = '已停止监听。请在 GGScanner 中停止扫描。'
            self.watch = None
        return self.status()
