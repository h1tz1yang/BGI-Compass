"""Run with python -B -X utf8 -m tests.test_ui and Node Playwright + Chromium installed."""
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
from unittest.mock import patch

from src.resources import TESTS_DIR
from src import ai_planner
from src import desktop_app as desktop
from src import mhy_sync
from src import passport_qr
from tests.test_accounts import Local
from src import onboarding
from src import offline
from src import service


def fixture():
    # Pick two distinct open domains for the current server day.
    names = '雷电将军 香菱 行秋 纳西妲 芙宁娜 枫原万叶 可莉 班尼特 甘雨 钟离 神里绫华 夜兰'.split()
    plan = service.engine(text='；'.join(n+'90级天赋188' for n in names))['report']['plan']
    pair = [names[t['roles'][0]] for t in plan['tasks'][:2]]
    assert len(pair) == 2, 'Need two open domains for browser tests'
    db = desktop.offline.catalog()
    now = datetime.now(timezone.utc).replace(microsecond=0)
    row = dict(desktop.load(TESTS_DIR/'test_schedule.json'), Begin=(now-timedelta(hours=1)).isoformat(),
               End=(now+timedelta(hours=1)).isoformat())
    guest = next(n for n,c in db['chars'].items() if c['id'] in row['SpecialAvatars'] and n not in pair)
    return dict(pair=pair, schedule=[row], guest=guest)


class ScheduleHandler(BaseHTTPRequestHandler):
    def log_message(self,*args):
        pass

    def do_GET(self):
        content = json.dumps(self.server.schedule).encode()
        self.send_response(200)
        self.send_header('Content-Length',str(len(content)))
        self.end_headers()
        self.wfile.write(content)


def run():
    checks = [
        dict(checks=[dict(item='管理员权限', state='warn', tip='待核验'),
                     dict(item='游戏客户区', state='block', code='RESOLUTION_INVALID',
                          tip=service.ERRORS['RESOLUTION_INVALID'])], blocks=['游戏客户区']),
        dict(checks=[dict(item='游戏客户区', state='ok'),dict(item='BetterGI-MCP',state='block')],
             blocks=['未连接'],
             setup=dict(installed=True, running=False, canImport=True))]
    def probe(sid):
        assert sid == 'S-1-0-0'
        if pipe.call_count < 2:
            return False
        checks[-1]['checks'][-1].update(state='ok')
        checks[-1]['blocks']=[]
        checks[-1]['setup'].update(running=True,runningTarget=True)
        return True

    with tempfile.TemporaryDirectory() as tmp, \
            patch.object(Path, 'home', return_value=Path(tmp).resolve()), \
            patch.object(offline, 'local_dir', side_effect=lambda name: Path(tmp).resolve()/name), \
            patch.object(service, 'health', side_effect=lambda: checks.pop(0) if len(checks)>1 else checks[0]), \
            patch.object(service, 'single', side_effect=AssertionError('No live dispatch')) as single, \
            patch.object(service, 'record', side_effect=AssertionError('No report writes')), \
            patch.object(service, 'windows') as windows, \
            patch.object(onboarding, 'launch', return_value=dict(message='已请求启动')) as launch, \
            patch.object(service, 'pipe_available', side_effect=probe) as pipe, \
            patch.object(ai_planner.Planner, 'models', side_effect=ai_planner.PlannerError('NETWORK','模拟断开')), \
            ThreadingHTTPServer(('127.0.0.1',0), ScheduleHandler) as calendar, \
            desktop.Server() as server:
        target, source = Path(tmp).resolve()/'enhanced', Path(tmp).resolve()/'other'
        for path in [target/'BetterGI.exe',target/'BGI_MCP/server/control.mjs',source/'BetterGI.exe',
                     source/'User/AutoPathing/地方特产/a.json']:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.touch()
        windows.return_value = dict(sid='S-1-0-0', installs=[str(p/'BetterGI.exe') for p in (target,source)])
        server.desk.workspace.update(onboardingDone=True)
        data = fixture()
        data['hasUpdates'] = '安娜丝塔夏' in server.desk.workspace.chars
        # Exercise the single-claim Stygian review without touching real schedules.
        schedules=Path(tmp)/'schedules'
        schedules.mkdir(exist_ok=True)
        db=desktop.offline.catalog()
        for kind in ('hard','windows'):
            row=dict(db[kind][-1], **{k:data['schedule'][0][k] for k in ('Begin','End')})
            (schedules/(kind+'.json')).write_text(json.dumps([row]),encoding='utf8')
        calendar.schedule = data['schedule']
        data['scheduleUrl'] = f'http://127.0.0.1:{calendar.server_port}/schedule.json'
        threading.Thread(target=calendar.serve_forever,daemon=True).start()
        thread = threading.Thread(target=server.run)
        thread.start()
        try:
            data['url'] = server.origin+'/?token='+server.start_token
            subprocess.run(['node',str(TESTS_DIR/'test_ui.js')], cwd=desktop.ROOT, input=json.dumps(data),
                           text=True, check=True, timeout=120)
            single.assert_not_called()
            assert launch.call_count == 2 and pipe.call_count == 2
            assert (target/'User/AutoPathing/地方特产/a.json').exists()
            saved = desktop.load(Path(tmp)/'state/workspace.json')
            assert set(saved) == {'version','goals','theme','roster','owned','onboardingDone','accountChars','lastSync','goodStamp'}
            assert saved['roster'][data['guest']] == 60 and saved['theme'] == 'light'
        finally:
            calendar.shutdown()
            server.stop = True
            thread.join(5)


