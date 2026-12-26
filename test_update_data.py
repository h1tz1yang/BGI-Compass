"""Offline checks for the public overlay. Never contact the game or an API."""
from datetime import datetime, timezone
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import fetch_icons
import game_data
import good
import offline
import service
import update_data


class Safety(unittest.TestCase):
    def test_failed_download_preserves_snapshot(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder).resolve()/'public.json'
            path.write_bytes(b'original')
            with patch.object(update_data,'PUBLIC',path), \
                    patch.object(fetch_icons,'refresh',side_effect=OSError('offline')):
                with self.assertRaises(OSError):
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


@unittest.skipUnless(game_data.PUBLIC.exists(), '本机未运行公共数据更新')
class PublicData(unittest.TestCase):
    def test_catalog(self):
        db = game_data.catalog()
        patch_data = game_data.overlay()
        for kind,rows in patch_data['schedules'].items():
            self.assertEqual(rows,offline.validate(rows,kind,db['chars'],datetime.now(timezone.utc)))
        self.assertEqual(db['chars']['尼可']['element'],'火元素')
        self.assertIn('法尔伽',db['chars'])
        for group in fetch_icons.index().values():
            for entry in group.values():
                self.assertTrue(fetch_icons.valid_png((fetch_icons.CACHE/entry['file']).read_bytes()),entry)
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
