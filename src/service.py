"""Windows checks, one-shot deployment and corroborated reports."""
import ctypes, json, re, shutil, subprocess, threading, time, uuid, winreg
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from ctypes import wintypes
from datetime import datetime, timezone
from pathlib import Path
from src.resources import ENGINE_DIR, ROOT, load, save, host_code, MANIFEST
import hashlib
import logging
import math
import sys
from src import fight_config
from src import healer
from src import offline
from src import onboarding

HIDDEN = subprocess.CREATE_NO_WINDOW


ERRORS = {
    'SCAN_BUSY':'正在扫描或等待扫描线程退出，请先停止扫描并等待结束。',
    'TASK_BUSY':'任务正在执行，请等待任务结束后再开始扫描或执行其他任务。',
    'PATH_STUCK':'采集路线卡住或传送失败。',
    'STRATEGY_CHANGED':'战斗策略已变化，请重新核对。',
    'STOPPED':'已按 F12 暂停，后续步骤已取消。',
    'ROUTE_CHANGED':'采集路线已变化，请重新核对。',
    'PIPE_DISCONNECTED':'BetterGI-MCP 管道已断开，请打开增强版并核对任务状态。',
    'PIPE_REJECTED':'BetterGI-MCP 拒绝请求，请检查当前操作权限。',
    'PIPE_TIMEOUT':'等待管道响应超时，请到 BetterGI 核对任务状态。',
    'PIPE_PROTOCOL':'管道回包格式异常，请检查 BetterGI-MCP 版本。',
    'REQUEST_MISMATCH':'回复编号与本次请求不符，请核对 BetterGI 任务记录。',
    'REQUEST_INVALID':'单次请求无效或已使用，请重新预览。',
    'ENGINE_TIMEOUT':'本地引擎超时，请检查 Node.js 运行环境。',
    'ENGINE_FAILURE':'本地引擎响应异常，请检查 Node.js 与 BGI Compass 文件。',
    'WINDOW_MINIMIZED':'游戏窗口已最小化，请还原窗口后重新体检。',
    'RESOLUTION_INVALID':'请打开游戏，确保实际客户区为 16∶9 且至少 1920×1080。',
    'PLAN_MISMATCH':'计划或配置已变化，请重新预览并确认。',
    'APPROVAL_INVALID':'确认已失效，请重新预览并核对任务和树脂。',
    'PARAM_MISMATCH':'消费参数回读不一致，已阻止执行，请检查 BetterGI 版本。',
    'RESIN_LOW':'所选树脂不足以完成剩余轮次，请减少轮次或等待恢复。',
    'RESIN_UNCERTAIN':'树脂消耗无法确认，请手动核对树脂和掉落。',
    'OCR_BEFORE':'执行前未能识别四类树脂，已阻止执行，请检查画面和语言。',
    'OCR_AFTER':'执行后树脂识别失败，请手动核对树脂与掉落。',
    'DISPATCH_FAILED':'执行器拒绝或中断，请检查 BetterGI 任务记录。',
    'RESIN_REGEN_POSSIBLE':'原粹差额可能受自然恢复影响，未确认消耗，请手动核对树脂与掉落。',
    'SPEND_MISMATCH':'树脂变化与授权不符，请核对四类树脂和实际掉落。',
    'JOB_INVALID':'未收到有效的任务编号，请查看 BetterGI 当前任务。',
    'JOB_CHANGED':'进程或任务编号已变化，请核对 BetterGI 任务记录。',
    'JOB_FAILED':'BetterGI 未确认脚本正常结束，请检查任务记录。',
    'JOB_TIMEOUT':'等待任务超时，请到 BetterGI 检查任务是否仍在运行。',
    'REPORT_INVALID':'缺少本次树脂核验凭据，请手动核对树脂与掉落。',
    'REPORT_WRITE':'报告写入失败，请检查磁盘空间与目录权限。',
    'CLEANUP_FAILED':'单次任务文件清理失败，请检查 BetterGI 脚本目录及任务状态。',
    'IO_FAILURE':'本地文件操作失败，请检查目录权限与可用空间。',
    'OPERATION_FAILED':'本地操作异常，请检查运行环境和任务记录。',
}


class Failure(ValueError):
    def __init__(self, code: str, message: str | None = None, request_id: str | None = None) -> None:
        self.code = code
        self.request_id = request_id
        super().__init__(message or ERRORS[code])


class ScanLease:
    """The scanner and its supervising worker can both finish the same reservation."""
    def __init__(self, release: Callable[[], None]) -> None:
        self._release: Callable[[], None] | None = release

    def release(self) -> None:
        release, self._release = self._release, None
        if release is not None:
            release()


class GameOperation:
    """One process-wide gate from first input through the final scan or task cleanup."""
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self._task_owner: int | None = None

    def busy(self) -> Failure:
        return Failure('TASK_BUSY' if self._task_owner is not None else 'SCAN_BUSY')

    def acquire_scan(self) -> ScanLease:
        if not self.lock.acquire(False):
            raise self.busy()
        return ScanLease(self.lock.release)

    @contextmanager
    def task(self, *, nested: bool = False) -> Iterator[None]:
        # Desk.execute -> run_steps -> single share one reservation, including
        # gaps between steps. Service entry points can also be called directly.
        ident = threading.get_ident()
        if nested and self._task_owner == ident:
            yield
            return
        if not self.lock.acquire(False):
            raise self.busy()
        self._task_owner = ident
        try:
            yield
        finally:
            self._task_owner = None
            self.lock.release()


GAME = GameOperation()


