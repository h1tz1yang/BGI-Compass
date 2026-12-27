"""匹配本地策略，按需从 BetterGI 官方脚本仓库新增通用策略。"""
from contextlib import ExitStack
from functools import lru_cache
from pathlib import Path
import re
import json
import hashlib
import http.client
import os
import secrets
import stat
import urllib.request
from urllib.parse import quote

import game_data
from onboarding import checked, files, protected

_FOLDER = Path('User/AutoFight')
_LIMIT = 1024 * 1024
# 固定原生可识别的标准名，防止新版图鉴或外部输入引入旧解析器不认识的角色。
_NAMES = frozenset("""
旅行者 荧 空 奇偶·男性 奇偶·女性 神里绫华 琴 丽莎 芭芭拉 凯亚 迪卢克 雷泽 安柏 温迪 香菱
北斗 行秋 魈 凝光 可莉 钟离 菲谢尔 班尼特 达达利亚 诺艾尔 七七 重云 甘雨 阿贝多 迪奥娜
莫娜 刻晴 砂糖 辛焱 罗莎莉亚 胡桃 枫原万叶 烟绯 宵宫 托马 优菈 雷电将军 早柚 珊瑚宫心海
五郎 九条裟罗 荒泷一斗 八重神子 鹿野院平藏 夜兰 绮良良 埃洛伊 申鹤 云堇 久岐忍 神里绫人
柯莱 多莉 提纳里 妮露 赛诺 坎蒂丝 纳西妲 莱依拉 流浪者 珐露珊 瑶瑶 艾尔海森 迪希雅 米卡
卡维 白术 琳妮特 林尼 菲米尼 莱欧斯利 那维莱特 夏洛蒂 芙宁娜 夏沃蕾 娜维娅 嘉明 闲云
千织 希格雯 阿蕾奇诺 赛索斯 克洛琳德 艾梅莉埃 卡齐娜 基尼奇 玛拉妮 希诺宁 恰斯卡 欧洛伦
玛薇卡 茜特菈莉 蓝砚 梦见月瑞希 伊安珊 瓦雷莎 爱可菲 伊法 丝柯克 塔利雅 伊涅芙 菈乌玛
菲林斯 爱诺 奈芙尔 杜林 雅珂达 哥伦比娅 兹白 叶洛亚 法尔伽 莉奈娅 洛恩 尼可 布伦妮 桑多涅
阿罗夏 奥黛塔 沃雅妮莎 薇斯纳 瓦列里 米提亚 达妮卡 安娜丝塔夏
""".split())
SUBSCRIPTION_HINT = '请在 BetterGI 脚本仓库订阅与队伍匹配的战斗策略，确认 TXT 已保存到 User/AutoFight 后刷新。'


@lru_cache(maxsize=1)
def _aliases():
    # 图鉴别名可用于输入，脚本正文仅接受本版 BetterGI 已知的别名。
    aliases = {name: name for name in _NAMES}
    for name, info in game_data.catalog()['chars'].items():
        if name in _NAMES:
            for alias in info.get('aliases', []):
                aliases.setdefault(alias, name)
    native = aliases.copy()
    for key in ('堇云 莱伊拉 老伴 蓝剑 梦见岳瑞希 艾可飞 斯科克 丝科克 哥伦比亚 莉娅 露米妈 莉姐 咔库库 '
                '莉奈亚 丽奈娅 粉毛妖精 利奈亚 你可 布伦尼 木偶大人 木偶 达尼卡 冰神 冰之女皇').split():
        native.pop(key, None)
    native.update(主角='旅行者', 女主='荧', 男主='空', 岩莉莉='卡齐娜', Marionette='桑多涅',
                  水妖='沃雅妮莎', 沃='沃雅妮莎', 风仙='薇斯纳', 没头脑='薇斯纳')
    return aliases, native


def _members(value):
    """接受角色名列表、含 name 的记录、accountChars 字典或包含 chars 的队伍。"""
    if isinstance(value, dict) and ('chars' in value or 'accountChars' in value):
        value = value.get('chars', value.get('accountChars'))
    if isinstance(value, str) or isinstance(value, dict) and isinstance(value.get('name'), str):
        value = [value]
    if isinstance(value, dict):
        value = value.keys()
    for entry in value or ():
        name = entry.get('name') if isinstance(entry, dict) else entry
        if not isinstance(name, str) or not name.strip():
            raise ValueError('请提供有效的角色名。')
        yield name.strip()


