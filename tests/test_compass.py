"""All actions use an ephemeral workspace, synthetic routes and fake Windows/MCP services."""
from contextlib import ExitStack
import hashlib
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch, Mock

from src.resources import TESTS_DIR
from src import desktop_app as desktop
from src import offline
from src import onboarding
from src import service
from tests.test_ui import fixture

REAL_SINGLE = service.single


def verified(ident, resin='original'):
    return dict(id=ident,status='verified-spend',resin=resin,
                delta=dict(original=40 if resin=='original' else 0,condensed=int(resin=='condensed'),
                           fragile=0,transient=0))


ROUTE = dict(info=dict(type='collect'),positions=[dict(type='teleport',x=2,y=3,action='')])
ROSTER = dict.fromkeys('雷电将军 芙宁娜 行秋 神里绫华 甘雨 八重神子 菲谢尔 那维莱特 刻晴 神里绫人 申鹤 莫娜 久岐忍'.split(),80)
ROSTER.update(夜兰=90,莱依拉=50,芭芭拉=68,枫原万叶=62,北斗=60,丽莎=31,凯亚=40,香菱=85)


def write(path,data):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(data,ensure_ascii=False),'utf8')


def sandbox(stack):
    root=Path(stack.enter_context(tempfile.TemporaryDirectory())).resolve()
    stack.enter_context(patch.object(Path, 'home', return_value=root))
    stack.enter_context(patch.object(offline,'local_dir',side_effect=lambda name:root/name))
    target,source=root/'enhanced',root/'standard'
    for path in [target/'BetterGI.exe',target/'BGI_MCP/server/control.mjs',source/'BetterGI.exe']:
        write(path,{})
    info=dict(installs=[str(p/'BetterGI.exe') for p in (target,source)],pid=100,
              runningPath=str(target/'BetterGI.exe'),bgiHwnd=200)
    stack.enter_context(patch.object(service,'windows',return_value=info))
    stack.enter_context(patch.object(service,'record'))
    stack.enter_context(patch.object(service,'health',return_value=dict(checks=[],blocks=[])))
    stack.enter_context(patch.object(service.ctypes.windll.user32,'GetAsyncKeyState',return_value=0))
    return target,source,info


