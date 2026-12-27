"""Windows setup operations. All paths originate in local discovery, never in HTTP input."""
import os
import json
import math
import re
import hashlib
from pathlib import Path
import secrets
import shutil
import subprocess
import tempfile
import time

import script_repo
from script_repo import checked, unsafe_component

CATEGORIES = {
    'specialty': (Path('User/AutoPathing/地方特产'), '.json'),
    'enemy': (Path('User/AutoPathing/敌人与魔物'), '.json'),
    'fight': (Path('User/AutoFight'), '.txt'),
}
PROTECTED = Path(r'D:\BetterGI')


def protected(root):
    return root == PROTECTED or PROTECTED in root.parents


def installations(info):
    roots, enhanced = [], []
    # An elevated process's path may only be available from process_image().
    running = info.get('runningPath') if info.get('pid') else None
    for filename in [running, *(info.get('installs') or [])]:
        if not filename or Path(filename).name.casefold() != 'bettergi.exe':
            continue
        root = Path(filename).parent
        try:
            if root in roots or not checked(root, Path('BetterGI.exe')).is_file():
                continue
            roots.append(root)
            if (not protected(root) and
                    checked(root, Path('BGI_MCP/server/control.mjs')).is_file()):
                enhanced.append(root)
        except (OSError, ValueError, RuntimeError):
            continue
    target = next(iter(enhanced), None)
    # Prefer a standard install, then another independent enhanced install.
    source = next((r for r in sorted(roots, key=lambda r: r in enhanced) if target and r != target and
                   r not in target.parents and target not in r.parents), None)
    return target, source


def options(info):
    target, source = installations(info)
    path = info.get('runningPath')
    return dict(installed=bool(target), target=str(target or ''), running=bool(info.get('pid')),
                runningTarget=bool(info.get('pid') and target and path and Path(path) == target/'BetterGI.exe'),
                canImport=bool(source), source=str(source or ''))


def launch(info):
    target, _ = installations(info)
    if not target:
        raise ValueError('未找到 BetterGI-MCP，请先安装增强版。')
    if info.get('pid'):
        raise ValueError('BetterGI 已在运行，请先检查当前实例。')
    exe = checked(target, Path('BetterGI.exe'))
    env = dict(os.environ, GI_MCP_EXE=str(exe))
    script = r"""
$ErrorActionPreference='Stop'
try {
    if (Get-Process BetterGI -ErrorAction SilentlyContinue) { exit 2 }
    Start-Process -FilePath $env:GI_MCP_EXE -WorkingDirectory (Split-Path -LiteralPath $env:GI_MCP_EXE) -Verb RunAs
} catch {
    for ($e=$_.Exception; $null -ne $e; $e=$e.InnerException) {
        if ($e.NativeErrorCode -eq 1223 -or ($e.HResult -band 65535) -eq 1223 -or
            $e.Message -match '用户取消|操作被取消|canceled by the user|cancelled by the user') { exit 1223 }
    }
    exit 1
}
"""
    shell = Path(os.environ['SystemRoot'])/'System32/WindowsPowerShell/v1.0/powershell.exe'
    try:
        result = subprocess.run([str(shell), '-NoProfile', '-NonInteractive', '-Command', script],
                                env=env, cwd=shell.parent, creationflags=subprocess.CREATE_NO_WINDOW,
                                capture_output=True, timeout=90)
    except subprocess.TimeoutExpired:
        raise ValueError('等待 Windows 确认超时，请检查启动状态。') from None
    if result.returncode == 1223:
        raise ValueError('已取消 Windows 授权，未启动 BetterGI-MCP。')
    if result.returncode == 2:
        raise ValueError('BetterGI 已在运行，请检查当前实例。')
    if result.returncode:
        raise ValueError('启动失败，请检查 BetterGI-MCP 安装目录。')
    return dict(message='已请求启动，正在等待连接…')


def files(root, folder, extension):
    try:
        path = checked(root, folder)
    except ValueError:
        return
    if not path.is_dir():
        return
    for item in path.iterdir():
        relative = item.relative_to(root)
        try:
            checked(root, relative)
        except ValueError:
            continue
        if item.is_dir():
            yield from files(root, relative, extension)
        elif item.suffix.lower() == extension and item.is_file() and item.stat().st_nlink == 1:
            yield relative


def scan(info):
    target, source = installations(info)
    if not target or not source:
        raise ValueError('未找到可导入的其他 BetterGI。')
    entries, counts, skipped = [], {}, 0
    for key, (folder, extension) in CATEGORIES.items():
        counts[key] = 0
        for relative in files(source, folder, extension):
            if checked(target, relative).exists():
                skipped += 1
                continue
            st = (source / relative).stat()
            entries.append((relative, st.st_ino, st.st_size, st.st_mtime_ns))
            counts[key] += 1
    return (target, source, sorted(entries)), dict(**counts, skipped=skipped)


