"""Local frame recognition and opt-in, foreground-only character navigation."""
import base64
import hashlib
from functools import lru_cache
import json
import os
import math
import threading
import time
from pathlib import Path
import re
import subprocess
import unicodedata

import good
import good_import
from good_import import CAPS
import service


# Fixed script only. Image bytes travel over stdin, never via arguments or files.
_OCR = r"""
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
$bytes = [Convert]::FromBase64String([Console]::In.ReadToEnd())
$src = [Drawing.Image]::FromStream([IO.MemoryStream]::new($bytes))
if ($src.Width*9 -ne $src.Height*16) { exit 4 }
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
$src.Dispose()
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
$png = [IO.MemoryStream]::new()
$bitmap.Save($png,[Drawing.Imaging.ImageFormat]::Png)
$bitmap.Dispose()
$stream = [Windows.Storage.Streams.InMemoryRandomAccessStream,Windows.Storage.Streams,ContentType=WindowsRuntime]::new()
$writer = [Windows.Storage.Streams.DataWriter,Windows.Storage.Streams,ContentType=WindowsRuntime]::new($stream)
$writer.WriteBytes($png.ToArray())
$null = Wait-WinRT $writer.StoreAsync() ([uint32])
$null = $writer.DetachStream()
$stream.Seek(0)
$decoderType = [Windows.Graphics.Imaging.BitmapDecoder,Windows.Graphics.Imaging,ContentType=WindowsRuntime]
$decoder = Wait-WinRT ($decoderType::CreateAsync($stream)) $decoderType
$soft = Wait-WinRT $decoder.GetSoftwareBitmapAsync() ([Windows.Graphics.Imaging.SoftwareBitmap,Windows.Graphics.Imaging,ContentType=WindowsRuntime])
$result = Wait-WinRT $engine.RecognizeAsync($soft) ([Windows.Media.Ocr.OcrResult,Windows.Foundation,ContentType=WindowsRuntime])
$rows = foreach ($line in $result.Lines) {
  foreach ($side in @('left','right')) {
    $words = @($line.Words | Where-Object { ($_.BoundingRect.X -lt 580) -eq ($side -eq 'left') })
    if ($words.Count) {
      @{side=$side; y=[int]$words[0].BoundingRect.Y; text=($words.Text -join '')}
    }
  }
}
ConvertTo-Json -Depth 4 -Compress -InputObject @{rows=@($rows);strip=[Convert]::ToBase64String($raw)}
"""


def recognize(image):
    exe = Path(os.environ['SystemRoot'])/'System32/WindowsPowerShell/v1.0/powershell.exe'
    encoded = base64.b64encode(_OCR.encode('utf-16-le')).decode('ascii')
    try:
        result = subprocess.run([exe, '-NoLogo', '-NoProfile', '-NonInteractive', '-EncodedCommand', encoded],
                                input=image.encode('ascii'), capture_output=True, timeout=14,
                                creationflags=subprocess.CREATE_NO_WINDOW)
        if result.returncode == 3:
            raise ValueError('未安装 Windows 简体中文 OCR，请在语言选项中添加中文光学字符识别。')
        if result.returncode == 4:
            raise ValueError('截图不是 16∶9，请检查游戏窗口。')
        if not result.returncode:
            data = json.loads(result.stdout)
            rows = data['rows']
            if any('命之座' in clean(r['text']) for r in rows if r['side']=='left') and not any(
                    re.search(r'等级|普通攻击|精炼|[Ll][Vv]|生命值|圣遗物|[0-9]级', r['text'])
                    for r in rows if r['side']=='right'):
                nodes = detect_nodes(base64.b64decode(data['strip']))
                if sum(v is not None for v in nodes) >= 4:
                    rows.append(dict(side='nodes', y=0, text='', states=nodes))
            return rows
    except subprocess.TimeoutExpired:
        raise ValueError('Windows 文字识别超时，请重试。') from None
    except (OSError, UnicodeError, json.JSONDecodeError):
        pass
    raise ValueError('无法启动 Windows 文字识别，请检查系统 OCR 和 PowerShell 是否可用。')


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


def auto_frame(hwnd):
    rows = recognize(service.read_frame(scan=True, expected=hwnd)['image'])
    menu = ''.join(clean(r['text']) for r in rows if r['side']=='left' and r['y']>=120)
    item = extract(rows)
    if not item and sum(label in menu for label in ('属性','武器','圣遗物','命之座','天赋')) < 2:
        raise ValueError('未确认角色页，请在游戏中按 C 打开角色属性。')
    if item and item['kind']=='material':
        raise ValueError('请先按 C 打开角色页。')
    return item


