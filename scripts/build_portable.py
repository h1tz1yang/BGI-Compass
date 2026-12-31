"""Windows x64 portable release. Run python -B scripts/build_portable.py from the source checkout.

Use --dev-launcher to rebuild just the development EXE and ICO.
The build uses Windows' .NET Framework 4 compiler and System.Drawing.
Only the two pinned runtime archives need network access on the first run.
Only --with-icons includes locally cached artwork.
Use --sync to migrate an existing dist folder in place after closing the app.
"""
import sys

sys.dont_write_bytecode = True

import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import urllib.request
import zipfile

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.resources import BUNDLED_PUBLIC, ICONS_DIR, ROOT, SCRIPTS_DIR, VERSION, load
from src.updater import ALLOWED, VERSION_FILE, RecoveryRequired, UpdateError, safe_target
from scripts import fetch_icons

CACHE = ROOT / "_portable_cache"
DEST = ROOT / "dist" / "BGI Compass"
ENTRY = "启动 BGI Compass.cmd"
EXE = "BGI Compass.exe"
ICO = "BGI Compass.ico"
PYTHON = "3.13.17"
NODE = "22.24.0"
# Published SHA-256 values from python.org/downloads/release/python-31317/
# and nodejs.org/dist/v22.24.0/SHASUMS256.txt.
PY_SHA = "9e35319bffedab8b36ad44d8f377cb4f1733bcec257a0b6d04d94f01486ddb38"
NODE_SHA = "4263b6f719b291ceec663d4416100e745429f3981e76eb97d362409e635e3366"
APP = ALLOWED | {"LICENSE", "scripts/__init__.py", "scripts/update_data.py", "scripts/fetch_icons.py"}
# Delete only known files from pre-1.4 releases. Never walk a user's installation.
LEGACY_FILES = {
    "ai_planner.py", "app.py", "build.py", "fetch_icons.py", "fight_config.py", "game_data.py",
    "ggscanner.py", "good.py", "good_import.py", "good_scanner.py", "healer.py", "installer.py",
    "mhy_sync.py", "mhy_verify.py", "offline.py", "onboarding.py", "passport_qr.py", "qr_svg.py",
    "resources.py", "script_repo.py", "service.py", "update_data.py", "updater.py", "core.js",
    "engine.js", "host.js", "allowlist.json", "defaults.json", "good_keys.json", "route_pins.json",
    "CHANGELOG.md", "使用说明.md", "功能总览.md", "启动养成管家.cmd",
}
LAUNCHER = r"""@echo off
setlocal DisableDelayedExpansion
cd /d "%~dp0" || exit /b 1
if not exist "runtime\node\node.exe" (echo Missing bundled Node.js & exit /b 1)
if not exist "runtime\python\python.exe" (echo Missing bundled Python & exit /b 1)
set "PATH=%~dp0runtime\node;%PATH%"
set "NODE_OPTIONS="
set "NODE_PATH="
if not "%~1"=="" goto console
if not exist "runtime\python\pythonw.exe" (echo Missing bundled pythonw & exit /b 1)
start "" "runtime\python\pythonw.exe" -B -X utf8 "desktop.py"
exit /b %errorlevel%
:console
"runtime\python\python.exe" -B -X utf8 "desktop.py" %*
exit /b %errorlevel%
"""


def require(ok, message):
    if not ok:
        raise ValueError(message)


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def download(url, checksum):
    path = CACHE / url.rsplit("/", 1)[1]
    require(path.resolve() == path, "缓存路径被重定向")
    if path.exists() and sha(path) == checksum:
        return path
    print("下载", url, flush=True)
    with tempfile.TemporaryDirectory(dir=CACHE) as work:
        part = Path(work) / "download"
        with urllib.request.urlopen(url, timeout=90) as response, part.open("xb") as out:
            shutil.copyfileobj(response, out)
        require(sha(part) == checksum, f"官方压缩包校验失败：{url}")
        part.replace(path)
    return path


def runtimes(dest):
    py = download(f"https://www.python.org/ftp/python/{PYTHON}/python-{PYTHON}-embed-amd64.zip", PY_SHA)
    base = f"node-v{NODE}-win-x64"
    node = download(f"https://nodejs.org/dist/v{NODE}/{base}.zip", NODE_SHA)
    folder = dest / "runtime/python"
    folder.mkdir(parents=True)
    with zipfile.ZipFile(py) as archive:
        names = archive.namelist()
        for name in names:
            require(Path(name).name == name and ":" not in name, "Python 压缩包结构异常")
            (folder / name).write_bytes(archive.read(name))
    (folder / "python313._pth").write_bytes(b"python313.zip\r\n.\r\n..\\..\r\n")
    folder = dest / "runtime/node"
    folder.mkdir()
    with zipfile.ZipFile(node) as archive:
        for name in ("node.exe", "LICENSE"):
            (folder / name).write_bytes(archive.read(f"{base}/{name}"))
    return {"runtime/python/" + n for n in names} | {"runtime/node/node.exe", "runtime/node/LICENSE"}


