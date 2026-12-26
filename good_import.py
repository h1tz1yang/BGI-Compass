"""GOOD keys joined by ID to the CHS catalog using the public tables in
frzyc/genshin-optimizer libs/gi/dm/src/mapping/{character,weapon}.ts.
"""
from build import ROOT, load
import good
from game_data import overlay

KEYS = load(ROOT/'good_keys.json')
for group in ('characters', 'weapons'):
    KEYS[group].update(overlay().get('good', {}).get(group, {}))


def require(ok):
    if not ok:
        raise ValueError('请核对 GOOD 角色、武器与突破等级，等级须为 1–90，天赋为 1–10。')


def number(n, low=1, high=90):
    require(type(n) is int and low <= n <= high)
    return n


def parse(raw, workspace):
    data = good.decode(raw)
    items = good.materials(data, workspace.materials) if 'materials' in data else {}
    chars, ascensions = {}, {}
    for key in ('characters', 'weapons'):
        require(type(data.get(key, [])) is list)
    seen = set()
    for row in data.get('characters', []):
        require(type(row) is dict and type(row.get('key')) is str and row['key'] and
                row['key'] not in seen and type(row.get('talent')) is dict)
        seen.add(row['key'])
        name = KEYS['characters'].get(row['key'])
        level = number(row.get('level'))
        talents = [number(row['talent'].get(k), 1, 10) for k in ('auto', 'skill', 'burst')]
        if 'ascension' in row:
            ascension = number(row['ascension'], 0, 6)
            if name:
                ascensions[name] = ascension
        if name:
            chars[name] = dict(level=level, talents=talents)
    equipped = set()
    for row in data.get('weapons', []):
        require(type(row) is dict and type(row.get('key')) is str and row['key'] and
                type(row.get('location', '')) is str)
        level = number(row.get('level'))
        if 'ascension' in row:
            number(row['ascension'], 0, 6)
        name = KEYS['characters'].get(row.get('location'))
        weapon = KEYS['weapons'].get(row['key'])
        if name not in chars:
            continue
        require(name not in equipped)
        equipped.add(name)
        if weapon:
            require(workspace.weapons[weapon]['type'] == workspace.chars[name]['weapon'])
            chars[name]['weapon'] = dict(name=weapon, level=level)
    if not chars and not items:
        raise ValueError('未找到可匹配的角色或材料，请核对 GOOD 文件。')
    return dict(items=items, accountChars=chars, ascensions=ascensions, skipped=len(seen)-len(chars),
                partial=data.get('source') == 'BGI Compass')
