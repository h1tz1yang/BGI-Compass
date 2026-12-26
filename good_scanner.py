"""Read one game frame at a time. No input injection, screenshots on disk or remote OCR."""
import base64
import hashlib
from functools import lru_cache
import json
import os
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
$g.DrawImage($src,[Drawing.RectangleF]::new(0,0,580,170),
  [Drawing.RectangleF]::new(0,0,(580*$scale),(170*$scale)),[Drawing.GraphicsUnit]::Pixel)
$g.DrawImage($src,[Drawing.RectangleF]::new(645,0,755,1020),
  [Drawing.RectangleF]::new((1165*$scale),0,(755*$scale),(1020*$scale)),[Drawing.GraphicsUnit]::Pixel)
$g.Dispose()
$src.Dispose()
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
ConvertTo-Json -Compress -InputObject @($rows)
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
            return json.loads(result.stdout)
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


def extract(rows):
    """Only associate tabs by a visible name, never by the previous frame."""
    rows = sorted(rows, key=lambda r:r['y'])
    left = [clean(r['text']).split('/')[-1] for r in rows if r['side']=='left' and r['y'] < 150]
    right = [(r['y'], clean(r['text'])) for r in rows if r['side']=='right']
    top = [t for y,t in right if y < 300]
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
            return observed(kind='weapon', name=name, weapon=weapon, **fields)
        if person and (not name or name == person):
            if fixed and not corrected:
                review.append('name')
            return observed(kind='level', name=person, level=level, cap=cap)
        return None
    if name and '普通攻击' in text:
        levels = re.findall(LV + r'(.*)$', text, re.M)
        if len(levels) >= 3:
            # Keep invalid/boosted slots blank instead of shifting a passive into slot 3.
            talents = [numeric(t, f'talent{i}', review, 1, 10)
                       if re.fullmatch(TOKEN+'{1,2}', t) else None for i,t in enumerate(levels[:3])]
            return observed(kind='talent', name=name, talents=talents)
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
