"""Windows x64 portable release. Run python -B build_portable.py from the source checkout.

Use --dev-launcher to rebuild just the development EXE and ICO.
The build uses Windows' .NET Framework 4 compiler and System.Drawing.
Only the two pinned runtime archives need network access on the first run.
All application resources come from the reviewed local tree, never the Pro archive.
"""
import sys

sys.dont_write_bytecode = True

import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import urllib.request
import zipfile

import build
import desktop
import fetch_icons
import game_data

ROOT = build.ROOT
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
ACCOUNT_FILES = {"installer.py", "good_import.py", "good_keys.json", "mhy_sync.py"}
QR_FILES = {"passport_qr.py", "qr_svg.py"}
PLANNING_FILES = {"fight_config.py", "healer.py", "script_repo.py", "route_pins.json"}
SCAN_FILES = {"good_scanner.py"}
APP = ACCOUNT_FILES | QR_FILES | PLANNING_FILES | SCAN_FILES | {
    "game_data.py", "update_data.py",
    "desktop.py", "service.py", "offline.py", "ai_planner.py", "good.py",
    "onboarding.py", "fetch_icons.py", "build.py", "core.js", "engine.js",
    "host.js", "defaults.json", "ui/index.html", "ui/desk.js", "ui/desk.css",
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


def copy_public(source, target, names, checksum=None):
    digest = hashlib.sha256()
    for name in sorted(names):
        src, dst = source / name, target / name
        require(src.resolve() == src and src.is_file() and src.is_relative_to(source)
                and dst.resolve().is_relative_to(target), f"文件路径异常：{name}")
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dst)
        if checksum:
            digest.update(name.encode() + b"\0" + bytes.fromhex(sha(dst)))
    if checksum:
        require(digest.hexdigest() == checksum, f"公开资源版本或内容不匹配：{source}")


def build_launcher(dest, work, *, portable):
    framework = Path(os.environ["SystemRoot"]) / "Microsoft.NET"
    compiler = next((p for arch in ("Framework64", "Framework")
                     if (p := framework / arch / "v4.0.30319/csc.exe").is_file()), None)
    require(compiler, "未找到 Windows .NET Framework 4 的 csc.exe")
    csc = [compiler, "/nologo", "/codepage:65001", "/optimize+", "/debug-"]
    helper = work / "build_icon.exe"
    icon, exe = work / ICO, work / EXE
    subprocess.run([*csc, "/r:System.Drawing.dll", f"/out:{helper}", ROOT / "build_icon.cs"],
                   check=True)
    subprocess.run([helper, dest / "Pro/assets/resin_inventory/original_resin.png", icon],
                   check=True)
    subprocess.run([*csc, "/target:winexe", "/r:System.Windows.Forms.dll",
                    "/define:PORTABLE" if portable else "/define:DEVELOPMENT",
                    f"/win32icon:{icon}", f"/out:{exe}", ROOT / "launcher.cs"], check=True)
    icon.replace(dest / ICO)
    exe.replace(dest / EXE)
    return {EXE, ICO}


def application(dest, work):
    copy_public(ROOT, dest, APP)
    # Restrict the delivered allowlist to resources actually shipped. In particular
    # the development allowlist also includes regression scripts and hutaoTest.js.
    chs = "data/hutao_cache/CHS/"
    public = {chs + "Material.json", chs + "Weapon.json", "manifest.json"}
    public.update("assets/" + name for name in desktop.ICONS)
    public.update(n for n in build.PUBLIC if n.startswith((chs + "Avatar/", "assets/resin_inventory/")))
    require(public <= build.PUBLIC, "Pro 资源不在开发白名单中")
    build.save(dest / "allowlist.json", sorted(public))
    pro = dest / "Pro"
    copy_public(ROOT / "Pro", pro, public | {"catalog.json"},
                "a44a95c8e4b84c38828a78e9e2b2e23ed5ede4b6e64ee83fba473a0a800aa29c")
    (pro / "data/run_data").mkdir()
    # Rebuild the restricted entry with current defaults, core and host.
    libs = {"lib/" + name + ".js" for name in (
        "constants", "utils", "calculator", "plannerContract", "cultivationPlanner",
        "plannerRunner", "resinInventory")}
    copy_public(ROOT / "Pro", work, libs,
                "2a1883cd12f47736a90dc94a4d9df70d4227a7a6ce881788a3098de042f2decc")
    build.bundle(work)
    (work / "manager.js").rename(pro / "manager.js")

    icons = {row["file"] for group in fetch_icons.index().values() for row in group.values()}
    extra = set()
    icon_hash = "64a027357063883caed50c870e5519ce965e2b7cf15f4c0e524aafee3a781596"
    if game_data.overlay():
        # Pin only the reviewed public snapshot, never copy state or enumerate an update directory.
        extra.add("game_data/public.json")
        copy_public(ROOT, dest, extra, "a52254fbd265e75db6ad342610bc17f825eccc047c85f85df70a302f7f5e67c8")
        icon_hash = "db03b5b6a4140f4045889e3daa53e939cae8a619ab0fced3e46badce0426f988"
    require(len(icons) == (902 if extra else 823) and all(map(fetch_icons.NAME.fullmatch, icons)),
            "离线图标清单异常")
    icons.add("manifest.json")
    copy_public(ROOT / "ui/icons", dest / "ui/icons", icons, icon_hash)
    guide = (ROOT / "使用说明.md").read_text("utf-8-sig")
    intro = "Windows x64 独立版已内置 Python 和 Node.js，无需另行安装。请保留完整目录并解压到可写位置。" \
            "运行 `BGI Compass.exe --smoke` 可做离线自检，需查看输出时使用 `启动 BGI Compass.cmd --smoke`。独立版仅提供浏览器窗口。"
    guide = re.sub(r"(?m)^本机需要 Python .*", intro, guide)
    (dest / "使用说明.md").write_text(guide, encoding="utf8")
    (dest / ENTRY).write_text(LAUNCHER, encoding="ascii", newline="\r\n")
    return (APP | extra | {ENTRY, "使用说明.md", "allowlist.json", "Pro/catalog.json", "Pro/manager.js"}
            | {"Pro/" + n for n in public} | {"ui/icons/" + n for n in icons})