class Resources:
    def __init__(self):
        self.pending = None

    def preview(self, info):
        self.pending = None
        manifest, counts = scan(info)
        token = secrets.token_urlsafe()
        self.pending = token, time.monotonic()+120, manifest
        return dict(**counts, token=token, source=str(manifest[1]), target=str(manifest[0]))

    def copy(self, info, body):
        pending, self.pending = self.pending, None
        if (not pending or body != dict(token=pending[0], confirmed=True) or
                body.get('confirmed') is not True or time.monotonic() >= pending[1]):
            raise ValueError('请重新预览并确认导入。')
        manifest, counts = scan(info)
        if manifest != pending[2]:
            raise ValueError('文件已变化，请重新预览。')
        return self.publish(manifest, counts)

    @staticmethod
    def publish(manifest, counts):
        target, source, entries = manifest
        if protected(target):
            raise ValueError('请选择独立的增强版安装目录。')
        copied = 0
        for relative, inode, size, mtime in entries:
            if not any(folder in relative.parents and relative.suffix.lower() == extension
                       for folder, extension in CATEGORIES.values()):
                raise ValueError('导入文件不在允许的资源目录内。')
            src = checked(source, relative)
            dst = checked(target, relative)
            dst.parent.mkdir(parents=True, exist_ok=True)
            checked(target, relative)
            with src.open('rb') as reader:
                st = os.fstat(reader.fileno())
                if st.st_nlink != 1 or (st.st_ino, st.st_size, st.st_mtime_ns) != (inode, size, mtime):
                    raise ValueError('文件已变化，请重新预览。')
                # Publish only a complete file. Windows rename fails if the destination exists.
                writer = tempfile.NamedTemporaryFile(dir=dst.parent, delete=False)
                tmp = Path(writer.name)
                try:
                    with writer:
                        shutil.copyfileobj(reader, writer)
                        if writer.tell() != size or os.fstat(reader.fileno()).st_mtime_ns != mtime:
                            raise ValueError('文件已变化，请重新预览。')
                    tmp.rename(checked(target, relative))
                except FileExistsError:
                    counts['skipped'] += 1
                    continue
                finally:
                    tmp.unlink(missing_ok=True)
            copied += 1
        return dict(copied=copied, skipped=counts['skipped'])


# Equipment and avatar drops are expressed in highest-tier units by core.js.
ENEMIES = {
    '名刀镡':'野伏众', '不祥的面具':'丘丘人', '史莱姆原浆':'史莱姆', '源生嵌合体':'异种合成魔兽', '禁咒绘卷':'丘丘萨满',
    '攫金鸦印':'盗宝团', '尉官的徽记':'愚人众先遣队', '历战的箭簇':'丘丘人射手', '原素花蜜':'骗骗花',
    '浮游晶化核':'飘浮灵', '织金红绸':'镀金旅团', '孢囊晶尘':'蕈兽', '奇械机芯齿轮':'发条机关',
    '异色结晶石':'原海异种', '龙冠武士的金哨':'部族龙形武士', '横行霸者的利齿':'纳塔龙众',
    '霜镌的执凭':'愚人众特辖队', '精制机轴':'巡陆艇', '黑晶号角':'丘丘暴徒',
    '地脉的新芽':'深渊法师', '混沌炉心':'遗迹守卫', '督察长祭刀':'债务处理人', '雾虚灯芯':'萤术士',
    '石化的骨片':'龙蜥', '混沌真眼':'遗迹机兵', '幽邃刻像':'黑蛇众', '混沌锚栓':'遗迹龙兽',
    '辉光棱晶':'元能构装体', '初生的浊水幻灵':'浊水幻灵', '役人的时时刻刻':'愚人众风役人',
    '意志巡游的符像':'大灵显化身', '未熄的剑柄':'魔像禁卫', '迷光的蜷叶之心':'深邃拟覆叶',
    '霜夜的煌荣':'霜夜灵嗣', '繁光躯外骸':'蕴光异兽', '锲纹的横脊':'圣骸兽', '秘源真芯':'秘源机兵',
    '幽雾兜盔':'荒野狂猎', '隐兽鬼爪':'兽境之狼', '异界生命核':'隙境原体', '聚燃的游像眼':'熔岩游像',
    '明燃的棱状壳':'炉壳山鼬', '深黯的钩喙':'深黯钓客', '漫游者的盛放之花':'丘丘游侠',
    '渊光鳍翅':'玄文兽', '偏光棱镜':'冬国仕女', '茁壮菌核':'蕈兽'
}
ROUTE_TYPES = {'local-specialty':'specialty', 'enemy':'enemy'}


