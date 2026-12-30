"""GOOD keys joined by ID to the CHS catalog using the public tables in
frzyc/genshin-optimizer libs/gi/dm/src/mapping/{character,weapon}.ts.
"""
from resources import ROOT, load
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


CAPS = (20, 40, 50, 60, 70, 80, 90)


def check_stage(level, stage):
    number(stage, 0, len(CAPS)-1)
    number(level, CAPS[stage-1] if stage else 1, CAPS[stage])
    return stage


def parse(raw, workspace):
    data = good.decode(raw)
    version = data.get('version', 1)  # Older GOOD files sometimes omit version.
    if type(version) is not int or version not in (1, 2, 3):
        raise ValueError('请选择 GOOD v1、v2 或 v3 文件。')
    gg = data.get('source') == 'yas-GOODScanner'
    capped = 0
    items = good.materials(data, workspace.materials) if 'materials' in data else {}
    chars, ascensions, reviewed = {}, {}, {}
    partial = data.get('source') == 'BGI Compass'
    for key in ('characters', 'weapons'):
        require(type(data.get(key, [])) is list)
    seen = set()
    for row in data.get('characters', []):
        require(type(row) is dict and type(row.get('key')) is str and row['key'] and
                row['key'] not in seen and type(row.get('talent')) is dict)
        seen.add(row['key'])
        name = KEYS['characters'].get(row['key'])
        level = row.get('level')
        if gg and version == 3 and type(level) is int and level in (95, 100):
            # GGScanner supports post-90 caps. The planner tops out at 90.
            level = 90
            capped += 1
        level = number(level)
        talents = [number(row['talent'].get(k), 1, 10) for k in ('auto', 'skill', 'burst')]
        if 'constellation' in row:
            number(row['constellation'], 0, 6)
        if 'ascension' in row:
            ascension = check_stage(level, row['ascension'])
            if name:
                ascensions[name] = ascension
        if name:
            require(name in workspace.chars and name not in chars)
            chars[name] = dict(level=level, talents=talents)
            # Preserve GOOD-only fields without changing the planner's account schema.
            if partial:
                review = reviewed[name] = dict(name=name, level=level, talents=talents)
                if 'ascension' in row:
                    review['cap'] = CAPS[ascension]
                if 'constellation' in row:
                    review['constellation'] = row['constellation']
    equipped = set()
    for row in data.get('weapons', []):
        require(type(row) is dict and type(row.get('key')) is str and row['key'] and
                type(row.get('location', '')) is str)
        level = number(row.get('level'))
        if 'ascension' in row:
            ascension = check_stage(level, row['ascension'])
        if 'refinement' in row:
            number(row['refinement'], 1, 5)
        if 'lock' in row:
            require(type(row['lock']) is bool)
        name = KEYS['characters'].get(row.get('location'))
        weapon = KEYS['weapons'].get(row['key'])
        if name not in chars:
            continue
        require(name not in equipped)
        equipped.add(name)
        if weapon:
            require(weapon in workspace.weapons and workspace.weapons[weapon]['type'] == workspace.chars[name]['weapon'])
            chars[name]['weapon'] = dict(name=weapon, level=level)
            if partial:
                review = reviewed[name]
                review.update(weapon=weapon, weaponLevel=level)
                if 'ascension' in row:
                    review['weaponCap'] = CAPS[ascension]
                for field in ('refinement', 'lock'):
                    if field in row:
                        review[field] = row[field]
    if not chars and not items:
        if gg:
            raise ValueError('未找到可匹配的角色。请在 GGScanner 勾选角色并重新扫描，材料请用自带背包扫描。')
        raise ValueError('未找到可匹配的角色或材料，请核对 GOOD 文件。')
    result = dict(items=items, accountChars=chars, ascensions=ascensions,
                  skipped=len(seen)-len(chars), partial=partial or gg, capped=capped)
    if partial:
        titles = {key:name for name,key in good.display_keys().items()}
        result['reviewRows'] = list(reviewed.values()) + [
            dict(name=titles[key], quantity=count)
            for key,count in data.get('materials', {}).items()
            if key in titles and good.mapping()[key] in items]
    return result
