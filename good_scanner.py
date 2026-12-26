"""Read one game frame at a time. No input injection, screenshots on disk or remote OCR."""
import base64
import json
import os
from pathlib import Path
import re
import subprocess
import unicodedata

import good
import good_import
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
if ([Math]::Abs($src.Width*9-$src.Height*16) -gt 16) { exit 4 }
$bitmap = [Drawing.Bitmap]::new(1920,1080)
$g = [Drawing.Graphics]::FromImage($bitmap)
$g.DrawImage($src,0,0,1920,1080)
# Ignore the middle grid and the UID strip before recognition.
$g.FillRectangle([Drawing.Brushes]::Black,580,0,585,1080)
$g.FillRectangle([Drawing.Brushes]::Black,0,1020,1920,60)
$g.Dispose()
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


CAPS = (20, 40, 50, 60, 70, 80, 90)


def clean(text):
    return re.sub(r'\s+', '', unicodedata.normalize('NFKC', text))


def title(lines, names):
    matches = {name for name in names if clean(name) in lines}
    return matches.pop() if len(matches) == 1 else None


def extract(rows):
    """Only associate tabs by a visible name, never by the previous frame."""
    rows = sorted(rows, key=lambda r:r['y'])
    left = [clean(r['text']).split('/')[-1] for r in rows if r['side']=='left' and r['y'] < 150]
    right = [(r['y'], clean(r['text'])) for r in rows if r['side']=='right']
    top = [t for y,t in right if y < 300]
    text = '\n'.join(t for _,t in right)
    chars = good_import.KEYS['characters'].values()
    name = title(left, chars)
    weapon = title(top, good_import.KEYS['weapons'].values())
    level = re.search(r'(?:Lv\.?|等级)(\d{1,2})/(\d{2})(?!\d)', text, re.I)
    if level and int(level[2]) in CAPS:
        fields = dict(level=int(level[1]), cap=int(level[2]))
        if weapon and name:
            rank = re.search(r'精炼(?:等级|等阶)?([1-5])阶?',text)
            if rank:
                fields['refinement'] = int(rank[1])
            return dict(kind='weapon', name=name, weapon=weapon, **fields)
        if not weapon and (not name or name in top) and (person:=title(top, chars)):
            return dict(kind='level', name=person, **fields)
    if name and '普通攻击' in text:
        levels = re.findall(r'Lv\.?(\d{1,2})(?![\d/])', text, re.I)
        if len(levels) >= 3:
            return dict(kind='talent', name=name, talents=list(map(int,levels[:3])))
    material = title(top, good.display_keys())
    if material and not name:
        counts = re.findall(r'(?:持有(?:数量)?|拥有(?:数量)?|数量)[:×x]?(\d{1,9})(?![\d,.])', text)
        return dict(kind='material', name=material, quantity=int(counts[0]) if len(counts)==1 else None)
    return None


def capture():
    try:
        frame = service.read_frame(scan=True)
    except service.Failure as exc:
        if exc.code in ('PIPE_PROTOCOL','PIPE_REJECTED'):
            raise ValueError('当前 BetterGI-MCP 未提供可用的只读截图，请检查截图器和版本。') from None
        raise
    return dict(observation=extract(recognize(frame['image'])))


def generate(rows, workspace):
    """Build a partial GOOD v1 snapshot only from reviewed values."""
    def check(ok):
        if not ok:
            raise ValueError('请核对扫描结果，补齐等级、等级上限、命座和基础天赋，或移除不完整的条目。')

    def ascension(level, cap):
        check(type(cap) is int and cap in CAPS and type(level) is int)
        stage = CAPS.index(cap)
        check((CAPS[stage-1] if stage else 1) <= level <= cap)
        return stage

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
    parsed = good_import.parse(json.dumps(data).encode(), workspace)
    return data, parsed