def audit(root, allowed):
    require(root.resolve() == root and root.is_dir(), "发行目录异常")
    expected_dirs = {"Pro", "Pro/data", "Pro/data/run_data"}
    for name in allowed:
        expected_dirs.update(p.as_posix() for p in Path(name).parents if p != Path("."))
    files, dirs = set(), set()
    for path in root.rglob("*"):
        rel = path.relative_to(root).as_posix()
        name = path.name.casefold()
        require(path.resolve() == path and (rel == "mhy_sync.py" or not name.startswith(("ai_secret", "mhy_", "test")))
                and name not in {"state", "reports", "output", "_preview", "__pycache__", "user_settings.json"}
                and not name.endswith(("test.js", "_test.py", ".pyc"))
                and not rel.casefold().startswith("pro/data/run_data/"), f"拒绝非发布数据：{rel}")
        if path.is_dir():
            dirs.add(rel)
        else:
            require(path.is_file() and path.stat().st_nlink == 1, f"文件异常：{rel}")
            files.add(rel)
    require(files == allowed and dirs == expected_dirs, "发行目录与白名单不一致，请保留原目录后另行构建")
    return sum((root / name).stat().st_size for name in files)


def smoke(dest):
    system = Path(os.environ["SystemRoot"]) / "System32"
    env = dict(os.environ, PATH="", TEMP=str(CACHE), TMP=str(CACHE), TMPDIR=str(CACHE))
    for key in ("NODE_PATH", "NODE_OPTIONS", "PYTHONHOME", "PYTHONPATH"):
        env.pop(key, None)
    require((dest / "runtime/python/pythonw.exe").is_file(), "缺少静默启动程序")
    print("隔离 PATH = <空>", flush=True)
    probe = f"""
import urllib, http.server, ctypes, ssl, json, sys, desktop, pathlib, platform
root = pathlib.Path.cwd()
assert platform.python_version() == '{PYTHON}' and sys.flags.isolated
assert all(pathlib.Path(p).resolve().is_relative_to(root) for p in sys.path)
assert len(desktop.PUBLIC_ICONS) == {len(desktop.PUBLIC_ICONS)} and all(p.is_file() for p in desktop.ASSETS.values())
if (root/'game_data/public.json').exists():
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


def main():
    for folder in (CACHE, DEST.parent):
        require(folder.resolve() == folder, f"目录被重定向：{folder}")
        folder.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=CACHE) as tmp:
        work = Path(tmp).resolve()
        if sys.argv[1:] == ["--dev-launcher"]:
            build_launcher(ROOT, work, portable=False)
            return
        require(not sys.argv[1:], "用法：python -B build_portable.py [--dev-launcher]")
        stage = work / "release"
        allowed = runtimes(stage) | application(stage, work)
        allowed |= build_launcher(stage, work, portable=True)
        audit(stage, allowed)
        previous = work / "previous"
        if DEST.exists():
            # Never overwrite a release in use with state, reports or unknown files.
            # A clean release from before the WinExe migration lacks both files.
            legacy = not any((DEST / name).exists() for name in (EXE, ICO))
            previous_files = allowed - {EXE, ICO} if legacy else allowed
            if not any((DEST / name).exists() for name in ACCOUNT_FILES):
                previous_files = previous_files - ACCOUNT_FILES
            if not any((DEST / name).exists() for name in QR_FILES):
                previous_files = previous_files - QR_FILES
            if not any((DEST / name).exists() for name in PLANNING_FILES):
                previous_files = previous_files - PLANNING_FILES
            if not (DEST / "good_scanner.py").exists():
                previous_files = previous_files - SCAN_FILES
            audit(DEST, previous_files)
            DEST.rename(previous)
        try:
            stage.rename(DEST)
            smoke(DEST)
            size = audit(DEST, allowed)
        except BaseException:
            if DEST.exists() and not stage.exists():
                DEST.rename(stage)
            if previous.exists():
                previous.rename(DEST)
            raise
        print(f"白名单通过：{DEST}，{len(allowed)} 个文件，{size:,} 字节（{size / 2**20:.2f} MiB）")


if __name__ == "__main__":
    main()