def command(args: list[str], text: str | None = None, timeout: float = 8) -> str:
    p = subprocess.run(args, input=text, encoding='utf8', errors='replace',
                       capture_output=True, creationflags=HIDDEN, timeout=timeout, cwd=ROOT)
    return p.stdout.strip()


def engine(**request) -> dict:
    if not shutil.which('node'):
        raise Failure('ENGINE_FAILURE','未找到 Node.js，请安装 22 或更新版本再启动。')
    ipc = request.get('op') == 'ipc'
    if not ipc:
        request['schedules'] = offline.overrides()
    try:
        raw = command(['node', str(ENGINE_DIR/'engine.js')], json.dumps(request,ensure_ascii=False))
        result = json.loads(raw, object_pairs_hook=offline.unique_keys)
    except subprocess.TimeoutExpired as exc:
        raise Failure('PIPE_TIMEOUT' if ipc else 'ENGINE_TIMEOUT') from exc
    except (OSError, ValueError, RecursionError) as exc:
        raise Failure('ENGINE_FAILURE') from exc
    if not isinstance(result,dict):
        raise Failure('ENGINE_FAILURE')
    if 'error' in result:
        code = result.get('code')
        if isinstance(code,str) and code in ERRORS:
            raise Failure(code)
        if ipc or code != 'INVALID_PLAN':
            raise Failure('ENGINE_FAILURE')
        raise Failure('INVALID_PLAN',result['error'])
    if request.get('schedules'):
        result['schedules']=request['schedules']
    return result


def process_image(pid: int) -> str | None:
    # PowerShell's Process.Path can be empty for an elevated process.
    kernel = ctypes.WinDLL('kernel32')
    kernel.OpenProcess.restype = wintypes.HANDLE
    handle = kernel.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return None
    try:
        path = ctypes.create_unicode_buffer(32768)
        size = wintypes.DWORD(len(path))
        if kernel.QueryFullProcessImageNameW(wintypes.HANDLE(handle), 0, path, ctypes.byref(size)):
            return path.value
    finally:
        kernel.CloseHandle(wintypes.HANDLE(handle))


def windows() -> dict:
    script = r"""
[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)
$u=[Security.Principal.WindowsIdentity]::GetCurrent()
$p=Get-Process BetterGI -ErrorAction SilentlyContinue | Select-Object -First 1
$g=Get-Process YuanShen,GenshinImpact -ErrorAction SilentlyContinue | Where-Object MainWindowHandle | Select-Object -First 1
$paths=@($p.Path)
foreach($d in @($env:BETTERGI_ROOT,'E:\BetterGI-MCP-Compass','D:\BetterGI-MCP-Compass','E:\BetterGI-MCP','D:\BetterGI-MCP','D:\BetterGI','E:\BetterGI','C:\BetterGI',"$env:LOCALAPPDATA\BetterGI-MCP","$env:LOCALAPPDATA\BetterGI","$env:ProgramFiles\BetterGI","$env:USERPROFILE\Desktop\BetterGI")) {
 if($d){$paths+=Join-Path $d 'BetterGI.exe'}
}
$installs=@($paths | Where-Object {$_ -and (Test-Path -LiteralPath $_ -PathType Leaf)} | Select-Object -Unique)
$exe=$installs | Select-Object -First 1
$v=if($exe){(Get-Item -LiteralPath $exe).VersionInfo.ProductVersion}
@{sid=$u.User.Value;installs=$installs;exe=$exe;version=$v;pid=$p.Id;bgiHwnd=[long]$p.MainWindowHandle;runningPath=$p.Path;hwnd=[long]$g.MainWindowHandle}|ConvertTo-Json -Compress
"""
    info = json.loads(command(['powershell.exe','-NoProfile','-NonInteractive','-Command',script]))
    if info.get('pid') and not info.get('runningPath'):
        info['runningPath'] = process_image(info['pid'])
    try:
        marker = offline.local_dir('state')/'mcp-install.json'
        if marker.is_file() and marker.resolve() == marker:
            root = onboarding.checked(Path(offline.read_json(marker)['path']))
            exe = root/'BetterGI.exe'
            if onboarding.installations(dict(installs=[str(exe)]))[0] and str(exe) not in info['installs']:
                info['installs'].insert(0, str(exe))
                if not info.get('pid'):
                    info.update(exe=str(exe), version='MCP')
    except (ValueError, KeyError, TypeError, OSError, RuntimeError):
        logging.getLogger(__name__).debug('MCP_INSTALL_MARKER_INVALID')
    return info


def focus_bettergi() -> dict:
    info = windows()
    pid, handle = info.get('pid'), info.get('bgiHwnd')
    path = info.get('runningPath')
    if not pid or not handle or not path or Path(path).name.lower() != 'bettergi.exe':
        raise ValueError('请先从托盘打开 BetterGI 主窗口。')
    user = ctypes.windll.user32
    hwnd, owner = wintypes.HWND(handle), wintypes.DWORD()
    image = process_image(pid)
    if (not image or Path(image) != Path(path) or not user.GetWindowThreadProcessId(hwnd,ctypes.byref(owner))
            or owner.value != pid or not user.IsWindowVisible(hwnd)):
        raise ValueError('窗口已变化，请从托盘打开 BetterGI。')
    try:
        if user.IsIconic(hwnd):
            user.ShowWindowAsync(hwnd,9)
        focused = user.SetForegroundWindow(hwnd)
    except OSError:
        focused = False
    if not focused:
        try:
            user.FlashWindow(hwnd, True)
        except OSError:
            pass
        raise ValueError('Windows 限制自动切换窗口，可能与管理员权限有关。请点击任务栏中的 BetterGI，或按 Alt+Tab 切换。')
    return dict(message='已切到 BetterGI')


