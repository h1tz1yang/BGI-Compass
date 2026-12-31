"""Build the compact baseline from public numeric tables. No artwork or scripts."""
import json
import sys
from pathlib import Path

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.resources import BUNDLED_PUBLIC, CATALOG, GOOD_KEYS, load
from scripts.update_data import DIM, ELEMENTS, TYPES, KINDS, api, get, check

ALIASES = {
    '雷电将军': ['雷神','影','雷电影','将军','雷军'], '阿蕾奇诺':['仆人'], '芙宁娜':['水神','芙芙'],
    '那维莱特':['龙王','水龙王','那维'], '纳西妲':['草神','小草神','草萝莉'], '钟离':['岩神','帝君','岩王帝君','钟老爷子'],
    '枫原万叶':['万叶'], '温迪':['风神'], '玛薇卡':['火神'], '达达利亚':['公子'], '神里绫华':['绫华','神里'],
    '神里绫人':['绫人'], '迪卢克':['卢姥爷','迪老爷'], '珊瑚宫心海':['心海'], '八重神子':['神子','八重'],
    '流浪者':['散兵'], '艾尔海森':['海森'], '菲谢尔':['皇女'], '班尼特':['班神'], '荒泷一斗':['一斗'],
    '久岐忍':['阿忍'], '诺艾尔':['女仆'], '哥伦比娅':['少女'], '茜特菈莉':['奶奶'], '闲云':['留云'],
}
# Yatta city IDs, mastery and forgery respectively.
DOMAINS = [('忘却之峡','塞西莉亚苗圃'),('太山府','震雷连山密宫'),('堇色之庭','砂流之庭'),
           ('昏识塔','有顶塔'),('苍白的遗荣','深潮的余响'),('蕴火的幽墟','深古瞭望所'),
           ('无光的深都','失落的月庭'),('荒坠的圣迹','妄念的创痕')]


def table(name):
    return get(DIM+'ExcelBinOutput/'+name+'ExcelConfigData.json', 24_000_000)


def generate(snapshot):
    keys = load(GOOD_KEYS)
    version = api('static/version')['vh']
    result = dict(version=version, chars={}, weapons={}, materials={}, domains={})
    rowset = api('chs/material')
    mats = rowset['items']
    for key, m in mats.items():
        kind = m['type']
        if not (kind in KINDS or kind.startswith('localSpecialty') or
                int(key) in (202,104001,104002,104003,104011,104012,104013)):
            continue
        # New regions and new material families are supplied by the updatable snapshot.
        if key in snapshot['materials']:
            continue
        result['materials'][key] = dict(name=m['name'],icon=m['icon'],rank=m['rank'],category=rowset['types'][kind])
    daily = api('chs/dailyDungeon')
    for idx, day in enumerate(('monday','tuesday','wednesday'),1):
        for r in daily[day].values():
            m = mats[str(r['reward'][3])]
            weapon = m['type']=='weaponAscensionMaterial'
            family = m['name'][:4] if weapon else m['name'].split('」')[0].lstrip('「')
            check(family not in result['domains'],family)
            result['domains'][family] = dict(name=DOMAINS[r['city']-1][weapon],row=idx)
    depots = {r['id']:r for r in table('AvatarSkillDepot')}
    skills = {r['id']:r.get('proudSkillGroupId') for r in table('AvatarSkill')}
    talents = {r['proudSkillGroupId']:r for r in table('ProudSkill') if r.get('level')==10 and r.get('coinCost')}
    for kind, key, out in [('Avatar','characters','chars'), ('Weapon','weapons','weapons')]:
        pk = kind.lower()+'PromoteId'
        details = {r['id']:r for r in table(kind)}
        stages = {r[pk]:r for r in table(kind+'Promote') if r.get('promoteLevel')==6}
        index = {r['name'].strip('「」'):r for i,r in api('chs/'+kind.lower())['items'].items()
                 if i.isdigit() and not r.get('isWeaponSkin')}
        for alias, name in keys[key].items():
            if name in snapshot['chars']:
                continue
            row = index[name]
            detail = details[row['id']]
            get_names = lambda stage: [mats[str(item['id'])]['name'] for item in stage['costItems'] if item]
            items = get_names(stages[detail[pk]])
            record = dict(id=row['id'], name=row['name'], star=row['rank'], icon=row['icon'],items=items)
            if kind=='Avatar':
                depot = depots[detail['skillDepotId']]
                last = get_names(talents[skills[depot['skills'][0]]])
                check(len(items)==4 and last[1]==items[3] and len(last)==4,name)
                items.extend([last[0],last[2]])
                record.update(aliases=[name,alias,*ALIASES.get(name,[])],element=ELEMENTS[row['element']],weapon=TYPES[row['weaponType']])
            else:
                check(len(items)==3,name)
                record.update(type=TYPES[row['type']])
            result[out][name] = record
    check(api('static/version')['vh']==version,'数据源版本变化')
    return result


if __name__=='__main__':
    snapshot = load(BUNDLED_PUBLIC)
    db = generate(snapshot)
    CATALOG.write_text(json.dumps(db,ensure_ascii=False,sort_keys=True,indent=1)+'\n',encoding='utf8')