# CombatCommand 会把 attack()、wait() 的空参数交给 double.Parse，必须显式给出秒数。
_SECONDS = r'[0-9]+(?:\.[0-9]+)?'
_METHODS = set(('skill e burst q attack 普攻 普通攻击 charge 重击 wait after 等待 ready 完成 check 检测 '
                'walk 行走 w a s d dash 冲刺 jump j 跳跃 mousedown mouseup click moveby keydown keyup '
                'keypress scroll verticalscroll round').split())
_COMMAND = re.compile(r'([^(),|\s]+)\s*(?:\(([^()]*)\))?\s*(,|$)')


def _valid_rounds(args):
    # 原生解析器展开闭区间。排除倒序、非正数及过大的区间，不在本地展开。
    for item in (args or '').split(','):
        match = re.fullmatch(r'\s*([0-9]{1,5})(?:\s*-\s*([0-9]{1,5}))?\s*', item)
        if not match or not 0 < int(match[1]) <= int(match[2] or match[1]):
            return False
    return True


def _check_commands(commands):
    for part in commands.split('|'):
        part = part.strip()
        pos = 0
        while pos < len(part):
            match = _COMMAND.match(part, pos)
            if not match or match[1] not in _METHODS:
                raise ValueError('无法识别战斗指令。')
            method, args, _ = match.groups()
            if method == 'round' and (pos or not match[3] or not _valid_rounds(args)):
                raise ValueError('无效的回合范围。')
            if method in ('walk', '行走'):
                parts = (args or '').split(',')
                if len(parts) != 2 or not re.fullmatch(_SECONDS, parts[1].strip()) or float(parts[1]) <= 0:
                    raise ValueError('无效的行走参数。')
            if method in ('wait', 'after', '等待', 'w', 'a', 's', 'd') or (
                    method in ('attack', '普攻', '普通攻击', 'charge', '重击', 'dash', '冲刺') and args is not None):
                if not re.fullmatch(_SECONDS, (args or '').strip()):
                    raise ValueError('缺少有效时长。')
            pos = match.end()
            while pos < len(part) and part[pos].isspace():
                pos += 1
        if not pos:
            raise ValueError('缺少战斗指令。')


def _parse(content):
    if not isinstance(content, str) or len(content.encode('utf-8')) > _LIMIT or '\x00' in content:
        raise ValueError('策略文本无效或过大。')
    names = set()
    for line in re.split(r'[\r\n]+', content.removeprefix('\ufeff')):
        line = line.strip()
        if not line or line.startswith(('#', '//')):
            continue
        for statement in line.replace('，', ',').replace('（', '(').split(';'):
            if not statement:
                continue
            name, _, commands = statement.strip().partition(' ')
            name = _aliases()[1].get(name)
            if name not in _NAMES or not commands.strip():
                raise ValueError('每行须以 BetterGI 支持的角色名和空格开头。')
            _check_commands(commands.strip())
            names.add(name)
    if not names:
        raise ValueError('策略中没有可识别的角色。')
    return names