def pipe_available(sid: str | None) -> bool:
    # Availability only. health() still verifies the IPC reply, process and path.
    if not isinstance(sid, str) or not re.fullmatch(r'S-1-[0-9]+(?:-[0-9]+)*', sid):
        return False
    return bool(ctypes.windll.kernel32.WaitNamedPipeW(
        rf'\\.\pipe\BetterGI.v2.user-{sid}.control', 1))


def enable_dpi_awareness() -> None:
    user = ctypes.windll.user32
    try:
        if user.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4)):  # per-monitor v2
            return
    except (AttributeError, OSError):
        pass
    try:
        if ctypes.windll.shcore.SetProcessDpiAwareness(2) == 0:  # per-monitor v1, S_OK
            return
    except (AttributeError, OSError):
        pass
    try:
        user.SetProcessDPIAware()
    except (AttributeError, OSError):
        pass


def client_size(hwnd: int) -> tuple[int, int] | None:
    # An embedding host may already have locked the process to system DPI.
    user = ctypes.windll.user32
    previous = None
    try:
        switch = user.SetThreadDpiAwarenessContext
        switch.restype = ctypes.c_void_p
        for context in (-4, -3):
            previous = switch(ctypes.c_void_p(context))
            if previous:
                break
    except (AttributeError, OSError):
        pass
    if not previous:
        enable_dpi_awareness()
    try:
        rect = wintypes.RECT()
        if user.GetClientRect(wintypes.HWND(hwnd), ctypes.byref(rect)):
            return rect.right - rect.left, rect.bottom - rect.top
    finally:
        if previous:
            switch(ctypes.c_void_p(previous))


def game_info(hwnd: int | None) -> tuple[tuple[int, int] | None, int | None]:
    size,lang=None,None
    for key in (r'Software\miHoYo\原神',r'Software\miHoYo\Genshin Impact'):
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER,key) as k:
                get=lambda name:winreg.QueryValueEx(k,name)[0]
                m=re.search(rb'"deviceLanguageType"\s*:\s*(\d+)',get('GENERAL_DATA_h2389025596'))
                lang=int(m[1]) if m else None
                size=(get('Screenmanager Resolution Width_h182942802'),get('Screenmanager Resolution Height_h2627697771'))
                break
        except OSError:
            continue
    return (client_size(hwnd) if hwnd else size),lang


def valid_client(hwnd: int | None, size: tuple[int, int] | None) -> bool:
    if not hwnd or not size:
        return False
    w,h=size
    return w>=1920 and h>=1080 and w*9==h*16


def check_resources(root: Path | None, add: Callable) -> None:
    for kind in ('specialty','enemy'):
        folder, extension = onboarding.CATEGORIES[kind]
        name = folder.name
        count = sum(1 for _ in onboarding.files(root,folder,extension)) if root else 0
        add(count,f'{name}路线 {count} 条（未核验具体材料覆盖）',
            f'缺少{name}路线。' + onboarding.route_hint(kind),False,
            item=name+'路线',value=f'{count} 条',tip='请核对路线覆盖的材料。' if count else onboarding.route_hint(kind))
    fights=sum(p.is_file() for p in (root/'User/AutoFight').rglob('*.txt')) if root else 0
    add(fights,f'已找到 {fights} 个战斗策略，请核对当前队伍',
        '缺少战斗策略。' + fight_config.SUBSCRIPTION_HINT,
        item='战斗策略',value=f'{fights} 个',tip='请核对当前队伍。' if fights else fight_config.SUBSCRIPTION_HINT)


def period(rows: list[dict], now: datetime) -> str:
    parse=datetime.fromisoformat
    if any(parse(x['Begin'])<=now<parse(x['End']) for x in rows):
        return '有效'
    if any(parse(x['Begin'])>now for x in rows):
        return '尚未开放，请等待活动开始'
    return '已过期（'+max((x['End'][:10] for x in rows),default='无数据')+'），请更新公开排期'


