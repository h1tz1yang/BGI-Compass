"""Isolated OCR, navigation, subscription and command-center acceptance tests."""
from contextlib import ExitStack
import hashlib
import io
import json
import math
import subprocess
import sys
import threading
import unittest
from unittest.mock import patch

from src.resources import TESTS_DIR
from src import ai_planner
from src import desktop_app as desktop
from src import fight_config as fight
from src import script_repo
from src import good_scanner as scan
from src import onboarding
from src import service
from tests.test_compass import sandbox, write, ROSTER, ROUTE
from tests.test_good_scanner import screen
from tests.test_bag_scan import grid, header, detail
from tests.test_ui import fixture


def tabs(name):
    return [dict(kind='level', name=name, level=80, cap=90),
            dict(kind='weapon', name=name, level=90, cap=90, weapon='西风剑', refinement=3, lock=True),
            dict(kind='constellation', name=name, constellation=2),
            dict(kind='talent', name=name, talents=[6,8,9])]


class ScannerTests(unittest.TestCase):
    def test_wait_for_game_then_scan_both_modes(self):
        for job in (scan.AutoScan(), scan.BagScan()):
            lock = threading.Lock()
            lock.acquire()
            messages = []
            def wait(delay):
                self.assertAlmostEqual(delay, .2)
                self.assertIsNone(job.hwnd)
                messages.append(job.status()['message'])
                return False
            with patch.object(service, 'windows', return_value={'hwnd':7}), \
                    patch.object(service, 'frame_source'), patch.object(job, 'guard'), \
                    patch.object(service.ctypes.windll, 'user32') as user, \
                    patch.object(service, 'scan_foreground', side_effect=[False, False, False, True]), \
                    patch.object(job.stop, 'wait', side_effect=wait), \
                    patch.object(job, 'collect', side_effect=lambda: self.assertEqual(job.status()['message'], '')) as collect:
                job.run(lock)
            user.SetForegroundWindow.assert_called_once()
            user.FlashWindow.assert_called_once()
            self.assertEqual(messages, ['请切到原神窗口，检测到后自动开始（剩余 15 秒）']*2)
            self.assertEqual(job.hwnd, 7)
            collect.assert_called_once()
            self.assertFalse(lock.locked())

    def test_focus_timeout_countdown_and_admin_offer(self):
        for admin in (False, True):
            job = scan.AutoScan()
            lock = threading.Lock()
            lock.acquire()
            messages = []
            with patch.object(service, 'windows', return_value={'hwnd':7}), \
                    patch.object(service, 'frame_source'), patch.object(job, 'guard'), \
                    patch.object(service.ctypes.windll, 'user32'), \
                    patch.object(service, 'scan_foreground', return_value=False), \
                    patch.object(service, 'is_admin', return_value=admin), \
                    patch.object(service, 'time') as clock, patch.object(job, 'collect') as collect, \
                    patch.object(job.stop, 'wait', side_effect=lambda _: messages.append(job.status()['message'])):
                clock.monotonic.side_effect = [0] + [i/5 for i in range(76)]
                job.run(lock)
            self.assertEqual(len(messages), 75)
            self.assertIn('剩余 1 秒', messages[-1])
            self.assertIn('超时', job.status()['message'])
            self.assertEqual(job.status()['canRelaunchAdmin'], not admin)
            collect.assert_not_called()

    def test_cancel_during_focus_wait(self):
        job = scan.BagScan()
        lock = threading.Lock()
        lock.acquire()
        with patch.object(service, 'windows', return_value={'hwnd':7}), \
                patch.object(service, 'frame_source'), patch.object(job, 'guard'), \
                patch.object(service.ctypes.windll, 'user32'), \
                patch.object(service, 'scan_foreground', return_value=False), \
                patch.object(job.stop, 'wait', side_effect=lambda _: job.finish('已取消') or True), \
                patch.object(job, 'collect') as collect:
            job.run(lock)
        collect.assert_not_called()
        self.assertEqual(job.status()['message'], '已取消')
        self.assertFalse(job.status()['canRelaunchAdmin'])

    def test_character_menu_required_even_for_valid_level(self):
        rows = screen('芙宁娜', '等级 80 / 90')
        self.assertEqual(scan.extract(rows)['kind'], 'level')
        with patch.object(service, 'read_frame', return_value={'image':'mock'}), \
                patch.object(scan, 'recognize', return_value=rows), patch.object(service, 'scan_click') as click:
            for label in (None, '属性', '属性'):
                if label:
                    rows.append(dict(side='left', y=190, text=label))
                with self.assertRaisesRegex(ValueError, '未确认角色页'):
                    scan.AutoScan().collect()
            click.assert_not_called()
            rows.append(dict(side='left', y=245, text='武器'))
            self.assertEqual(scan.auto_frame(7), tabs('芙宁娜')[0])

    def test_stop_after_two_empty_character_tabs(self):
        level, weapon, constellation, talent = tabs('琴')
        for frames in ([level, None, None], [level, None, dict(constellation, constellation=None)],
                       [level, weapon, None, dict(talent, talents=[None]*3)]):
            job = scan.AutoScan()
            with patch.object(scan,'auto_frame',side_effect=frames), patch.object(job,'move',return_value=True) as move:
                job.collect()
            self.assertTrue(job.stop.is_set())
            self.assertIn('连续两个', job.message)
            self.assertEqual(job.items[0], level)
            self.assertEqual(move.call_count, len(frames)-1)
        job = scan.AutoScan()
        with patch.object(scan,'auto_frame',side_effect=[level,None,dict(constellation,constellation=0),None]), \
                patch.object(job,'move',return_value=True), patch.object(scan,'AUTO_LIMIT',1):
            job.collect()
        self.assertIn('上限', job.message)

    def test_zh_hans(self):
        rows = screen('安娜丝塔夏', '等级 90 / 90', name='冰元素 / 安娜丝塔霞')
        self.assertNotIn('review',scan.extract(rows))
        item = scan.extract(screen('西风剑 已锁定','Lv.90 / 90','精炼等阶','5',
                                   name='冰元素 安娜丝塔夏'))
        self.assertEqual((item['name'],item['level'],item['refinement'],item['lock']),
                         ('安娜丝塔夏',90,5,True))
        self.assertNotIn('review',item)
        self.assertFalse(scan.extract(screen('西风剑','Lv.90','/ 90','未锁定'))['lock'])
        item = scan.extract(screen('普通攻击·独舞之邀','等级','6','元素战技','Lv.11','+3','元素爆发 9 级'))
        self.assertEqual(item['talents'],[6,8,9])
        self.assertIn('talent1',item['review'])
        self.assertEqual(scan.extract(screen('普通攻击 6级','元素战技','元素爆发 等级 9'))['talents'],[6,None,9])
        self.assertEqual(scan.extract(screen('普通攻击·测试','Lv.10','等级12+3','等级13（+3）'))['talents'],[10,9,10])

    def test_constellation_evidence(self):
        for k in range(7):
            self.assertEqual(scan.constellation([True]*k+[False]*(6-k)),k)
        for invalid in ([True]*5,[True,None]+[False]*4,[False,True]+[False]*4,[0]*6):
            item=scan.extract(screen()+[dict(side='nodes',y=0,text='',states=invalid)])
            self.assertIsNone(item['constellation'])
            self.assertIn('constellation',item['review'])
        # Synthetic green channel of the normalized right panel, including a curved rail.
        raw = bytearray(280*425*4)
        for i in range(6):
            cx,cy=100+i*(5-i)*3,round(55+i*56.25)
            for y in range(-22,23):
                for x in range(-22,23):
                    d=math.hypot(x,y)
                    lock = (-5<=x<=5 and 0<=y<=6) or (abs(x)<=4 and -8<=y<=-5)
                    intensity=230 if 18<=d<=21 or (i>=2 and lock) else 152 if i<2 and d<18 else 28
                    raw[((cy+y)*280+cx+x)*4+1]=intensity
        self.assertEqual(scan.constellation(scan.detect_nodes(raw)),2)
        self.assertIsNone(scan.constellation(scan.detect_nodes(bytes(len(raw)))))

    def test_navigation_and_stop(self):
        for tab in service.SCAN_POINTS:
            xy=service.scan_point(tab,(1280,720))
            self.assertEqual(service.scan_point(tab,(3840,2160)),tuple(3*n for n in xy))
        with self.assertRaises(service.Failure):
            service.scan_point('next',(1920,1200))
        job=scan.AutoScan()
        frames=tabs('芙宁娜')+tabs('琴')+tabs('芙宁娜')[:1]
        with patch.object(scan,'auto_frame',side_effect=frames), patch.object(job,'move',return_value=True) as move:
            job.collect()
        self.assertEqual([c.args[0] for c in move.call_args_list],['weapon','constellation','talent','next','level']*2)
        self.assertIn('重复',job.status()['message'])
        self.assertEqual(len(job.items),8)
        with patch.object(scan,'AUTO_LIMIT',1), patch.object(scan,'auto_frame',side_effect=tabs('琴')):
            job=scan.AutoScan()
            with patch.object(job,'move',return_value=True):
                job.collect()
            self.assertIn('上限',job.status()['message'])
        for key,focus in [(True,True),(False,False)]:
            job=scan.AutoScan()
            job.hwnd=7
            with patch.object(service,'scan_key',return_value=key), patch.object(service,'scan_foreground',return_value=focus), \
                    patch.object(service,'scan_click') as click:
                job.guard()
                self.assertFalse(job.move('next'))
                click.assert_not_called()

    def test_cancel_during_ocr(self):
        job=scan.AutoScan()
        def blocked(hwnd):
            job.finish('已取消')
            return tabs('芙宁娜')[0]
        with patch.object(scan,'auto_frame',side_effect=blocked), patch.object(service,'scan_click') as click:
            job.collect()
            click.assert_not_called()
            self.assertFalse(job.items)