def needs(plan, kind=None):
    return {row['name']:ROUTE_TYPES[row['category']] for row in plan.get('gaps', [])
            if row['gap'] > 0 and row['category'] in ROUTE_TYPES
            and (kind is None or ROUTE_TYPES[row['category']] == kind)}


def route_bytes(root, relative):
    path = checked(root, relative)
    with path.open('rb') as file:
        st = os.fstat(file.fileno())
        if st.st_nlink != 1 or st.st_size > 2**20:
            raise ValueError('路线文件无效。')
        raw = file.read(2**20+1)
        if len(raw) != st.st_size:
            raise ValueError('路线文件已变化。')
        return raw


def route_data(root, relative):
    # Stage a closed subset of map positions. Never run embedded scripts or user paths.
    raw = route_bytes(root, relative)
    return hashlib.sha256(raw).hexdigest(), route_payload(raw)


def route_payload(raw):
    data = json.loads(raw.decode('utf-8-sig'))
    points = data.get('positions') if type(data) is dict else None
    if type(points) is not list or not 1 <= len(points) <= 5000:
        raise ValueError('缺少路线点位。')
    clean = []
    for i,p in enumerate(points,1):
        if (type(p) is not dict or any(type(p.get(k)) not in (int,float) or not math.isfinite(p[k])
                or abs(p[k]) > 100000 for k in ('x','y'))
                or p.get('action','') not in ('','force_tp','stop_flying','fight','pick_up_collect','pick_around')
                or p.get('action_params') not in ('',None)
                or p.get('type') not in ('teleport','path','target','orientation')
                or p.get('move_mode','walk') not in ('walk','run','fly','climb','jump','swim','dash')):
            raise ValueError('路线含不支持的指令。')
        clean.append(dict(id=i,x=p['x'],y=p['y'],type=p['type'],move_mode=p.get('move_mode','walk'),
                          action=p.get('action',''),action_params=''))
    return dict(info=dict(name='BGI Compass',type='collect',map_name='Teyvat',version='1.0'),positions=clean)


def route_keys(name, kind):
    keys = {name}
    if kind == 'enemy':
        keys.add(ENEMIES.get(name, name))
        # Keep the shorter directory names used by older local subscriptions.
        old = {'尉官的徽记':'先遣队', '历战的箭簇':'丘丘射手', '役人的时时刻刻':'愚人众役人', '石化的骨片':'岩龙蜥'}
        if name in old:
            keys.add(old[name])
    return {key.replace('·', '') for key in keys}


def routes(root, wanted):
    if not root:
        return
    keys = {name:route_keys(name, kind) for name,kind in wanted.items()}
    for kind in sorted(set(wanted.values())):
        folder, extension = CATEGORIES[kind]
        for rel in sorted(files(root,folder,extension)):
            parts = rel.relative_to(folder).with_suffix('').parts
            labels = [part.replace('·','') for part in parts]
            stem = labels[-1]
            labels = {part.split('@')[0] for part in labels[:-1]} | set(re.split(r'[-_\s@]', stem))
            labels.add(stem.removesuffix('速刷'))
            matches = [name for name,k in wanted.items() if k==kind and labels & keys[name]]
            if not matches:
                continue
            try:
                digest, _ = route_data(root,rel)
            except (ValueError,OSError,RecursionError,OverflowError):
                continue
            for name in matches:
                yield name,rel,digest


def select_routes(root,plan):
    wanted = needs(plan)
    selected = {}
    for name,rel,digest in routes(root,wanted):
        selected.setdefault(name,dict(kind='collection',material=name,category=wanted[name],
                                      file=rel.as_posix(),digest=digest))
    return list(selected.values()), sorted(wanted.keys()-selected.keys())


def route_hint(kind, missing=()):
    category = CATEGORIES[kind][0].name
    labels = [f'{name}（{ENEMIES[name]}）' if kind == 'enemy' and name in ENEMIES else name
              for name in missing]
    return ('还缺 ' + '、'.join(labels) + '。' if labels else '') + (
        f'可点「自动备齐」查找本机和官方路线，或到 BetterGI-MCP → 脚本仓库 → 地图追踪 → {category}，选择路线并点「订阅」和「确认导入」，再回到「准备」重新检查。')