def health() -> dict:
    info=windows()
    setup = onboarding.options(info)
    root = Path(setup['target']) if setup['installed'] else None
    lines,blocks,checks=[],[],[]
    def add(ok,good,bad,required=True,*,item,value=None,tip=None):
        checks.append(dict(item=item,required=required,state='ok' if ok else 'block' if required else 'warn',
                           value=value or (good if ok else '未通过'),tip=tip or ('—' if ok else bad)))
        lines.append(('✓ '+good) if ok else ('• '+bad))
        if not ok and required:
            blocks.append(bad)
    import platform
    node=command(['node','-v']) if shutil.which('node') else ''
    dotnet=command(['dotnet','--list-runtimes']) if shutil.which('dotnet') else ''
    lines.append(f'Windows {platform.release()}  ·  Python {platform.python_version()}  ·  Node {node or "未安装"}')
    checks.append(dict(item='本机环境',required=False,state='ok',value=lines[0],tip='—'))
    add(bool(node) and int(node[1:].split('.')[0])>=22,'本地规划引擎可用','请安装 Node.js 22 或更新版本',item='规划引擎',value=node or '未安装')
    add('Microsoft.WindowsDesktop.App 8.' in dotnet,'.NET 8 桌面运行时可用','未检测到 .NET 8 桌面运行时，请检查 BetterGI 能否启动',False,item='.NET 8 桌面运行时')
    exe = info.get('runningPath') or info.get('exe')
    add(exe, f'BetterGI {info["version"]}  ·  {Path(exe).parent if exe else ""}',
        '未找到 BetterGI，请先安装并打开它',item='BetterGI',value=info['version'] if exe else '未找到')
    state = {}
    pipe_code = 'PIPE_DISCONNECTED'
    if setup['runningTarget']:
        try:
            state = engine(op='ipc',sid=info['sid'])
        except (ValueError,OSError,subprocess.TimeoutExpired) as exc:
            pipe_code = getattr(exc,'code','PIPE_DISCONNECTED')
    connected = (setup['runningTarget'] and isinstance(state, dict) and type(state.get('processId')) is int
                 and state['processId'] > 0 and state['processId'] == info['pid'])
    hint = ('请先从系统托盘退出当前的 BetterGI，再启动增强版。'
            if setup['running'] and not setup['runningTarget'] else ERRORS[pipe_code])
    add(connected,'BetterGI-MCP 控制管道已连接',hint,
        item='BetterGI-MCP',value='已连接' if connected else '未连接')
    if not connected:
        checks[-1].update(code=pipe_code,tip=hint)
    if connected:
        add(state.get('gameAttached') is True,'已连接游戏','请在 BetterGI 首页启动截图器',item='游戏连接')
        add(state.get('elevated') is True and state.get('inputBlocked') is False,
            'BetterGI 权限正常','请以管理员身份重新打开 BetterGI',item='管理员权限')
        add(state.get('taskRunning') is False,'当前空闲','请等待正在运行的任务结束',item='任务状态')
        add(state.get('actionsAllowed') is True and state.get('accessLevel') in ('partial','full'),
            '当前允许操作','请在 BetterGI 确认允许操作及树脂消费权限',item='操作权限')
    else:
        lines.append('• BetterGI 管理员权限待连接后核验')
        for item in ('操作权限','游戏连接'):
            checks.append(dict(item=item,required=False,state='warn',value='待连接',tip='连接后自动检查。'))
        checks.append(dict(item='管理员权限',required=False,state='warn',value='待核验',tip='连接后请刷新体检。'))
    size,lang=game_info(info['hwnd'])
    desc=('×'.join(map(str,size)) if size else '未知')+('（实际窗口）' if info['hwnd'] else '（上次设置）')
    minimized=bool(info['hwnd'] and ctypes.windll.user32.IsIconic(wintypes.HWND(info['hwnd'])))
    valid=not minimized and valid_client(info['hwnd'],size)
    add(valid,'游戏客户区 '+desc,'分辨率 '+desc+'，请打开游戏，确保实际客户区为 16:9 且至少 1920×1080',
        item='游戏客户区',value=desc,tip=('建议无边框全屏，首次请验证捕获、OCR 和点击位置。' if valid and size[1]>1080
                                    else '—' if valid else '打开游戏，确保实际客户区为 16∶9 且至少 1920×1080。'))
    if not valid:
        code='WINDOW_MINIMIZED' if minimized else 'RESOLUTION_INVALID'
        checks[-1].update(code=code,tip=ERRORS[code])
        if minimized:
            blocks[-1]=ERRORS[code]
            lines[-1]='• '+blocks[-1]
    if valid and size[1]>1080:
        lines.append('• 高分辨率兼容性提示：建议无边框全屏，首次请实机验证画面捕获、OCR 和点击位置。')
    add(lang==2,'游戏语言设置为简体中文','语言未确认，请将游戏及 BetterGI 设为简体中文',item='游戏语言',value='简体中文' if lang==2 else '未确认')
    check_resources(root,add)
    db=offline.catalog()
    db.update(offline.overrides(lines))
    for name,key in [('剧诗','theater'),('幽境赛季','hard'),('幽境爆发期','windows')]:
        lines.append(name+' · '+period(db[key],datetime.now(timezone.utc)))
    return dict(lines=lines,blocks=blocks,checks=checks,root=root,sid=info['sid'],pid=info['pid'],
                setup=setup)


# Internal menu targets only. No input coordinates are accepted over HTTP.
SCAN_POINTS = {'level':(137,105), 'weapon':(137,151), 'constellation':(137,245),
               'talent':(137,291), 'next':(1230,350),
               'development':(512,32), 'materials':(640,32), 'grid':(446,360)}


def scan_point(tab: str | tuple[int, int], size: tuple[int, int] | None) -> tuple[int, int]:
    if not size or min(size)<=0 or size[0]*9 != size[1]*16:
        raise Failure('RESOLUTION_INVALID', '自动扫描需要 16∶9 游戏客户区。')
    if isinstance(tab, tuple):
        # Card centres detected in the normalized 1920 × 1080 inventory grid.
        x,y = tab
        if not (90 <= x <= 1240 and 155 <= y <= 932):
            raise ValueError('背包网格超出可点击范围。')
        return round(x*size[0]/1920), round(y*size[1]/1080)
    x,y = SCAN_POINTS[tab]
    return round(x*size[0]/1280), round(y*size[1]/720)


class _Mouse(ctypes.Structure):
    _fields_ = [('x', wintypes.LONG), ('y', wintypes.LONG), ('data', wintypes.DWORD),
                ('flags', wintypes.DWORD), ('time', wintypes.DWORD), ('extra', ctypes.c_size_t)]


class _Input(ctypes.Structure):
    _fields_ = [('kind', wintypes.DWORD), ('mouse', _Mouse)]


def scan_foreground(hwnd: int) -> bool:
    user = ctypes.windll.user32
    user.GetForegroundWindow.restype = wintypes.HWND
    return user.GetForegroundWindow() == hwnd and not user.IsIconic(wintypes.HWND(hwnd))


# The watcher must latch a recent press before the input thread can poll again.
SCAN_KEY_LOCK = threading.Lock()


