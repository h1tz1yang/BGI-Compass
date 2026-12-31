"""Shared transport and exclusive publication for official BetterGI resources."""
from contextlib import ExitStack
from pathlib import Path, PureWindowsPath
import hashlib
import http.client
import os
import re
import secrets
import stat
import urllib.request
from urllib.parse import quote

_ORIGINS = ('https://raw.githubusercontent.com/babalae/bettergi-scripts-list/',
            'https://cdn.jsdelivr.net/gh/babalae/bettergi-scripts-list@')


def unsafe_component(name):
    reserved = os.path.isreserved(name) if hasattr(os.path, 'isreserved') else PureWindowsPath(name).is_reserved()
    return (not name or reserved or name.endswith((' ', '.'))
            or any(ord(c) < 32 or c in '\\/:*?"<>|' for c in name))


def checked(root, relative=Path()):
    """Reject traversal, alternate streams and every reparse point, including dangling links."""
    if (not root.is_absolute() or root.drive.startswith('\\') or relative.anchor or
            any(unsafe_component(part) for part in (*root.parts[1:], *relative.parts))):
        raise ValueError('目录路径无效，请重新检查。')
    path = root / relative
    for parent in (*reversed(path.parents), path):
        try:
            st = parent.lstat()
        except FileNotFoundError:
            break
        if (stat.S_ISLNK(st.st_mode) or
                getattr(st, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
            raise ValueError('目录包含链接，请检查安装位置。')
    if path.resolve() != path:
        raise ValueError('目录不能重定向。')
    return path


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def download(ref, path, limit, verify, digest=None):
    # The catalog is discovery only. Never trust a digest supplied by either mirror.
    if path == 'repo.json':
        if ref != 'main':
            raise ValueError('仓库索引地址无效。')
    elif (not re.fullmatch('[0-9a-f]{40}', ref) or not re.fullmatch('[0-9a-f]{64}', digest or '')
          or any(unsafe_component(part) for part in path.split('/'))
          or not (path.startswith('repo/combat/') and path.endswith('.txt') or
                  path.startswith(('repo/pathing/敌人与魔物/', 'repo/pathing/地方特产/')) and path.endswith('.json'))):
        raise ValueError('仓库文件地址或校验值无效。')
    for origin in _ORIGINS:
        url = origin + ref + '/' + quote(path)
        try:
            with urllib.request.build_opener(_NoRedirect()).open(url, timeout=8) as response:
                if response.status != 200 or int(response.headers.get('Content-Length', 0)) > limit:
                    continue
                raw = response.read(limit + 1)
                if len(raw) != int(response.headers.get('Content-Length', len(raw))):
                    continue
            if not raw or len(raw) > limit:
                continue
            if path != 'repo.json' and hashlib.sha256(raw).hexdigest() != digest:
                continue
            return verify(raw)
        except (OSError, ValueError, RecursionError, KeyError, TypeError, OverflowError, http.client.HTTPException):
            continue
    raise ValueError('官方仓库连接超时或文件未通过校验。')


def _publish_windows(root, path, raw):
    import ctypes
    from ctypes import wintypes as win

    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    create = kernel.CreateFileW
    create.argtypes = (win.LPCWSTR, win.DWORD, win.DWORD, win.LPVOID, win.DWORD, win.DWORD, win.HANDLE)
    create.restype = win.HANDLE
    kernel.CloseHandle.argtypes = (win.HANDLE,)
    kernel.WriteFile.argtypes = (win.HANDLE, win.LPCVOID, win.DWORD, win.LPDWORD, win.LPVOID)
    set_info = kernel.SetFileInformationByHandle
    set_info.argtypes = (win.HANDLE, ctypes.c_int, win.LPVOID, win.DWORD)

    with ExitStack() as handles, ExitStack() as staging:
        def open_handle(file, access, share, disposition, flags, owner=handles):
            handle = create(str(file), access, share, None, disposition, flags, None)
            if handle == win.HANDLE(-1).value:
                raise ctypes.WinError(ctypes.get_last_error())
            owner.callback(kernel.CloseHandle, handle)
            return handle

        # Lock each ancestor before creating/opening its child. No write/delete
        # sharing: a directory cannot be renamed or made into a junction in use.
        for folder in reversed(path.parents):
            if folder == folder.parent:
                continue
            if root in folder.parents:
                folder.mkdir(exist_ok=True)
            # FILE_LIST_DIRECTORY | FILE_READ_ATTRIBUTES (attributes alone do
            # not participate in share checks), FILE_SHARE_READ, OPEN_EXISTING,
            # FILE_FLAG_BACKUP_SEMANTICS | FILE_FLAG_OPEN_REPARSE_POINT.
            open_handle(folder, 0x81, 1, 3, 0x02000000 | 0x00200000,
                        staging if folder == path.parent else handles)
            info = folder.lstat()
            if not stat.S_ISDIR(info.st_mode) or info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                raise ValueError('资源目录不能包含链接。')
        checked(root, path.relative_to(root))
        temp = path.with_name(secrets.token_hex(16) + '.tmp')
        # GENERIC_WRITE | DELETE, no sharing, CREATE_NEW. Keep the same handle
        # through publication and cleanup so a swapped temporary file cannot win.
        handle = open_handle(temp, 0x40000000 | 0x10000, 0, 1, 0)
        published = False
        try:
            written = win.DWORD()
            if not kernel.WriteFile(handle, raw, len(raw), ctypes.byref(written), None):
                raise ctypes.WinError(ctypes.get_last_error())
            if written.value != len(raw):
                raise OSError('资源文件写入不完整。')
            # Rename needs write sharing on the destination directory. Keep
            # delete denied continuously, and only relax write sharing once
            # the exclusive staging file prevents an empty-directory junction.
            open_handle(path.parent, 0x81, 3, 3, 0x02000000 | 0x00200000)
            staging.close()
            target = str(path).encode('utf-16-le')

            class RenameInfo(ctypes.Structure):
                _fields_ = [('replace', win.DWORD), ('root', win.HANDLE), ('length', win.DWORD),
                            ('name', ctypes.c_char * (len(target)+2))]

            rename = RenameInfo(0, None, len(target))
            ctypes.memmove(ctypes.addressof(rename) + RenameInfo.name.offset, target, len(target))
            if not set_info(handle, 3, ctypes.byref(rename), ctypes.sizeof(rename)):  # FileRenameInfo
                error = ctypes.get_last_error()
                if error in (80, 183):  # ERROR_FILE_EXISTS / ERROR_ALREADY_EXISTS
                    return False
                raise ctypes.WinError(error)
            published = True
            return True
        finally:
            if not published:
                delete = win.BOOL(True)
                if not set_info(handle, 4, ctypes.byref(delete), ctypes.sizeof(delete)):  # FileDispositionInfo
                    raise ctypes.WinError(ctypes.get_last_error())


def publish(root, relative, raw):
    """Publish complete bytes once, with each directory pinned until cleanup."""
    if not (relative.parent == Path('User/AutoFight') and relative.suffix == '.txt' or
            relative.parts[:3] in (('User','AutoPathing','敌人与魔物'), ('User','AutoPathing','地方特产'))
            and relative.suffix.lower() == '.json'):
        raise ValueError('资源路径无效。')
    path = checked(root, relative)
    name = path.name
    if os.name == 'nt':
        return _publish_windows(root, path, raw)

    # Use descriptor-relative operations throughout, including mkdir and cleanup.
    with ExitStack() as handles:
        parent = None
        for folder in reversed(path.parents):
            if root in folder.parents:
                try:
                    os.mkdir(folder.name, dir_fd=parent)
                except FileExistsError:
                    pass
            parent = os.open(folder.name or folder.anchor, os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
            handles.callback(os.close, parent)
        temp = secrets.token_hex(16) + '.tmp'
        fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=parent)
        try:
            with os.fdopen(fd, 'wb') as stream:
                stream.write(raw)
            os.link(temp, name, src_dir_fd=parent, dst_dir_fd=parent, follow_symlinks=False)
            return True
        except FileExistsError:
            return False
        finally:
            os.unlink(temp, dir_fd=parent)
