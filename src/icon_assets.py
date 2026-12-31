"""Index public artwork without requiring the download tools or a local cache."""
import re

from src.game_data import overlay
from src.resources import CATALOG, load

NAME = re.compile(r'UI_(?:AvatarIcon|EquipIcon|ItemIcon|Buff_Element)_[A-Za-z0-9_]{1,90}\.png')


def index(patch=None):
    db = load(CATALOG)
    avatars, weapons, materials, elements = {}, {}, {}, {}
    for name, key in zip('火水风雷草冰岩', ('Fire', 'Water', 'Wind', 'Electric', 'Grass', 'Ice', 'Rock')):
        elements[name] = dict(file='UI_Buff_Element_'+key+'.png')
    patch = overlay() if patch is None else patch
    for name, c in (db['chars'] | patch.get('chars', {})).items():
        avatars[name] = dict(file=c['icon']+'.png', element=c['element'][0], rank=c['star'], weapon=c['weapon'])
    for name, w in (db['weapons'] | patch.get('weapons', {})).items():
        weapons[name] = dict(file=w['icon']+'.png', rank=w['star'], type=w['type'], name=w['name'])
    for m in (db['materials'] | patch.get('materials', {})).values():
        materials[m['name']] = dict(file=m['icon']+'.png', rank=m['rank'], category=m['category'])
    return dict(avatars=avatars, weapons=weapons, materials=materials, elements=elements)
