"""No live game frames, user folders, network or saved account."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import good
import good_scanner as scan
import offline
import service


def screen(*texts, name='水元素 / 芙宁娜'):
    return [dict(side='left',y=50,text=name)] + [
        dict(side='right',y=130+65*i,text=text) for i,text in enumerate(texts)]


class Scanner(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.ws = offline.Workspace(Path(tmp).resolve()/'draft')
        self.row = dict(name='芙宁娜',level=80,cap=90,talents=[6,8,9],constellation=1,
                        weapon='西风剑',weaponLevel=70,weaponCap=80,refinement=3,lock=True)

    def test_tabs_and_unknown_names(self):
        self.assertEqual(scan.extract(screen('芙宁娜','等 级 ８０／９０')),
                         dict(kind='level',name='芙宁娜',level=80,cap=90))
        self.assertEqual(scan.extract(screen('西风剑','Lv.70/80','精炼3阶')),
                         dict(kind='weapon',name='芙宁娜',weapon='西风剑',level=70,cap=80,refinement=3))
        self.assertEqual(scan.extract(screen('普通攻击·独舞之邀','Lv.6','Lv.8','Lv.9','Lv.1')),
                         dict(kind='talent',name='芙宁娜',talents=[6,8,9]))
        self.assertIsNone(scan.extract(screen('西风剑','Lv.70/80',name='')))
        self.assertIsNone(scan.extract(screen('琴','等级80/90')))
        self.assertIsNone(scan.extract(screen('普通攻击','Lv.6','Lv.8')))
        self.assertIsNone(scan.extract(screen('芙宁娜','生命值 12345')))

    def test_inventory_exact_grade_and_missing_quantity(self):
        self.assertEqual(scan.extract(screen('「天光」的指引','持有数量：38',name='背包')),
                         dict(kind='material',name='「天光」的指引',quantity=38))
        self.assertIsNone(scan.extract(screen('大英难的经验',name='背包')))
        self.assertIsNone(scan.extract(screen('大英雄的经验','123',name='背包'))['quantity'])
        self.assertEqual(set(good.display_keys().values()),set(good.mapping()))

    def test_good_roundtrip(self):
        data, result = scan.generate([self.row,dict(name='「天光」的指引',quantity=38)], self.ws)
        self.assertEqual(data['format'],'GOOD')
        self.assertEqual(data['version'],1)
        self.assertEqual(data['characters'],[dict(key='Furina',level=80,ascension=6,
                         talent=dict(auto=6,skill=8,burst=9),constellation=1)])
        self.assertEqual(data['weapons'],[dict(key='FavoniusSword',level=70,ascension=5,
                         refinement=3,lock=True,location='Furina')])
        self.assertEqual(data['materials'],dict(GuideToLight=38))
        self.assertEqual(result['items'],{'天光·蓝色':38})
        self.assertEqual(result['accountChars']['芙宁娜']['weapon']['name'],'西风剑')
        self.assertFalse(self.ws.data['accountChars'])

    def test_no_defaults_or_overcap_talents(self):
        for change in [dict(level=70),dict(constellation=None),dict(lock=0),dict(talents=[1,12,3]),
                       dict(weapon='渔获'),dict(weaponCap=None),dict(refinement=0),dict(cap=True)]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                scan.generate([{**self.row,**change}],self.ws)
        for rows in [[],[self.row,self.row],[dict(name='摩拉',quantity=None)],
                     [dict(name='未知',quantity=1)],[dict(name='摩拉',quantity=-1)]]:
            with self.assertRaises(ValueError):
                scan.generate(rows,self.ws)

    def test_capture_never_returns_raw_frame_or_unknown_text(self):
        for size in [(1280,720),(1920,1080),(2560,1440),(3840,2160),(5120,2880)]:
            with patch.object(service,'windows',return_value=dict(pid=4,hwnd=10,sid='mock',
                              runningPath=str(self.ws.path.parent/'BetterGI.exe'))), \
                 patch.object(service.onboarding,'installations',return_value=(self.ws.path.parent,None)), \
                 patch.object(service,'game_info',return_value=(size,2)), \
                 patch.object(service.ctypes.windll.user32,'IsIconic',return_value=0), \
                 patch.object(service,'engine',side_effect=[dict(processId=4,gameAttached=True),
                              dict(image='synthetic')]) as ipc, \
                 patch.object(scan,'recognize',return_value=screen('unknown')) as ocr:
                self.assertEqual(scan.capture(),dict(observation=None))
                ocr.assert_called_once_with('synthetic')
                self.assertEqual(ipc.call_args.kwargs,dict(op='ipc',sid='mock',frame=True))

    def test_unavailable_and_unsupported(self):
        for code, message in [('PIPE_DISCONNECTED','已断开'),('PIPE_REJECTED','只读截图')]:
            with patch.object(service,'read_frame',side_effect=service.Failure(code)), \
                 patch.object(scan,'recognize') as ocr, self.assertRaisesRegex(ValueError,message):
                scan.capture()
            ocr.assert_not_called()
        with patch.object(scan.subprocess,'run') as run:
            run.return_value.returncode = 3
            with self.assertRaisesRegex(ValueError,'简体中文 OCR'):
                scan.recognize('synthetic')


if __name__ == '__main__':
    unittest.main()