def scan_key() -> bool:
    user = ctypes.windll.user32
    return bool((user.GetAsyncKeyState(0x1B) | user.GetAsyncKeyState(0x7B)) & 0x8001)


def is_admin() -> bool:
    return bool(ctypes.windll.shell32.IsUserAnAdmin())


def launch_command() -> list[str]:
    launcher = ROOT/'BGI Compass.exe'
    if launcher.is_file():
        return [str(launcher)]
    return [sys.executable, '-B', '-X', 'utf8', str(ROOT/'desktop.py')]


def relaunch_admin() -> None:
    """Request elevation only for the local app, with fixed arguments."""
    if is_admin():
        raise ValueError('当前已使用管理员权限运行。')
    executable, *args = launch_command()
    params = subprocess.list2cmdline(args) if args else None
    execute = ctypes.windll.shell32.ShellExecuteW
    execute.restype = ctypes.c_ssize_t
    if execute(None, 'runas', executable, params, str(ROOT), 1) <= 32:
        raise ValueError('已取消授权或 Windows 未能启动管理员实例。当前窗口仍可使用。')


class ScanPermissionError(ValueError):
    """A foreground timeout or rejected input may warrant an explicit UAC offer."""


def scan_focus(hwnd: int, stopped: threading.Event, report: Callable[[int], None]) -> None:
    if scan_foreground(hwnd):
        return
    user = ctypes.windll.user32
    user.SetForegroundWindow(wintypes.HWND(hwnd))
    if scan_foreground(hwnd):
        return
    user.FlashWindow(wintypes.HWND(hwnd), True)
    deadline = time.monotonic() + 15
    while not stopped.is_set():
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise ScanPermissionError('等待原神窗口切到前台已超时（15 秒）。')
        report(math.ceil(remaining))
        if stopped.wait(min(.2, remaining)) or scan_foreground(hwnd):
            return


def scan_scroll(hwnd: int, direction: str, stopped: threading.Event) -> None:
    if direction not in ('top', 'down'):
        raise ValueError('无效的背包滚动方向。')
    # Individual detents: the game can clamp a combined high-delta event.
    # Measure progress from captured rows, never assume detents equal rows.
    for i in range(10 if direction=='top' else 3):
        if i and stopped.wait(.035):
            return
        scan_click(hwnd, 'grid', stopped, wheel=120 if direction=='top' else -120)


def scan_click(hwnd: int, tab: str | tuple[int, int], stopped: threading.Event, *, wheel: int = 0) -> None:
    user = ctypes.windll.user32
    user.SetThreadDpiAwarenessContext.restype = ctypes.c_void_p
    previous = user.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))
    try:
        point = wintypes.POINT(*scan_point(tab,client_size(hwnd)))
        user.WindowFromPoint.restype = wintypes.HWND
        if (not user.ClientToScreen(wintypes.HWND(hwnd),ctypes.byref(point))
                or user.WindowFromPoint(point) != hwnd):
            raise ValueError('游戏窗口已被遮挡或切出。')
        left,top,width,height = [user.GetSystemMetrics(n) for n in (76,77,78,79)]
        if not (left<=point.x<left+width and top<=point.y<top+height):
            raise ValueError('游戏窗口超出桌面范围。')
        x,y = (round((point.x-left+.5)*65536/width), round((point.y-top+.5)*65536/height))
        # One contiguous SendInput batch. No elevation, message injection or retry on denial.
        move = _Input(0,_Mouse(x,y,0,0xC001))
        if wheel:
            inputs = (_Input*2)(move, _Input(0,_Mouse(0,0,wheel,0x0800)))
        else:
            inputs = (_Input*3)(move, _Input(0,_Mouse(0,0,0,2)), _Input(0,_Mouse(0,0,0,4)))
        with SCAN_KEY_LOCK:
            if stopped.is_set() or not scan_foreground(hwnd) or scan_key():
                raise ValueError('已取消或切出游戏窗口。')
            sent = user.SendInput(len(inputs), inputs, ctypes.sizeof(_Input))
        if sent != len(inputs):
            if not wheel and sent == 2:  # MOVE and LEFTDOWN only. Never replay a click.
                release = (_Input*1)(inputs[2])
                if user.SendInput(1, release, ctypes.sizeof(_Input)) != 1:
                    raise ValueError('Windows 未接受左键释放，请手动按下并松开鼠标左键。')
            if sent == 0:
                raise ScanPermissionError('Windows 未接受输入，可能受权限或 UIPI 限制。')
            raise ValueError('Windows 仅接受了部分输入，可能受权限或 UIPI 限制。')
    finally:
        if previous:
            user.SetThreadDpiAwarenessContext(ctypes.c_void_p(previous))


def frame_source(expected: int | None = None) -> dict:
    info = windows()
    if expected is not None and info.get('hwnd') != expected:
        raise ValueError('游戏窗口已更换。')
    target, _ = onboarding.installations(info)
    if not target or not info.get('pid') or not info.get('runningPath') or Path(info['runningPath']) != target/'BetterGI.exe':
        raise Failure('PIPE_DISCONNECTED', '未连接 BetterGI-MCP。')
    state = engine(op='ipc', sid=info['sid'])
    if state.get('processId') != info['pid'] or state.get('gameAttached') is not True:
        raise Failure('PIPE_DISCONNECTED', '未连接游戏，请在 BetterGI 启动截图器。')
    if expected is not None and (state.get('taskRunning') is not False
                                 or state.get('inputBlocked') is not False
                                 or state.get('actionsAllowed') is not True):
        raise ValueError('无法确认 BetterGI 任务空闲、输入未受限且允许操作，已停止自动扫描。')
    return info