class Compass(unittest.TestCase):
    def setUp(self):
        self.target,self.source,self.info=sandbox(self.enterContext(ExitStack()))
        self.desk=desktop.Desk()
        self.single=self.enterContext(patch.object(service,'single',side_effect=lambda data,index,**kw:
            verified(str(self.single.call_count),'none' if kw['route'] else data['report']['plan']['resin'])))
        self.name=fixture()['pair'][0]

    def preview(self,condensed=False):
        return self.desk.action('preview',dict(text=self.name+'从60级到90级天赋188',owned={},roster={},
                                              inspect=True,condensed=condensed))

    def review(self,rounds=1,collect=False,condensed=False):
        ticket=self.preview(condensed)['ticket']
        review=self.desk.action('prepare',dict(ticket=ticket,index=0,rounds=rounds,collect=collect))
        del review['task']
        return dict(review,ticket=ticket,confirmed=True)

    def test_focus_verified_pid_only(self):
        user=Mock()
        def owner(hwnd,pid):
            pid._obj.value=100
            return 1
        user.GetWindowThreadProcessId.side_effect=owner
        with patch.object(service.ctypes.windll,'user32',user),patch.object(service,'process_image',return_value=self.info['runningPath']):
            self.desk.action('mcp_focus',{})
            user.ShowWindowAsync.assert_called_once()
            user.SetForegroundWindow.assert_called_once()
            user.FlashWindow.assert_not_called()
            user.SetForegroundWindow.return_value = 0
            with self.assertRaisesRegex(ValueError, '管理员权限.*任务栏.*Alt'):
                self.desk.action('mcp_focus',{})
            hwnd, invert = user.FlashWindow.call_args.args
            self.assertEqual(hwnd.value, self.info['bgiHwnd'])
            self.assertIs(invert, True)
            user.SetForegroundWindow.reset_mock()
            self.info['pid']=101
            with self.assertRaises(ValueError): self.desk.action('mcp_focus',{})
            with self.assertRaises(ValueError): self.desk.action('mcp_focus',dict(hwnd=300))
            user.SetForegroundWindow.assert_not_called()
            user.FlashWindow.assert_called_once()
            self.info['pid']=100
            user.SetForegroundWindow.side_effect = PermissionError
            user.FlashWindow.side_effect = OSError
            with self.assertRaisesRegex(ValueError, '任务栏.*Alt'):
                self.desk.action('mcp_focus',{})

    def test_routes_only_missing_safe_additive(self):
        plan=self.preview()['plan']
        required=onboarding.needs(plan)
        for name,kind in required.items():
            folder=onboarding.CATEGORIES[kind][0]
            route=folder/onboarding.ENEMIES.get(name,name)/'01.json'
            write(self.source/route,ROUTE)
            write(self.source/route.with_name('unsafe.json'),dict(positions=[dict(ROUTE['positions'][0],action='combat_script')]))
            write(self.source/folder/'无关材料.json',ROUTE)
            write(self.source/route.with_name('keep.json'),ROUTE)
            write(self.target/route.with_name('keep.json'),{'old':True})
            result=self.desk.action('route_fill',dict(category=kind))
            self.assertEqual(result['copied'],1)
            self.assertEqual(result['missing'],[])
            self.assertEqual(json.loads((self.target/route.with_name('keep.json')).read_text()),{'old':True})
            self.assertFalse((self.target/route.with_name('unsafe.json')).exists())
            self.assertFalse((self.target/folder/'无关材料.json').exists())
            self.assertEqual(self.desk.action('route_fill',dict(category=kind))['copied'],0)
        command=self.review(2,True)
        self.assertEqual(len(command['steps']),4)
        self.desk.action('execute',command)
        self.assertEqual([x.kwargs['route'] is not None for x in self.single.call_args_list],[False,False,True,True])
        self.desk.action('workspace',dict(owned={n:99999 for n in required}))
        self.assertIn('没有',self.desk.action('route_fill',dict(category='enemy'))['message'])

    def test_missing_and_protected_paths(self):
        plan=self.preview()['plan']
        with patch('src.script_repo.download', side_effect=ValueError):
            self.assertEqual(onboarding.fill(self.info,plan,'specialty')['missing'],list(onboarding.needs(plan,'specialty')))
        self.assertTrue(onboarding.protected(Path(r'D:\BetterGI')/'User'))
        self.assertFalse(onboarding.protected(Path(r'E:\BetterGI-MCP')/'User'))
        with self.assertRaises(ValueError): self.review(1,True)
        self.single.assert_not_called()

    def test_each_verified_step_queues_a_check(self):
        with patch.object(self.desk, 'after_step') as check:
            self.desk.action('execute', self.review(4))
            self.assertEqual(check.call_count, 4)
            self.single.side_effect = service.Failure('SPEND_MISMATCH')
            with self.assertRaises(service.Failure):
                self.desk.action('execute', self.review(1))
            self.assertEqual(check.call_count, 4)

    def test_all_limits_and_confirmation_binding(self):
        for n in (1,2,3,4,5):
            command=self.review(n)
            self.assertEqual((len(command['steps']),command['limit']),(n,40*n))
            self.desk.action('execute',command)
            self.assertEqual(self.single.call_count,n)
            self.single.reset_mock()
            with self.assertRaises(service.Failure): self.desk.action('execute',command)
        for n in (0,True,6,7,1.0):
            with self.assertRaises(ValueError): self.review(n)
        self.assertEqual(self.review(condensed=True)['limit'],1)
        with self.assertRaises(ValueError): self.review(2,condensed=True)
        for change in [dict(rounds=4),dict(collect=True),dict(limit=120),dict(steps=[]),dict(confirmed=1)]:
            command=self.review(2)
            with self.assertRaises(service.Failure): self.desk.action('execute',dict(command,**change))
            with self.assertRaises(service.Failure): self.desk.action('execute',command)
        self.single.assert_not_called()

    def test_five_round_ledger_stops_on_incorrect_fourth_charge(self):
        wrong = verified('4')
        wrong['delta']['original'] = 20
        self.single.side_effect = [verified(str(i)) for i in range(1,4)] + [wrong, verified('5')]
        with self.assertRaisesRegex(service.Failure,'第 4/5 步暂停'):
            self.desk.action('execute',self.review(5))
        self.assertEqual([c.kwargs['remaining_rounds'] for c in self.single.call_args_list],[5,4,3,2])

    def test_error_or_f12_cancels_remaining_steps(self):
        self.single.side_effect=[verified('ok'),service.Failure('SPEND_MISMATCH')]
        with self.assertRaisesRegex(service.Failure,'第 2/4 步暂停'):
            self.desk.action('execute',self.review(4))
        self.assertEqual(self.single.call_count,2)
        def stop(*a,**kw):
            kw['stop'].set()
            return verified('ok')
        self.single.side_effect=stop
        with self.assertRaisesRegex(service.Failure,'F12'):
            self.desk.action('execute',self.review(4))
        self.assertEqual(self.single.call_count,3)

    def test_collection_deployment_and_route_change(self):
        data=service.engine(text=self.name+'从60级到90级天赋188')
        plan=data['report']['plan']
        material=next(iter(onboarding.needs(plan,'specialty')))
        rel=onboarding.CATEGORIES['specialty'][0]/(material+'.json')
        write(self.target/rel,ROUTE)
        scripts=self.target/'User/JsScript'
        scripts.mkdir(parents=True)
        route=onboarding.select_routes(self.target,plan)[0][0]
        service.health.return_value=dict(root=self.target,pid=100,sid='mock',blocks=[])
        dispatched=[]
        def simulate(**kw):
            if 'input' in kw: return data
            if 'script' in kw:
                path=scripts/kw['script']
                dispatched.append(path)
                self.assertEqual(desktop.load(path/'collection.json')['positions'][0]['x'],2)
                req=desktop.load(path/'request.json')
                self.assertEqual(req['approvedResin'],'none')
                self.assertFalse((path/'main.js').exists())
                write(path/'report.json',dict(id=req['id'],action='single',status='verified-spend',task=req['task'],
                    stage='done',dispatched=True,resin='none',delta=dict(original=0,condensed=0,fragile=0,transient=0)))
                return dict(job=dict(id=8))
            return dict(processId=100,job=dict(id=8,kind='javascript',running=False,cancelled=False,
                                             problem=False,results=[dict(status='succeeded')]))
        with patch.object(service,'engine',side_effect=simulate),patch.object(service.time,'sleep'):
            report=REAL_SINGLE(data,0,route=route)
            self.assertEqual(report['resin'],'none')
            write(self.target/rel,dict(ROUTE,info=dict(name='changed')))
            with self.assertRaisesRegex(service.Failure,'路线已变化'): REAL_SINGLE(data,0,route=route)
        self.assertEqual(len(dispatched),1)
        self.assertEqual(list(scripts.iterdir()),[])

    def test_training_appends_only_unplanned_candidates_and_undo_preserves_edits(self):
        write(self.target.parent/'schedules/theater.json',fixture()['schedule'])
        goals = [{'name':'雷电将军','from':70,'to':90,'currentTalents':[1,6,6],'talents':[1,9,9],
                  'weapon':{'name':'渔获','from':60,'to':90}}, {'name':'北斗','from':60,'to':70}]
        self.desk.workspace.update(goals=goals,roster=ROSTER)
        def budget():
            return self.desk.action('theater_budget',dict(roster=self.desk.workspace.data['roster'],target=22))
        result=budget()
        self.assertEqual(result['covered'],1)
        self.assertEqual(result['picks'],['芭芭拉','枫原万叶'])
        with self.assertRaises(ValueError):
            self.desk.action('training_add',dict(names=['北斗'],token=result['offer']))
        request=dict(names=result['picks'],token=result['offer'])
        self.desk.workspace.update(roster={**ROSTER,'芭芭拉':67})
        with self.assertRaises(ValueError):
            self.desk.action('training_add',request)
        result=budget()
        request=dict(names=result['picks'],token=result['offer'])
        self.desk.action('training_add',request)
        with self.assertRaises(ValueError):
            self.desk.action('training_add',request)
        saved=self.desk.workspace.data['goals']
        self.assertEqual(saved[:2],goals)
        self.assertEqual(saved[2],{'name':'芭芭拉','from':67,'to':70})
        self.assertFalse(budget()['picks'])
        edited=dict(saved[2],to=80)
        self.desk.workspace.update(goals=goals+[edited,saved[3]])
        undo=dict(token=result['offer'])
        self.desk.action('training_undo',undo)
        self.assertEqual(self.desk.workspace.data['goals'],goals+[edited])
        with self.assertRaises(ValueError):
            self.desk.action('training_undo',undo)
        self.single.assert_not_called()

    def test_zero_delta_collection_evidence(self):
        req=dict(id='id',input=dict(condensed=True),task=dict(kind='collection'))
        job=dict(id=1,kind='javascript',running=False,cancelled=False,problem=False,results=[dict(status='succeeded')])
        report=dict(id='id',task=req['task'],action='single',stage='done',status='verified-spend',resin='none',
                    delta=dict(original=0,condensed=0,fragile=0,transient=0),dispatched=True)
        service.validate_result(report,job,1,req)
        for key in report['delta']:
            with self.assertRaises(service.Failure):
                service.validate_result(dict(report,delta={**report['delta'],key:1}),job,1,req)


