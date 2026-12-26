"""Read only the public update, separate from the pinned Pro export and player state."""
from functools import lru_cache
from build import ROOT, load

PUBLIC = ROOT / 'game_data/public.json'


@lru_cache(maxsize=1)
def overlay():
    if not PUBLIC.exists():
        return {}
    if PUBLIC.resolve() != PUBLIC or PUBLIC.stat().st_nlink != 1 or PUBLIC.stat().st_size > 8_000_000:
        raise ValueError('公共数据路径或大小异常')
    data = load(PUBLIC)
    if data.get('schema') != 1:
        raise ValueError('公共数据版本无效')
    return data


def catalog():
    db = load(ROOT / 'Pro/catalog.json')
    patch = overlay()
    for key in ('chars', 'weapons'):
        db[key].update(patch.get(key, {}))
    for field in ('domains', 'costItems', 'exp'):
        db[field] = patch.get(field, {})
    if patch.get('schedules'):
        import offline
        from datetime import datetime, timezone
        for key, rows in patch['schedules'].items():
            db[key] = offline.validate(rows, key, db['chars'], datetime.now(timezone.utc))
    return db