def read_frame(*, scan: bool = False, expected: int | None = None) -> dict:
    info = frame_source(expected)
    size, _ = game_info(info['hwnd'])
    if scan:
        if not info['hwnd'] or not size or min(size) <= 0 or size[0]*9 != size[1]*16:
            raise Failure('RESOLUTION_INVALID', '请将游戏客户区设为 16∶9。')
    elif not valid_client(info['hwnd'], size):
        raise Failure('RESOLUTION_INVALID')
    if ctypes.windll.user32.IsIconic(wintypes.HWND(info['hwnd'])):
        raise Failure('WINDOW_MINIMIZED')
    return engine(op='ipc', sid=info['sid'], frame=True)


def record(report: dict) -> None:
    path=offline.local_dir('reports')
    path.mkdir(exist_ok=True)
    save(path/(report['id']+'.json'), report)


def save_plan(preview: dict) -> None:
    try:
        current=engine(input=preview['input'])
        if current['report']['plan']!=preview['report']['plan'] or current['cfg']!=preview['cfg']:
            raise ValueError('计划已变化，请重新预览。')
    except Exception:
        record(dict(id=uuid.uuid4().hex,action='plan-only',status='failed',stage='readback',dispatched=False))
        raise
    record(current['report'])


ORIGINAL_COST = {'domain': 40, 'stygian': 20}
CONDENSED_VALUE = 60
DOMAIN_ROUNDS = (1, 2, 3, 4, 5)


def matches_spend(delta: object, kind: str, resin: str) -> bool:
    if kind == 'collection':
        if resin != 'none':
            return False
    elif kind not in ORIGINAL_COST or resin not in ('original','condensed'):
        return False
    expected = dict(original=ORIGINAL_COST[kind] if resin=='original' else 0,
                    condensed=int(resin=='condensed'), fragile=0, transient=0)
    return isinstance(delta,dict) and all(type(v) is int for v in delta.values()) and delta==expected


def uncertain_receipt(report: dict) -> bool:
    return (bool(report.get('uncertain') or report.get('resin_uncertain'))
            or str(report.get('code','')).upper()=='RESIN_UNCERTAIN'
            or report.get('status')=='resin_uncertain')


def validate_result(report: dict, job: dict, run_id: int, request: dict) -> dict:
    if (not isinstance(job,dict) or type(run_id) is not int or run_id<1 or type(job.get('id')) is not int
            or job['id']!=run_id or job.get('kind')!='javascript' or job.get('running') is not False):
        raise Failure('JOB_CHANGED')
    if not isinstance(report,dict) or report.get('id')!=request['id'] or report.get('action')!='single':
        raise Failure('REQUEST_MISMATCH')
    if uncertain_receipt(report):
        raise Failure('RESIN_UNCERTAIN')
    if report.get('status')=='failed':
        code=report.get('code')
        if code=='PATH_STUCK' and not (request['task'].get('kind')=='collection'
                and request.get('approvedResin')=='none' and job.get('cancelled') is False
                and report.get('task')==request['task'] and report.get('resin')=='none'
                and report.get('dispatched') is True and report.get('stage')=='evidence'
                and matches_spend(report.get('delta'),'collection','none')):
            raise Failure('REPORT_INVALID')
        raise Failure(code if isinstance(code,str) and code in ERRORS else 'JOB_FAILED')
    if not (job.get('cancelled') is False and job.get('problem') is False
            and job.get('results')==[{'status':'succeeded'}]):
        raise Failure('JOB_FAILED')
    kind=request['task'].get('kind')
    collect=kind=='collection'
    resin='none' if collect else 'condensed' if request['input'].get('condensed',False) else 'original'
    if not (report.get('id')==request['id'] and report.get('action')=='single'
            and report.get('status')=='verified-spend' and report.get('stage')=='done'
            and report.get('dispatched') is True and report.get('task')==request['task']
            and report.get('resin')==resin and request.get('approvedResin',resin)==resin
            and matches_spend(report.get('delta'),kind,resin)):
        raise Failure('REPORT_INVALID')
    return {k:report[k] for k in ('id','action','task','resin','delta','status','stage','dispatched')}


def valid_strategy(name: object) -> bool:
    return (type(name) is str and 0 < len(name) <= 100 and name==name.strip()
            and name not in ('根据队伍自动选择','自动选择','无','默认','无现成策略')
            and not re.search(r'[<>:"/\\|?*\x00-\x1f]|\.\.|\.$', name))


def strategy_binding(root: Path, name: str) -> dict:
    if not valid_strategy(name):
        raise Failure('STRATEGY_CHANGED')
    try:
        path = onboarding.checked(root, Path('User/AutoFight')/(name+'.txt'))
        with path.open('rb') as stream:
            content = stream.read(1024*1024+1)
        if len(content)>1024*1024:
            raise Failure('STRATEGY_CHANGED')
        return dict(root=root, name=name, digest=hashlib.sha256(content).hexdigest())
    except (ValueError, OSError, RuntimeError):
        raise Failure('STRATEGY_CHANGED') from None


