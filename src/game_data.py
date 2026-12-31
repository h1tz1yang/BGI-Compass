"""Read bundled public data or a validated local update."""
from functools import lru_cache
from src.resources import BUNDLED_PUBLIC, CATALOG, GOOD_KEYS, LOCAL_DATA_DIR, load

BASE = CATALOG
BUNDLED = BUNDLED_PUBLIC
PUBLIC = LOCAL_DATA_DIR/'public.json'
TRAVELERS = {10000005, 10000007}


def validate_overlay(data):
    """Check references before any phase can silently disappear from a budget."""
    def require(ok, label):
        if not ok:
            raise ValueError('公共数据不完整或不一致：'+label)

    def positive(n):
        return type(n) is int and 0 < n <= 2**31-1

    try:
        exp = data['exp']
        require(len(exp['avatar']) == len(exp['weapon']) == 89 and all(map(positive, exp['avatar']))
                and all(len(row) == 5 and all(map(positive, row)) for row in exp['weapon']), '等级经验')
        costs, good = data['costItems'], data['good']
        base_keys = load(GOOD_KEYS)
        for group, key in [('chars','characters'), ('weapons','weapons')]:
            rows, keys = data[group], good[key]
            require(set(keys.values()) == set(rows) and len(keys) == len(rows) and
                    all(base_keys[key].get(k, name) == name for k,name in keys.items())
                    and len(set((base_keys[key] | keys).values())) == len(base_keys[key] | keys)
                    and len({row['id'] for row in rows.values()}) == len(rows), key)
            for name, row in rows.items():
                char = group == 'chars'
                require(row['name'].strip('「」') == name and positive(row['id'])
                        and row['id'] not in TRAVELERS and row['star'] in (3,4,5), name)
                phases = row['promote']
                require([p['level'] for p in phases] == [40,50,60,70,80,90], name)
                if not char and row['items'] == []:
                    require(all('items' not in p and 'mora' not in p for p in phases), name)
                    continue
                require(len(row['items']) == (6 if char else 3) and all(row['items']), name)
                if char:
                    require(len(row['talent']) == 9 and name in row['aliases'], name)
                    phases = phases + row['talent']
                for phase in phases:
                    require(positive(phase['mora']) and phase['items'] and
                            all(k in costs and positive(v) for k,v in phase['items'].items()), name)
        for k, item in costs.items():
            if item['category'] in ('talent-book','weapon-material'):
                group, tier = item['name'].rsplit('·',1)
                require(group == item['group'] and tier in ('绿色','蓝色','紫色','金色'), k)
        for k, mat in data['materials'].items():
            require(str(mat['id']) == k and good['materials'][mat['good']] == costs[k]['name'], k)
        require({v['name'] for v in costs.values()} <= set(good['materials'].values()), '材料映射')
    except (KeyError, TypeError, AttributeError) as exc:
        raise ValueError('公共数据字段无效') from exc


@lru_cache(maxsize=1)
def overlay():
    source = PUBLIC if PUBLIC.exists() else BUNDLED
    if source.resolve() != source or source.stat().st_nlink != 1 or source.stat().st_size > 8_000_000:
        raise ValueError('公共数据路径或大小异常')
    data = load(source)
    if data.get('schema') != 1:
        raise ValueError('公共数据版本无效')
    validate_overlay(data)
    return data


def catalog():
    db = load(BASE)
    db.pop('materials')
    db.update(theater=[],hard=[],windows=[])
    patch = overlay()
    for key in ('chars', 'weapons'):
        db[key].update(patch.get(key, {}))
    for alias, name in load(GOOD_KEYS)['characters'].items():
        aliases = db['chars'][name]['aliases']
        if alias not in aliases:
            aliases.append(alias)
    db['domains'].update(patch.get('domains',{}))
    for field in ('costItems', 'exp'):
        db[field] = patch.get(field, {})
    if patch.get('schedules'):
        from src import offline
        from datetime import datetime, timezone
        for key, rows in patch['schedules'].items():
            db[key] = offline.validate(rows, key, db['chars'], datetime.now(timezone.utc))
    return db
