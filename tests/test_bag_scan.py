"""Inventory navigation fixtures. No desktop input, account data or live game."""
from contextlib import ExitStack
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

from src import desktop_app as desktop
from src import good_scanner as scan
from src import service
from tests.test_compass import sandbox
from tests.test_good_scanner import screen


def grid(columns=range(8), shift=0):
    raw = bytearray(480*270*4)
    for col in columns:
        x = 48+35*col
        for y in range(68+shift,76+shift):
            i = (480*y+x-15)*4
            raw[i:i+120] = bytes((222,230,234,255))*30
    return bytes(raw)


def header(tab='养成道具'):
    return screen(name='背包 / '+tab) + [dict(side='mora',y=250,text='1，023，456')]


def detail(title, count, tab='养成道具'):
    return header(tab) + screen(title,'持有数量：'+str(count),name='')


class BagTests(unittest.TestCase):
    def setUp(self):
        self.click = self.enterContext(patch.object(service,'scan_click'))
        self.scroll = self.enterContext(patch.object(service,'scan_scroll'))
        self.reader = self.enterContext(patch.object(scan,'BagReader')).return_value.__enter__.return_value

    def job(self, gaps=None):
        job = scan.BagScan(scan.bag_targets(gaps) if gaps is not None else None)
        job.stop.wait = lambda delay: job.stop.is_set()
        return job

    def test_normalized_grid_and_empty_slots(self):
        cells = scan.bag_grid(grid())
        self.assertEqual([p for p,_ in cells],[(188+140*i,224) for i in range(8)])
        for w,h in ((1920,1080),(2560,1440),(3840,2160)):
            for (x,y),_ in cells:
                self.assertEqual(service.scan_point((x,y),(w,h)),(round(x*w/1920),round(y*h/1080)))
        self.assertEqual(scan.bag_grid(grid([0,2,5])),[cells[i] for i in (0,2,5)])
        self.assertEqual(scan.bag_grid(grid([])),[])
        self.assertFalse(scan.same_grid(cells,scan.bag_grid(grid(shift=12))))
        with self.assertRaises(ValueError):
            service.scan_point((1880,1020),(1920,1080))

    def test_pc_anchors_split_numbers_and_capacity(self):
        rows = screen(name='养成道具') + [dict(side='capacity',y=46,text='背包容量 664/2000')]
        self.assertIn('养成道具',scan.bag_header(rows,'development'))
        with self.assertRaises(scan.MenuMissing):
            scan.bag_header(screen(name='养成道具'))
        with self.assertRaises(ValueError):
            scan.bag_header(rows,'materials')
        raw = bytearray(480*270*4)
        for col in range(8):
            for row in range(4):
                if row==3 and col>=5:
                    continue
                x = round(45+36.6*col)
                for y in range(61+44*row,68+44*row):
                    for u in range(x-15,x+15):
                        if abs(x-u)<5 and y%44 in range(19,23):
                            continue
                        i = (480*y+u)*4
                        raw[i:i+4] = bytes((219,229,235,255))
        cells = scan.bag_grid(raw)
        self.assertEqual(len(cells),29)
        self.assertEqual(cells[0][0],(180,192))
        self.assertEqual(cells[7][0],(1204,192))
        self.assertEqual(cells[-1][0],(764,720))
        for w,h in ((1920,1080),(2560,1440),(3840,2160)):
            self.assertEqual(service.scan_point('development',(w,h)),(round(.4*w),round(h*32/720)))
            self.assertEqual(service.scan_point('materials',(w,h)),(w//2,round(h*32/720)))

    def test_stuck_mid_page_is_not_an_endpoint(self):
        job = self.job()
        raw = bytearray(grid())
        for y in range(71,121):
            i = (480*y+322)*4
            raw[i:i+4] = bytes((181,192,191,255))
        self.assertEqual(scan.bag_scrollbar(raw),(71,120))
        self.reader.read.return_value = raw
        cells = job.grid(self.reader)
        for direction in ('top','down'):
            with self.assertRaisesRegex(ValueError,'滚轮可能未响应'):
                job.advance(self.reader,cells,direction)
        self.assertEqual(self.scroll.call_count,4)
        self.click.assert_not_called()

    def test_overlap_uses_motion_consensus_not_a_single_icon(self):
        first = [((180+i*146,368), (1<<40)-1) for i in range(8) if i!=3]
        after = [((180+i*146,312), (1<<20)-1 if i else 0) for i in range(8)]
        seen = scan.grid_overlap(first,after)
        self.assertEqual(seen,{point for point,_ in after if point[0]!=618})
        self.assertFalse(scan.grid_overlap(first,first))
        self.assertFalse(scan.grid_overlap(first,[(point,0) for point,_ in after]))
        with self.assertRaises(scan.MenuMissing):
            scan.BagScan(force=True).header(screen(name='养成道具'))

    def test_ignored_wheel_delayed_detail_and_uncertain_quantity(self):
        job = self.job([dict(category='character-exp',name='大英雄的经验',gap=1)])
        job.tab = 'development'
        first = [((188,224),1),((188,392),2**32-1)]
        second = [((188,224),2**32-1),((188,392),2)]
        job.grid = Mock(side_effect=[first,first,first,first,second])
        self.reader.read.side_effect = [header(),detail('大英雄的经验','2O'),detail('大英雄的经验',3),
                                        detail('冒险家的经验',3),header(),detail('大英雄的经验',25)]
        job.scan_tab(self.reader)
        self.assertEqual(self.click.call_count,3)
        self.assertEqual([item['quantity'] for item in job.items],[20,25])
        self.assertEqual(job.targets['development'],set())

    def test_mora_and_count_sources(self):
        self.assertEqual(scan.bag_count(header(),'mora'),(1023456,[]))
        self.assertEqual(scan.bag_quantity('摩拉：１２，３O４'),(12304,['quantity']))
        for text in ('1,23','12/30','UID12345','-20','1000000000'):
            self.assertIsNone(scan.bag_quantity(text))
        self.assertEqual(scan.bag_count(header()*2,'mora'),(None,[]))
        card = [dict(side='card',y=445,text='28')]
        self.assertEqual(scan.bag_detail(screen('大英雄的经验',name='')+card)['quantity'],28)
        conflict = scan.bag_detail(detail('大英雄的经验',45)+card)
        self.assertIsNone(conflict['quantity'])
        self.assertIn('quantity',conflict['review'])
        self.assertIsNone(scan.bag_detail(detail('未收录物品',45)))

    def test_overlap_and_bottom_no_repeat_ocr(self):
        job = self.job()
        job.tab = 'development'
        first = [((188,224),1),((188,392),65535)]
        second = [((188,224),65535),((188,392),2**33-1)]
        job.grid = Mock(side_effect=[first,first,first,second,second,second])
        self.reader.read.side_effect = [header(),detail('大英雄的经验',23),detail('流浪者的经验',5),
                                        header(),detail('冒险家的经验',10)]
        job.scan_tab(self.reader)
        self.assertEqual(self.click.call_count,3)
        self.assertEqual([c.args[1] for c in self.scroll.call_args_list],['top','top','down','down','down'])
        self.assertEqual([item['quantity'] for item in job.items],[23,5,10])

    def test_missing_early_stop_skips_specialties(self):
        job = self.job([dict(category='talent-book',name='天光·蓝色',gap=3),
                        dict(category='local-specialty',name='清心',gap=0)])
        self.reader.read.side_effect = [header(),grid(),grid(),grid(),header(),detail('大英雄的经验',5),
                                        detail('「天光」的指引',11)]
        job.collect()
        self.assertEqual(job.status()['tabs'],['development'])
        self.assertIn('提前',job.message)
        self.assertEqual([i['name'] for i in job.items],['「天光」的指引'])
        self.assertEqual(self.click.call_count,2)
        self.assertEqual(self.scroll.call_count,2)

    def test_specialties_and_mora_only(self):
        job = self.job([dict(category='local-specialty',name='清心',gap=2),dict(category='mora',name='摩拉',gap=1)])
        self.reader.read.side_effect = [header(),header('材料'),grid(),grid(),grid(),header('材料'),detail('清心',20,'材料')]
        job.collect()
        self.assertEqual(self.click.call_args_list[0].args[1],'materials')
        self.assertEqual([i['name'] for i in job.items],['摩拉','清心'])
        self.assertEqual(job.status(1)['observations'][0]['quantity'],20)

    def test_all_tabs_and_cancel(self):
        job = self.job()
        one = grid([0])
        self.reader.read.side_effect = [header(),one,one,one,header(),detail('大英雄的经验',3),one,one,
                                        header('材料'),one,one,one,header('材料'),detail('清心',4,'材料'),one,one]
        job.collect()
        self.assertEqual([i['name'] for i in job.items],['摩拉','大英雄的经验','清心'])
        self.assertIn('末页',job.message)
        self.click.reset_mock()
        job = self.job()
        def cancel(*args):
            job.finish('已取消')
            return detail('大英雄的经验',2)
        self.reader.read.side_effect = lambda mode,*args: (grid() if mode=='grid' else
                                                           header() if mode=='header' else cancel())
        job.collect()
        self.assertEqual([i['name'] for i in job.items],['摩拉'])
        self.assertEqual(self.click.call_count,1)

    def test_interrupted_scan_keeps_confirmed_values_and_retry_targets(self):
        targets = scan.bag_targets([dict(category='character-exp', name='大英雄的经验', gap=1),
                                    dict(category='character-exp', name='冒险家的经验', gap=1)])
        job = scan.BagScan(targets)
        job.stop.wait = lambda delay: job.stop.is_set()
        self.reader.read.side_effect = [header(), grid(), grid(), grid(), header(),
                                        detail('大英雄的经验',27), ValueError('识别中断')]
        with self.assertRaisesRegex(ValueError, '识别中断'):
            job.collect()
        job.finish('中断。')
        saved = job.status()['observations']
        self.assertEqual(saved, [dict(kind='material',name='大英雄的经验',quantity=27)])
        self.assertEqual(job.status(1)['observations'], [])
        self.assertIn('保留',job.message)
        retry = scan.BagScan(targets)
        self.assertEqual(retry.targets['development'], {'大英雄的经验','冒险家的经验'})
        retry.tab = 'development'
        retry.remember(saved[0])
        retry.remember(dict(saved[0],quantity=None,review=['quantity']))
        self.assertEqual(retry.items, saved)

    def test_partial_review_blank_never_replaces_confirmed_zero_or_other_inventory(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        desk = desktop.Desk(state_dir=root/'draft')
        old = {'琴':dict(level=70,talents=[6,7,8],weapon=dict(name='西风剑',level=60))}
        desk.workspace.update(owned={'摩拉':100,'清心':23},accountChars=old)
        zero = dict(name='摩拉',quantity=0)
        blank = dict(zero,quantity=None)
        for rows in ([zero,blank], [blank,zero]):
            _, parsed = scan.generate(rows, desk.workspace)
            self.assertEqual(parsed['items'], {'摩拉':0})
        with self.assertRaises(ValueError):
            scan.generate([zero,dict(zero,quantity=999)],desk.workspace)
        result = desk.action('good_generate',dict(rows=[zero,blank],baseRevision=desk.workspace_revision))
        self.assertEqual(result['owned'], {'摩拉':0,'清心':23})
        self.assertEqual(result['accountChars'],old)
        again = desk.action('good_generate',dict(rows=[dict(name='清心',quantity=9)],baseRevision=result['revision']))
        self.assertEqual(again['owned'], {'摩拉':0,'清心':9})
        self.assertEqual(again['accountChars'],old)

    def test_preflight_and_permission_failure(self):
        job = self.job()
        self.reader.read.return_value = screen(name='角色')
        with self.assertRaisesRegex(ValueError,'未确认背包'):
            job.collect()
        self.click.assert_not_called()
        self.scroll.assert_not_called()
        self.reader.read.side_effect = [header(),grid()]
        self.scroll.side_effect = ValueError('UIPI')
        with self.assertRaisesRegex(ValueError,'UIPI'):
            job.collect()
        self.assertEqual(job.items[0]['name'],'摩拉')
        self.click.assert_not_called()

    def test_require_unambiguous_bag_tab_before_input(self):
        for title in ('背包','背包 / 武器','背包容量不足','背包 / 材料 / 养成道具','未打开背包 / 材料'):
            self.reader.read.return_value = screen(name=title)
            with self.subTest(title=title), self.assertRaisesRegex(ValueError,'未确认背包'):
                self.job().collect()
        self.click.assert_not_called()
        self.scroll.assert_not_called()

    def test_two_empty_bag_tabs_stop_without_claiming_completion(self):
        one = grid([0])
        for first in ([grid([])], [one,one,one,header(),detail('未收录物品',1),one,one]):
            job = self.job()
            self.reader.read.side_effect = [header(),*first,header('材料'),grid([])]
            job.collect()
            self.assertTrue(job.stop.is_set())
            self.assertIn('连续两个', job.message)
            self.assertNotIn('末页', job.message)
            self.assertEqual([item['name'] for item in job.items], ['摩拉'])

    def test_empty_tab_and_stale_detail(self):
        job = self.job()
        self.reader.read.side_effect = [header(),grid([]),header('材料'),grid([0]),grid([0]),grid([0]),
                                        header('材料'),detail('清心',24,'材料'),grid([0]),grid([0])]
        job.collect()
        self.assertIn('未定位到网格',job.message)
        self.assertEqual(job.items[-1]['name'],'清心')
        job = self.job()
        self.reader.read.side_effect = [header(),grid(),grid(),grid(),header(),detail('大英雄的经验',23),
                                        detail('大英雄的经验',77),detail('大英雄的经验',77)]
        with self.assertRaisesRegex(ValueError,'详情未切换'):
            job.collect()
        self.assertEqual(job.items[-1]['quantity'],23)


class Commands(unittest.TestCase):
    def input_user(self):
        user = Mock()
        user.SetThreadDpiAwarenessContext.return_value = 1
        user.WindowFromPoint.return_value = 7
        user.GetSystemMetrics.side_effect = lambda key: {76:0,77:0,78:1920,79:1080}[key]
        user.GetAsyncKeyState.return_value = 0
        self.enterContext(patch.object(service.ctypes.windll,'user32',user))
        self.enterContext(patch.object(service,'client_size',return_value=(1920,1080)))
        self.enterContext(patch.object(service,'scan_foreground',return_value=True))
        return user

    def test_rejected_input_offers_admin_without_automatically_elevating(self):
        user = self.input_user()
        user.SendInput.return_value = 0
        for job in (scan.AutoScan(), scan.BagScan()):
            lock = threading.Lock()
            lock.acquire()
            with patch.object(service, 'windows', return_value={'hwnd':7}), \
                    patch.object(service, 'frame_source'), patch.object(service, 'is_admin', return_value=False), \
                    patch.object(service, 'relaunch_admin') as relaunch, \
                    patch.object(job, 'collect', side_effect=lambda: job.move('level')):
                job.run(lock)
            relaunch.assert_not_called()
            self.assertTrue(job.status()['canRelaunchAdmin'])
            self.assertIn('以管理员重启', job.status()['message'])
            self.assertIn('手动翻页', job.status()['message'])
        self.assertEqual(user.SendInput.call_count, 2)

    def test_partial_click_only_releases_injected_down(self):
        user = self.input_user()
        for sent in (0,1,2,3):
            with self.subTest(sent=sent):
                job = scan.AutoScan()
                user.SendInput.reset_mock()
                user.SendInput.side_effect = [sent,1]
                if sent == 3:
                    service.scan_click(7,'level',job.stop)
                else:
                    with self.assertRaisesRegex(ValueError,'UIPI'):
                        service.scan_click(7,'level',job.stop)
                self.assertEqual(user.SendInput.call_count, 2 if sent==2 else 1)
                if sent==2:
                    count, events, size = user.SendInput.call_args.args
                    self.assertEqual((count,len(events),events[0].mouse.flags),(1,1,4))
        user.SendInput.side_effect = [2,0]
        with self.assertRaisesRegex(ValueError,'手动'):
            service.scan_click(7,'level',job.stop)

    def test_recent_or_held_stop_key_latched_and_rechecked_before_input(self):
        user = self.input_user()
        for key in (0x1B,0x7B):
            for bits in (1, -32768):
                with self.subTest(key=key,bits=bits):
                    job = scan.AutoScan()
                    user.GetAsyncKeyState.side_effect = lambda code: bits if code==key else 0
                    self.assertTrue(service.scan_key())
                    with self.assertRaisesRegex(ValueError,'取消'):
                        service.scan_click(7,'weapon',job.stop)
                    with self.assertRaisesRegex(ValueError,'取消'):
                        service.scan_scroll(7,'top',job.stop)
                    job.deadline = 0
                    job.guard()
                    self.assertIn('Esc', job.message)
                    user.GetAsyncKeyState.side_effect = None
                    self.assertFalse(job.move('next'))
        user.SendInput.assert_not_called()

    def test_wheel_detents_recheck_stop_between_inputs(self):
        user = self.input_user()
        user.SendInput.return_value = 2
        job = scan.BagScan()
        service.scan_scroll(7,'down',job.stop)
        self.assertEqual(user.SendInput.call_count,3)
        for call in user.SendInput.call_args_list:
            self.assertEqual(service.ctypes.c_int32(call.args[1][1].mouse.data).value,-120)
        user.SendInput.reset_mock()
        user.SendInput.side_effect = lambda *args: job.stop.set() or 2
        service.scan_scroll(7,'top',job.stop)
        user.SendInput.assert_called_once()

    def test_scroll_obeys_foreground_keys_and_uipi(self):
        user = Mock()
        user.SetThreadDpiAwarenessContext.return_value = 1
        user.WindowFromPoint.return_value = 7
        user.GetSystemMetrics.side_effect = lambda key: {76:0,77:0,78:1920,79:1080}[key]
        user.SendInput.return_value = 0
        job = scan.BagScan()
        with patch.object(service.ctypes.windll,'user32',user), \
                patch.object(service,'client_size',return_value=(1920,1080)), \
                patch.object(service,'scan_foreground',return_value=False) as focus, \
                patch.object(service,'scan_key',return_value=False) as key:
            with self.assertRaisesRegex(ValueError,'切出'):
                service.scan_scroll(7,'down',job.stop)
            focus.return_value = True
            key.return_value = True
            with self.assertRaisesRegex(ValueError,'取消'):
                service.scan_scroll(7,'down',job.stop)
            user.SendInput.assert_not_called()
            key.return_value = False
            with self.assertRaisesRegex(ValueError,'UIPI'):
                service.scan_scroll(7,'down',job.stop)
            user.SendInput.assert_called_once()
            events = user.SendInput.call_args.args[1]
            self.assertEqual(len(events),2)
            self.assertEqual(events[1].mouse.flags,0x0800)
            self.assertEqual(service.ctypes.c_int32(events[1].mouse.data).value,-120)

    def test_local_intents_and_strict_api(self):
        sandbox(self.enterContext(ExitStack()))
        desk = desktop.Desk()
        for text,action in [('自动扫描背包','scanBag'),('扫描材料','scanBag'),('只扫缺的材料','scanMissingBag'),
                            ('仅扫当前目标缺的材料','scanMissingBag'),('扫描全部材料','scanAllBag'),
                            ('手动扫描背包','manualScan')]:
            self.assertEqual(desk.parse_nl(text)['actions'],[dict(type=action)])
        for body in [dict(mode='bag',missingOnly=1),dict(mode='bag',missingOnly=False,x=40),
                     dict(mode='bag',missingOnly=True),dict(mode='other',missingOnly=False)]:
            with self.assertRaises(ValueError):
                desk.action('auto_start',body)
        self.assertIsNone(desk.auto_scan)
        desk.workspace.update(goals=[{'name':'香菱','from':60,'to':90}],owned={'绝云椒椒':999})
        with patch.object(scan.BagScan,'run'):
            status = desk.action('auto_start',dict(mode='bag',missingOnly=True))
        self.assertTrue(status['missingOnly'])
        self.assertEqual(status['tabs'],['development'])
        desk.action('auto_cancel',dict(offset=0))


if __name__=='__main__':
    unittest.main()
