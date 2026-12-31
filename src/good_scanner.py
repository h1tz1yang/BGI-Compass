"""Local frame recognition and opt-in, foreground-only game navigation."""
import base64
import hashlib
from functools import lru_cache
from contextlib import contextmanager, suppress
from copy import deepcopy
import json
import os
import math
import threading
import time
from pathlib import Path
import re
import subprocess
import unicodedata
import weakref

from src import good
from src import good_import
from src.good_import import CAPS
from src.offline import unique_keys
from src import service


# Fixed script only. Image bytes travel over stdin, never via arguments or files.
_OCR_INIT = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
Add-Type -AssemblyName System.Runtime.WindowsRuntime
Add-Type -AssemblyName System.Drawing
$null = [Windows.Media.Ocr.OcrEngine,Windows.Foundation,ContentType=WindowsRuntime]
$null = [Windows.Globalization.Language,Windows.Globalization,ContentType=WindowsRuntime]
$lang = [Windows.Media.Ocr.OcrEngine]::AvailableRecognizerLanguages |
  Where-Object { $_.LanguageTag -match '^zh-(Hans|CN)' } | Select-Object -First 1
if (!$lang) { exit 3 }
$engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage($lang)
if (!$engine) { exit 3 }
$asTask = [System.WindowsRuntimeSystemExtensions].GetMethods() |
  Where-Object { $_.Name -eq 'AsTask' -and $_.IsGenericMethod -and
    $_.GetParameters().Length -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation' + [char]96 + '1' } |
  Select-Object -First 1
function Wait-WinRT($operation, [Type]$type) {
  $task = $asTask.MakeGenericMethod($type).Invoke($null,@($operation))
  $task.GetAwaiter().GetResult()
}
function Read-Text($bitmap) {
  $png = [IO.MemoryStream]::new()
  $bitmap.Save($png,[Drawing.Imaging.ImageFormat]::Png)
  $stream = [Windows.Storage.Streams.InMemoryRandomAccessStream,Windows.Storage.Streams,ContentType=WindowsRuntime]::new()
  $writer = [Windows.Storage.Streams.DataWriter,Windows.Storage.Streams,ContentType=WindowsRuntime]::new($stream)
  $writer.WriteBytes($png.ToArray())
  $null = Wait-WinRT $writer.StoreAsync() ([uint32])
  $null = $writer.DetachStream()
  $stream.Seek(0)
  $decoderType = [Windows.Graphics.Imaging.BitmapDecoder,Windows.Graphics.Imaging,ContentType=WindowsRuntime]
  $decoder = Wait-WinRT ($decoderType::CreateAsync($stream)) $decoderType
  $soft = Wait-WinRT $decoder.GetSoftwareBitmapAsync() ([Windows.Graphics.Imaging.SoftwareBitmap,Windows.Graphics.Imaging,ContentType=WindowsRuntime])
  try {
    Wait-WinRT $engine.RecognizeAsync($soft) ([Windows.Media.Ocr.OcrResult,Windows.Foundation,ContentType=WindowsRuntime])
  } finally {
    $soft.Dispose()
    $writer.Dispose()
    $stream.Dispose()
    $png.Dispose()
  }
}
"""

_CHARACTER = r"""
function Read-Character {
# Crop in source pixels before scaling. Keep y in 1080p units and leave a gutter
# so WinRT cannot concatenate the character header with the details panel.
$scale = $src.Height / 1080.0
$bitmap = [Drawing.Bitmap]::new(1400,1020)
$g = [Drawing.Graphics]::FromImage($bitmap)
$g.Clear([Drawing.Color]::Black)
$g.InterpolationMode = [Drawing.Drawing2D.InterpolationMode]::HighQualityBicubic
$g.DrawImage($src,[Drawing.RectangleF]::new(0,0,580,520),
  [Drawing.RectangleF]::new(0,0,(580*$scale),(520*$scale)),[Drawing.GraphicsUnit]::Pixel)
$g.DrawImage($src,[Drawing.RectangleF]::new(645,0,755,1020),
  [Drawing.RectangleF]::new((1165*$scale),0,(755*$scale),(1020*$scale)),[Drawing.GraphicsUnit]::Pixel)
$g.Dispose()
# Preserve only the icon strip at half scale in memory. No frame leaves this process tree.
$strip = [Drawing.Bitmap]::new(280,425,[Drawing.Imaging.PixelFormat]::Format32bppArgb)
$canvas = [Drawing.Graphics]::FromImage($strip)
$canvas.DrawImage($bitmap,[Drawing.Rectangle]::new(0,0,280,425),645,160,560,850,[Drawing.GraphicsUnit]::Pixel)
$canvas.Dispose()
$bits = $strip.LockBits([Drawing.Rectangle]::new(0,0,280,425),[Drawing.Imaging.ImageLockMode]::ReadOnly,$strip.PixelFormat)
$raw = [byte[]]::new(280*425*4)
[Runtime.InteropServices.Marshal]::Copy($bits.Scan0,$raw,0,$raw.Length)
$strip.UnlockBits($bits)
$strip.Dispose()
$result = Read-Text $bitmap
$bitmap.Dispose()
$rows = foreach ($line in $result.Lines) {
  foreach ($side in @('left','right')) {
    $words = @($line.Words | Where-Object { ($_.BoundingRect.X -lt 580) -eq ($side -eq 'left') })
    if ($words.Count) {
      @{side=$side; y=[int]$words[0].BoundingRect.Y; text=($words.Text -join '')}
    }
  }
}
[Console]::WriteLine((ConvertTo-Json -Depth 4 -Compress -InputObject @{rows=@($rows);strip=[Convert]::ToBase64String($raw)}))
}
"""


_session = threading.local()


def _terminate(proc):
    # TerminateProcess can race with normal exit (including a broken pipe).
    try:
        proc.kill()
    except OSError:
        with suppress(OSError):
            proc.terminate()


def _reap(proc):
    """Also used at interpreter exit. One broken pipe must not strand the other."""
    try:
        try:
            if proc.poll() is None:
                _terminate(proc)
            proc.wait(timeout=2)
        except (OSError, subprocess.SubprocessError):
            _terminate(proc)
            with suppress(OSError, subprocess.SubprocessError):
                proc.wait(timeout=2)
    finally:
        for pipe in (proc.stdin, proc.stdout):
            if pipe is not None:
                with suppress(OSError, ValueError):
                    pipe.close()


def _decode_reply(line, mode):
    if mode == 'grid':
        raw = base64.b64decode(line.strip(), validate=True)
        if len(raw) != 480*270*4:
            raise ValueError('OCR grid')
        return raw
    data = json.loads(line, object_pairs_hook=unique_keys)
    rows = data['rows'] if mode == 'frame' else data
    sides = ('left', 'right') if mode == 'frame' else ('left', 'right', 'card', 'mora', 'capacity')
    if type(rows) is not list or any(type(r) is not dict or r.get('side') not in sides or
            type(r.get('text')) is not str or type(r.get('y')) is not int for r in rows):
        raise ValueError('OCR rows')
    if mode == 'frame' and ('strip' in data or any('命之座' in clean(r['text']) for r in rows if r['side']=='left')):
        strip = data.get('strip')
        pixels = base64.b64decode(strip, validate=True) if type(strip) is str else b''
        if len(pixels) != 280*425*4:
            raise ValueError('OCR strip')
        data['strip'] = pixels
    return data


class _OCRSetupError(RuntimeError):
    """Known, non-retryable configuration reported by the fixed script."""


class OCRWorker:
    """Single caller under scan_lock. A watchdog covers both pipe reads and writes."""
    def __init__(self, stop=None, timeout=14):
        self.stop = stop or threading.Event()
        self.timeout = timeout
        self.proc = None
        self._cleanup = None
        self._closing = threading.Event()
        self.lock = threading.Lock()

    @contextmanager
    def bind(self):
        _session.worker = self
        try:
            yield
        finally:
            del _session.worker

    def close(self):
        self._closing.set()
        try:
            with self.lock:
                self._discard()
        finally:
            self._closing.clear()

    def _discard(self):
        cleanup, self._cleanup, self.proc = self._cleanup, None, None
        if cleanup:
            cleanup()

    def _cancelled(self):
        return self.stop.is_set() or self._closing.is_set()

    def _watch(self, proc, done, interrupted):
        deadline = time.monotonic() + self.timeout
        while not done.wait(.05):
            if self._cancelled() or time.monotonic() >= deadline:
                interrupted.set()
                _terminate(proc)
                return

    def _exchange(self, packet, mode):
        if self.proc is not None and self.proc.poll() is not None:
            self._discard()
        if self.proc is None:
            exe = Path(os.environ['SystemRoot'])/'System32/WindowsPowerShell/v1.0/powershell.exe'
            encoded = base64.b64encode(_OCR.encode('utf-16-le')).decode('ascii')
            self.proc = subprocess.Popen([exe, '-NoLogo', '-NoProfile', '-NonInteractive', '-EncodedCommand', encoded],
                                         stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                         creationflags=subprocess.CREATE_NO_WINDOW)
            self._cleanup = weakref.finalize(self, _reap, self.proc)
        proc = self.proc
        done, interrupted = threading.Event(), threading.Event()
        watchdog = threading.Thread(target=self._watch, args=(proc, done, interrupted), daemon=True)
        watchdog.start()
        try:
            try:
                proc.stdin.write(packet)
                proc.stdin.flush()
                line = proc.stdout.readline(2*1024*1024)
            except OSError:
                line = b''
        finally:
            done.set()
            watchdog.join()
        if interrupted.is_set():
            raise TimeoutError
        if not line.endswith(b'\n'):
            code = proc.wait(timeout=1)
            if code == 3:
                raise _OCRSetupError('未安装 Windows 简体中文 OCR，请在语言选项中添加中文光学字符识别。')
            if code == 4:
                raise _OCRSetupError('请将游戏客户区设为 16∶9。')
            raise OSError('OCR worker stopped')
        return _decode_reply(line, mode)

    def request(self, image, mode='frame', point=(0,0)):
        packet = f'{mode}|{point[0]}|{point[1]}|{image}\n'.encode('ascii')
        with self.lock:
            for attempt in range(2):
                if self._cancelled():
                    self._discard()
                    raise ValueError('已停止扫描。')
                try:
                    data = self._exchange(packet, mode)
                    if self._cancelled():
                        raise OSError('cancelled')
                    return data
                except (OSError, ValueError, KeyError, TypeError, RuntimeError, subprocess.SubprocessError) as exc:
                    self._discard()
                    if self._cancelled():
                        raise ValueError('已停止扫描。') from None
                    if isinstance(exc, _OCRSetupError):
                        raise ValueError(str(exc)) from None
                    if attempt:
                        raise ValueError('文字识别中断或超时，已重试。请检查 Windows OCR 和 PowerShell。') from None


def recognize(image):
    worker = getattr(_session, 'worker', None)
    if worker is None:
        worker = OCRWorker()
        try:
            data = worker.request(image)
        finally:
            worker.close()
    else:
        data = worker.request(image)
    rows = data['rows']
    if any('命之座' in clean(r['text']) for r in rows if r['side']=='left') and not any(
            re.search(r'等级|普通攻击|精炼|[Ll][Vv]|生命值|圣遗物|[0-9]级', r['text'])
            for r in rows if r['side']=='right'):
        nodes = detect_nodes(data['strip'])
        if sum(v is not None for v in nodes) >= 4:
            rows.append(dict(side='nodes', y=0, text='', states=nodes))
    return rows


CONFUSIONS = ('雄难', '娜那', '芙夫', '剑剣', '风凤', '绫凌')
DIGITS = str.maketrans({'O':'0', 'o':'0', 'l':'1', 'I':'1', 'S':'5'})
TOKEN = r'[0-9OolIS]'
LV = r'(?i:lv)[.,:·。]*'


def clean(text):
    return re.sub(r'\s+', '', unicodedata.normalize('NFKC', text))


def title_key(text):
    return re.sub(r'[「」『』【】《》“”‘’·•.,:;!?。、…]+', '', clean(text))


def near_title(text, key):
    # Only one substitution. Never complete truncated titles or infer a grade.
    if len(text) != len(key) or len(key) < 3 or not re.fullmatch(r'[\u3400-\u9fff]+', text):
        return False
    diff = [(a,b) for a,b in zip(text,key) if a != b]
    if len(diff) != 1:
        return False
    a,b = diff[0]
    if a+b in CONFUSIONS or b+a in CONFUSIONS:
        return True
    return len(key) >= 5 and text[0] == key[0] and text[-1] == key[-1]


@lru_cache(maxsize=1)
def material_keys():
    return frozenset(map(title_key, good.material_titles()))


def candidates(lines, names):
    catalog = [(name,title_key(name)) for name in names]
    exact = {name for name,key in catalog if key in lines}
    if exact:
        return exact, False
    return {name for name,key in catalog if any(near_title(t,key) for t in lines)}, True


def match_title(lines, names, *, material=False):
    lines = {title_key(line) for line in lines}
    matches, corrected = candidates(lines, names)
    if len(matches) != 1:
        return None, False
    name = matches.pop()
    if material and corrected:
        # One substituted character can change the entire two-character book family.
        if name.startswith('「') and name.endswith(('的教导','的指引','的哲学')):
            return None, False
        key = title_key(name)
        for t in lines:
            if t in material_keys() or (near_title(t,key) and any(
                    other != key and near_title(t,other) for other in material_keys())):
                return None, False
    return name, corrected


def title(lines, names):
    return match_title(lines, names)[0]


def numeric(token, field, review, low, high):
    digits = token.translate(DIGITS)
    value = int(digits)
    if not low <= value <= high:
        return None
    if token != digits:
        review.append(field)
    return value


def constellation(states):
    """Only a complete unlocked prefix followed by a locked suffix is admissible."""
    if len(states) != 6 or any(type(v) is not bool for v in states):
        return None
    count = sum(states)
    return count if list(states) == [True]*count + [False]*(6-count) else None


def detect_nodes(raw):
    # 1080p right panel at 1:2. Each node sits on a curved rail, so search x
    # separately and require circular contrast around most of the perimeter.
    width = 280
    if len(raw) != width*425*4:
        return [None]*6
    # Use luminance from the brightest channel across different elemental backgrounds.
    light = bytes(map(max, raw[0::4], raw[1::4], raw[2::4]))
    rays = [(math.cos(i*math.pi/8), math.sin(i*math.pi/8)) for i in range(16)]
    def circle(r):
        return [round(x*r)+width*round(y*r) for x,y in rays]
    rings = [(circle(r), circle(r+4)) for r in (16,18,20,22,24)]
    result = []
    for i in range(6):
        y0 = round(55 + i*56.25)
        best, center = 0, None
        for y in range(y0-18, y0+19, 2):
            for x in range(50,216,2):
                p = y*width+x
                for inner, outer in rings:
                    if light[p+inner[0]] < 90 or light[p+inner[8]] < 90:
                        continue
                    score = sum(light[p+a] >= 100 and light[p+a]-light[p+b] > 28
                                for a,b in zip(inner,outer))
                    if score > best:
                        best, center = score, p
        state = None
        if best >= 12:
            # A lock has a filled lower body, a narrower hollow shackle above
            # and dark shoulders. Never interpret a merely dim icon as locked.
            def avg(x1,x2,y1,y2):
                pixels = [light[center+x+width*y] for y in range(y1,y2) for x in range(x1,x2)]
                return sum(pixels)/len(pixels)
            body = avg(-5,6,0,6)
            shoulders = (avg(-11,-7,-8,6) + avg(8,12,-8,6))/2
            arch = avg(-4,5,-8,-5)
            hole = avg(-2,3,-5,-2)
            if body > 145 and body-shoulders > 55 and arch-hole > 22:
                state = False
            elif best >= 14 and shoulders > 95 and abs(body-shoulders) < 50 and avg(-10,11,-10,11)>120:
                state = True
        result.append(state)
    return result


def talent_levels(right, review):
    labels = ('普通攻击','元素战技','元素爆发')
    # Keep each explicit label attached to its own slot even when an OCR line
    # disappears. Some characters show only skill names after the first row.
    rows = [t.strip('。;!') for _,t in right]
    if not any(label in t for label in labels for t in rows):
        return None
    explicit = any(label in t for label in labels[1:] for t in rows)
    slots, current, index = [None]*3, None, 0
    first_y = None
    seen = set()
    for i,t in enumerate(rows):
        if re.search('固有天赋|生活天赋|被动天赋', t):
            break
        for k,label in enumerate(labels):
            if label in t:
                current = k
        if re.fullmatch(rf'(?:{LV}|等级[:.]?)',t) and i+1 < len(rows):
            t += rows[i+1]
        if re.fullmatch(rf'{TOKEN}{{1,2}}',t) and i+1 < len(rows) and rows[i+1]=='级':
            t += '级'
        boosted = bool(re.search(r'\+3[)）]?$',t) or i+1<len(rows) and rows[i+1] in ('+3','(+3)'))
        t = re.sub(r'\(?\+3\)?$', '',t)
        m = re.search(rf'(?:{LV}|等级[:.]?)({TOKEN}{{1,2}})$|(?<![0-9])({TOKEN}{{1,2}})级$',t)
        if not m:
            continue
        if first_y is None:
            first_y = right[i][0]
        # Custom skill names have no slot labels. In a full-height list, use the
        # row pitch as a guard against shifting a passive over a missed OCR row.
        if not explicit and right[i][0]-first_y >= 300 and index < 3:
            break
        k = current if explicit else index
        index += 1
        if k is None or k in seen or k>2:
            continue
        seen.add(k)
        field = 'talent'+str(k)
        value = numeric(m[1] or m[2], field, review, 1, 13 if boosted else 10)
        if boosted:
            # The total includes the constellation bonus. Require review of the deduction.
            value = value-3 if value and value>3 else None
            if field not in review:
                review.append(field)
        slots[k] = value
    if not explicit and index<3 and len(rows)<=3:
        return None
    for k in range(3):
        if k not in seen:
            review.append('talent'+str(k))
    return slots


def extract(rows):
    """Only associate tabs by a visible name, never by the previous frame."""
    rows = sorted(rows, key=lambda r:r['y'])
    left = [re.sub(r'^[水冰雷火风岩草]元素[丨|/·:]*', '', clean(r['text'])).split('/')[-1]
            for r in rows if r['side']=='left' and r['y'] < 140]
    right = [(r['y'], clean(r['text'])) for r in rows if r['side']=='right']
    top = [re.sub('(?:已|未)锁定$', '', t) for y,t in right if y < 330]
    text = '\n'.join(t.strip('。;!') for _,t in right)
    chars = good_import.KEYS['characters'].values()
    owners, corrected = candidates({title_key(t) for t in left}, chars)
    if len(owners) > 1:
        return None
    name = next(iter(owners), None)
    corrected = bool(name and corrected)
    review = ['name'] if corrected else []

    def observed(**fields):
        if review:
            fields['review'] = review
        return fields

    text = re.sub(r'(?:已|未)锁定', '', text)
    text = re.sub(r'(?<=/)\n|\n(?=/)|(?<=等阶)\n|(?<=等级)\n|(?<=Lv\.)\n', '', text)
    levels = re.findall(rf'^(?:{LV}|等级[.,:·。]*)({TOKEN}{{1,2}})/({TOKEN}{{2}})$', text, re.M)
    if levels:
        if len(levels) != 1:
            return None
        person, fixed = match_title(top, chars)
        weapon, fixed_weapon = match_title(top, good_import.KEYS['weapons'].values())
        if person and weapon:
            return None
        level = numeric(levels[0][0], 'weaponLevel' if weapon else 'level', review, 1, 90)
        cap = numeric(levels[0][1], 'weaponCap' if weapon else 'cap', review, 20, 90)
        if cap not in CAPS or level is None:
            return None
        try:
            good_import.check_stage(level, CAPS.index(cap))
        except ValueError:
            return None
        if weapon and name:
            if fixed_weapon:
                review.append('weapon')
            fields = dict(level=level, cap=cap)
            ranks = re.findall(rf'^精炼(?:等级|等阶)?:?({TOKEN})阶?$', text, re.M)
            if len(ranks) == 1 and (rank := numeric(ranks[0], 'refinement', review, 1, 5)):
                fields['refinement'] = rank
            locks = {m for _,t in right for m in re.findall('([已未])锁定',t)}
            if len(locks)==1:
                fields['lock'] = locks.pop()=='已'
            return observed(kind='weapon', name=name, weapon=weapon, **fields)
        if person and (not name or name == person):
            if corrected and not fixed:
                review.remove('name')
            if fixed and not corrected:
                review.append('name')
            return observed(kind='level', name=person, level=level, cap=cap)
        return None
    if name:
        talents = talent_levels(right, review)
        if talents is not None:
            return observed(kind='talent', name=name, talents=talents)
        nodes = next((r['states'] for r in rows if r['side']=='nodes'), None)
        if nodes is not None:
            value = constellation(nodes)
            if value is None:
                review.append('constellation')
            return observed(kind='constellation', name=name, constellation=value)
    material, fixed = match_title(top, good.display_keys(), material=True)
    if material and not name:
        if fixed:
            review.append('name')
        counts = re.findall(r'^(?:(?:持有|拥有)(?:数量)?|数量)[:×x]*(.*)$', text, re.M)
        count = None
        if len(counts) == 1 and re.fullmatch(rf'{TOKEN}{{1,9}}|{TOKEN}{{1,3}}(?:,{TOKEN}{{3}}){{1,2}}', counts[0]):
            count = numeric(counts[0].replace(',', ''), 'quantity', review, 0, 999999999)
        return observed(kind='material', name=material, quantity=count)
    return None


def capture(cache=None):
    try:
        frame = service.read_frame(scan=True)
    except service.Failure as exc:
        if exc.code in ('PIPE_PROTOCOL','PIPE_REJECTED'):
            raise ValueError('当前 BetterGI-MCP 未提供可用的只读截图，请检查截图器和版本。') from None
        raise
    image = frame['image']
    digest = hashlib.sha256(image.encode('ascii')).digest()
    if cache is not None and cache.get('digest') == digest:
        return dict(observation=cache['observation'], duplicate=True)
    observation = extract(recognize(image))
    if cache is not None:
        # Store only the digest and catalog-backed fields. Never cache OCR text or pixels.
        cache.update(digest=digest, observation=observation)
    return dict(observation=observation)


TABS = ('level','weapon','constellation','talent')
AUTO_LIMIT = 150


class MenuMissing(ValueError):
    pass


def auto_frame(hwnd, *, force=False):
    rows = recognize(service.read_frame(scan=True, expected=hwnd)['image'])
    menu = {clean(r['text']).strip('·•|/<>›') for r in rows
            if r['side']=='left' and 120 <= r['y'] < 520}
    if not force and len(menu.intersection({'属性','武器','圣遗物','命之座','天赋'})) < 2:
        raise MenuMissing('未确认角色页，请在游戏中按 C 打开角色属性。')
    item = extract(rows)
    if item and item['kind']=='material':
        raise ValueError('请先按 C 打开角色页。')
    return item


class AutoScan:
    """One foreground session. Cancellation and status never wait for OCR or IPC."""
    guide = '按 C 打开角色页'

    def __init__(self, *, force=False):
        self.force = force
        self.stop = threading.Event()
        self.lock = threading.Lock()
        self.items = []
        self.tab, self.name, self.message = 'level', '', ''
        self.can_relaunch_admin = False
        self.deadline = time.monotonic()+12
        self.hwnd = None

    def focus_progress(self, seconds):
        with self.lock:
            if not self.stop.is_set():
                self.message = f'请切到原神窗口，检测到后自动开始（剩余 {seconds} 秒）' if seconds else ''

    def finish(self, message, *, can_relaunch_admin=False):
        with self.lock:
            if not self.stop.is_set():
                self.message = message
                if self.items:
                    self.message += ' 已保留本次读取的条目，可继续手动翻页或核对后导入。'
                self.can_relaunch_admin = can_relaunch_admin
                self.stop.set()

    def remember(self, item):
        # Cancellation and the final offset read must see the same immutable prefix.
        with self.lock:
            if not self.stop.is_set():
                self.name = item['name']
                self.items.append(item)

    def status(self, offset=0):
        with self.lock:
            self.deadline = time.monotonic()+12
            return dict(done=self.stop.is_set(), message=self.message, name=self.name,
                        canRelaunchAdmin=self.can_relaunch_admin,
                        tab=self.tab, observations=deepcopy(self.items[offset:]))

    def guard(self):
        while not self.stop.wait(.03):
            with service.SCAN_KEY_LOCK:
                if service.scan_key():
                    self.finish('已按 Esc 或 F12 停止。')
                    return
            if self.hwnd and not service.scan_foreground(self.hwnd):
                self.finish('已切出游戏，自动扫描停止。可改用手动翻页。')
            elif time.monotonic()>self.deadline:
                self.finish('进度窗口已断开，自动扫描停止。')

    def move(self, tab):
        if self.stop.is_set():
            return False
        self.tab = tab
        service.scan_click(self.hwnd, tab, self.stop)
        return not self.stop.wait(.65)

    def preflight(self, read):
        hint = '未确认到角色/背包菜单，请确认已停留在对应页面'
        for attempt in range(3):
            if self.stop.is_set():
                raise ValueError('已停止扫描。')
            try:
                result = read()
            except MenuMissing as exc:
                if attempt == 2:
                    raise ValueError(f'{hint}。{exc} 确认后可勾选强制翻页。') from None
                with self.lock:
                    if not self.stop.is_set():
                        self.message = f'{hint}（重试 {attempt+1}/2）'
                self.stop.wait(.45)
            else:
                self.focus_progress(0)
                return result

    def frame(self):
        return auto_frame(self.hwnd, force=True) if self.force else auto_frame(self.hwnd)

    def collect(self):
        seen = set()
        item = self.preflight(self.frame)
        if item and item['kind'] in TABS[1:] and 'name' not in item.get('review', []):
            # A scan can resume on the weapon/talent page. Keep this frame even
            # if navigating back to attributes is subsequently interrupted.
            self.remember(item)
        for _ in range(AUTO_LIMIT):
            if self.stop.is_set():
                return
            if not item or item['kind']!='level':
                if not self.move('level'):
                    return
                item = self.frame()
            if self.stop.is_set():
                return
            if not item or item['kind']!='level' or 'name' in item.get('review',[]):
                raise ValueError('无法确认角色属性或名称，请检查简体中文角色页。')
            if item['name'] in seen:
                self.finish('角色已重复，已停止扫描。请核对是否已扫完，若未翻页请检查权限。')
                return
            self.remember(item)
            seen.add(item['name'])
            empty = 0
            for tab in TABS[1:]:
                if not self.move(tab):
                    return
                item = self.frame()
                if self.stop.is_set():
                    return
                if item and (item['name']!=self.name or item['kind']!=tab):
                    raise ValueError('角色或页签未按预期切换，请检查游戏窗口和输入权限。')
                if item:
                    self.remember(item)
                if (not item or (tab=='constellation' and item.get('constellation') is None)
                        or (tab=='talent' and not any(item.get('talents', [])))):
                    empty += 1
                    if empty >= 2:
                        self.finish('连续两个角色页签未识别到有效数据，已停止扫描，请手动核对。')
                        return
                else:
                    empty = 0
            if len(seen)>=AUTO_LIMIT:
                self.finish('已达到扫描人数上限。')
                return
            if not self.move('next') or not self.move('level'):
                return
            item = self.frame()
            if not item or item['kind']!='level':
                raise ValueError('未识别到下一名角色的属性。')

    def run(self, scan_lock):
        watcher = threading.Thread(target=self.guard, daemon=True)
        try:
            watcher.start()
            hwnd = service.windows().get('hwnd')
            if not hwnd:
                raise ValueError('未连接游戏，请启动截图器并'+self.guide+'。')
            service.frame_source(hwnd)
            if self.stop.is_set():
                return
            service.scan_focus(hwnd, self.stop, self.focus_progress)
            self.focus_progress(0)
            self.hwnd = hwnd
            if not self.stop.is_set():
                worker = OCRWorker(self.stop)
                try:
                    with worker.bind():
                        self.collect()
                finally:
                    worker.close()
        except service.ScanPermissionError as exc:
            offer = not service.is_admin()
            hint = ' 可尝试以管理员重启，或改用手动翻页。' if offer else ' 可改用手动翻页。'
            self.finish(str(exc) + hint, can_relaunch_admin=offer)
        except (ValueError, OSError, subprocess.SubprocessError) as exc:
            self.finish((str(exc) if isinstance(exc,ValueError) else '无法访问游戏窗口或截图器。') + ' 可改用手动翻页。')
        finally:
            self.finish('自动扫描已停止，请核对结果或改用手动翻页。')
            scan_lock.release()



# Reuse a single local WinRT engine for an entire bag scan. Grid-only requests
# return a thumbnail without invoking OCR. The pipe never carries user scripts.
_OCR = _OCR_INIT + _CHARACTER + r"""
function Draw-Crop($x,$y,$w,$h,$dx,$dy,$zoom) {
  $g.DrawImage($src,[Drawing.RectangleF]::new($dx,$dy,($w*$zoom),($h*$zoom)),
    [Drawing.RectangleF]::new(($x*$scale),($y*$scale),($w*$scale),($h*$scale)),[Drawing.GraphicsUnit]::Pixel)
}
while ($null -ne ($line = [Console]::In.ReadLine())) {
  $mode,$x,$y,$data = $line.Split('|')
  $buffer = [IO.MemoryStream]::new([Convert]::FromBase64String($data))
  $src = [Drawing.Image]::FromStream($buffer)
  if ($src.Width*9 -ne $src.Height*16) { exit 4 }
  $scale = $src.Height / 1080.0
  if ($mode -eq 'frame') {
    Read-Character
  } elseif ($mode -eq 'grid') {
    $thumb = [Drawing.Bitmap]::new(480,270,[Drawing.Imaging.PixelFormat]::Format32bppArgb)
    $g = [Drawing.Graphics]::FromImage($thumb)
    $g.DrawImage($src,0,0,480,270)
    $g.Dispose()
    $bits = $thumb.LockBits([Drawing.Rectangle]::new(0,0,480,270),[Drawing.Imaging.ImageLockMode]::ReadOnly,$thumb.PixelFormat)
    $raw = [byte[]]::new(480*270*4)
    [Runtime.InteropServices.Marshal]::Copy($bits.Scan0,$raw,0,$raw.Length)
    $thumb.UnlockBits($bits)
    $thumb.Dispose()
    [Console]::WriteLine([Convert]::ToBase64String($raw))
  } else {
    $bitmap = [Drawing.Bitmap]::new(1260,1080)
    $g = [Drawing.Graphics]::FromImage($bitmap)
    $g.Clear([Drawing.Color]::Black)
    $g.InterpolationMode = [Drawing.Drawing2D.InterpolationMode]::HighQualityBicubic
    # Exclude the bag icon (often read as a Chinese character). A separate
    # capacity heading disambiguates the bare tab name from other item menus.
    Draw-Crop 117 12 300 70 0 8 1.5
    Draw-Crop 1510 12 305 70 600 8 1.5
    if ($mode -eq 'header') {
      # Mora follows the primogem balance and the coin icon.
      # The preceding currency may have a variable digit count. Locate the
      # gold coin on the balance line, never OCR the primogem count.
      $coin = 0
      for ($u=300; $u -le 460; $u+=2) {
        $c = $src.GetPixel([int]($u*$scale),[int](1020*$scale))
        if ($c.R -gt 183 -and $c.G -gt 125 -and ($c.R-$c.B) -gt 80) { $coin=$u; break }
      }
      if ($coin) { Draw-Crop ($coin+34) 993 200 54 0 200 2.5 }
    } else {
      Draw-Crop 1300 115 510 845 600 140 1
      Draw-Crop ([int]$x-58) ([int]$y+40) 116 46 0 420 3
    }
    $g.Dispose()
    $result = Read-Text $bitmap
    $bitmap.Dispose()
    $rows = foreach ($row in $result.Lines) {
      foreach ($right in @($true,$false)) {
        $words = @($row.Words | Where-Object { ($_.BoundingRect.X -ge 580) -eq $right })
        if (!$words.Count) { continue }
        $pos = [int]$words[0].BoundingRect.Y
        $side = if ($right -and $pos -lt 120) {'capacity'} elseif ($right) {'right'} elseif ($pos -lt 150) {'left'} elseif ($pos -lt 400) {'mora'} else {'card'}
        @{side=$side; y=$pos; text=($words.Text -join '')}
      }
    }
    [Console]::WriteLine((ConvertTo-Json -Depth 4 -Compress -InputObject @($rows)))
  }
  $src.Dispose()
  $buffer.Dispose()
}
"""


class BagReader:
    def __init__(self, hwnd, stop):
        self.hwnd, self.stop = hwnd, stop

    def __enter__(self):
        self.worker = getattr(_session, 'worker', None) or OCRWorker(self.stop)
        return self

    def __exit__(self, *args):
        self.worker.close()

    def read(self, mode, point=(0,0)):
        if self.stop.is_set():
            raise ValueError('已停止扫描。')
        image = service.read_frame(scan=True, expected=self.hwnd)['image']
        if self.stop.is_set() or not service.scan_foreground(self.hwnd):
            raise ValueError('已取消或切出游戏窗口。')
        return self.worker.request(image, mode, point)


def bag_quantity(text):
    token = re.sub(r'^(?:摩拉|持有数量|拥有数量|数量)[:×x]?', '', clean(text))
    if not re.fullmatch(rf'{TOKEN}{{1,9}}|{TOKEN}{{1,3}}(?:,{TOKEN}{{3}}){{1,2}}', token):
        return None
    review = []
    count = numeric(token.replace(',', ''), 'quantity', review, 0, 999999999)
    return count, review


def bag_count(rows, side):
    counts = [q for row in rows if row['side']==side and (q:=bag_quantity(row['text']))]
    return counts[0] if len(counts)==1 else (None, [])


def bag_detail(rows):
    item = extract([r for r in rows if r['side']=='right'])
    if not item or item['kind']!='material' or item['name']=='摩拉':
        return None
    # Some layouts only show the count below the selected card.
    count, review = bag_count(rows, 'card')
    if item['quantity'] is None:
        item['quantity'] = count
        if count is None:
            review = ['quantity']
    elif count is not None and count != item['quantity']:
        item['quantity'], review = None, ['quantity']
    if review:
        item['review'] = sorted(set(item.get('review', []) + review))
    return item


BAG_TABS = {'development':'养成道具', 'materials':'材料'}
BAG_COLUMNS = 8


def bag_header(rows, tab=None):
    header = ''.join(clean(r['text']) for r in sorted(rows, key=lambda r:r['y'])
                     if r['side']=='left' and 0 <= r['y'] < 150)
    if header in BAG_TABS.values() and any(
            r['side']=='capacity' and '背包容量' in clean(r['text']) for r in rows):
        header = '背包/'+header
    if not any(re.fullmatch(r'背包[/|·:丨-]*' + label, header) for label in BAG_TABS.values()):
        raise MenuMissing('未确认背包，请按 B 打开背包并选择「养成道具」或「材料」。')
    if tab and BAG_TABS[tab] not in header:
        raise ValueError('未确认「'+BAG_TABS[tab]+'」标签，请检查游戏界面和输入权限。')
    return header


def bag_grid(raw):
    """Locate the ivory count strips at 1/4 scale, including after partial-row scrolls.

    Each strip anchors its own icon and count crop. Empty slots have no strip.
    Hash the inset icon only, excluding the hover border, count and cursor.
    """
    if len(raw)!=480*270*4:
        raise ValueError('背包网格截图不完整。')
    # At 1080p the first centre is x=180 and the column pitch is 146.4.
    # Count digits split the strip. Look for both ivory margins, not two
    # uninterrupted full-width scanlines (which fail on real multi-digit stacks).
    bright = bytearray(480*270)
    for y in range(45, 241):
        for i in range(y*480+20, y*480+320):
            b,g,r = raw[4*i:4*i+3]
            bright[i] = r>=196 and -6<=r-b<=48 and abs(r-g)<=20
    points = []
    def locate(x):
        anchors = []
        start = None
        for y in range(49, 241):
            i = y*480+x
            margins = (sum(bright[i-13:i-8])>=4 and sum(bright[i+9:i+14])>=4)
            if margins:
                if start is None:
                    start = y
                continue
            if start is None:
                continue
            height, start = y-start, None
            if not 4<=height<=12 or y<59:
                continue
            # Printed count, plus a contrast change above the strip. Avoid
            # clicking a blank region of bright scenery behind the inventory.
            ink = sum(raw[4*(v*480+x+u)+1]<177 for v in range(y-height+1,y-1) for u in range(-7,8))
            above = (y-height-3)*480+x
            # Require a bridge across the centre too: the gap between two
            # adjacent cards otherwise looks like digits between two margins.
            bridge = max(sum(bright[v*480+x-7:v*480+x+8]) for v in range(y-height,y))
            if ink>=2 and bridge>=11 and sum(bright[above-12:above+13])<18:
                anchors.append((x,y-1))
        return anchors
    points = [p for col in range(BAG_COLUMNS) for p in locate(round(45 + col*36.6))]
    legacy = sum(len(locate(round(67 + col*36.6))) for col in range(7))
    if legacy>=3 and legacy>len(points):
        raise ValueError('当前背包不是支持的八列布局，请改用手动翻页。')
    if not points:
        # Uniform strips can survive low-resolution capture even if the
        # digits disappear. Accept only a bounded run with both edges visible.
        runs = {}
        for y in range(51, 240):
            x = 20
            while x<320:
                if not bright[y*480+x]:
                    x += 1
                    continue
                start = x
                while x<320 and bright[y*480+x]:
                    x += 1
                if 27<=x-start<=34:
                    mid = (start+x-1)//2
                    runs[mid] = (y, runs[mid][1]+1 if mid in runs and runs[mid][0]==y-1 else 1)
                    if runs[mid][1]>=5 and y>=58 and 23<=mid<=310:
                        if points and (mid,y-1) in points:
                            points.remove((mid,y-1))
                        points.append((mid,y))
    points = [(x,y) for x,y in points if 155<=4*y-76<=932]
    cells = []
    while points:
        top = min(y for _,y in points)
        row = sorted((x,y) for x,y in points if y<=top+6)
        points = [(x,y) for x,y in points if y>top+6]
        if len(row)>BAG_COLUMNS or len(set(x for x,y in row)) != len(row):
            raise ValueError('无法确认背包的八列布局。')
        y = sorted(v for _,v in row)[len(row)//2]
        for x,_ in row:
            # Difference hash, robust to slight brightness changes and JPEG noise.
            digest = 0
            for v in range(y-30,y-8,2):
                i = (480*v+x-11)*4
                for u in range(i,i+80,8):
                    digest = (digest<<1) | (raw[u+1] > raw[u+9]+5)
            cells.append(((4*x,4*y-76), digest))
    return cells


def bag_scrollbar(raw):
    # A positive thumb detection can disprove an endpoint. An invisible or
    # ambiguous scrollbar cannot prove one. Coordinates are on the 480x270 grid.
    spans = []
    start = None
    for y in range(30,238):
        i = (480*y+322)*4
        b,g,r = raw[i:i+3]
        if r>=170 and abs(r-g)<20 and abs(r-b)<32 and g-raw[i+5]>=24:
            if start is None:
                start = y
        elif start is not None:
            if y-start>=9:
                spans.append((start,y-1))
            start = None
    if start is not None and 237-start>=9:
        spans.append((start,237))
    return spans[0] if len(spans)==1 else None


def same_grid(before, after):
    return len(before)==len(after) and all(
        abs(p[0]-q[0])<=8 and abs(p[1]-q[1])<=8 and (a^b).bit_count()<=12
        for (p,a),(q,b) in zip(before,after))


def grid_overlap(before, after):
    # Estimate vertical travel by voting across icons. A one-pixel resample
    # can flip many bits in one icon. A single wrong match cannot align a page.
    votes = []
    for (x,y),a in before:
        for (u,v),b in after:
            if abs(x-u)<=8 and y-v>8 and (a^b).bit_count()<=24:
                votes.append(y-v)
    if not votes:
        return set()
    delta = max(set(votes), key=lambda d:(sum(abs(d-t)<=12 for t in votes),-d))
    if sum(abs(delta-t)<=12 for t in votes)<min(4, max(1,min(len(before),len(after))//2)):
        return set()
    # Match by column and observed displacement. An unseen cell in a sparse
    # preceding row still needs its own click, even if its neighbours overlap.
    return {point for point,_ in after if any(
        abs(x-point[0])<=8 and abs(y-point[1]-delta)<=12 for (x,y),_ in before)}


def bag_targets(gaps):
    targets = {'development':set(), 'materials':set(), 'mora':set()}
    titles = {good.mapping()[key]:title for title,key in good.display_keys().items()}
    for row in gaps:
        if row['gap']>0 and row['name'] in titles:
            tab = {'local-specialty':'materials', 'mora':'mora'}.get(row['category'],'development')
            targets[tab].add(titles[row['name']])
    return targets


class BagScan(AutoScan):
    guide = '按 B 打开背包'

    def __init__(self, targets=None, *, force=False):
        super().__init__(force=force)
        self.tab = 'mora'
        # A cancelled job must not consume the caller's target list for a retry.
        self.targets = None if targets is None else {tab:set(names) for tab,names in targets.items()}
        self.page = 0
        self.found = {}
        self.unread = 0
        self.checked = 0
        self.empty_tabs = []
        self.thumb = None
        self.tabs = [tab for tab in BAG_TABS if targets is None or targets[tab]]

    def status(self, offset=0):
        return dict(super().status(offset), page=self.page, checked=self.checked,
                    missingOnly=self.targets is not None,
                    tabs=self.tabs)

    def remember(self, item):
        name = item['name']
        def quality(row):
            if row['quantity'] is None:
                return 0
            return 1 if row.get('review') else 2

        with self.lock:
            if self.stop.is_set() or (self.targets is not None and name not in self.targets[self.tab]):
                return
            old = self.found.get(name)
            if old and quality(old) >= quality(item):
                return
            self.name = name
            self.found[name] = item
            self.items.append(item)
            if self.targets is not None and quality(item) == 2:
                self.targets[self.tab].discard(name)

    def grid(self, reader):
        raw = reader.read('grid')
        cells = bag_grid(raw)
        self.thumb = bag_scrollbar(raw)
        return cells

    def scroll(self, reader, direction):
        if self.stop.is_set():
            return []
        service.scan_scroll(self.hwnd, direction, self.stop)
        if self.stop.wait(.55):
            return []
        cells = self.grid(reader)
        if not cells:
            raise ValueError('滚动后未能定位背包网格。')
        return cells

    def advance(self, reader, cells, direction):
        # One ignored wheel event or an old capture is not an endpoint.
        for _ in range(2):
            after = self.scroll(reader, direction)
            if self.stop.is_set() or not same_grid(cells, after):
                return after
        if self.thumb and (self.thumb[0]>35 if direction=='top' else self.thumb[1]<230):
            raise ValueError('滚动条尚未到达边界，滚轮可能未响应，已停止扫描。')
        return cells

    def scan_tab(self, reader):
        cells = self.grid(reader)
        if not cells:
            return
        # The game remembers scroll position. Rewind before visiting the first row.
        for _ in range(120):
            top = self.advance(reader, cells, 'top')
            if self.stop.is_set():
                return
            if same_grid(cells, top):
                break
            cells = top
        else:
            raise ValueError('未能确认背包顶部，已停止滚动。')
        previous, last = [], None
        for page in range(1, 301):
            self.page = page
            if self.stop.is_set():
                return
            self.header(reader.read('header'), self.tab)
            seen = grid_overlap(previous, cells)
            if previous and not seen and len(previous)>=16 and len(cells)>=16:
                raise ValueError('翻页后未确认重叠行，可能漏扫，请手动核对。')
            for point,_ in cells:
                if point in seen:
                    continue
                if self.stop.is_set():
                    return
                service.scan_click(self.hwnd, point, self.stop)
                if self.stop.wait(.22):
                    return
                for attempt in range(2):
                    rows = reader.read('detail', point)
                    self.header(rows, self.tab)
                    item = bag_detail(rows)
                    if not item or item['name']!=last or attempt:
                        break
                    # Give a delayed detail panel one more frame, without
                    # injecting a second click or accepting a stale count.
                    if self.stop.wait(.35):
                        return
                self.checked += 1
                if item and item['name']==last:
                    # A click may have been ignored even after SendInput succeeded.
                    # Never pair a stale title with the next card's count.
                    raise ValueError('背包详情未切换，请检查游戏窗口和输入权限。')
                last = item and item['name']
                if item:
                    self.remember(item)
                    if self.targets is not None and not self.targets[self.tab]:
                        return
                else:
                    self.unread += 1
            if self.stop.is_set():
                return
            previous, cells = cells, self.advance(reader, cells, 'down')
            if self.stop.is_set() or same_grid(previous, cells):
                return
        raise ValueError('已达到背包翻页上限，请核对结果。')

    def header(self, rows, tab=None):
        try:
            return bag_header(rows, tab)
        except MenuMissing:
            # Force may tolerate an unreadable heading, never a known wrong
            # heading or an item selection screen without inventory capacity.
            if not self.force or any(r['side']=='left' and clean(r['text']) for r in rows):
                raise
            return ''

    def collect(self):
        with BagReader(self.hwnd, self.stop) as reader:
            def first():
                rows = reader.read('header')
                return rows, self.header(rows)
            rows, header = self.preflight(first)
            if self.targets is None or self.targets['mora']:
                count, review = bag_count(rows, 'mora')
                self.remember(dict(kind='material',name='摩拉',quantity=count,
                                   review=review if count is not None else ['quantity']))
            for tab,label in BAG_TABS.items():
                if self.stop.is_set():
                    return
                if self.targets is not None and not self.targets[tab]:
                    continue
                self.tab, self.page, self.name = tab, 0, ''
                if label not in header:
                    if not self.move(tab):
                        return
                    header = self.header(reader.read('header'),tab)
                matched = self.checked - self.unread
                self.scan_tab(reader)
                if self.stop.is_set():
                    return
                if self.checked - self.unread == matched:
                    self.empty_tabs.append(label)
                    if len(self.empty_tabs) >= 2:
                        self.finish('连续两个背包页签未识别到物品，已停止扫描，请手动核对库存。')
                        return
        if self.targets is not None:
            missing = sum(map(len,self.targets.values()))
            message = f'仍有 {missing} 项缺口未确认，保留原库存。' if missing else '目标材料已全部读到，提前结束。'
        else:
            message = ('连续滚动后网格未变化，可能已到末页或滚轮未响应，请核对库存。'
                       if not self.empty_tabs else '已结束本次背包扫描。')
        if self.empty_tabs:
            message += '「'+'、'.join(self.empty_tabs)+'」未识别到物品或未定位到网格，请手动核对。'
        if self.unread:
            message += f' 跳过 {self.unread} 格未匹配的物品。'
        self.finish(message)


def _merge_reviewed(rows):
    """Join complementary review rows without treating a blank as a correction.

    Keep one reviewed value per field. Conflicting fragments need human review.
    Never combine fields from different weapons or infer missing values from defaults.
    """
    merged = {}
    weapon_fields = {'weaponLevel','weaponCap','refinement','lock'}
    char_fields = {'name','level','cap','talents','constellation','weapon'} | weapon_fields
    for row in rows:
        if type(row) is not dict or type(row.get('name')) is not str:
            raise ValueError('扫描条目无效，请重新核对。')
        material = 'quantity' in row
        if not row.keys() <= ({'name','quantity'} if material else char_fields):
            raise ValueError('扫描条目含未核对的字段，请重新核对。')
        if row.keys() & weapon_fields and type(row.get('weapon')) is not str:
            raise ValueError('武器信息缺少名称，请核对后再导入。')
        key = (material, row['name'])
        if key not in merged:
            merged[key] = row.copy()
            continue
        old = merged[key]
        if material:
            if None in (row['quantity'], old['quantity']):
                if old['quantity'] is None:
                    old['quantity'] = row['quantity']
                continue
            raise ValueError('材料数量重复，请核对后只保留一项。')
        if old.get('weapon') != row.get('weapon') and old.get('weapon') and row.get('weapon'):
            raise ValueError('同一角色有不同武器，请核对后只保留一件。')
        if row == old:
            raise ValueError('角色条目重复，请核对后只保留一项。')
        for field, value in row.items():
            if value is None:
                continue
            prior = old.get(field)
            if prior is None:
                old[field] = value
            elif field == 'talents' and type(prior) is list and type(value) is list and len(prior)==len(value)==3:
                combined = []
                for a,b in zip(prior,value):
                    if a is not None and b is not None and (type(a) is not type(b) or a != b):
                        raise ValueError('同一角色的天赋结果有冲突，请手动核对。')
                    combined.append(a if a is not None else b)
                old[field] = combined
            elif type(prior) is not type(value) or prior != value:
                raise ValueError('同一角色的扫描结果有冲突，请手动核对。')
    return list(merged.values())


def generate(rows, workspace):
    """Build a partial GOOD v1 snapshot only from reviewed values."""
    def check(ok):
        if not ok:
            raise ValueError('请核对扫描结果，补齐等级、等级上限、命座和基础天赋，或移除不完整的条目。')

    def ascension(level, cap):
        check(type(cap) is int and cap in CAPS and type(level) is int)
        return good_import.check_stage(level, CAPS.index(cap))

    check(type(rows) is list and 0 < len(rows) <= 600)
    rows = _merge_reviewed(rows)
    keys = {group:{v:k for k,v in table.items()} for group,table in good_import.KEYS.items()}
    chars, weapons, materials = [], [], {}
    for row in rows:
        name = row['name']
        if 'quantity' in row:
            key = good.display_keys().get(name)
            check(key and key not in materials and good.mapping()[key] in workspace.materials)
            materials[key] = good_import.number(row['quantity'],0,999999999)
            continue
        key = keys['characters'].get(name)
        talents = row.get('talents')
        check(key and name in workspace.chars and type(talents) is list and len(talents)==3)
        stage = ascension(row.get('level'),row.get('cap'))
        chars.append(dict(key=key, level=row['level'], ascension=stage,
                          constellation=good_import.number(row.get('constellation'),0,6),
                          talent=dict(zip(('auto','skill','burst'),talents))))
        if 'weapon' in row:
            check(type(row['weapon']) is str and row['weapon'] in workspace.weapons and
                  row['weapon'] in keys['weapons'] and type(row.get('lock')) is bool)
            stage = ascension(row.get('weaponLevel'),row.get('weaponCap'))
            weapons.append(dict(key=keys['weapons'][row['weapon']], location=key,
                                level=row['weaponLevel'], ascension=stage, lock=row['lock'],
                                refinement=good_import.number(row.get('refinement'),1,5)))
    data = dict(format='GOOD', version=1, source='BGI Compass', characters=chars,
                weapons=weapons, materials=materials)
    parsed = good_import.parse(json.dumps(data, ensure_ascii=False, indent=2).encode(), workspace)
    expected = [r for r in rows if 'quantity' not in r] + [r for r in rows if 'quantity' in r]
    check(not parsed['skipped'] and parsed['reviewRows'] == expected)
    return data, parsed
