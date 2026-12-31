"""Offline checks for the public overlay. Never contact the game or an API."""
from datetime import datetime, timezone
from copy import deepcopy
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts import fetch_icons
from src import game_data
from src import good
from src import good_import
from src import offline
from src import service
from scripts import update_data


class Safety(unittest.TestCase):
    def test_failed_validation_preserves_snapshot(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder).resolve()/'public.json'
            path.write_bytes(b'original')
            with patch.object(update_data,'PUBLIC',path), \
                    patch.object(update_data,'validate_overlay',side_effect=ValueError('invalid')):
                with self.assertRaises(ValueError):
                    update_data.install({'schema':1})
            self.assertEqual(path.read_bytes(),b'original')
            self.assertEqual(list(path.parent.iterdir()),[path])

    def test_unsafe_input(self):
        for name in ('../x','__proto__','file:.png','x\n'):
            with self.assertRaises(ValueError):
                update_data.clean(name)
        self.assertFalse(fetch_icons.valid_png(fetch_icons.PNG+b'x'*90+b'IEND'+bytes(4)))
        with self.assertRaises(ValueError):
            update_data.costs(dict(costItems={'unknown':1},coinCost=1),{})


class PublicData(unittest.TestCase):
    def test_good_catalog_and_workspace(self):
        db, data = game_data.catalog(), game_data.overlay()
        if data['version'] == '73F0':
            self.assertEqual((len(db['chars']), len(db['weapons'])), (124,246))
            self.assertEqual([n for n,w in db['weapons'].items() if not w['items']], ['星锋剑'])
        for kind, key in [('chars','characters'),('weapons','weapons')]:
            names = list(good_import.KEYS[key].values())
            self.assertCountEqual(names, db[kind].keys())
        self.assertFalse(game_data.TRAVELERS & {c['id'] for c in db['chars'].values()})
        self.assertTrue({'Traveler','TravelerM','TravelerF'}.isdisjoint(good_import.KEYS['characters']))
        for alias,name in good_import.KEYS['characters'].items():
            self.assertIn(alias,db['chars'][name]['aliases'])
        with tempfile.TemporaryDirectory() as folder:
            ws = offline.Workspace(Path(folder).resolve())
            self.assertEqual(set(good.mapping().values()), ws.materials)
            self.assertEqual(good.mapping()['ArtfulDeviceFragment'],'奇巧秘器·绿色')
            self.assertEqual(good.mapping()['HookedBeakOfTheDeepShadow'],'深黯的钩喙')
            for old,new in good.LEGACY_KEYS.items():
                self.assertEqual(good.materials({'materials':{old:3}},ws.materials),{good.mapping()[new]:3})
                with self.assertRaises(ValueError):
                    good.materials({'materials':{new:2,old:3}},ws.materials)
            goals = [{'name':'行秋','from':20,'to':40,'weapon':{'name':'星锋剑','from':1,'to':20}}]
            ws.update(goals=goals)
            self.assertEqual(offline.Workspace(Path(folder).resolve()).data['goals'],goals)

    def test_damaged_references_are_rejected(self):
        for damage in (
            lambda p:p['exp']['weapon'][0].pop(),
            lambda p:p['chars']['尼可']['talent'].pop(),
            lambda p:p['weapons']['银昼']['promote'][0]['items'].update(unknown=1),
            lambda p:p['good']['characters'].update(Nicole='达妮卡'),
            lambda p:p['chars']['尼可'].update(id=10000005),
            lambda p:p['weapons']['星锋剑']['promote'][0].update(mora=1),
            lambda p:p['costItems'].pop(next(iter(p['materials']))),
        ):
            data = deepcopy(game_data.overlay())
            damage(data)
            with self.assertRaises(ValueError):
                game_data.validate_overlay(data)

    def test_catalog(self):
        db = game_data.catalog()
        patch_data = game_data.overlay()
        for kind,rows in patch_data['schedules'].items():
            self.assertEqual(rows,offline.validate(rows,kind,db['chars'],datetime.now(timezone.utc)))
        self.assertEqual(db['chars']['尼可']['element'],'火元素')
        self.assertIn('法尔伽',db['chars'])
        for group in fetch_icons.index().values():
            for entry in group.values():
                self.assertTrue(fetch_icons.NAME.fullmatch(entry['file']),entry)
                path=fetch_icons.CACHE/entry['file']
                if path.exists(): self.assertTrue(fetch_icons.valid_png(path.read_bytes()),entry)
        for m in patch_data['materials'].values():
            self.assertIn(m['good'], good.mapping())

    def test_public_plans(self):
        for text,name,material,quantity in [
            ('我想把冰神升到90级','安娜丝塔夏','破碎的稳定锚',46),
            ('安娜丝塔夏 70→90','安娜丝塔夏','妖精绿艾',105),
            ('达尼卡 80→90','达妮卡','破损的燧石',20)]:
            result = service.engine(text=text)
            self.assertEqual(result['input']['goals'][0]['name'],name)
            gaps = {x['name']:x['need'] for x in result['report']['plan']['gaps']}
            self.assertEqual(gaps[material],quantity)
        for name,weapon,book,domain in [('冰之女皇','银昼','慈爱','凛雪帝皇'),('达妮卡','春潮','荣光','苍星军势')]:
            for condensed in (False,True):
                p = service.engine(text=name+'80→90天赋1/9/9武器'+weapon+'90',condensed=condensed)['report']['plan']
                gaps = {x['name']:x['need'] for x in p['gaps']}
                self.assertEqual([gaps[book+'·'+t] for t in update_data.TIERS[:3]],[6,42,44])
                self.assertEqual([gaps[domain+'·'+t] for t in update_data.TIERS],[5,14,14,6])
                items = [x for x in p['budget']['items'] if x.get('group') in (book,domain)]
                self.assertEqual([x['cost'] for x in items], [60 if condensed else 40]*2)
                self.assertEqual(p['budget']['total']['resin'],sum(x['runs']*x['cost'] for x in p['budget']['items']))