def failure_diagnosis(exc: Failure, route: dict | None) -> dict:
    report = getattr(exc, 'evidence', {})
    logs = []
    if getattr(exc, 'log_root', None):
        try:
            logs = healer.parse_recent_errors(onboarding.checked(exc.log_root, Path('log')))
        except (ValueError, OSError, RuntimeError):
            logging.getLogger(__name__).debug('DIAGNOSIS_LOG_UNAVAILABLE')
    step = dict(report, task=route or report.get('task', {}))
    # A verified zero-cost route failure is the sole retryable dispatch.
    if route and exc.code=='PATH_STUCK':
        if (step.get('stage')=='evidence' and step.get('dispatched') is True
                and report.get('task')==route and matches_spend(step.get('delta'),'collection','none')):
            step.pop('delta')
            step['stage']='dispatch'
        else:
            step['uncertain']=True
    state = dict(resin='none') if route else {}
    if report and report.get('dispatched') is not False and not route:
        state['uncertain'] = True
    diagnosis = healer.diagnose(exc.code, str(exc), logs, step, state)
    # Old log entries may explain a failure, never authorize another dispatch.
    if diagnosis['kind']=='unknown' and logs and exc.code in ('DISPATCH_FAILED','JOB_FAILED'):
        diagnosis = healer.diagnose(log_entries=logs, step=step, resin_state=state)
    if diagnosis['kind']=='unknown' and exc.code in ERRORS:
        diagnosis.update(summary=ERRORS[exc.code], user_action='请核对当前任务和游戏状态。')
    if diagnosis['safe_to_retry'] and not (route and route.get('kind')=='collection' and exc.code=='PATH_STUCK'
            and diagnosis['recovery_plan']==['retry_route'] and not getattr(exc, 'cleanup_failed', False)):
        diagnosis.update(safe_to_retry=False, max_retries=0, recovery_plan=[])
    return diagnosis


@GAME.task(nested=True)
def run_steps(data: dict, index: int, rounds: int, routes: list[dict], *,
              on_step: Callable[[], None] | None = None) -> dict:
    plan = data['report']['plan']
    if (plan['mode'] not in ('grow','stygian') or plan['resin'] not in ('original','condensed')
            or type(rounds) is not int or rounds not in DOMAIN_ROUNDS
            or (plan['resin']=='condensed' and rounds!=1)
            or (plan['mode']!='grow' and (rounds!=1 or routes))):
        raise Failure('APPROVAL_INVALID')
    stopped, done = threading.Event(), threading.Event()
    def watch():
        while not done.is_set():
            if ctypes.windll.user32.GetAsyncKeyState(0x7B) & 0x8000:
                stopped.set()
                return
            done.wait(.02)
    listener = threading.Thread(target=watch,daemon=True)
    listener.start()
    try:
        steps = [None]*rounds + list(routes)
        ids = []
        tracker = healer.RecoveryTracker()
        for i, route in enumerate(steps,1):
            while True:
                try:
                    if stopped.is_set():
                        raise Failure('STOPPED')
                    report = single(data,index,route=route,stop=stopped,remaining_rounds=max(1,rounds-i+1))
                    kind = 'collection' if route else 'domain' if plan['mode']=='grow' else 'stygian'
                    resin = 'none' if route else plan['resin']
                    if (not isinstance(report,dict) or report.get('status')!='verified-spend'
                            or uncertain_receipt(report) or not isinstance(report.get('id'),str)
                            or not report['id'] or report['id'] in ids or report.get('resin')!=resin
                            or not matches_spend(report.get('delta'),kind,resin)):
                        raise Failure('REPORT_INVALID')
                    ids.append(report['id'])
                    break
                except Failure as exc:
                    diagnosis = failure_diagnosis(exc, route)
                    if (diagnosis['kind']!='resin_uncertain' and diagnosis['safe_to_retry'] is True
                            and not stopped.is_set() and not tracker.try_recover(i, diagnosis)['should_abort']):
                        continue
                    if diagnosis['safe_to_retry']:
                        diagnosis.update(safe_to_retry=False, max_retries=0, recovery_plan=[],
                                         user_action='本次采集已暂停，请检查传送点或跳过这条路线。')
                    failure = Failure(exc.code,f'第 {i}/{len(steps)} 步暂停 · {exc}',exc.request_id)
                    failure.diagnosis = dict(diagnosis, step=i, total=len(steps))
                    raise failure from exc
            if on_step:
                on_step()
        return dict(requestId=ids[-1],requestIds=ids,message=f'今日计划已完成 · {len(ids)} 步树脂变化均已核验。')
    finally:
        done.set()
        listener.join()