def copy_public(source, target, names):
    for name in sorted(names):
        src, dst = source / name, target / name
        require(src.resolve() == src and src.is_file() and src.is_relative_to(source)
                and dst.resolve().is_relative_to(target), f"文件路径异常：{name}")
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dst)


def build_launcher(dest, work, *, portable):
    framework = Path(os.environ["SystemRoot"]) / "Microsoft.NET"
    compiler = next((p for arch in ("Framework64", "Framework")
                     if (p := framework / arch / "v4.0.30319/csc.exe").is_file()), None)
    require(compiler, "未找到 Windows .NET Framework 4 的 csc.exe")
    csc = [compiler, "/nologo", "/codepage:65001", "/optimize+", "/debug-"]
    helper = work / "build_icon.exe"
    icon, exe = work / ICO, work / EXE
    subprocess.run([*csc, "/r:System.Drawing.dll", f"/out:{helper}", SCRIPTS_DIR / "build_icon.cs"],
                   check=True)
    subprocess.run([helper, icon],
                   check=True)
    subprocess.run([*csc, "/target:winexe", "/r:System.Windows.Forms.dll",
                    "/define:PORTABLE" if portable else "/define:DEVELOPMENT",
                    f"/win32icon:{icon}", f"/out:{exe}", SCRIPTS_DIR / "launcher.cs"], check=True)
    icon.replace(dest / ICO)
    exe.replace(dest / EXE)
    return {EXE, ICO}


def application(dest, *, with_icons=False):
    copy_public(ROOT, dest, APP)
    icons = set()
    if with_icons:
        # Only icons named in the shipped snapshot qualify, even if local data is newer.
        index = fetch_icons.index(load(BUNDLED_PUBLIC))
        for name in {row['file'] for group in index.values() for row in group.values()}:
            require(fetch_icons.NAME.fullmatch(name), '图标名称无效')
            path = fetch_icons.CACHE / name
            if not path.is_file():
                continue
            require(path.resolve()==path and path.stat().st_nlink==1 and path.stat().st_size<=2_000_000
                    and fetch_icons.valid_png(path.read_bytes()), '图标缓存无效：'+name)
            icons.add(name)
        copy_public(ICONS_DIR, dest / ICONS_DIR.relative_to(ROOT), icons)
    (dest / ENTRY).write_text(LAUNCHER, encoding="ascii", newline="\r\n")
    return APP | {ENTRY} | {"ui/icons/" + n for n in icons}


def audit(root, allowed):
    require(root.resolve() == root and root.is_dir(), "发行目录异常")
    expected_dirs = set()
    for name in allowed:
        expected_dirs.update(p.as_posix() for p in Path(name).parents if p != Path("."))
    files, dirs = set(), set()
    for path in root.rglob("*"):
        rel = path.relative_to(root).as_posix()
        name = path.name.casefold()
        require(path.resolve() == path and (rel in {"src/mhy_sync.py", "src/mhy_verify.py"} or not name.startswith(("ai_secret", "mhy_", "test")))
                and name not in {"state", "reports", "output", "_preview", "__pycache__", "user_settings.json"}
                and not name.endswith(("test.js", "_test.py", ".pyc")), f"拒绝非发布数据：{rel}")
        if path.is_dir():
            dirs.add(rel)
        else:
            require(path.is_file() and path.stat().st_nlink == 1, f"文件异常：{rel}")
            files.add(rel)
    require(files == allowed and dirs == expected_dirs, "发行目录与白名单不一致，请保留原目录后另行构建")
    return sum((root / name).stat().st_size for name in files)