def route_index(raw, kind):
    """Read only the requested pathing subtree. Reject incomplete or unsafe catalogs."""
    data = json.loads(raw.decode('utf-8-sig'))
    ref = data['build']['sourceCommit']
    if not re.fullmatch('[0-9a-f]{40}', ref):
        raise ValueError
    def children(entries, name):
        node, = [x for x in entries if x['name'] == name and x['type'] == 'directory']
        if not isinstance(node['children'], list):
            raise ValueError
        return node['children']

    category = CATEGORIES[kind][0].name
    def walk(entries, prefix):
        if len(prefix) > 10 or not isinstance(entries, list):
            raise ValueError
        for entry in entries:
            name = entry['name']
            if not isinstance(name, str) or unsafe_component(name):
                raise ValueError
            parts = (*prefix, name)
            if entry['type'] == 'directory':
                yield from walk(entry['children'], parts)
            elif entry['type'] != 'file':
                raise ValueError
            elif name.endswith('.json'):
                yield parts

    entries = children(children(data['indexes'], 'pathing'), category)
    return ref, list(walk(entries, (category,)))


def route_pins():
    return json.loads(Path(__file__).with_name('route_pins.json').read_text('utf-8'))['sha256']


def official_routes(target, kind, missing):
    if kind not in ('enemy', 'specialty') or protected(target):
        raise ValueError('请选择独立的增强版安装目录。')
    ref, paths = script_repo.download('main', 'repo.json', 12 << 20, lambda raw: route_index(raw, kind))
    pins = route_pins()
    added, absent, unsupported = 0, [], []
    for material in missing:
        keys = route_keys(material, kind)
        # Match whole material / enemy directories, never comments or filename substrings.
        matches = {'/'.join(parts) for parts in paths if any(
            part.replace('·','') in keys for part in parts[1:-1])}
        if not matches:
            absent.append(material)
            continue
        candidates = [path for path in pins if path in matches]
        if not candidates:
            unsupported.append(material)
            continue
        for path in candidates:
            relative = Path('User/AutoPathing') / path
            try:
                if checked(target, relative).exists():
                    continue
                raw = script_repo.download(ref, 'repo/pathing/' + path, 1 << 20, verified_route, pins[path])
                if script_repo.publish(target, relative, raw):
                    added += 1
                    break
            except (ValueError, OSError):
                continue
    return added, absent, unsupported


def verified_route(raw):
    route_payload(raw)
    return raw


def fill(info,plan,kind):
    wanted = needs(plan,kind)
    if not wanted:
        return dict(copied=0,downloaded=0,missing=[],message='当前计划没有这类采集缺口。')
    target,source = installations(info)
    if not target:
        raise ValueError('请先选择独立的 BetterGI-MCP 安装目录。' + route_hint(kind, wanted))
    covered = {name for name,_,_ in routes(target,wanted)}
    copied = 0
    roots = [source] + [Path(x).parent for x in info.get('installs',[])]
    for root in dict.fromkeys(roots):
        if not root or root==target or target in root.parents or root in target.parents:
            continue
        try:
            if not checked(root,Path('BetterGI.exe')).is_file():
                continue
        except (ValueError,OSError):
            continue
        pending = {k:v for k,v in wanted.items() if k not in covered}
        if not pending:
            break
        for name,rel,digest in routes(root,pending):
            try:
                if name in covered or checked(target,rel).exists():
                    continue
                raw = route_bytes(root,rel)
                if hashlib.sha256(raw).hexdigest() == digest and script_repo.publish(target,rel,raw):
                    copied += 1
                    covered.add(name)
            except (OSError, ValueError):
                continue
        covered = {name for name,_,_ in routes(target,wanted)}
    missing = sorted(wanted.keys()-covered)
    downloaded, absent, unsupported = 0, [], []
    if missing:
        try:
            downloaded, absent, unsupported = official_routes(target, kind, missing)
        except (OSError, ValueError, KeyError, TypeError):
            pass  # A failed catalog lookup cannot establish that a material is absent.
        covered = {name for name,_,_ in routes(target,wanted)}
        missing = sorted(wanted.keys()-covered)
    messages = [f'本机导入 {copied} 条，官方仓库下载 {downloaded} 条。']
    if not missing:
        messages.append('当前缺口路线已备齐。')
    for name in missing:
        if name in absent:
            messages.append(f'官方脚本仓库暂未收录「{name}」路线，可在游戏内手动刷取或关注仓库更新。')
        elif name in unsupported:
            messages.append(f'官方脚本仓库已收录「{name}」，当前版本暂无可安全导入的路线，请手动刷取或等待更新。')
    failed = [name for name in missing if name not in absent and name not in unsupported]
    if failed:
        messages.append('路线下载、校验或写入失败，已保留已有文件。' + route_hint(kind, failed))
    return dict(copied=copied+downloaded,downloaded=downloaded,missing=missing,message=''.join(messages))