@GAME.task(nested=True)
def single(preview: dict, index: int, *, route: dict | None = None, stop: threading.Event | None = None,
           remaining_rounds: int = 1) -> dict:
    ident=uuid.uuid4().hex
    report=dict(id=ident,action='single',status='blocked',stage='preflight',dispatched=False)
    folder=None
    failure=None
    env={}
    try:
        env=health()
        if env['blocks']:
            code=next((r['code'] for r in env.get('checks',[]) if r.get('code') and r['state']=='block'),'PREFLIGHT')
            raise Failure(code, ERRORS.get(code) or '；'.join(env['blocks']))
        current=engine(input=preview['input'])
        plan=current['report']['plan']
        if current['cfg']!=preview['cfg'] or plan!=preview['report']['plan'] or type(index) is not int or not 0<=index<len(plan['tasks']):
            raise Failure('PLAN_MISMATCH')
        request=dict(id=ident,input=current['input'],action='single',approved=True,approvedResin=plan['resin'],
                     remainingRounds=remaining_rounds,
                     expires=int(time.time()*1000)+120000,task=plan['tasks'][index])
        fight = preview.get('fight')
        if fight and route is None:
            if strategy_binding(env['root'], fight['name']) != fight:
                raise Failure('STRATEGY_CHANGED')
            request['strategy'] = fight['name']
        if route is not None:
            if (plan['mode']!='grow' or onboarding.needs(plan).get(route['material']) != route['category']
                    or route not in onboarding.select_routes(env['root'],plan)[0]):
                raise Failure('ROUTE_CHANGED')
            digest, payload = onboarding.route_data(env['root'],Path(route['file']))
            if digest!=route['digest']:
                raise Failure('ROUTE_CHANGED')
            request.update(task=route,approvedResin='none')
        name='GIManager_'+ident
        if onboarding.protected(env['root']):
            raise Failure('IO_FAILURE','请切换到 BetterGI-MCP 安装目录。')
        parent = env['root']/'User'/'JsScript'
        # Ensure each parent component exists and is not redirected before creating the task folder.
        cursor = env['root']
        for part in ('User', 'JsScript'):
            cursor = cursor/part
            if cursor.exists() or cursor.is_symlink():
                if cursor.resolve() != cursor.absolute() or not cursor.is_dir():
                    raise Failure('IO_FAILURE', f'BetterGI 脚本目录异常（{cursor}），请检查目录权限或链接。')
            else:
                try:
                    cursor.mkdir()
                except OSError as exc:
                    raise Failure('IO_FAILURE', f'无法创建 BetterGI 脚本目录（{cursor}：{exc.strerror or type(exc).__name__}），请检查权限。') from exc
        path = parent/name
        if path.resolve() != path.absolute():
            raise Failure('IO_FAILURE', f'BetterGI 任务目录被重定向（{path}），已取消派发。')
        try:
            path.mkdir()
        except OSError as exc:
            raise Failure('IO_FAILURE', f'无法写入 BetterGI 任务目录（{exc.strerror or type(exc).__name__}），请检查权限、可用空间或杀毒拦截。') from exc
        folder=path
        save(path/'manifest.json',MANIFEST)
        (path/'manager.js').write_text(host_code(),encoding='utf8')
        db=offline.catalog()
        if request['task']['kind']=='stygian':
            for key in ('hard','windows'):
                if key in current.get('schedules',{}):
                    db[key]=current['schedules'][key]
        save(path/'catalog.json',db)
        save(path/'effective.json',current['cfg'])
        if load(path/'effective.json')!=current['cfg']:
            raise Failure('PLAN_MISMATCH')
        if route is not None:
            save(path/'collection.json',payload)
        save(path/'request.json',request)
        report.update(stage='dispatch',status='unconfirmed',dispatched=None,task=request['task'])
        try:
            record(report)
        except (ValueError,OSError) as exc:
            report.update(stage='preflight',status='blocked',dispatched=False)
            raise Failure('REPORT_WRITE') from exc
        if stop is not None and stop.is_set():
            report.update(dispatched=False)
            raise Failure('STOPPED')
        start=engine(op='ipc',sid=env['sid'],script=name)
        job=start.get('job')
        run_id=job.get('id') if isinstance(job,dict) else None
        if type(run_id) is not int or not 0<run_id<=2**53-1 or job.get('kind','javascript')!='javascript':
            raise Failure('JOB_INVALID')
        report.update(runId=run_id,stage='waiting')
        deadline=time.monotonic()+900
        while time.monotonic()<deadline:
            time.sleep(2)
            state=engine(op='ipc',sid=env['sid'])
            job=state.get('job')
            if time.monotonic()>=deadline:
                break
            if (state.get('processId')!=env['pid'] or not isinstance(job,dict)
                    or type(job.get('id')) is not int or job['id']!=run_id):
                raise Failure('JOB_CHANGED')
            if type(job.get('running')) is not bool:
                raise Failure('PIPE_PROTOCOL')
            if not job['running']:
                report['stage']='evidence'
                try:
                    result=offline.read_json(path/'report.json')
                except (OSError,ValueError,RecursionError) as exc:
                    raise Failure('REPORT_INVALID') from exc
                if isinstance(result,dict) and result.get('id')==ident and result.get('action')=='single':
                    if result.get('stage') in ('request','readback','approval','before','recheck','dispatch','evidence','done'):
                        report['stage']=result['stage']
                    if type(result.get('dispatched')) is bool:
                        report['dispatched']=result['dispatched']
                    delta=result.get('delta')
                    if isinstance(delta,dict) and delta.keys()=={'original','condensed','fragile','transient'} and all(type(n) is int for n in delta.values()):
                        report['delta']=delta
                report=validate_result(result,job,run_id,request)
                report['runId']=run_id
                return report
        raise Failure('JOB_TIMEOUT')
    except Exception as exc:
        code=exc.code if isinstance(exc,Failure) else ('IO_FAILURE' if isinstance(exc,OSError) else 'OPERATION_FAILED')
        report['code']=code
        message=str(exc) if isinstance(exc,Failure) else ERRORS[code]
        if report['dispatched'] is not False:
            message+=' 请勿重复提交。'
        failure=Failure(code,message,ident)
        failure.evidence = report
        failure.log_root = env.get('root')
        raise failure from exc
    finally:
        issues=[]
        if folder:
            try:
                if folder.name!='GIManager_'+ident or folder.resolve()!=folder.absolute():
                    raise Failure('CLEANUP_FAILED')
                (folder/'request.json').unlink(missing_ok=True)
                shutil.rmtree(folder)
            except (ValueError,OSError,RuntimeError):
                issues.append('CLEANUP_FAILED')
                report['cleanup']='failed'
        try:
            record(report)
        except (ValueError,OSError):
            issues.append('REPORT_WRITE')
        if issues:
            # Preserve the primary failure and correlation ID even if report writing also fails.
            extra=' '.join(ERRORS[k] for k in issues if not failure or k!=failure.code)
            if failure:
                failure.cleanup_failed = True
                failure.args=((str(failure)+' '+extra).strip(),)
            else:
                failure=Failure(issues[0],extra+' 请核对游戏状态，切勿重复提交。',ident)
                failure.evidence=report
                raise failure