NAME=next(iter(fight._GENERIC))
INDEX=json.dumps(dict(build=dict(sourceCommit='a'*40),indexes=[
    dict(name='combat',type='directory',children=[dict(name=NAME,type='file'),dict(name='../跳过.txt',type='file')])
])).encode()
# A parser fixture from test_fight_config. No model-generated strategy or game dispatch.
SAMPLE='钟离 e(hold)'.encode()


def response(raw):
    stream=io.BytesIO(raw)
    stream.status=200
    stream.headers={'Content-Length':str(len(raw))}
    return stream


class RouteSubscriptionTests(unittest.TestCase):
    slime = '敌人与魔物/史莱姆/史莱姆速刷.json'
    chimera = '敌人与魔物/异种合成魔兽/作者/路线.json'
    pepper = '地方特产/璃月/绝云椒椒/石门.json'
    raw = json.dumps(ROUTE).encode()

    def setUp(self):
        self.target,self.source,self.info = sandbox(self.enterContext(ExitStack()))
        self.http = self.enterContext(patch.object(script_repo.urllib.request,'build_opener'))
        self.open = self.http.return_value.open
        self.pins = dict.fromkeys([self.slime,self.chimera,self.pepper],hashlib.sha256(self.raw).hexdigest())
        self.enterContext(patch.object(onboarding,'route_pins',return_value=self.pins))

    def catalog(self,*paths):
        tree = []
        for path in paths:
            entries = tree
            *parts,filename = path.split('/')
            for name in parts:
                node = next((x for x in entries if x['name']==name),None)
                if not node:
                    node = dict(name=name,type='directory',children=[])
                    entries.append(node)
                entries = node['children']
            entries.append(dict(type='file',name=filename,sha256='0'*64))
        return response(json.dumps(dict(build=dict(sourceCommit='a'*40),indexes=[
            dict(name='pathing',type='directory',children=tree)])).encode())

    def fill(self,*names,kind='enemy'):
        category = 'enemy' if kind=='enemy' else 'local-specialty'
        plan = dict(gaps=[dict(category=category,name=name,gap=1) for name in names])
        result = onboarding.fill(self.info,plan,kind)
        self.assertEqual(result['missing'],onboarding.select_routes(self.target,plan)[1])
        return result

    def test_repository_paths_and_redirects_are_restricted(self):
        self.assertIsNone(script_repo._NoRedirect().redirect_request(None,None,302,'',{},'https://example.org'))
        for path in ('../escape.json','敌人与魔物/../escape.json','地方特产/dir:x/test.json',
                     '敌人与魔物/史莱姆/01.js','其他/史莱姆/01.json'):
            with self.assertRaises(ValueError):
                script_repo.download('a'*40,'repo/pathing/'+path,1024,bytes,'0'*64)
        self.http.assert_not_called()

    def test_local_first_then_mirror_and_refresh(self):
        write(self.source/'User/AutoPathing'/self.slime,ROUTE)
        self.open.side_effect = [self.catalog(self.slime,self.chimera),
                                 response(b'tampered'),response(self.raw)]
        result = self.fill('史莱姆原浆','源生嵌合体')
        self.assertEqual((result['copied'],result['downloaded'],result['missing']),(2,1,[]))
        self.assertEqual(self.open.call_count,3)
        self.assertIn('cdn.jsdelivr.net',self.open.call_args.args[0])
        self.assertIn('a'*40,self.open.call_args.args[0])
        self.assertTrue(all(isinstance(c.args[0],script_repo._NoRedirect) for c in self.http.call_args_list))
        self.assertEqual((self.target/'User/AutoPathing'/self.chimera).read_bytes(),self.raw)
        self.assertEqual(self.fill('史莱姆原浆','源生嵌合体')['copied'],0)
        self.assertEqual(self.open.call_count,3)

    def test_specialty_and_absent_enemy_are_distinct(self):
        self.open.side_effect = [TimeoutError(),self.catalog(self.pepper),response(self.raw)]
        self.assertEqual(self.fill('绝云椒椒',kind='specialty')['downloaded'],1)
        self.open.side_effect = [self.catalog(self.slime,'敌人与魔物/其他/源生嵌合体.json'),response(self.raw)]
        result = self.fill('史莱姆原浆','源生嵌合体')
        self.assertEqual(result['missing'],['源生嵌合体'])
        self.assertIn('官方脚本仓库暂未收录「源生嵌合体」路线，可在游戏内手动刷取或关注仓库更新。',result['message'])
        self.assertTrue((self.target/'User/AutoPathing'/self.slime).exists())

    def test_failed_or_unsafe_lookup_never_claims_absence(self):
        for responses in ([TimeoutError(),TimeoutError()],
                          [self.catalog('敌人与魔物/../逃逸.json') for _ in range(2)],
                          [self.catalog(self.slime),response(b'bad'),response(b'bad')],
                          [self.catalog(self.slime),response(b'x'*(2**20+1)),response(b'bad')],
                          [self.catalog('敌人与魔物/史莱姆/未校验.json')]):
            self.open.side_effect = responses
            result = self.fill('史莱姆原浆')
            self.assertEqual(result['missing'],['史莱姆原浆'])
            self.assertNotIn('暂未收录',result['message'])
        unsafe = json.dumps(dict(positions=[dict(ROUTE['positions'][0],action='combat_script')])).encode()
        self.pins[self.slime] = hashlib.sha256(unsafe).hexdigest()
        self.open.side_effect = [self.catalog(self.slime),response(unsafe),response(unsafe)]
        self.assertEqual(self.fill('史莱姆原浆')['downloaded'],0)
        self.assertFalse((self.target/'User').exists())

    def test_never_overwrite_even_during_publication(self):
        dst = self.target/'User/AutoPathing'/self.slime
        def competitor(_):
            dst.write_bytes(b'keep')
            return 'stage'
        self.open.side_effect = [self.catalog(self.slime),response(self.raw)]
        with patch.object(script_repo.secrets,'token_hex',side_effect=competitor):
            self.assertEqual(self.fill('史莱姆原浆')['downloaded'],0)
        self.open.side_effect = [self.catalog(self.slime)]
        self.assertEqual(self.fill('史莱姆原浆')['downloaded'],0)
        self.assertEqual(dst.read_bytes(),b'keep')
        self.assertEqual(list(dst.parent.iterdir()),[dst])


