"""No live game frames, user folders, network or saved account."""
import json
from pathlib import Path
import subprocess
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

from src import desktop_app as desktop
from src import good
from src import good_import
from src import good_scanner as scan
from src import offline
from src import service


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
        self.assertEqual(scan.extract(screen('西风剑','Lv，70/80','精炼3阶')),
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
        self.assertEqual(scan.extract(screen('大英难的经验',name='背包')),
                         dict(kind='material',name='大英雄的经验',quantity=None,review=['name']))
        self.assertIsNone(scan.extract(screen('大英雄的经验','123',name='背包'))['quantity'])
        self.assertEqual(set(good.display_keys().values()),set(good.mapping()))

    def test_corrections_are_local_and_reviewable(self):
        for typo in ('大英难的经验','大英雎的经验'):
            self.assertEqual(scan.extract(screen('【'+typo+'】。','持有数量：　l，ＯＳＯ',name='背包')),
                             dict(kind='material',name='大英雄的经验',quantity=1050,review=['name','quantity']))
        item = scan.extract(screen('西凤剑','Ｌｖ．７Ｏ／８Ｏ','精炼S阶',name='水元素 / 芙宁那'))
        self.assertEqual((item['name'],item['weapon'],item['level'],item['cap'],item['refinement']),
                         ('芙宁娜','西风剑',70,80,5))
        self.assertCountEqual(item['review'],['name','weapon','weaponLevel','weaponCap','refinement'])
        self.assertEqual(scan.extract(screen('芙　宁那！','等级：8O/90')),
                         dict(kind='level',name='芙宁娜',level=80,cap=90,review=['level','name']))
        item = scan.extract(screen('普通攻击','Lv.lO','Lv.12','Lv.0','Lv.9'))
        self.assertEqual(item['talents'],[10,None,None])
        self.assertEqual(item['review'],['talent0'])

    def test_ambiguous_short_unknown_and_other_grades_are_rejected(self):
        for text in ('谧林涓露的木符','大英难的经','大英难的经念','精锻用良矿','精锻用杂矿','「风土」的指引'):
            with self.subTest(text=text):
                self.assertIsNone(scan.extract(screen(text,'数量10',name='背包')))
        self.assertIsNone(scan.title(['芙宁甲'],['芙宁娜']))
        self.assertIsNone(scan.title(['雷凤'],['雷风']))
        self.assertIsNone(scan.title(['西凤剑','西凤长枪'],['西风剑','西风长枪']))
        self.assertIsNone(scan.title(['芙宁娜','琴'],['芙宁娜','琴']))
        self.assertIsNone(scan.extract(screen('芙宁娜','等级80/90')+[dict(side='left',y=90,text='琴')]))
        self.assertEqual(scan.title(['西风剑'],['西风剑','西凤剑']),'西风剑')

    def test_no_truncated_numbers_or_impossible_caps(self):
        for text in ('0/20','91/90','60/90','70/60','80/85','100/90','80/900','80/90.5','8O/9S'):
            self.assertIsNone(scan.extract(screen('芙宁娜','Lv.'+text)))
        for text in ('-1','12.4','123,45','1000000000','999999999O','35万'):
            self.assertIsNone(scan.extract(screen('摩拉','数量'+text,name='背包'))['quantity'])
        self.assertNotIn('refinement',scan.extract(screen('西风剑','Lv.70/80','精炼12阶')))
        for cap in (80,90):
            self.assertEqual(scan.extract(screen('芙宁娜',f'等级80/{cap}'))['cap'],cap)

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
        raw = json.dumps(data,ensure_ascii=False,indent=2).encode()
        parsed = good_import.parse(raw,self.ws)
        self.assertEqual(parsed,result)
        self.assertEqual(parsed['reviewRows'],[self.row,dict(name='「天光」的指引',quantity=38)])
        self.assertEqual(scan.generate(parsed['reviewRows'],self.ws)[0],data)

    def test_roundtrip_catalog_and_ascension_boundaries(self):
        rows = [dict(name=name,quantity=i) for i,name in enumerate(good.display_keys())]
        data, parsed = scan.generate(rows,self.ws)
        self.assertEqual(len(parsed['items']),len(rows))
        self.assertEqual(scan.generate(parsed['reviewRows'],self.ws)[0],data)
        for stage,cap in enumerate(scan.CAPS):
            for level in (scan.CAPS[stage-1] if stage else 1,cap):
                row = dict(self.row,level=level,cap=cap,weaponLevel=level,weaponCap=cap,
                           constellation=0,lock=False,talents=[1,1,1])
                snapshot, parsed = scan.generate([row],self.ws)
                self.assertEqual(parsed['reviewRows'],[row])
                self.assertEqual(snapshot['weapons'][0]['ascension'],stage)
                self.assertEqual(scan.generate(parsed['reviewRows'],self.ws)[0],snapshot)

    def test_import_rejects_inconsistent_good_fields(self):
        for group,key,value in [('characters','ascension',4),('characters','constellation',7),
                                ('weapons','ascension',6),('weapons','lock',0),('weapons','refinement',6)]:
            data,_ = scan.generate([self.row],self.ws)
            data[group][0][key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                good_import.parse(json.dumps(data).encode(),self.ws)

    def test_all_catalog_characters_and_weapons_roundtrip(self):
        players = [dict(name=n,level=90,cap=90,constellation=6,talents=[10,10,10])
                   for n in self.ws.chars]
        data, parsed = scan.generate(players,self.ws)
        self.assertEqual(scan.generate(parsed['reviewRows'],self.ws)[0],data)
        by_type = {v['weapon']:n for n,v in self.ws.chars.items()}
        for weapon,info in self.ws.weapons.items():
            with self.subTest(weapon=weapon):
                row = dict(self.row,name=by_type[info['type']],weapon=weapon)
                data, parsed = scan.generate([row],self.ws)
                self.assertEqual(parsed['reviewRows'],[row])
                self.assertEqual(scan.generate(parsed['reviewRows'],self.ws)[0],data)

    def test_skip_only_consecutive_identical_frames_and_retry_after_error(self):
        cache = {}
        frames = [dict(image=image) for image in ('first','first','second','second','first')]
        level = screen('芙宁娜','等级80/90')
        with patch.object(service,'read_frame',side_effect=frames), patch.object(
                scan,'recognize',side_effect=[level,ValueError('timeout'),screen('unknown'),level]) as ocr:
            first = scan.capture(cache)
            self.assertEqual(scan.capture(cache),dict(first,duplicate=True))
            self.assertEqual(ocr.call_count,1)
            with self.assertRaises(ValueError):
                scan.capture(cache)
            self.assertEqual(scan.capture(cache),dict(observation=None))
            self.assertEqual(scan.capture(cache),first)
            self.assertEqual(ocr.call_count,4)
        self.assertEqual(set(cache),{'digest','observation'})
        self.assertNotIn('first',repr(cache))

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
        proc = Mock()
        proc.stdout.readline.return_value = b''
        proc.wait.return_value = 3
        with patch.object(scan.subprocess,'Popen',return_value=proc) as launch:
            with self.assertRaisesRegex(ValueError,'简体中文 OCR'):
                scan.recognize('synthetic')
            launch.assert_called_once()

    def test_worker_reuses_engine_and_restarts_after_failure(self):
        first, second = Mock(), Mock()
        line = b'{"rows":[]}\n'
        first.stdout.readline.side_effect = [line,line,b'broken\n']
        second.stdout.readline.return_value = line
        first.poll.return_value = second.poll.return_value = None
        worker = scan.OCRWorker()
        with patch.object(scan.subprocess,'Popen',side_effect=[first,second]) as launch, worker.bind():
            self.assertEqual(scan.recognize('one'),[])
            self.assertEqual(scan.recognize('two'),[])
            self.assertEqual(launch.call_count,1)
            self.assertEqual(scan.recognize('three'),[])
            self.assertEqual(launch.call_count,2)
            self.assertEqual(second.stdin.write.call_args.args[0],b'frame|0|0|three\n')
            worker.close()
        for proc in (first,second):
            proc.kill.assert_called_once()
            proc.stdin.close.assert_called_once()
            proc.stdout.close.assert_called_once()

    def test_worker_cancel_and_timeout_during_read(self):
        for cancel in (True,False):
            worker = scan.OCRWorker(timeout=.05)
            blocked, replacement = Mock(), Mock()
            killed = threading.Event()
            def stall(limit):
                if cancel:
                    worker.stop.set()
                self.assertTrue(killed.wait(2))
                return b''
            blocked.stdout.readline.side_effect = stall
            blocked.kill.side_effect = killed.set
            blocked.poll.return_value = 1
            replacement.stdout.readline.return_value = b'{"rows":[]}\n'
            with patch.object(scan.subprocess,'Popen',side_effect=[blocked,replacement]) as launch:
                if cancel:
                    with self.assertRaisesRegex(ValueError,'停止'):
                        worker.request('abc')
                    self.assertIsNone(worker.proc)
                    launch.assert_called_once()
                else:
                    self.assertEqual(worker.request('abc'),dict(rows=[]))
                    self.assertEqual(launch.call_count,2)
                worker.close()
            blocked.kill.assert_called_once()
            blocked.stdout.close.assert_called_once()

    def test_worker_reaps_idle_crash_and_broken_cleanup_before_restart(self):
        stale, fresh = Mock(), Mock()
        stale.stdout.readline.return_value = fresh.stdout.readline.return_value = b'{"rows":[]}\n'
        stale.poll.return_value = 9
        stale.wait.side_effect = [subprocess.TimeoutExpired('ocr', 2), 9]
        stale.kill.side_effect = ProcessLookupError()
        stale.stdin.close.side_effect = BrokenPipeError()
        fresh.poll.return_value = None
        worker = scan.OCRWorker()
        with patch.object(scan.subprocess,'Popen',side_effect=[stale,fresh]) as launch:
            worker.request('one')
            self.assertEqual(worker.request('two'), {'rows':[]})
            worker.close()
            worker.close()
        self.assertEqual(launch.call_count, 2)
        stale.stdin.write.assert_called_once_with(b'frame|0|0|one\n')
        self.assertEqual(stale.wait.call_count, 2)
        for proc in (stale, fresh):
            proc.stdout.close.assert_called_once()
            proc.stdin.close.assert_called_once()
        fresh.kill.assert_called_once()

    def test_worker_timeout_during_write_rejects_late_reply(self):
        blocked, fresh = Mock(), Mock()
        killed = threading.Event()
        blocked.stdin.write.side_effect = lambda _: self.assertTrue(killed.wait(2))
        blocked.kill.side_effect = killed.set
        blocked.stdout.readline.return_value = b'{"rows":[{"text":"stale","side":"left","y":0}]}\n'
        fresh.stdout.readline.return_value = b'{"rows":[]}\n'
        worker = scan.OCRWorker(timeout=.05)
        with patch.object(scan.subprocess,'Popen',side_effect=[blocked,fresh]):
            self.assertEqual(worker.request('one'), {'rows':[]})
            worker.close()
        self.assertEqual(blocked.stdin.write.call_args, fresh.stdin.write.call_args)
        blocked.wait.assert_called_once()
        blocked.stdout.close.assert_called_once()

    def test_worker_close_interrupts_active_read_without_respawn(self):
        worker = scan.OCRWorker()
        proc = Mock()
        reading, killed = threading.Event(), threading.Event()
        proc.kill.side_effect = killed.set
        proc.poll.side_effect = lambda: 1 if killed.is_set() else None
        def read(limit):
            reading.set()
            self.assertTrue(killed.wait(2))
            return b''
        proc.stdout.readline.side_effect = read
        stopped = []
        def run():
            try:
                worker.request('one')
            except ValueError as exc:
                stopped.append(str(exc))
        with patch.object(scan.subprocess,'Popen',return_value=proc) as launch:
            thread = threading.Thread(target=run)
            thread.start()
            self.assertTrue(reading.wait(2))
            worker.close()
            thread.join(2)
        self.assertFalse(thread.is_alive())
        self.assertEqual(stopped,['已停止扫描。'])
        launch.assert_called_once()
        proc.kill.assert_called_once()
        proc.wait.assert_called_once()
        proc.stdout.close.assert_called_once()

    def test_worker_protocol_errors_retry_once_and_close_both_processes(self):
        for mode, bad in [('grid',b'YQ==\n'), ('frame',b'{"rows":[],"strip":123}\n'),
                          ('frame',b'{"rows":[{"text":3,"side":"left","y":0}]}\n'),
                          ('header',b'[{"text":"ok","side":"left","y":true}]\n'),
                          ('detail',b'['*1500+b']'*1500+b'\n')]:
            pair = [Mock(),Mock()]
            for proc in pair:
                proc.poll.return_value = None
                proc.stdout.readline.return_value = bad
            worker = scan.OCRWorker()
            with self.subTest(mode=mode), patch.object(scan.subprocess,'Popen',side_effect=pair) as launch:
                with self.assertRaisesRegex(ValueError,'已重试'):
                    worker.request('abc', mode)
                self.assertIsNone(worker.proc)
                self.assertEqual(launch.call_count, 2)
                for proc in pair:
                    proc.kill.assert_called_once()
                    proc.wait.assert_called_once()
                    proc.stdin.close.assert_called_once()
                    proc.stdout.close.assert_called_once()

    def test_character_interrupted_on_first_tab_keeps_snapshot_and_offsets(self):
        job = scan.AutoScan()
        first = dict(kind='talent', name=self.row['name'], talents=[6,None,9])
        with patch.object(job, 'frame', side_effect=[first,ValueError('中断')]), \
                patch.object(job,'move',return_value=True), self.assertRaisesRegex(ValueError,'中断'):
            job.collect()
        status = job.status()
        self.assertEqual(status['observations'], [first])
        status['observations'][0]['talents'][0] = 1
        job.finish('已取消。')
        job.remember(dict(kind='level', name='琴', level=70, cap=80))
        self.assertEqual(job.status()['observations'], [first])
        self.assertEqual(job.status(1)['observations'], [])
        self.assertIn('保留', job.status()['message'])

    def test_character_review_joins_complementary_fragments_without_overwrite(self):
        first = dict(self.row, talents=[6,None,9], lock=False, constellation=0)
        second = dict(name=first['name'], talents=[None,8,None])
        complete = dict(self.row, lock=False, constellation=0)
        for rows in ([first, second], [second, first], [complete, second]):
            snapshot, parsed = scan.generate(rows, self.ws)
            self.assertEqual(parsed['reviewRows'], [complete])
            self.assertFalse(snapshot['weapons'][0]['lock'])
        self.assertEqual(first['talents'], [6,None,9])
        for conflict in (dict(weapon='祭礼剑'),dict(level=1),dict(talents=[9,None,None]),dict(lock=0)):
            with self.assertRaises(ValueError):
                scan.generate([complete,dict(conflict, name=first['name'])], self.ws)
        self.assertFalse(self.ws.data['accountChars'])

    def test_rescan_only_commits_reviewed_fields_and_preserves_saved_equipment(self):
        desk = desktop.Desk(state_dir=self.ws.path.parent)
        saved = desk.action('good_generate',dict(rows=[self.row,dict(name='清心',quantity=25)],
                                                baseRevision=desk.workspace_revision))
        prior = saved['accountChars']['芙宁娜']
        part = dict(name='芙宁娜',level=81,cap=90,constellation=1,talents=[6,None,9])
        with self.assertRaises(ValueError):
            desk.action('good_generate',dict(rows=[part],baseRevision=saved['revision']))
        self.assertEqual(desk.workspace.data['accountChars']['芙宁娜'], prior)
        rows = [part,dict(name='芙宁娜',talents=[None,9,None])]
        updated = desk.action('good_generate',dict(rows=rows,baseRevision=saved['revision']))
        self.assertEqual(updated['accountChars']['芙宁娜'], dict(prior,level=81,talents=[6,9,9]))
        self.assertEqual(updated['snapshot']['weapons'],[])
        self.assertEqual(updated['owned'],{'清心':25})
        reverted = desk.action('sync_undo',dict(token=updated['undo']))
        self.assertEqual(reverted['accountChars'], saved['accountChars'])

    def test_character_menu_retry_force_and_stop(self):
        missing = screen('芙宁娜','等级 80/90')
        ok = missing + [dict(side='left',y=140,text='属性'),dict(side='left',y=240,text='武器')]
        job = scan.AutoScan()
        job.stop.wait = lambda delay: False
        with patch.object(service,'read_frame',return_value=dict(image='test')), \
                patch.object(scan,'recognize',side_effect=[missing,missing,ok,missing,missing,missing,missing]) as ocr, \
                patch.object(service,'scan_click') as click:
            self.assertEqual(job.preflight(job.frame)['name'],'芙宁娜')
            self.assertEqual(ocr.call_count,3)
            with self.assertRaisesRegex(ValueError,'未确认到角色/背包菜单'):
                job.collect()
            self.assertEqual(ocr.call_count,6)
            forced = scan.AutoScan(force=True)
            self.assertEqual(forced.preflight(forced.frame)['name'],'芙宁娜')
            forced.finish('已取消')
            self.assertFalse(forced.move('next'))
            click.assert_not_called()

    def test_bag_menu_retry_and_force(self):
        job = scan.BagScan()
        job.stop.wait = lambda delay: False
        with patch.object(scan,'BagReader') as cls, patch.object(service,'scan_click') as click:
            read = cls.return_value.__enter__.return_value.read
            read.return_value = screen(name='未知页面')
            with self.assertRaisesRegex(ValueError,'未确认到角色/背包菜单'):
                job.collect()
            self.assertEqual(read.call_count,3)
            click.assert_not_called()
            forced = scan.BagScan(force=True)
            self.assertEqual(forced.header([]),'')
            with self.assertRaisesRegex(ValueError,'未确认「材料」'):
                forced.header(screen(name='背包 / 养成道具'),'materials')


if __name__ == '__main__':
    unittest.main()
