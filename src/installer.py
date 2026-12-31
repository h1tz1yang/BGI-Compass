"""Pinned, cancellable BetterGI-MCP installation. No merge or update mode."""
import errno
import hashlib
import http.client
import os
from pathlib import Path
import shutil
import stat
import tempfile
import threading
import urllib.request
import zipfile

from src import onboarding

FILE = 'BetterGI-MCP-0.68.0-mcp.20261224.zip'
SOURCES = ('https://dl.monodock.org/bettergi-mcp/'+FILE,
           'https://github.com/Ibenlau/BetterGI-MCP/releases/download/v0.68.0%2Bmcp.20261224/'+FILE)
SIZE = 548448435
SHA256 = '17caf36a6c5ed6146d1af8250df45f177c2f887fc0defee3f10134047c300b02'
DOTNET = 'https://aka.ms/dotnet/8.0/windowsdesktop-runtime-win-x64.exe'
MARKER = Path('BGI_MCP/server/control.mjs')
CHUNK = 256 * 1024


def default_path():
    parent = next((Path(d) for d in ('E:/', 'D:/') if Path(d).is_dir()),
                  Path(os.environ.get('LOCALAPPDATA', Path.home()/'AppData/Local')))
    target = parent/'BetterGI-MCP'
    if onboarding.protected(target) or target.exists():
        target = parent/'BetterGI-MCP-Compass'
    return target


def destination(path):
    if not path.name or onboarding.protected(path) or onboarding.checked(path).exists():
        raise ValueError('安装位置已存在或受保护，请选一个新文件夹。')
    if not path.parent.is_dir() or path.name.casefold() == 'bettergi':
        raise ValueError('请选择本机已有目录下的新文件夹。')
    if any((p/'BetterGI.exe').exists() for p in path.parents):
        raise ValueError('请在现有 BetterGI 文件夹之外安装。')
    return path


class Cancelled(Exception):
    pass


class InstallError(ValueError):
    pass


def check_member(info):
    parts = info.orig_filename.removesuffix('/').split('/')
    if (any(onboarding.unsafe_component(part) for part in parts)
            or stat.S_IFMT(info.external_attr >> 16) not in (0, stat.S_IFREG, stat.S_IFDIR)
            or info.external_attr & 0x400 or info.flag_bits & 1):
        raise InstallError('安装包包含不安全的路径或链接。')
    return Path(*parts)


def check_space(folder, needed):
    required = needed + 64*1024**2
    if shutil.disk_usage(folder).free < required:
        raise InstallError(f'磁盘空间不足，请确保安装盘至少有 {(required+1024**2-1)//1024**2} MiB 可用空间。')


