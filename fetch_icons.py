"""Refresh the optional public UI cache. No player profile or game connection."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import re
from urllib.request import Request, urlopen
from http.client import HTTPException

ROOT = Path(__file__).resolve().parent
CHS = ROOT/'Pro/data/hutao_cache/CHS'
CACHE = ROOT/'ui/icons'
SOURCES = ('https://enka.network/ui/', 'https://gi.yatta.moe/assets/UI/')
PNG = b'\x89PNG\r\n\x1a\n'
NAME = re.compile(r'UI_(?:AvatarIcon|EquipIcon|ItemIcon|Buff_Element)_[A-Za-z0-9_]{1,90}\.png')


def read(path):
    return json.loads(path.read_text('utf-8-sig'))


def index():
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
    return dict(avatars=avatars, weapons=weapons, materials=materials, elements=elements)


def download(source, name):
    try:
        req = Request(source+name, headers={'User-Agent': 'Mozilla/5.0'})
        with urlopen(req, timeout=9) as response:
            data = response.read(2_000_001)
        if data.startswith(PNG) and len(data) <= 2_000_000 and data[-8:-4] == b'IEND':
            return data
    except (OSError, HTTPException):
        pass


def main():
    CACHE.mkdir(exist_ok=True)
    if CACHE.resolve() != CACHE:
        raise ValueError('图标目录无效')
    manifest = index()
    files = sorted({item['file'] for group in manifest.values() for item in group.values()})
    if not all(NAME.fullmatch(f) for f in files):
        raise ValueError('图标文件名无效')
    with ThreadPoolExecutor(12) as pool:
        sources = [s for s, ok in zip(SOURCES, pool.map(lambda s: download(s, 'UI_AvatarIcon_Shougun.png'), SOURCES)) if ok]
        print('可用源', sources, '图标数', len(files), flush=True)

        def fetch(name):
            path = CACHE/name
            if path.is_file() and path.resolve() == path and path.stat().st_nlink == 1 and path.read_bytes().startswith(PNG):
                return True
            for source in sources:
                data = download(source, name)
                if data:
                    temp = path.with_suffix('.part')
                    with temp.open('xb') as stream:
                        stream.write(data)
                    temp.replace(path)
                    return True
            return False

        missing = [f for f, ok in zip(files, pool.map(fetch, files)) if not ok]
    for group in manifest.values():
        for item in group.values():
            if item['file'] in missing:
                item['file'] = ''
    tmp = CACHE/'manifest.tmp'
    with tmp.open('x', encoding='utf-8') as stream:
        json.dump(manifest, stream, ensure_ascii=False, indent=2)
    tmp.replace(CACHE/'manifest.json')
    print('缓存', len(files)-len(missing), '缺失', len(missing), missing[:25])


if __name__ == '__main__':
    main()