def smoke(dest, icon_count):
    system = Path(os.environ["SystemRoot"]) / "System32"
    env = dict(os.environ, PATH="", TEMP=str(CACHE), TMP=str(CACHE), TMPDIR=str(CACHE))
    for key in ("NODE_PATH", "NODE_OPTIONS", "PYTHONHOME", "PYTHONPATH"):
        env.pop(key, None)
    require((dest / "runtime/python/pythonw.exe").is_file(), "缺少静默启动程序")
    print("隔离 PATH = <空>", flush=True)
    probe = f"""
import urllib, http.server, ctypes, ssl, json, sys, pathlib, platform
from src import desktop_app as desktop
from src.resources import BUNDLED_PUBLIC
from scripts import update_data, fetch_icons
root = pathlib.Path.cwd()
assert platform.python_version() == '{PYTHON}' and sys.flags.isolated
assert all(pathlib.Path(p).resolve().is_relative_to(root) for p in sys.path)
assert len(desktop.PUBLIC_ICONS) == {icon_count} and all(p.is_file() for p in desktop.ASSETS.values())
if BUNDLED_PUBLIC.exists():
    import os
    os.environ['PATH'] = str(root/'runtime/node')
    db = desktop.offline.catalog()
    assert '安娜丝塔夏' in db['chars'] and '春潮' in db['weapons']
    assert desktop.service.engine(text='达尼卡 80→90')['input']['goals'][0]['name']=='达妮卡'
print('Python', platform.python_version(), 'imports OK, icons =', len(desktop.PUBLIC_ICONS))
"""
    subprocess.run([dest / "runtime/python/python.exe", "-B", "-X", "utf8", "-c", probe],
                   cwd=dest, env=env, check=True, timeout=40)
    version = subprocess.check_output([dest / "runtime/node/node.exe", "--version"],
                                      cwd=dest, env=env, timeout=15).strip().decode()
    require(version == "v" + NODE, "Node.js 版本不匹配")
    print("Node.js", version, flush=True)
    subprocess.run([dest / EXE, "--smoke"], cwd=CACHE, env=env, check=True, timeout=60)
    print("WinExe --smoke 通过", flush=True)
    subprocess.run([system / "cmd.exe", "/d", "/c", "call", ENTRY, "--smoke"],
                   cwd=dest, env=env, check=True, timeout=60)


def sync_install(target, stage, allowed):
    """Apply the audited build with the same backup and rollback as in-app updates."""
    require(target.resolve() == target and target.is_dir(), "同步目标目录异常")
    require(not LEGACY_FILES.intersection(allowed), "旧版清单冲突")
    work = target / ".compass-update"
    work.mkdir()  # Refuse to overlap an update or reuse a recovery directory.
    keep = False
    try:
        # Leave identical files (especially the embedded runtimes) in place.
        changed = []
        for name in sorted(allowed, key=lambda name: (name == VERSION_FILE, name)):
            current = safe_target(target, name)
            if not current.exists() or sha(current) != sha(stage / name):
                changed.append(name)
        stage.rename(work / "new")
        remove = sorted(LEGACY_FILES)
        paths = changed + remove
        backups, written = {}, []
        for name in paths:
            dest = safe_target(target, name)
            if dest.exists():
                backup = safe_target(work, "backup/" + name)
                backup.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(dest, backup)
                backups[name] = backup
        try:
            for name in changed:
                dest = safe_target(target, name)
                dest.parent.mkdir(parents=True, exist_ok=True)
                os.replace(safe_target(work, "new/" + name), dest)
                written.append(name)
            for name in remove:
                if name in backups:
                    safe_target(target, name).unlink()
                    written.append(name)
        except Exception:
            failed = False
            for name in reversed(written):
                try:
                    dest = safe_target(target, name)
                    if name in backups:
                        os.replace(safe_target(work, "backup/" + name), dest)
                    else:
                        dest.unlink()
                except (OSError, UpdateError):
                    failed = True
            if failed:
                raise RecoveryRequired("同步失败且回滚未完成，已保留备份目录。")
            raise UpdateError("同步失败，已回滚到原有文件。", "UPDATE_ROLLED_BACK")
    except RecoveryRequired:
        keep = True
        raise
    finally:
        if not keep:
            shutil.rmtree(work)


def main():
    for folder in (CACHE, DEST.parent):
        require(folder.resolve() == folder, f"目录被重定向：{folder}")
        folder.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=DEST.parent) as tmp:
        work = Path(tmp).resolve()
        if sys.argv[1:] == ["--dev-launcher"]:
            build_launcher(ROOT, work, portable=False)
            return
        require(sys.argv[1:] in ([], ["--with-icons"], ["--sync"]), "用法：python -B scripts/build_portable.py [--dev-launcher | --with-icons | --sync]")
        stage = work / "release"
        allowed = runtimes(stage) | application(stage, with_icons="--with-icons" in sys.argv)
        allowed |= build_launcher(stage, work, portable=True)
        audit(stage, allowed)
        # Smoke only the fresh tree. Never rename, replace or inspect a live workspace.
        smoke(stage, sum(name.startswith('ui/icons/') for name in allowed))
        size = audit(stage, allowed)
        target = DEST
        if target.exists() and "--sync" in sys.argv:
            sync_install(target, stage, allowed)
            print(f"同步完成：{target}，已迁移旧版文件，保留本地数据和图标")
            return
        if target.exists():
            try:
                require(not (target/'state').exists(),'保留本地状态')
                audit(target, allowed)
            except ValueError:
                target = DEST.with_name(f'{DEST.name}-{VERSION}')
                require(not target.exists(), f'保留已有目录，请先另存 {target}')
        previous = work / 'previous'
        if target.exists():
            target.rename(previous)
        try:
            stage.rename(target)
        except BaseException:
            if previous.exists():
                previous.rename(target)
            raise
        print(f"白名单通过：{target}，{len(allowed)} 个文件，{size:,} 字节（{size / 2**20:.2f} MiB）")


if __name__ == "__main__":
    main()