class IntegrationTests(unittest.TestCase):
    def setUp(self):
        self.target,_,_=sandbox(self.enterContext(ExitStack()))
        self.desk=desktop.Desk()
        self.single=self.enterContext(patch.object(service,'single',side_effect=AssertionError('no dispatch')))

    def test_subscribe_http_mirror_and_no_overwrite(self):
        path=self.target/'User/AutoFight'/NAME
        self.desk.workspace.update(goals=[{'name':'钟离','from':60,'to':80}])
        service.health.return_value.update(setup=dict(target=str(self.target)))
        with patch.object(script_repo.urllib.request,'build_opener') as http, \
                patch.dict(fight._GENERIC,{NAME:hashlib.sha256(SAMPLE).hexdigest()}):
            op=http.return_value.open
            op.side_effect=[TimeoutError(),response(INDEX),TimeoutError(),response(SAMPLE)]
            result=self.desk.action('fight_subscribe',{})
            self.assertEqual(result['added'],[NAME])
            self.assertEqual(result['env']['fight']['status'],'通用兜底')
            self.assertEqual(path.read_bytes(),SAMPLE)
            self.assertIn('cdn.jsdelivr.net',op.call_args.args[0])
            self.assertIn('a'*40,op.call_args.args[0])
            path.write_bytes(b'leave untouched')
            op.side_effect=[response(INDEX)]
            self.assertEqual(fight.subscribe(self.target)['skipped'],[NAME])
            self.assertFalse(fight._publish(self.target,NAME,SAMPLE))
            self.assertEqual(path.read_bytes(),b'leave untouched')
            self.assertEqual(list(path.parent.iterdir()),[path])

    def test_rejected_downloads(self):
        with patch.object(script_repo.urllib.request,'build_opener') as http:
            op=http.return_value.open
            for raw in (b'not a strategy',b'x'*(fight._LIMIT+1),b'\x00'):
                op.side_effect=[response(INDEX),response(raw),response(SAMPLE)]
                self.assertEqual(fight.subscribe(self.target)['failed'],[NAME])
            self.assertFalse((self.target/'User/AutoFight').exists())
            with self.assertRaises(ValueError):
                self.desk.action('fight_subscribe',dict(path='untrusted'))

    def test_body_pin_independent_of_index_and_body_origin(self):
        with patch.object(script_repo.urllib.request,'build_opener') as http, patch.object(fight,'_publish') as publish:
            op = http.return_value.open
            for mirror in (False, True):
                for pin in (None, '', '0'*64):
                    with self.subTest(mirror=mirror,pin=pin), patch.dict(fight._GENERIC,{NAME:pin}):
                        op.side_effect = ([TimeoutError()] if mirror else []) + [
                            response(INDEX), response(SAMPLE), response(SAMPLE)]
                        self.assertEqual(fight.subscribe(self.target)['failed'], [NAME])
            publish.assert_not_called()
            with patch.dict(fight._GENERIC,{NAME:hashlib.sha256(SAMPLE).hexdigest()}):
                op.side_effect = [TimeoutError(),response(INDEX),response(SAMPLE)]
                self.assertEqual(fight.subscribe(self.target)['added'], [NAME])
                self.assertIn('raw.githubusercontent.com', op.call_args.args[0])
                publish.assert_called_once_with(self.target, NAME, SAMPLE)

    def test_auto_ipc_requires_explicit_permission_before_focus_and_each_frame(self):
        service.windows.return_value.update(hwnd=7, sid='test')
        state = dict(processId=100, gameAttached=True, taskRunning=False, inputBlocked=False, actionsAllowed=True)
        with patch.object(service,'engine') as ipc, patch.object(service,'scan_focus') as focus, \
                patch.object(service,'scan_click') as click, patch.object(scan,'BagReader') as reader:
            ipc.return_value = state
            self.assertEqual(service.frame_source(7)['hwnd'],7)
            for field in ('taskRunning','inputBlocked','actionsAllowed'):
                for value in (None, not state[field], int(state[field])):
                    ipc.return_value = dict(state)
                    if value is None:
                        del ipc.return_value[field]
                    else:
                        ipc.return_value[field] = value
                    with self.subTest(field=field,value=value):
                        for job in (scan.AutoScan(), scan.BagScan()):
                            lock = threading.Lock()
                            lock.acquire()
                            job.run(lock)
                            self.assertFalse(lock.locked())
                            self.assertIn('允许操作', job.message)
                        with self.assertRaisesRegex(ValueError,'允许操作'):
                            service.read_frame(scan=True,expected=7)
                        self.assertEqual(service.frame_source()['hwnd'],7)
            self.assertFalse(any(c.kwargs.get('frame') for c in ipc.call_args_list))
            focus.assert_not_called()
            click.assert_not_called()
            reader.assert_not_called()

    def test_commands_do_not_dispatch(self):
        for text,kind in [('我想打最新的剧诗','theater'),('我要打卓越 22 人','theater'),('剧诗缺几个','theater'),
                          ('幽境什么时候结束','countdown'),('排一次幽境困难','reviewHard'),('扫描背包','scanBag'),
                          ('自动扫描全角色','autoScan'),('导入最新 GOOD','latestGood'),('导入文件','importFile'),
                          ('订阅通用战斗策略','subscribe'),('自动备齐路线','routes'),('重新检查','check'),
                          ('切到准备页','setup'),('切到活动页','activity'),('切到深色','dark'),('切到浅色','light'),
                          ('开始刷今日推荐','reviewToday'),('用 1 个浓缩刷太山府','reviewDomain')]:
            result=self.desk.action('parse_nl',dict(text=text))
            self.assertEqual(result['actions'][0]['type'],kind,text)
            self.assertFalse(result['questions'])
            self.assertIsNone(self.desk.approval)
            self.assertIsNone(self.desk.ticket)
        self.assertEqual(result['actions'][0],dict(type='reviewDomain',domain='太山府',condensed=True))
        self.assertEqual(self.desk.parse_nl('我要打卓越 22 人')['actions'][0]['target'],22)
        self.single.assert_not_called()

    def test_auto_cancel_does_not_wait_for_capture(self):
        waiting, release = threading.Event(), threading.Event()
        def capture(hwnd):
            waiting.set()
            release.wait(3)
            return tabs('芙宁娜')[0]
        service.windows.return_value.update(hwnd=7)
        with patch.object(service,'frame_source'), patch.object(service,'scan_focus'), \
                patch.object(service,'scan_foreground',return_value=True), \
                patch.object(scan,'auto_frame',side_effect=capture), patch.object(service,'scan_click') as click:
            self.desk.action('auto_start',{})
            try:
                self.assertTrue(waiting.wait(1))
                with self.assertRaises(ValueError):
                    self.desk.action('auto_start',{})
                status=self.desk.action('auto_cancel',dict(offset=0))
                self.assertTrue(status['done'])
                self.assertEqual(status['observations'],[])
            finally:
                release.set()
            self.assertTrue(self.desk.scan_lock.acquire(timeout=1))
            self.desk.scan_lock.release()
            click.assert_not_called()

    def test_model_safety_and_diagnostics(self):
        self.desk.ai.options['provider']='ollama'
        with patch.object(self.desk.ai,'chat') as chat:
            chat.return_value=dict(actions=[dict(type='theater',target=22)])
            self.assertEqual(self.desk.parse_nl('剧诗这期我想看看卓越入场门槛')['actions'][0]['target'],22)
            chat.return_value=dict(actions=[dict(type='autoScan')])
            self.assertEqual(self.desk.parse_nl('能不能帮我自动扫描全角色呀')['actions'][0]['type'],'autoScan')
            for kind in ('execute','autoScan','subscribe','importFile','reviewToday'):
                chat.return_value=dict(actions=[dict(type=kind)])
                result=self.desk.parse_nl('香菱80级')
                self.assertTrue(result['fallback'])
                self.assertNotIn('actions',result)
            for code,reason in [('TIMEOUT','超时'),('AUTH','HTTP 401'),('JSON','格式不符')]:
                chat.side_effect=ai_planner.PlannerError(code,'HTTP 401 secret_token')
                result=self.desk.parse_nl('香菱80级')
                self.assertIn(reason,result['summary'])
                self.assertNotIn('secret_token',str(result))
        self.assertGreaterEqual(ai_planner.TIMEOUT,25)
        self.single.assert_not_called()