class AutoScan:
    """One foreground session. Cancellation and status never wait for OCR or IPC."""
    def __init__(self):
        self.stop = threading.Event()
        self.lock = threading.Lock()
        self.items = []
        self.tab, self.name, self.message = 'level', '', ''
        self.deadline = time.monotonic()+12
        self.hwnd = None

    def finish(self, message):
        with self.lock:
            if not self.stop.is_set():
                self.message = message
                self.stop.set()

    def status(self, offset=0):
        with self.lock:
            self.deadline = time.monotonic()+12
            return dict(done=self.stop.is_set(), message=self.message, name=self.name,
                        tab=self.tab, observations=self.items[offset:])

    def guard(self):
        while not self.stop.wait(.03):
            if service.scan_key():
                self.finish('已按 Esc 或 F12 停止。')
            elif self.hwnd and not service.scan_foreground(self.hwnd):
                self.finish('已切出游戏，自动扫描停止。可改用手动翻页。')
            elif time.monotonic()>self.deadline:
                self.finish('进度窗口已断开，自动扫描停止。')

    def move(self, tab):
        if self.stop.is_set():
            return False
        self.tab = tab
        service.scan_click(self.hwnd, tab, self.stop)
        return not self.stop.wait(.65)

    def collect(self):
        seen = set()
        # Require a recognizable game page before the first click.
        item = auto_frame(self.hwnd)
        for _ in range(AUTO_LIMIT):
            if self.stop.is_set():
                return
            if not item or item['kind']!='level':
                if not self.move('level'):
                    return
                item = auto_frame(self.hwnd)
            if self.stop.is_set():
                return
            if not item or item['kind']!='level' or 'name' in item.get('review',[]):
                raise ValueError('无法确认角色属性或名称，请检查简体中文角色页。')
            if item['name'] in seen:
                self.finish('角色已重复，已停止扫描。请核对是否已扫完，若未翻页请检查权限。')
                return
            self.name = item['name']
            seen.add(self.name)
            self.items.append(item)
            for tab in TABS[1:]:
                if not self.move(tab):
                    return
                item = auto_frame(self.hwnd)
                if self.stop.is_set():
                    return
                if item and (item['name']!=self.name or item['kind']!=tab):
                    raise ValueError('角色或页签未按预期切换，请检查游戏窗口和输入权限。')
                if item:
                    self.items.append(item)
            if len(seen)>=AUTO_LIMIT:
                self.finish('已达到扫描人数上限。')
                return
            if not self.move('next') or not self.move('level'):
                return
            item = auto_frame(self.hwnd)
            if not item or item['kind']!='level':
                raise ValueError('未识别到下一名角色的属性。')

    def run(self, scan_lock):
        watcher = threading.Thread(target=self.guard, daemon=True)
        try:
            watcher.start()
            hwnd = service.windows().get('hwnd')
            if not hwnd:
                raise ValueError('未连接游戏，请启动截图器并按 C 打开角色页。')
            if self.stop.is_set():
                return
            service.scan_focus(hwnd)
            self.hwnd = hwnd
            if not self.stop.is_set():
                self.collect()
        except (ValueError, OSError, subprocess.SubprocessError) as exc:
            self.finish((str(exc) if isinstance(exc,ValueError) else '无法访问游戏窗口或截图器。') + ' 可改用手动翻页。')
        finally:
            self.finish('自动扫描已停止，请核对结果或改用手动翻页。')
            scan_lock.release()


def generate(rows, workspace):
    """Build a partial GOOD v1 snapshot only from reviewed values."""
    def check(ok):
        if not ok:
            raise ValueError('请核对扫描结果，补齐等级、等级上限、命座和基础天赋，或移除不完整的条目。')

    def ascension(level, cap):
        check(type(cap) is int and cap in CAPS and type(level) is int)
        return good_import.check_stage(level, CAPS.index(cap))

    check(type(rows) is list and 0 < len(rows) <= 600)
    keys = {group:{v:k for k,v in table.items()} for group,table in good_import.KEYS.items()}
    chars, weapons, materials = [], [], {}
    for row in rows:
        check(type(row) is dict and type(row.get('name')) is str)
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
