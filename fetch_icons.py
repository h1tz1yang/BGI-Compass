"""Refresh the optional public UI cache. No player profile or game connection."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import re
import struct
import tempfile
import zlib
from urllib.request import Request, build_opener
from http.client import HTTPException
from game_data import overlay
from offline import _DirectOnly

ROOT = Path(__file__).resolve().parent
CHS = ROOT/'Pro/data/hutao_cache/CHS'
CACHE = ROOT/'ui/icons'
SOURCES = ('https://enka.network/ui/', 'https://gi.yatta.moe/assets/UI/')
PNG = b'\x89PNG\r\n\x1a\n'
NAME = re.compile(r'UI_(?:AvatarIcon|EquipIcon|ItemIcon|Buff_Element)_[A-Za-z0-9_]{1,90}\.png')


def read(path):
    return json.loads(path.read_text('utf-8-sig'))


def index(patch=None):
    db = read(ROOT/'Pro/catalog.json')
    avatars, weapons, materials, elements = {}, {}, {}, {}
    for name, c in db['chars'].items():
        a = read(CHS/'Avatar'/f"{c['id']}.json")
        avatars[name] = dict(file=a['Icon']+'.png', element=c['element'][0],
                             rank=5 if a['Quality'] >= 5 else 4, weapon=c['weapon'])
    by_name = {w['Name']: w for w in read(CHS/'Weapon.json')}
    for name, w in db['weapons'].items():
        a = by_name[w['name']]
        weapons[name] = dict(file=a['Icon']+'.png', rank=a['RankLevel'], type=w['type'], name=w['name'])
    names = {n for k in ('chars', 'weapons') for c in db[k].values() for n in c['items']}
    names.update(('大英雄的经验', '冒险家的经验', '流浪者的经验', '摩拉', '精锻用魔矿', '智识之冕'))
    for a in read(CHS/'Material.json'):
        kind, n = a['TypeDescription'], a['Name']
        if n in names or kind in ('角色天赋素材', '角色与武器培养素材', '武器突破素材', '角色培养素材', '角色突破素材') or kind.endswith('区域特产'):
            materials[n] = dict(file=a['Icon']+'.png', rank=a['RankLevel'], category=kind)
    for name, key in zip('火水风雷草冰岩', ('Fire', 'Water', 'Wind', 'Electric', 'Grass', 'Ice', 'Rock')):
        elements[name] = dict(file='UI_Buff_Element_'+key+'.png')
    patch = overlay() if patch is None else patch
    for name, c in patch.get('chars', {}).items():
        avatars[name] = dict(file=c['icon']+'.png', element=c['element'][0], rank=c['star'], weapon=c['weapon'])
    for name, w in patch.get('weapons', {}).items():
        weapons[name] = dict(file=w['icon']+'.png', rank=w['star'], type=w['type'], name=w['name'])
    for m in patch.get('materials', {}).values():
        materials[m['name']] = dict(file=m['icon']+'.png', rank=m['rank'], category=m['category'])
    return dict(avatars=avatars, weapons=weapons, materials=materials, elements=elements)


def valid_png(data):
    if not data.startswith(PNG) or not 45 <= len(data) <= 2_000_000:
        return False
    pos, compressed = 8, bytearray()
    while pos + 12 <= len(data):
        length, kind = struct.unpack_from('>I4s', data, pos)
        end = pos + 8 + length
        if end + 4 > len(data) or zlib.crc32(data[pos+4:end]) != int.from_bytes(data[end:end+4], 'big'):
            return False
        if pos == 8:
            if kind != b'IHDR' or length != 13:
                return False
            w, h = struct.unpack_from('>II', data, pos+8)
            if not (32 <= w <= 1024 and 32 <= h <= 1024):
                return False
        if kind == b'IDAT':
            compressed.extend(data[pos+8:end])
        if kind == b'IEND':
            decoder = zlib.decompressobj()
            try:
                pixels = decoder.decompress(compressed, 9_000_000)
            except zlib.error:
                return False
            return bool(pixels) and decoder.eof and not decoder.unused_data and length == 0 and end+4 == len(data)
        pos = end + 4
    return False


def download(source, name):
    try:
        req = Request(source+name, headers={'User-Agent': 'Mozilla/5.0'})
        with build_opener(_DirectOnly()).open(req, timeout=12) as response:
            data = response.read(2_000_001)
        if valid_png(data):
            return data
    except (OSError, HTTPException):
        pass


def refresh(patch=None):
    CACHE.mkdir(exist_ok=True)
    if CACHE.resolve() != CACHE:
        raise ValueError('图标目录无效')
    manifest = index(patch)
    files = sorted({item['file'] for group in manifest.values() for item in group.values()})
    if not all(NAME.fullmatch(f) for f in files):
        raise ValueError('图标文件名无效')
    with ThreadPoolExecutor(12) as pool:
        def fetch(name):
            path = CACHE/name
            if path.resolve() != path or (path.exists() and path.stat().st_nlink != 1):
                raise ValueError('图标路径异常')
            if path.is_file() and path.stat().st_size <= 2_000_000 and valid_png(path.read_bytes()):
                return True
            for source in SOURCES:
                data = download(source, name)
                if data:
                    with tempfile.NamedTemporaryFile(dir=CACHE, delete=False) as stream:
                        stream.write(data)
                    Path(stream.name).replace(path)
                    return True
            return False

        missing = [f for f, ok in zip(files, pool.map(fetch, files)) if not ok]
    if missing:
        raise ValueError('图标未齐，保留原清单：' + ', '.join(missing))
    with tempfile.NamedTemporaryFile(dir=CACHE, mode='w', encoding='utf-8', delete=False) as stream:
        json.dump(manifest, stream, ensure_ascii=False, indent=2,
                  sort_keys=bool(overlay() if patch is None else patch))
    Path(stream.name).replace(CACHE/'manifest.json')
    print('已校验 PNG', len(files), flush=True)


if __name__ == '__main__':
    refresh()