def match_strategies(root, team_or_chars, domain=None):
    """返回按匹配度降序排列的候选列表。超过四名视为持有角色池。"""
    aliases, _ = _aliases()
    team = {aliases.get(name, name) for name in _members(team_or_chars)}
    if not team or not root:
        return []
    root = Path(root)
    candidates = []
    for relative in files(root, _FOLDER, '.txt'):
        try:
            path = checked(root, relative)
            with path.open('rb') as stream:
                raw = stream.read(_LIMIT + 1)
            if len(raw) > _LIMIT:
                continue
            encoding = 'utf-16' if raw.startswith((b'\xff\xfe', b'\xfe\xff')) else 'utf-8-sig'
            names = _parse(raw.decode(encoding))
        except (OSError, ValueError):
            continue
        matched = team & names
        if not matched:
            continue
        missing = names - team
        if len(names) > 4 or '通用' in path.stem or '兜底' in path.stem:
            kind, label, base = 'generic', '通用兜底', 0
        elif names == team or (len(team) > 4 and not missing):
            kind, label, base = 'exact', '完全匹配', 200
        else:
            kind, label, base = 'partial', '部分匹配', 100
        filename = sorted(n for n in matched if n in path.stem)
        domain_hit = bool(domain and str(domain) in path.stem)
        # 档位优先，再按正文命中人数、额外角色数、文件名与秘境排序。
        points = dict(base=base, matched=20 * min(len(matched), 4),
                      missing=-2 * min(len(missing), 5), filename=min(len(filename), 4),
                      domain=3 if domain_hit else 0)
        candidates.append(dict(name=path.stem, path=str(path), relative=relative.as_posix(),
                               kind=kind, label=label, score=sum(points.values()), breakdown=points,
                               matched=sorted(matched), missing=sorted(missing), filenameMatches=filename,
                               uncovered=sorted(team - names) if len(team) <= 4 else []))
    return sorted(candidates, key=lambda c: (-c['score'], c['relative'].casefold(), c['relative']))

# repo.json supplies a commit and filenames only. Pin the body for every origin.
_GENERIC = {
    '全配队通用（日常向）.txt': '8f837b6a0020cdab38fad5b58a0ba22baa6b4a1cbdabde4f8f1cf0e6deac2d1f',
    '万能战斗策略（萌新推荐）.txt': 'cde82fcfed44b128bf5be429a58eefa74982391f8b9516f98cc5b449880f39e8',
}
_ORIGINS = ('https://raw.githubusercontent.com/babalae/bettergi-scripts-list/',
            'https://cdn.jsdelivr.net/gh/babalae/bettergi-scripts-list@')


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def _download(ref, path, limit, verify):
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
            if path != 'repo.json' and hashlib.sha256(raw).hexdigest() != _GENERIC.get(Path(path).name):
                continue
            return verify(raw)
        except (OSError, ValueError, RecursionError, KeyError, TypeError, http.client.HTTPException):
            continue
    raise ValueError('官方仓库连接超时或文件未通过校验。' + SUBSCRIPTION_HINT)


def _index(raw):
    data = json.loads(raw.decode('utf-8-sig'))
    ref = data['build']['sourceCommit']
    if not re.fullmatch('[0-9a-f]{40}', ref):
        raise ValueError
    combat, = [entry for entry in data['indexes']
               if entry['name'] == 'combat' and entry['type'] == 'directory']
    names = {entry['name'] for entry in combat['children'] if entry['type'] == 'file'}
    found = [name for name in _GENERIC if name in names]
    if not found:
        raise ValueError
    return ref, found


def _strategy_text(raw):
    content = raw.decode('utf-8-sig')
    if any(not c.isprintable() and c not in '\n\r\t\u3000\xa0' for c in content):
        raise ValueError
    _parse(content)
    return raw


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
                raise ValueError('策略目录不能包含链接。')
        checked(root, _FOLDER / path.name)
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
                raise OSError('策略文件写入不完整。')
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


def _publish(root, name, raw):
    if name not in _GENERIC:
        raise ValueError('策略文件名无效。')
    path = checked(root, _FOLDER / name)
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


def subscribe(root):
    if not root or protected(Path(root)):
        raise ValueError('请先连接独立安装的 BetterGI-MCP。' + SUBSCRIPTION_HINT)
    root = Path(root)
    if not checked(root).is_dir():
        raise ValueError('安装目录不存在，请重新检查。')
    checked(root, _FOLDER)
    ref, names = _download('main', 'repo.json', 12 * _LIMIT, _index)
    added, skipped, failed = [], [], []
    for name in names:
        try:
            path = checked(root, _FOLDER / name)
            if path.is_file():
                skipped.append(name)
                continue
            raw = _download(ref, 'repo/combat/' + name, _LIMIT, _strategy_text)
            (added if _publish(root, name, raw) else skipped).append(name)
        except (ValueError, OSError):
            failed.append(name)
    message = f'已新增 {len(added)} 份通用策略，保留 {len(skipped)} 份同名文件。'
    if failed:
        message += '下载、校验或写入失败，请检查网络和目录权限。' + SUBSCRIPTION_HINT
    return dict(added=added, skipped=skipped, failed=failed, message=message)