class Installer:
    def __init__(self, sources=SOURCES, size=SIZE, digest=SHA256, remember=None):
        self.remember = remember
        self.sources, self.size, self.digest = sources, size, digest
        self.stop = threading.Event()
        self.thread = None
        self.lock = threading.Lock()
        self.state = dict(stage='idle', downloaded=0, total=size, percent=0, message='', running=False)

    def status(self):
        with self.lock:
            return self.state.copy()

    def progress(self, stage, message='', **data):
        with self.lock:
            self.state.update(stage=stage, message=message, **data)
            self.state['percent'] = round(self.state['downloaded']*100/self.size, 2)

    def check(self):
        if self.stop.is_set():
            raise Cancelled

    def start(self, path):
        if self.thread and self.thread.is_alive():
            raise ValueError('已有安装正在进行。')
        target = destination(Path(path))
        self.stop.clear()
        self.progress('checking', '正在检查磁盘空间', running=True, downloaded=0, path=str(target))
        self.thread = threading.Thread(target=self.run, args=(target,), daemon=False)
        self.thread.start()
        return self.status()

    def cancel(self):
        self.stop.set()
        return self.status()

    def download(self, archive):
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        for index, url in enumerate(self.sources):
            self.check()
            message = '正在下载' if not index else '已切换至 GitHub 下载'
            self.progress('download', message, downloaded=0)
            try:
                digest, count = hashlib.sha256(), 0
                with opener.open(url, timeout=12) as response, archive.open('wb') as out:
                    self.check()
                    length = response.headers.get('Content-Length')
                    if response.status != 200 or (length and length != str(self.size)):
                        raise InstallError('下载大小不符，请稍后重试。')
                    while True:
                        self.check()
                        chunk = response.read1(CHUNK)
                        self.check()
                        if not chunk:
                            break
                        count += len(chunk)
                        if count > self.size:
                            raise InstallError('下载大小不符，请稍后重试。')
                        out.write(chunk)
                        digest.update(chunk)
                        self.progress('download', message, downloaded=count)
                self.check()
                self.progress('verify', '正在校验安装包')
                if count != self.size:
                    raise InstallError('下载中断，文件大小不符，请重试。')
                if digest.hexdigest() != self.digest:
                    raise InstallError('安装包 SHA-256 校验失败，请重新下载。')
                return
            except (OSError, http.client.HTTPException, InstallError) as exc:
                if hasattr(exc, 'close'):
                    exc.close()
                self.check()
                if isinstance(exc, OSError) and exc.errno in (errno.ENOSPC, errno.EROFS, errno.EACCES):
                    raise
                if index+1 == len(self.sources):
                    if isinstance(exc, InstallError):
                        raise
                    raise InstallError('下载中断，请检查网络后重试，或手动下载。') from None

    def unpack(self, archive, staging):
        self.progress('extract', '正在解压')
        staging.mkdir()
        with zipfile.ZipFile(archive) as z:
            entries = []
            for info in z.infolist():
                self.check()
                entries.append((info, check_member(info)))
            check_space(staging, sum(info.file_size for info, _ in entries))
            for info, rel in entries:
                self.check()
                file = staging/rel
                if info.is_dir():
                    file.mkdir(parents=True, exist_ok=True)
                    continue
                file.parent.mkdir(parents=True, exist_ok=True)
                with z.open(info) as src, file.open('xb') as dst:
                    while chunk := src.read(CHUNK):
                        self.check()
                        dst.write(chunk)
        roots = [p.parent for p in staging.rglob('BetterGI.exe') if p.is_file() and (p.parent/MARKER).is_file()]
        if len(roots) != 1:
            raise InstallError('未找到完整的 BetterGI-MCP 程序。')
        return roots[0]

    def run(self, target):
        try:
            self.check()
            destination(target)
            check_space(target.parent, self.size + 1024**3)
            with tempfile.TemporaryDirectory(prefix='.bgi-', dir=target.parent) as tmp:
                archive = Path(tmp)/'package.zip'
                self.download(archive)
                self.check()
                root = self.unpack(archive, Path(tmp)/'app')
                destination(target)
                self.check()
                # Windows rename fails if another program created the destination.
                root.rename(target)
            if self.remember:
                try:
                    self.remember(target)
                except (OSError, ValueError):
                    self.progress('done', '已安装，未能保存路径，请从安装目录启动。', running=False)
                    return
            self.progress('done', '安装完成', running=False)
        except Cancelled:
            self.progress('cancelled', '已取消安装', running=False)
        except OSError as exc:
            if exc.errno == errno.ENOSPC:
                message = '磁盘空间不足，请清理安装盘后重试。'
            else:
                message = '无法写入安装目录，请检查文件夹权限或文件占用后重试。'
            self.progress('error', message, running=False)
        except (zipfile.BadZipFile, RuntimeError, EOFError):
            self.progress('error', '安装包损坏，请重新下载。', running=False)
        except ValueError as exc:
            self.progress('error', str(exc), running=False)
        except Exception:
            self.progress('error', '安装失败，请检查文件夹权限和剩余空间。', running=False)