def wizard(preview=False):
    synced = {'芙宁娜':dict(level=73, talents=[4,6,7], weapon=dict(name='西风剑',level=60))}
    fixture_health = dict(
        setup=dict(installed=True, running=True, runningTarget=False, canImport=True),
        blocks=['未连接'], checks=[
            dict(item='本机环境',state='ok',required=False),
            dict(item='.NET 8 桌面运行时',state='ok',required=False),
            dict(item='规划引擎',state='ok',required=True),
            dict(item='BetterGI',state='ok',required=True),
            dict(item='BetterGI-MCP',state='block',required=True,value='未连接'),
            dict(item='管理员权限',state='warn',required=False,value='待核验'),
            dict(item='游戏客户区',state='ok',required=True,value='2560×1440（实际窗口）'),
            dict(item='游戏语言',state='ok',required=True,value='简体中文'),
            dict(item='战斗策略',state='ok',required=True,value='1 个'),
            dict(item='地方特产路线',state='warn',required=False,value='0 条'),
            dict(item='敌人与魔物路线',state='warn',required=False,value='0 条')])
    def probe(sid):
        assert sid=='S-1-0-0'
        row = next(r for r in fixture_health['checks'] if r['item']=='BetterGI-MCP')
        row.update(state='ok',value='已连接')
        fixture_health['setup']['runningTarget'] = True
        fixture_health['blocks']=[]
        return True
    with tempfile.TemporaryDirectory() as tmp, \
            patch.object(Path, 'home', return_value=Path(tmp).resolve()), \
            patch.object(offline,'local_dir',side_effect=lambda name:Path(tmp).resolve()/name), \
            patch.object(service,'health',return_value=fixture_health), \
            patch.object(service,'windows',return_value=dict(sid='S-1-0-0',installs=[])), \
            patch.object(service,'single',side_effect=AssertionError('no dispatch')), \
            patch.object(service,'pipe_available',side_effect=probe) as pipe, \
            ThreadingHTTPServer(('127.0.0.1',0),Local) as qr, \
            patch.object(passport_qr,'PASSPORT',f'http://127.0.0.1:{qr.server_port}/'), \
            patch.object(mhy_sync,'collect',return_value=(synced,'100***789')) as collect, \
            patch.object(onboarding,'launch',side_effect=[dict(conflict=True,message='请先退出当前的 BetterGI。'),
                                                         dict(message='已请求启动')]) as launch, \
            patch.object(ai_planner.Planner,'online_models',return_value=dict(models=['test-model'])), \
            patch.object(ai_planner.Planner,'test',return_value=dict(message='连接成功')), \
            desktop.Server() as server:
        qr.calls, qr.steps = [], []
        threading.Thread(target=qr.serve_forever,args=(.03,),daemon=True).start()
        fixture_health['setup'].update(target=str(Path(tmp)/'BetterGI-MCP'), source=str(Path(tmp)/'BetterGI'))
        thread = threading.Thread(target=server.run)
        thread.start()
        try:
            data = dict(url=server.origin+'/?token='+server.start_token,preview=preview)
            subprocess.run(['node',str(TESTS_DIR/'test_wizard.js')],cwd=desktop.ROOT,input=json.dumps(data),
                           text=True,check=True,timeout=70)
            saved = desktop.load(Path(tmp)/'state/workspace.json')
            assert saved['onboardingDone'] is True
            if not preview:
                assert launch.call_count==2 and pipe.call_count==1
                assert collect.call_count==2 and all(c.args[0]=='test=isolated' for c in collect.call_args_list)
                assert saved['accountChars']==synced and 'test=isolated' not in json.dumps(saved)
                assert saved['goals'][0]['name']=='芙宁娜'
            else:
                launch.assert_not_called()
                collect.assert_not_called()
        finally:
            qr.shutdown()
            server.stop=True
            thread.join(5)


if __name__ == '__main__':
    if sys.argv[1:]==['--preview']:
        wizard(True)
    elif sys.argv[1:]==['--sync-preview']:
        wizard('sync')
    else:
        wizard()
        run()
