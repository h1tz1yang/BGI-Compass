"""Refresh public game data only. Run with Python 3.11+ while Compass is closed."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from http.client import HTTPException
import json
import math
import sys
from pathlib import Path
import re
import tempfile
from urllib.request import Request, build_opener

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.resources import CATALOG, load
from src import icon_assets
from src.game_data import PUBLIC, TRAVELERS, overlay, validate_overlay
from src import offline

API = 'https://gi.yatta.moe/api/v2/'
RAW = 'https://raw.githubusercontent.com/'
DIM = RAW + 'DimbreathBot/AnimeGameData/main/'
GO = RAW + 'frzyc/genshin-optimizer/master/libs/gi/dm/src/'
NEWS = ('https://act-api-takumi-static.mihoyo.com/content_v2_user/app/16471662a82d418a/'
        'getContentList?iAppId=43&iChanId=719&iPageSize=100&iPage=1&sLangKey=zh-cn')
TZ = timezone(timedelta(hours=8))
ELEMENTS = dict(Fire='火元素', Water='水元素', Wind='风元素', Rock='岩元素',
                Grass='草元素', Ice='冰元素', Electric='雷元素')
TYPES = dict(WEAPON_SWORD_ONE_HAND=1, WEAPON_CLAYMORE=11, WEAPON_POLE=13,
             WEAPON_BOW=12, WEAPON_CATALYST=10)
ALIASES = {'安娜丝塔夏': ['冰神', '冰之女皇'], '达妮卡': ['达尼卡'],
           '赛诺': ['塞诺'], '迪奥娜': ['猫猫','冰猫']}
TIERS = ('绿色', '蓝色', '紫色', '金色')
KINDS = {'characterLevelUpMaterial', 'characterAscensionMaterial', 'characterTalentMaterial',
         'characterandWeaponEnhancementMaterial', 'weaponAscensionMaterial'}
LEVELS = [20, 40, 50, 60, 70, 80, 90]


def check(ok, message):
    if not ok:
        raise ValueError(message)


def get(url, limit=4_000_000, *, text=False):
    req = Request(url, headers={'User-Agent': 'BGI-Compass/public-update'})
    with build_opener(offline._DirectOnly()).open(req, timeout=35) as response:
        raw = response.read(limit+1)
        check(response.status == 200 and len(raw) <= limit and response.length in (0, None),
              '响应不完整或超过上限：'+url)
    value = raw.decode('utf-8-sig')
    return value if text else json.loads(value, object_pairs_hook=offline.unique_keys)


def api(endpoint):
    reply = get(API+endpoint)
    check(reply['response'] == 200 and isinstance(reply['data'], dict), endpoint+' 无效')
    return reply['data']


def excel(table):
    return get(DIM+'ExcelBinOutput/'+table+'ExcelConfigData.json')


def good_keys(kind):
    src = get(GO+'mapping/'+kind+'.ts', text=True)
    # Read the literal ID table only. Never evaluate downloaded TypeScript.
    return dict(re.findall(r"^  (\d+): '([A-Za-z0-9]+)',", src, re.M))


def clean(value):
    check(isinstance(value, str) and re.fullmatch(r'[\w「」·（）\- ]{1,64}', value)
          and value not in ('__proto__', 'constructor', 'prototype'), '名称异常')
    return value


def number(value):
    check(type(value) is int and 0 < value <= 2**31-1, '数据中的整数无效')
    return value


def stat(value):
    check(type(value) in (float, int) and math.isfinite(value) and abs(value) < 10**8, '属性无效')
    return value


def metadata(row, prefix):
    icon = row['icon']
    check(icon.startswith('UI_'+prefix+'_') and icon_assets.NAME.fullmatch(icon+'.png')
          and number(row['rank']) <= 5, '图标或品阶无效')
    return dict(id=number(row['id']), name=clean(row['name']), icon=icon, rank=row['rank'])


def costs(stage, mats):
    items = stage['costItems']
    check(items and all(k in mats and number(n) for k,n in items.items()), '材料或数量无效')
    return dict(items=items, mora=number(stage['coinCost']))


def detail(job):
    kind, row, version, mats, curves = job
    ident = str(number(row['id']))
    url = kind+'/'+ident
    try:
        data = api('chs/'+url+'?v='+version)
    except (OSError, HTTPException):
        data = api('en/'+url+'?v='+version)
    check(all(data[k] == row[k] for k in ('id','icon','rank')), '详情与索引不一致：'+ident)
    up = data['upgrade']
    check([x['unlockMaxLevel'] for x in up['promote']] == LEVELS and
          [x['promoteLevel'] for x in up['promote']] == list(range(7)), '突破阶段异常：'+ident)
    unavailable = kind=='weapon' and data['ascension']=={} and all(
        x.get('costItems')=={} and 'coinCost' not in x for x in up['promote'][1:])
    phases = [dict(**({} if unavailable else costs(x,mats)), level=x['unlockMaxLevel'],
                   stats={clean(k):stat(v) for k,v in x['addProps'].items()}) for x in up['promote'][1:]]
    props = [dict(type=clean(x['type']), propType=clean(x['propType']), initValue=stat(x['initValue']))
             for x in up['prop']]
    check(props and all(p['type'] in curves[kind] for p in props), '缺少等级曲线')
    result = dict(promote=phases, props=props)
    if unavailable:
        print(row['name'], '暂无公开消耗数据')
        return kind, ident, dict(**result,items=[])
    if kind == 'avatar':
        talents = [x['promote'] for x in data['talent'].values() if x.get('promote') and
                   x['promote'].get('10',{}).get('costItems')]
        tables = [[costs(t[str(i)], mats) for i in range(2,11)] for t in talents]
        check(len(tables) >= 3 and all(t == tables[0] for t in tables), '天赋消耗不统一：'+ident)
        result['talent'] = tables[0]
    used = {k for phase in phases+result.get('talent',[]) for k in phase['items']}
    check(used == set(data['ascension']), '材料不齐：'+ident)
    final = [mats[k] for k in phases[-1]['items']]

    def pick(rows, kind, rank=None):
        choices = [x['name'] for x in rows if x['type'].startswith(kind) and (rank is None or x['rank']==rank)]
        check(len(choices)==1, '材料类别不唯一：'+ident+kind)
        return clean(choices[0])

    enemy = 'characterandWeaponEnhancementMaterial'
    if kind == 'avatar':
        last = [mats[k] for k in result['talent'][-1]['items']]
        result['items'] = [pick(final,'characterAscensionMaterial'), pick(final,'characterLevelUpMaterial'),
                           pick(final,'localSpecialty'), pick(final,enemy), pick(last,'characterTalentMaterial',4),
                           pick(last,'characterLevelUpMaterial')]
        check(pick(last,enemy) == result['items'][3], '角色与天赋怪物材料不一致')
    else:
        result['items'] = [pick(final,'weaponAscensionMaterial'), pick(final,enemy,4), pick(final,enemy,3)]
    return kind, ident, result


def level_data(kind):
    values = api('static/'+kind+'Curve')
    curves = {clean(key):[stat(values[str(i)]['curveInfos'][key]) for i in range(1,91)]
              for key in values['1']['curveInfos']}
    rows = excel(kind.title()+'Level')
    check([x['level'] for x in rows[:90]] == list(range(1,91)), '等级表不完整')
    exp = [number(x['exp']) if kind=='avatar' else [number(n) for n in x['requiredExps']]
           for x in rows[:89]]
    return curves, exp


def domains(mats):
    # 国服 7.0 更新说明 https://ys.mihoyo.com/main/news/detail/165682
    daily = api('chs/dailyDungeon')
    result = {}
    for i, day in enumerate(('monday','tuesday','wednesday'), 1):
        for row in daily[day].values():
            if row['city'] != 8:
                continue
            material = mats[str(row['reward'][3])]
            if material['type'] == 'characterTalentMaterial':
                family = material['name'].split('」')[0].lstrip('「')
                name = '荒坠的圣迹'
            else:
                check(material['type']=='weaponAscensionMaterial', '秘境奖励异常')
                family, name = material['name'][:4], '妄念的创痕'
            check(family not in result and all(row in daily[d].values() for d in
                  (('thursday','friday','saturday')[i-1],'sunday')), '秘境日期不一致')
            result[clean(family)] = dict(row=i, name=name)
    check(len(result)==6, '至冬秘境资料不齐')
    return result


def instant(value):
    return datetime.strptime(value, '%Y-%m-%d %H:%M:%S').replace(tzinfo=TZ)


def dates(row):
    values = sorted(instant(v) for v in row.values() if isinstance(v,str)
                    and re.fullmatch(r'\d{4}-\d\d-\d\d \d\d:\d\d:\d\d', v))
    check(len(values)==2, '排期字段异常')
    return values


def theater(chars, now):
    configs = {r['avatarConfigId']:r for r in excel('RoleCombatAvatarConfig')}
    by_id = {v['id']:v['element'] for v in chars.values()}
    codes = {v:k for k,v in offline.ELEMENTS.items()}
    result = []
    for row in excel('RoleCombatSchedule'):
        if not row.get('beginTimeStr'):
            continue
        start = instant(row['beginTimeStr'])
        if not now-timedelta(days=32) < start < now+timedelta(days=120):
            continue  # exclude test schedules (e.g. 2099)
        begin, end = dates(row)
        if end <= now:
            continue
        check(start == begin, '剧诗起始时间异常')
        cfg = configs[row['avatarConfigId']]
        def roster(size):
            choices = [v for v in cfg.values() if type(v) is list and len(v)==size
                       and all(i in by_id for i in v)]
            check(len(choices)==1, '剧诗名单字段无效')
            return choices[0]
        opening = roster(6)
        result.append(dict(Id=row['scheduleId'], Begin=start.isoformat(), End=end.isoformat(),
                           InitialAvatars=opening, SpecialAvatars=roster(4),
                           Elements=sorted({codes[by_id[i]] for i in opening})))
    return result


def stygian(now):
    news = get(NEWS, 8_000_000)['data']['list']
    seasons = {dates(r)[0]:r for r in excel('LeyLineChallenge')}
    for item in news:
        title = item['sTitle']
        if title != '「幽境危战」活动：紊乱地脉挑战':
            continue
        def interval(label):
            stamp = r'(\d{4}/\d\d/\d\d \d\d:\d\d)'
            found = re.findall(label+'：'+stamp+r'\s*~\s*'+stamp, item['sContent'])
            check(len(found)==1, '公告时间格式改变')
            a,b = [datetime.strptime(s,'%Y/%m/%d %H:%M').replace(tzinfo=TZ) for s in found[0]]
            return a, b+timedelta(minutes=1)  # official last displayed minute is inclusive
        start,end = interval('整体活动时间')
        begin,stop = interval('紊乱爆发期')
        if end <= now:
            continue
        season = seasons[start]
        check(start <= begin < stop <= end <= dates(season)[1], '幽境公告与赛季不一致')
        ident = str(number(item['iInfoId']))
        names = get(DIM+'TextMap/TextMapCHS.json', 75_000_000)
        name = clean(names[str(season['challengeNameTextMapHash'])])
        hard = dict(Id=season['scheduleId'], Name=name, Begin=start.isoformat(), End=end.isoformat())
        window = dict(Id=ident, Name=title, Source='mihoyo-official-news', AnnouncementId=ident,
                      WindowKind='stygian-disorder-outbreak', Begin=begin.isoformat(), End=stop.isoformat())
        return {'hard':[hard], 'windows':[window] if stop>now else []}
    return {}


def schedules(chars, previous):
    now = datetime.now(TZ)
    result = {}
    for source in (lambda: {'theater':theater(chars,now)}, lambda: stygian(now)):
        try:
            for key, rows in source().items():
                if rows:
                    result[key] = offline.validate(rows,key,chars,now,importing=True)
        except (OSError, HTTPException, ValueError, KeyError, TypeError, IndexError) as exc:
            print('排期源不可用，保留已有有效数据：', exc)
    for key in offline.LABELS:
        old = [r for r in previous.get(key,[]) if offline.timestamp(r['End'])>now]
        if old and key not in result:
            result[key] = offline.validate(old,key,chars,now,importing=True)
        print(offline.LABELS[key], result.get(key, '无有效数据'))
    return result


def collect():
    base = load(CATALOG)
    previous = overlay()
    version = api('static/version')['vh']
    check(re.fullmatch(r'[A-Za-z0-9]{2,16}', version), '版本号无效')
    print('Yatta',version,flush=True)
    chars, weapons, materials, curves, exp = {}, {}, {}, {}, {}
    good = dict(characters={}, weapons={}, materials={})
    for kind in ('avatar','weapon'):
        curves[kind], exp[kind] = level_data(kind)
    table = api('chs/material')
    mats = table['items']
    go_materials = get(GO+'dm/material/MaterialExcelConfigData_idmap_gen.json')
    known = set(map(int,base['materials']))
    for ident, row in mats.items():
        kind = row['type']
        if row['id'] in known or not (kind in KINDS or kind.startswith('localSpecialty')):
            continue
        check(str(row['id'])==ident, '材料 ID 不一致')
        item = metadata(row,'ItemIcon')
        item['category'] = clean(table['types'][kind])
        item['good'] = clean(go_materials[ident])
        materials[ident] = item
    jobs = []
    for kind in ('avatar','weapon'):
        mapping = good_keys('character' if kind=='avatar' else kind)
        for ident,row in api('chs/'+kind)['items'].items():
            is_char = kind=='avatar'
            if not ident.isdigit() or row.get('isWeaponSkin') or row['rank']<3 or (
                    is_char and (row['id'] in TRAVELERS or not row['element'])):
                continue
            name = row['name'].strip('「」')
            existing = base['chars' if is_char else 'weapons'].get(name)
            if existing and (not is_char or (existing['id']==row['id'] and
                    existing['element']==ELEMENTS[row['element']] and existing['weapon']==TYPES[row['weaponType']])):
                continue
            check(str(row['id'])==ident, 'ID 不一致')
            item = metadata(row,'AvatarIcon' if is_char else 'EquipIcon')
            item['star'] = item.pop('rank')
            key = clean(mapping[ident])
            if is_char:
                aliases = (existing or {}).get('aliases',[]) + [name,key] + ALIASES.get(name,[])
                item.update(element=ELEMENTS[row['element']],weapon=TYPES[row['weaponType']],
                            aliases=list(dict.fromkeys(aliases)))
                chars[name] = item
                good['characters'][key] = name
            else:
                item.update(type=TYPES[row['type']])
                weapons[name] = item
                good['weapons'][key] = name
            jobs.append((kind,row,version,mats,curves))
    for key, group in [('chars',chars),('weapons',weapons),('materials',materials)]:
        check(previous.get(key,{}).keys() <= group.keys(), '拒绝覆盖较完整的旧数据：'+key)
    targets = {str(item['id']):item for group in (chars,weapons) for item in group.values()}
    check(len(targets)==len(jobs) and all((chars,weapons,materials)), '数据缺失或重复')
    with ThreadPoolExecutor(5) as pool:
        for kind,ident,value in pool.map(detail,jobs):
            targets[ident].update(value)
    used = {k for item in targets.values() for phase in item['promote']+item.get('talent',[])
            for k in phase.get('items',{})}
    costs_by_id = {}
    for k in used | materials.keys():
        m = mats[k]
        name, rank, kind = clean(m['name']), number(m['rank']), m['type']
        group = None
        if kind=='characterTalentMaterial' and name!='智识之冕':
            category, group = 'talent-book', name.split('」')[0].lstrip('「')
        elif kind=='weaponAscensionMaterial':
            category, group = 'weapon-material', name[:4]
        elif kind.startswith('localSpecialty'):
            category = 'local-specialty'
        elif kind=='characterLevelUpMaterial':
            category = 'weekly-boss' if rank==5 else 'boss'
        else:
            category = {'characterandWeaponEnhancementMaterial':'enemy',
                        'characterAscensionMaterial':'gem','characterTalentMaterial':'talent-crown'}[kind]
        if group:
            check(2 <= rank <= 5, '秘境素材星级异常')
            name = group+'·'+TIERS[rank-2]
        costs_by_id[k] = dict(name=name, category=category, group=group)
        good['materials'][clean(go_materials[k])] = name
    ore = next(k for k,m in mats.items() if m['name']=='精锻用魔矿')
    good['materials'][clean(go_materials[ore])] = '精锻用魔矿'
    patch = dict(schema=1, version=version, chars=chars, weapons=weapons, materials=materials,
                 curves=curves, exp=exp, good=good, costItems=costs_by_id, domains=domains(mats),
                 schedules=schedules(base['chars']|chars,previous.get('schedules',{})))
    validate_overlay(patch)
    check(api('static/version')['vh']==version, '更新期间版本变更，请重试')
    return patch


def install(patch):
    check(PUBLIC.resolve()==PUBLIC, '拒绝重定向公共数据')
    PUBLIC.parent.mkdir(exist_ok=True)
    data = json.dumps(patch,ensure_ascii=False,sort_keys=True,allow_nan=False,separators=(',',':')).encode()
    check(len(data)<=8_000_000, '数据包过大')
    with tempfile.NamedTemporaryFile(dir=PUBLIC.parent,delete=False) as stream:
        temp = Path(stream.name)
        stream.write(data)
    try:
        validate_overlay(patch)
        temp.replace(PUBLIC)
        overlay.cache_clear()
    finally:
        temp.unlink(missing_ok=True)


def main():
    patch = collect()
    install(patch)
    for key in ('chars','weapons','materials'):
        print(key,len(patch[key]),'、'.join(row['name'] for row in patch[key].values()))
    print('更新完成，请重启 BGI Compass。')


if __name__=='__main__':
    main()