def browser(interactive=False):
    with ExitStack() as stack:
        target,source,info=sandbox(stack)
        current=fixture()
        write(target.parent/'schedules/theater.json',current['schedule'])
        name=current['pair'][0]
        strategies=target/'User/AutoFight'
        strategies.mkdir(parents=True)
        (strategies/'今日队伍.txt').write_text(name+' e()\n',encoding='utf8')
        goal={'name':name,'from':60,'to':90,'talents':[1,8,8]}
        plan=service.engine(input=dict(mode='grow',goals=[goal]))['report']['plan']
        enemies, pins = [], {}
        raw = json.dumps(ROUTE).encode()
        for material,kind in onboarding.needs(plan).items():
            if kind=='specialty':
                write(source/onboarding.CATEGORIES[kind][0]/material/(material+'-01.json'),ROUTE)
            else:
                group = onboarding.ENEMIES.get(material,material)
                enemies.append(dict(type='directory',name=group,children=[dict(type='file',name='01.json')]))
                pins[f'敌人与魔物/{group}/01.json'] = hashlib.sha256(raw).hexdigest()
        catalog = json.dumps(dict(build=dict(sourceCommit='a'*40),indexes=[
            dict(type='directory',name='pathing',children=[
                dict(type='directory',name='敌人与魔物',children=enemies)])])).encode()
        def response(url,timeout):
            body = io.BytesIO(catalog if url.endswith('/repo.json') else raw)
            body.status,body.headers = 200,{}
            return body
        stack.enter_context(patch.object(onboarding,'route_pins',return_value=pins))
        stack.enter_context(patch('src.script_repo.urllib.request.build_opener')).return_value.open.side_effect=response
        checks=[dict(item=k,state=state,required=state!='warn',value=value,tip='') for k,state,value in [
            ('规划引擎','ok','Node.js 22'),('BetterGI-MCP','ok','已连接'),('管理员权限','ok','已通过'),
            ('操作权限','block','待设置'),('游戏连接','block','未连接'),('游戏客户区','ok','2560×1440'),
            ('游戏语言','ok','简体中文'),('战斗策略','ok','2 个'),('地方特产路线','warn','0 条'),
            ('敌人与魔物路线','warn','0 条')]]
        def health():
            return dict(checks=[dict(r) for r in checks],blocks=[r['item'] for r in checks if r['state']=='block'],
                        setup=onboarding.options(info))
        service.health.side_effect=health
        def focus():
            for row in checks:
                if row['state']=='block': row.update(state='ok',value='已通过')
            return {}
        stack.enter_context(patch.object(service,'focus_bettergi',side_effect=focus))
        single=stack.enter_context(patch.object(service,'single',side_effect=[
            verified('mock1'),service.Failure('SPEND_MISMATCH')]))
        server=stack.enter_context(desktop.Server())
        server.desk.workspace.update(goals=[goal],roster=ROSTER,onboardingDone=True)
        thread=threading.Thread(target=server.run)
        thread.start()
        try:
            url=server.origin+'/?token='+server.start_token
            if interactive:
                print(url,flush=True)
                thread.join(150)
            else:
                subprocess.run(['node',str(TESTS_DIR/'test_compass.js')],input=json.dumps(dict(url=url)),text=True,check=True,timeout=90)
                assert single.call_count==2
        finally:
            server.stop=True
            thread.join(5)


if __name__=='__main__':
    if '--browser' in sys.argv or '--interactive' in sys.argv:
        browser('--interactive' in sys.argv)
    else:
        unittest.main()
