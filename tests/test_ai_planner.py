"""Isolated loopback tests. No external services, real credentials or game bindings."""
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from src.resources import TESTS_DIR
from src import ai_planner
from src import desktop_app as desktop
from src import offline
from src import service

KEY = 'synthetic-only-47cf-credential'
TEXT = '雷神 70 级，行秋 60 级。先把雷神拉到 90，天赋 166 升 199，再把行秋练到 80，天赋 144 升 188。'
GOAL = {'name':'雷神', 'from':70, 'to':90, 'currentTalents':[1,6,6], 'talents':[1,9,9]}
INTENT = dict(mode='grow', goals=[GOAL, {'name':'行秋','from':60,'to':80,
              'currentTalents':[1,4,4],'talents':[1,8,8]}],
              summary='先把经验书和摩拉留给雷电将军冲 90 级，剩余材料再分给行秋。')


class MockModel(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        self.respond(None)

    def do_POST(self):
        self.respond(json.loads(self.rfile.read(int(self.headers['Content-Length']))))

    def respond(self, body):
        srv = self.server
        srv.calls.append((self.path, self.headers.get('Authorization'), body))
        if srv.delay:
            time.sleep(srv.delay)
        if self.path == '/v1/models':
            answer = dict(data=[dict(id='model-a'),dict(id='model-b'),dict(id=KEY),dict(id=7)])
        elif self.path == '/api/tags':
            answer = dict(models=[dict(name='qwen3:8b'),dict(name='gemma3:4b')])
        else:
            value = srv.answer
            if body and len(body['messages'])==1:
                value = dict(ok=True)
            elif callable(value):
                payload = json.loads(body['messages'][1]['content'])
                value = value(payload['text'], payload.get('replies', []))
            message = dict(content=value if type(value) is str else json.dumps(value))
            answer = dict(message=message) if self.path=='/api/chat' else dict(choices=[dict(message=message)])
        raw = json.dumps(answer).encode()
        try:
            self.send_response(srv.status)
            self.send_header('Content-Type','application/json')
            if srv.status==302:
                self.send_header('Location', '/unexpected')
            self.send_header('Content-Length',str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
        except OSError:
            pass  # The timeout test deliberately closes its socket.


class PlannerTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.object(Path, 'home', return_value=self.root))
        self.enterContext(patch.object(offline, 'local_dir', side_effect=lambda name:self.root/name))
        self.enterContext(patch.object(service, 'single', side_effect=AssertionError('no execution')))
        self.enterContext(patch.object(service, 'record', side_effect=AssertionError('no reports')))
        checks = [dict(item=item, state='ok') for item in
                  ('BetterGI-MCP','管理员权限','游戏客户区','游戏语言','地方特产路线','战斗策略')]
        self.enterContext(patch.object(service, 'health', return_value=dict(checks=checks,blocks=[])))
        self.mock = self.enterContext(ThreadingHTTPServer(('127.0.0.1',0), MockModel))
        self.mock.calls, self.mock.answer, self.mock.status, self.mock.delay = [], INTENT, 200, 0
        self.base = f'http://127.0.0.1:{self.mock.server_port}'
        threading.Thread(target=self.mock.serve_forever,args=(.03,),daemon=True).start()
        self.addCleanup(self.mock.shutdown)
        self.srv = self.enterContext(desktop.Server())
        self.srv.timeout = .03
        self.thread = threading.Thread(target=self.srv.run)
        self.thread.start()
        self.addCleanup(self.stop)
        if self._testMethodName != 'capture':
            self.session = desktop.request(self.srv,'start',self.srv.start_token)[1]['session']
        self.openai = dict(provider='openai',baseUrl=self.base+'/v1',model='test-model',apiKey=KEY)

    def stop(self):
        self.srv.stop = True
        self.thread.join(4)

    def capture(self):
        def reply(text, replies):
            if text=='香菱80级':
                return 'not JSON'
            if '剧诗' in text:
                goal = {'name':'行秋','to':70}
                if replies == [dict(questions=['行秋现在是多少级？'], answer='60 级')]:
                    goal['from'] = 60
                return dict(mode='theater',goals=[goal],summary='优先补练行秋。')
            return INTENT
        self.mock.answer = reply
        self.srv.desk.workspace.update(onboardingDone=True,owned={'摩拉':800000,'天光·紫色':16,'黄金·蓝色':24,
                                              '雷霆数珠':18,'天云草实':108,'大英雄的经验':115})
        data = dict(url=self.srv.origin+'/?token='+self.srv.start_token,base=self.base,text=TEXT,
                    shots='--preview' in sys.argv)
        subprocess.run(['node',str(TESTS_DIR/'test_ai_ui.js')],cwd=desktop.ROOT,input=json.dumps(data),
                       text=True,check=True,timeout=60)

    def api(self, path, body=None, status=200):
        if path in ('ai_save','ai_clear'):
            body = dict(body or {},baseRevision=self.srv.desk.ai_revision)
        if path == 'preview':
            body = dict(body,baseRevision=self.srv.desk.workspace_revision)
        code, result = desktop.request(self.srv,path,self.session,body)
        self.assertNotIn(KEY,str(result))
        self.assertEqual(code,status,result)
        return result

    def test_config_key_and_origin(self):
        self.assertFalse(self.api('info')['ai']['ready'])
        local = self.api('parse_nl',dict(text=TEXT))
        self.assertEqual([g['levelFrom'] for g in local['plan']['goals']],[70,60])
        self.assertFalse(self.mock.calls)
        cfg = self.api('ai_save',self.openai)
        self.assertTrue(cfg['ready'] and cfg['hasKey'] and cfg['mask'])
        self.api('theme',dict(value='dark'))
        folder = self.root/'state'
        for p in folder.iterdir():
            self.assertNotIn(KEY.encode(),p.read_bytes())
        self.assertNotIn('apiKey',(folder/'workspace.json').read_text('utf8'))
        if os.name=='nt':
            blob = (folder/'ai-key.dpapi').read_bytes()
            self.assertEqual(json.loads(ai_planner._dpapi(blob,True))['key'],KEY)
            self.srv.desk = desktop.Desk()
            self.assertEqual(self.api('ai_config'),cfg)
        self.api('ai_test')
        self.assertEqual(self.mock.calls[-1][:2],('/v1/chat/completions','Bearer '+KEY))
        other = self.api('ai_save',dict(self.openai,baseUrl=self.base+'/other',apiKey=''))
        self.assertFalse(other['ready'])
        self.api('ai_test',status=400)
        self.assertEqual(len(self.mock.calls),1)
        self.assertFalse(self.api('ai_clear')['hasKey'])
        self.assertFalse((folder/'ai-key.dpapi').exists())

    def test_context_uses_china_server_day(self):
        self.api('ai_save',self.openai)
        for time,day,weekday in [('03:59:59','28','一'),('04:00:00','29','二')]:
            with patch.object(ai_planner,'datetime') as clock:
                clock.now.return_value=datetime.fromisoformat('2026-12-29T'+time+'+08:00')
                self.api('parse_nl',dict(text=TEXT))
            context=json.loads(self.mock.calls[-1][2]['messages'][1]['content'])['context']
            self.assertEqual((context['date'],context['weekday']),('2026-12-'+day,'星期'+weekday))

    def test_free_speech_and_public_context(self):
        self.api('ai_save',self.openai)
        self.api('workspace',dict(roster={'行秋':60},owned={'摩拉':10000}))
        self.api('preview',dict(text='香菱80级',owned={},roster={'行秋':60},inspect=False,condensed=False))
        now=datetime.now(timezone.utc).replace(microsecond=0)
        row=dict(desktop.offline.catalog()['hard'][-1], Name='private-import-label',
                 Begin=(now-timedelta(hours=1)).isoformat(),End=(now+timedelta(hours=1)).isoformat())
        self.api('import',dict(content=json.dumps([row])))
        self.mock.answer=dict(INTENT, goals=[dict(GOAL,weapon={'name':'「渔获」','from':60,'to':90}),INTENT['goals'][1]])
        result=self.api('parse_nl',dict(text=TEXT+'渔获60升90'))
        plan=result['plan']
        self.assertEqual(plan['resin'],'original')
        self.assertEqual([g['characterName'] for g in plan['goals']],['雷电将军','行秋'])
        self.assertEqual(plan['goals'][0]['weapon']['levelFrom'],60)
        self.assertTrue(plan['gaps'] and result['breakdown'])
        self.assertEqual(result['summary'],INTENT['summary'])
        body=self.mock.calls[0][2]
        context=json.loads(body['messages'][1]['content'])['context']
        self.assertEqual(set(context),{'date','weekday','roster','owned','goals','characters','weapons','schedules'})
        self.assertEqual(context['goals'][0]['name'],'香菱')
        self.assertEqual(context['roster'],{'行秋':60})
        self.assertEqual(context['owned'],{'摩拉':10000})
        self.assertIn('幽境赛季',str(context['schedules']))
        for private in [KEY,self.session,'private-import-label',str(self.root)]:
            self.assertNotIn(private,str(body))
            self.assertNotIn(private,str(self.srv.desk.data['report']))
        self.api('prepare',dict(ticket=result['ticket'],index=0),400)
        self.assertEqual(self.api('restore')['plan'],plan)
        self.assertEqual(len(self.mock.calls),1)

    def test_ollama(self):
        self.api('ai_save',self.openai)
        cfg=self.api('ai_save',dict(provider='ollama',model='qwen3:8b'))
        self.assertEqual(cfg['baseUrl'],ai_planner.OLLAMA)
        self.api('ai_save',dict(provider='ollama',baseUrl=self.base,model='qwen3:8b'))
        models=self.api('ai_models',dict(baseUrl=self.base))
        self.assertEqual(models['models'],['qwen3:8b','gemma3:4b'])
        self.api('ai_test')
        self.mock.answer=dict(mode='stygian',goals=[],summary='按本期幽境困难排期核对开放时间。')
        result=self.api('parse_nl',dict(text='今天能打幽境吗'))
        self.assertEqual(result['plan']['mode'],'stygian')
        self.assertEqual([c[0] for c in self.mock.calls],['/api/tags','/api/chat','/api/chat'])
        self.assertTrue(all(c[1] is None for c in self.mock.calls))

    def test_artifacts_are_local_read_only_commands(self):
        self.api('ai_save', self.openai)
        for text,action in [('查看圣遗物',dict(type='artifacts')),
                            ('看雷电将军圣遗物',dict(type='artifacts',name='雷电将军')),
                            ('请帮我看看香菱的圣遗物详情',dict(type='artifacts',name='香菱'))]:
            self.assertEqual(self.api('parse_nl',dict(text=text))['actions'],[action])
        self.assertEqual(self.mock.calls,[])
        self.assertEqual(self.srv.desk.workspace.data['goals'],[])

    def test_local_shortcuts_resolve_names_and_keep_action_scope(self):
        self.api('ai_save',self.openai)
        for text, action in [
            ('圣遗物',dict(type='artifacts')), ('看看雷神的圣遗物',dict(type='artifacts',name='雷电将军')),
            ('Furina 圣遗物面板',dict(type='artifacts',name='芙宁娜')),
            ('推荐配队',dict(type='recommendTeam')), ('配队',dict(type='recommendTeam')),
            ('扫一下背包',dict(type='scanBag')), ('扫描所有角色',dict(type='autoScan')),
            ('只扫缺的材料',dict(type='scanMissingBag')), ('扫描全部材料',dict(type='scanAllBag')),
            ('更新',dict(type='checkUpdate')), ('检查版本更新',dict(type='checkUpdate')),
            ('查看这期剧诗排期',dict(type='theater',target=0)),
            ('本期幻想真境剧诗卓越模式',dict(type='theater',target=22)),
            ('幽境',dict(type='countdown')), ('看看幽境危战还有多久',dict(type='countdown')),
            ('排入一轮幽境困难',dict(type='reviewHard'))]:
            with self.subTest(text=text):
                result=self.api('parse_nl',dict(text=text))
                self.assertEqual(result['actions'],[action])
                self.assertNotIn('ticket',result)
        self.assertFalse(self.mock.calls)
        self.assertEqual(self.srv.desk.workspace.data['goals'],[])
        ask=self.api('parse_nl',dict(text='扫描'))
        self.assertNotIn('actions',ask)
        self.assertEqual(self.api('parse_nl',dict(text='扫描',replies=[
            dict(questions=ask['questions'],answer='背包')]))['actions'],[dict(type='scanBag')])
        self.assertFalse(self.mock.calls)

    def test_c11_engine_confirmation_precedes_controls_model_and_dispatch(self):
        self.api('ai_save',self.openai)
        old=self.api('preview',dict(text='行秋60升80',roster={},owned={},condensed=False,inspect=False))
        self.assertTrue(old['ticket'])
        goals=self.srv.desk.workspace.data['goals']
        with patch.object(ai_planner,'controls',side_effect=AssertionError('must ask first')):
            for text in ('不用浓缩','不要花120体力','别刷 5 次','最多两轮','不刷五轮，改用40原粹',
                         '雷神90级，别用浓缩，刷一轮','不要超过80体力','40和200原粹','２００原粹，４０原粹',
                         '40原粹刷五轮','刷五轮用1个浓缩','剧诗用40体力','幽境困难40原粹',
                         '用脆弱树脂','刷6轮','浓缩两个','用完全部树脂'):
                with self.subTest(text=text):
                    result=self.api('parse_nl',dict(text=text))
                    self.assertIn('请确认',result['questions'][0])
                    self.assertEqual(result['options'],[])
                    self.assertFalse({'ticket','plan','actions','resinPlan'} & result.keys())
                    self.assertEqual(self.srv.desk.workspace.data['goals'],goals)
                    self.assertIsNone(self.srv.desk.ticket)
            for text,answer in [('行秋80级','不要刷五轮'),('不要刷五轮','好的')]:
                result=self.api('parse_nl',dict(text=text,replies=[dict(questions=['怎样安排？'],answer=answer)]))
                self.assertIn('请确认',result['questions'][0])
        self.assertFalse(self.mock.calls)
        service.single.assert_not_called()

    def test_c11_explicit_reply_keeps_the_requested_character(self):
        self.api('ai_save',self.openai)
        self.api('preview',dict(text='行秋60升80',roster={},owned={},condensed=False,inspect=False))
        text='雷神从70到90，别用浓缩，刷五轮，不采集'
        ask=self.api('parse_nl',dict(text=text))
        reply=dict(questions=ask['questions'],answer='80原粹')
        result=self.api('parse_nl',dict(text=text,replies=[reply]))
        self.assertEqual([g['characterName'] for g in result['plan']['goals']],['雷电将军'])
        self.assertEqual(result['resinPlan'],dict(ai_planner.DEFAULT_RESIN,rounds=2))
        self.assertFalse(self.mock.calls)

    def test_c12_model_must_preserve_explicit_facts(self):
        self.api('ai_save',self.openai)
        raiden = dict(name='雷电将军',to=90)
        plan = ai_planner.DEFAULT_RESIN
        for text,goal,control,question in [
            ('雷神90级，40原粹',raiden,dict(plan,rounds=5),'树脂'),
            ('雷神90级',raiden,dict(plan,rounds=2),'树脂'),
            ('雷神90级，刷一轮',raiden,dict(plan,condensed=True),'树脂'),
            ('雷神90级，不采集',raiden,dict(plan,includeCollect=True),'采集'),
            ('雷神90级，加上采集',raiden,plan,'采集'),
            ('水神升到90级',raiden,None,'芙宁娜'),
            ('雷神和行秋都练到90级',raiden,None,'行秋'),
            ('雷神升到90级',dict(raiden,**{'from':70}),None,'雷电将军现在是多少级'),
            ('雷神90级',dict(raiden,**{'from':90}),None,'雷电将军现在是多少级'),
            ('雷神从50级升90级',dict(raiden,**{'from':1}),None,'雷电将军现在是多少级'),
            ('雷神90级武器渔获90级',dict(raiden,weapon={'name':'渔获','from':60,'to':90}),None,'渔获')]:
            with self.subTest(text=text):
                self.mock.answer=dict(summary='直接采用。',goals=[goal])
                if control:
                    self.mock.answer['resinPlan']=control
                result=self.api('parse_nl',dict(text=text))
                self.assertIn(question,result['questions'][0])
                self.assertNotIn('直接采用',str(result))
                self.assertFalse({'ticket','plan','actions'} & result.keys())
                self.assertEqual(self.srv.desk.workspace.data['goals'],[])
        service.single.assert_not_called()

    def test_c12_follow_up_uses_user_levels_not_suggested_numbers(self):
        self.api('ai_save',self.openai)
        text='帮我把雷神升到90级，40原粹'
        self.mock.answer=dict(summary='核对养成。',goals=[GOAL])
        first=self.api('parse_nl',dict(text=text))
        self.assertEqual(first['questions'],['雷电将军现在是多少级？'])
        self.assertNotIn('plan',self.api('parse_nl',dict(text=text,replies=[
            dict(questions=['雷电将军70级对吗？'],answer='嗯')])))
        reply=dict(text=text,replies=[dict(questions=first['questions'],answer='70 级')])
        self.mock.answer['resinPlan']=dict(ai_planner.DEFAULT_RESIN,rounds=5)
        self.assertIn('树脂',self.api('parse_nl',reply)['questions'][0])
        self.mock.answer.pop('resinPlan')
        result=self.api('parse_nl',reply)
        self.assertEqual(result['plan']['goals'][0]['levelFrom'],70)
        self.assertEqual(result['resinPlan'],ai_planner.DEFAULT_RESIN)

    def test_account_weapon_start_is_used_only_when_omitted_and_matching(self):
        self.srv.desk.workspace.update(accountChars={'雷电将军':dict(level=70,talents=[1,6,6],
            weapon=dict(name='渔获',level=60,ascension=4))})
        for instruction,start in [('渔获90级',60),('渔获从1级升到90级',1),('西风长枪90级',1)]:
            result=self.api('parse_nl',dict(text='雷神90级，武器'+instruction))
            self.assertEqual(result['plan']['goals'][0]['weapon']['levelFrom'],start)
            weapon=self.srv.desk.workspace.data['goals'][0]['weapon']
            self.assertEqual(weapon.get('ascension'),4 if start==60 else None)
        self.assertFalse(self.mock.calls)
        self.api('ai_save',self.openai)
        self.mock.answer=dict(summary='按原话核对。',goals=[
            dict(name='雷神',to=90,weapon=dict(name='渔获',to=90))])
        for desc,levels in [('雷神90级，武器渔获90级',(70,60)),('雷神从65升90，武器渔获从1升90',(65,1))]:
            goal=self.api('parse_nl',dict(text=desc))['plan']['goals'][0]
            self.assertEqual((goal['levelFrom'],goal['weapon']['levelFrom']),levels)

    def test_probe_without_saving_and_local_reinspection(self):
        self.api('ai_test', self.openai)
        self.assertFalse(self.api('ai_config')['hasKey'])
        self.assertFalse((self.root/'state/ai-settings.json').exists())
        self.api('ai_save', self.openai)
        goal=dict(GOAL, currentTalents=[1,10,9],talents=[1,10,10],
                  weapon={'name':'渔获','from':60,'to':90})
        self.mock.answer=dict(INTENT,goals=[goal])
        result=self.api('parse_nl',dict(text='雷神从70升90，战技已满，爆发从9升10，渔获从60升90'))
        recheck=self.api('preview',dict(text='雷电将军从70→90天赋1/10/9到1/10/10武器「渔获」从60→90',
                                        owned={},roster={},inspect=True,condensed=False))
        self.assertEqual(recheck['plan'],result['plan'])
        self.assertEqual(len(self.mock.calls),2)
        self.assertTrue(self.api('ai_save',dict(provider='off'))['hasKey'])
        self.assertFalse(self.api('ai_config')['ready'])
        self.assertEqual(len(self.api('parse_nl',dict(text=TEXT))['plan']['goals']),2)
        self.assertEqual(len(self.mock.calls),2)

    def test_invalid_intent_and_engine_rejection(self):
        self.api('ai_save',self.openai)
        invalid=[dict(INTENT,condensed=True),dict(INTENT,execute=True),dict(INTENT,questions=[1]),
                 dict(INTENT,summary=KEY),dict(INTENT,mode='farm'),dict(INTENT,goals=[GOAL,GOAL])]
        for fields in [dict(name='不在名录里'),dict(talents=[1,1,1]),dict(to=75),
                       {'from':True},dict(artifact=True),dict(fragile=1),dict(talents=[1,10,11]),
                       dict(weapon=dict(name='渔获',to=90,condensed=True))]:
            invalid.append(dict(INTENT,goals=[dict(GOAL,**fields)]))
        for value in invalid:
            self.mock.answer=value
            result=self.api('parse_nl',dict(text=TEXT))
            self.assertTrue(result['fallback'])
            self.assertIn('本地规则',result['summary'])
            self.assertEqual([g['characterName'] for g in result['plan']['goals']],['雷电将军','行秋'])
            self.assertNotIn('weapon',self.srv.desk.workspace.data['goals'][0])
        self.mock.answer=dict(INTENT,goals=[dict(GOAL,weapon=dict(name='西风剑',to=90))])
        self.assertTrue(self.api('parse_nl',dict(text=TEXT))['fallback'])
        self.assertEqual(self.srv.desk.workspace.data['goals'][0]['talents'],[1,9,9])

    def test_five_round_budget_and_model_bounds(self):
        expected = dict(rounds=5,condensed=False,includeCollect=False)
        for words in ('今天先花200体力','刷五次','5轮','把体力改成200'):
            self.assertEqual(ai_planner.controls(words,{})[1],expected)
        self.assertEqual(ai_planner.validate(dict(INTENT,resinPlan=expected),
                                           self.srv.desk.workspace,TEXT)['resinPlan'],expected)
        for mode, changes in [('grow',dict(rounds=6)),('grow',dict(rounds=True)),
                              ('grow',dict(condensed=True)),('stygian',{}),('theater',{})]:
            with self.assertRaises(ai_planner.PlannerError):
                ai_planner.resin_plan(dict(expected,**changes),mode)
        with self.assertRaises(ai_planner.PlannerError):
            ai_planner.controls('花240体力',{})

    def test_offline_compound_aliases_and_budget(self):
        text = '帮我把冰神和达尼卡都练到90级，天赋1/9/9；仆人80，水神80，龙王90；雷神从70到90，天赋166升199，武器渔获从60升90，今天先花120体力，顺便把特产采了'
        result = self.api('parse_nl',dict(text=text))
        goals = result['plan']['goals']
        self.assertEqual([g['characterName'] for g in goals],['安娜丝塔夏','达妮卡','阿蕾奇诺','芙宁娜','那维莱特','雷电将军'])
        self.assertEqual(goals[1]['talentTo'],[1,9,9])
        self.assertEqual(goals[-1]['weapon']['levelFrom'],60)
        self.assertEqual(result['resinPlan'],dict(rounds=3,condensed=False,includeCollect=True))
        self.assertFalse(self.mock.calls)

    def test_offline_level_question_continues_and_online_answer_can_fail(self):
        text = '本期剧诗把行秋补到70级'
        first = self.api('parse_nl',dict(text=text))
        self.assertEqual(first['questions'],['行秋现在是多少级？'])
        self.api('ai_save',dict(provider='ollama',baseUrl=self.base,model='local'))
        self.mock.answer = 'invalid'
        result = self.api('parse_nl',dict(text=text,replies=[dict(questions=first['questions'],answer='53')]))
        self.assertTrue(result['fallback'])
        self.assertEqual(result['plan']['goals'][0]['levelFrom'],53)
        self.assertEqual(result['plan']['mode'],'theater')
        self.assertEqual(result['plan']['tasks'],[])

    def test_model_prose_and_outage_do_not_leak_or_dispatch(self):
        self.api('ai_save',self.openai)
        for bad in [dict(INTENT,summary='自动生成战斗循环'),dict(INTENT,questions=['要自造战斗脚本吗？']),
                    dict(INTENT,quickReplies=['生成战斗脚本'],questions=['需要吗？'])]:
            self.mock.answer = bad
            result = self.api('parse_nl',dict(text='打幽境困难'))
            self.assertTrue(result['fallback'])
            self.assertIn('匹配现有战斗策略',result['summary'])
            self.assertNotIn('生成',str(result))
        with patch.object(ai_planner,'_request',side_effect=ConnectionError('offline')):
            result = self.api('parse_nl',dict(text='仆人80级'))
            self.assertTrue(result['fallback'])
            self.assertEqual(result['plan']['goals'][0]['characterName'],'阿蕾奇诺')

    def test_unknown_theater_level(self):
        self.api('ai_save',self.openai)
        for goal in [{'name':'行秋','to':70},{'name':'行秋','from':1,'to':70}]:
            self.mock.answer=dict(mode='theater',goals=[goal],summary='先核对行秋的等级。')
            result=self.api('parse_nl',dict(text='这期剧诗把行秋补到70'))
            self.assertNotIn('plan',result)
            self.assertTrue(result['questions'])
            self.assertFalse(self.api('info')['workspace']['roster'])
        self.api('workspace',dict(roster={'行秋':65}))
        self.mock.answer=dict(mode='theater',goals=[{'name':'行秋','to':70}],summary='行秋还差 5 级。')
        plan=self.api('parse_nl',dict(text='剧诗补到70'))['plan']
        self.assertEqual(plan['goals'][0]['levelFrom'],65)
        self.assertFalse(plan['tasks'])
        self.mock.answer=dict(mode='grow',goals=[],summary='需要补充角色信息。',questions=['想练谁？'])
        self.assertNotIn('ticket',self.api('parse_nl',dict(text='想练个人')))

    def test_follow_up_level_requires_user_evidence(self):
        self.api('ai_save',self.openai)
        text = '剧诗把行秋补到70级'
        self.mock.answer = dict(mode='theater',goals=[{'name':'行秋','from':60,'to':70}],summary='先练行秋。')
        questions = self.api('parse_nl',dict(text=text))['questions']
        replies = [dict(questions=questions, answer='60 级')]
        result = self.api('parse_nl',dict(text=text,replies=replies))
        self.assertEqual(result['plan']['goals'][0]['levelFrom'],60)
        payload = json.loads(self.mock.calls[-1][2]['messages'][1]['content'])
        self.assertEqual((payload['text'],payload['replies']),(text,replies))
        self.assertFalse(self.api('info')['workspace']['roster'])
        for q,a in [('行秋60级对吗？','不对'),('行秋现在是多少级？','50'),('行秋、香菱现在分别是多少级？','60')]:
            result = self.api('parse_nl',dict(text=text,replies=[dict(questions=[q],answer=a)]))
            self.assertNotIn('ticket',result)
            self.assertEqual(result['questions'],questions)
        calls = len(self.mock.calls)
        for invalid in [[], [{}], [dict(questions=[],answer='60')], [dict(replies[0],answer=' ')],
                        [dict(replies[0],execute=True)], replies*13]:
            self.api('parse_nl',dict(text=text,replies=invalid),400)
        self.assertEqual(len(self.mock.calls),calls)

    def test_online_models(self):
        body = dict(self.openai)
        del body['model']
        self.assertEqual(self.api('ai_models',body)['models'],['model-a','model-b'])
        self.assertEqual(self.mock.calls[-1],('/v1/models','Bearer '+KEY,None))
        self.api('ai_save',self.openai)
        body['apiKey']=''
        self.assertEqual(self.api('ai_models',body)['models'],['model-a','model-b'])
        self.api('ai_models',dict(body,baseUrl=self.base+'/other'),400)
        self.api('ai_models',dict(body,unknown='x'),400)
        self.assertEqual(len(self.mock.calls),2)

    def test_late_model_reply_cannot_replace_local_plan(self):
        self.api('ai_save',dict(provider='ollama',baseUrl=self.base,model='local'))
        waiting = threading.Event()
        def late(messages):
            waiting.wait(3)
            return INTENT
        try:
            with patch.object(ai_planner,'TIMEOUT',.05),patch.object(self.srv.desk.ai,'chat',side_effect=late) as chat:
                for text in ('仆人80级','水神90级'):
                    self.assertTrue(self.api('parse_nl',dict(text=text))['fallback'])
                self.assertEqual(chat.call_count,1)
        finally:
            waiting.set()
            self.srv.desk.ai.pending_chat.join(1)
        self.assertEqual(self.srv.desk.workspace.data['goals'][0]['name'],'芙宁娜')

    def test_failures_and_no_retry(self):
        for bad in ['file:///x','ftp://localhost','http://user@localhost','http://localhost?key=x',
                    'http://localhost#x','https://127.0.0.1:99999','http://127.0.0.1/\n']:
            self.api('ai_save',dict(self.openai,baseUrl=bad),400)
        self.api('ai_models',dict(baseUrl='http://invalid.example'),400)
        self.api('ai_save',self.openai)
        for value in ['not json','{"mode":"grow","mode":"theater"}','{"mode":NaN}']:
            self.mock.answer=value
            self.assertTrue(self.api('parse_nl',dict(text=TEXT))['fallback'])
        self.mock.answer=KEY
        for status,code in [(302,'AI_REDIRECT'),(401,'AI_AUTH'),(500,'AI_HTTP')]:
            self.mock.status=status
            self.assertTrue(self.api('parse_nl',dict(text=TEXT))['fallback'],code)
        self.mock.status=200
        self.mock.delay=.25
        with patch.object(ai_planner,'TIMEOUT',.05):
            self.assertTrue(self.api('parse_nl',dict(text=TEXT))['fallback'])
        self.assertEqual(len(self.mock.calls),7)
        self.assertTrue(all(path=='/v1/chat/completions' for path,_,_ in self.mock.calls))


if __name__=='__main__':
    if sys.argv[1:] in (['--preview'], ['--browser']):
        result=unittest.TextTestRunner().run(PlannerTest('capture'))
        sys.exit(not result.wasSuccessful())
    unittest.main()