def browser(interactive=False):
    with ExitStack() as stack:
        target,_,info=sandbox(stack)
        info.update(hwnd=7)
        data=fixture()
        write(target.parent/'schedules/theater.json',data['schedule'])
        db=desktop.offline.catalog()
        for kind in ('hard','windows'):
            write(target.parent/('schedules/'+kind+'.json'),[dict(db[kind][-1],**{
                k:data['schedule'][0][k] for k in ('Begin','End')})])
        def health():
            has=(target/'User/AutoFight'/NAME).exists()
            rows=[dict(item=k,state='ok',value=v) for k,v in [
                ('规划引擎','正常'),('BetterGI-MCP','已连接'),('游戏连接','已连接'),
                ('游戏客户区','3840 × 2160'),('游戏语言','简体中文')]]
            rows.append(dict(item='战斗策略',state='ok' if has else 'block',
                             value='1 个' if has else '0 个',tip='从官方脚本仓库订阅，仅新增缺少的文件。'))
            return dict(checks=rows,blocks=[] if has else ['战斗策略'],setup=onboarding.options(info))
        service.health.side_effect=health
        dispatch=stack.enter_context(patch.object(service,'single',side_effect=AssertionError('no dispatch')))
        for name in ('frame_source','scan_focus','scan_foreground','scan_click','scan_scroll'):
            stack.enter_context(patch.object(service,name,return_value=True))
        stack.enter_context(patch.object(service, 'is_admin', return_value=False))
        stack.enter_context(patch.object(service, 'relaunch_admin', side_effect=AssertionError('no real UAC')))
        if not interactive:
            def first_focus(hwnd, stopped, report):
                service.scan_focus.side_effect = None
                report(15)
                if not stopped.wait(1):
                    raise service.ScanPermissionError('等待原神窗口切到前台已超时（15 秒）。')
            service.scan_focus.side_effect = first_focus
        def bag_frame(mode, point=None):
            tab='材料' if server.desk.auto_scan.tab=='materials' else '养成道具'
            if mode=='header':
                return header(tab)
            if mode=='grid':
                return grid([0,1]) if tab=='材料' else grid()
            slot=(point[0]-188)//140
            if tab=='材料':
                return detail(['绝云椒椒','石珀'][slot],8+slot,tab)
            name=['大英雄的经验','常燃火种','史莱姆原浆','「勤劳」的指引','「勤劳」的哲学',
                  '智识之冕','坚牢黄玉块','涤净青金块'][slot]
            return detail(name,'2O' if slot==0 else 12+slot)
        reader=stack.enter_context(patch.object(scan,'BagReader'))
        reader.return_value.__enter__.return_value.read.side_effect=bag_frame
        frames=[f for n in ('芙宁娜','琴','安娜丝塔夏','行秋','芙宁娜') for f in tabs(n)]
        stack.enter_context(patch.object(scan,'auto_frame',side_effect=frames))
        stack.enter_context(patch.object(scan,'capture',side_effect=[
            dict(observation=tabs('安娜丝塔夏')[0]),dict(observation=None),dict(observation=None)]))
        stack.enter_context(patch.object(fight,'_download',side_effect=lambda ref,path,limit,verify:
                                         verify(INDEX if path=='repo.json' else SAMPLE)))
        server=stack.enter_context(desktop.Server())
        goals=[{'name':n,'from':60,'to':90,'talents':[1,8,8]} for n in dict.fromkeys(['香菱','钟离',*data['pair']])]
        server.desk.workspace.update(goals=goals,roster=ROSTER,theme='dark',onboardingDone=True)
        thread=threading.Thread(target=server.run)
        thread.start()
        try:
            url=server.origin+'/?token='+server.start_token
            if interactive:
                print(url,flush=True)
                thread.join(150)
            else:
                subprocess.run(['node',str(TESTS_DIR/'test_autoscan.js')],input=json.dumps(dict(url=url)),text=True,check=True,timeout=75)
            dispatch.assert_not_called()
        finally:
            server.stop=True
            thread.join(5)


if __name__=='__main__':
    if '--browser' in sys.argv or '--interactive' in sys.argv:
        browser('--interactive' in sys.argv)
    else:
        unittest.main()
