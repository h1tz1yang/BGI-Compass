"""Natural language commands and plan confirmation. No real game, credentials, or remote model."""
from contextlib import ExitStack
from http.server import ThreadingHTTPServer
import json
import subprocess
import sys
import threading
import unittest
from unittest.mock import patch

from src.resources import TESTS_DIR
from src import ai_planner
from src import desktop_app as desktop
from src import healer
from src import onboarding
from src import service
from tests.test_ai_planner import MockModel
from tests.test_compass import REAL_SINGLE, sandbox, verified
from tests.test_ui import fixture

TEAM = ['雷电将军','行秋','香菱','班尼特']
TEAM_FIXTURE = '雷电将军 q()\n行秋 q()\n香菱 q()\n班尼特 q()\n'
GOALS = [{'name':n,'from':70,'to':90,'currentTalents':[1,6,6],'talents':[1,9,9]} for n in TEAM]
GOALS[0]['weapon'] = {'name':'渔获','from':60,'to':90}


def budget(n=1, collect=False, condensed=False):
    return dict(rounds=n, condensed=condensed, includeCollect=collect)


def team_account():
    rows = {n:dict(level=70,talents=[1,6,6]) for n in TEAM}
    rows['雷电将军']['weapon'] = dict(name='渔获',level=60)
    return rows


def choices():
    return dict(summary='今天想先提升哪一部分？', questions=['选一套直接加入今日计划，也可以告诉我你的偏好。'],
                quickReplies=['先练输出','优先补辅助','只刷一轮'],
                options=[dict(title=title,reason=why,patch=dict(mode='grow', goals=goals, resinPlan=budget(n)))
                         for title,why,goals,n in [
                             ('雷电将军 · 强化爆发','先刷天赋书，再补渔获的突破材料。',GOALS[:1],2),
                             ('行秋与香菱 · 补齐后台','两位副输出一起练，优先升级元素爆发。',GOALS[1:3],3),
                             ('班尼特 · 轻量养成','只安排一轮秘境，留出体力做其他任务。',GOALS[3:],1)]])


def environment(stack):
    target, _, info = sandbox(stack)
    checks = [dict(item=k,state='ok') for k in ('BetterGI-MCP','管理员权限','游戏客户区','游戏语言','战斗策略')]
    service.health.return_value = dict(checks=checks,blocks=[],setup=onboarding.options(info),root=target)
    return target


class Integration(unittest.TestCase):
    def setUp(self):
        self.target = environment(self.enterContext(ExitStack()))
        self.desk = desktop.Desk()
        self.desk.ai.options['provider'] = 'ollama'
        self.chat = self.enterContext(patch.object(self.desk.ai,'chat'))
        self.single = self.enterContext(patch.object(service,'single',side_effect=AssertionError('no dispatch')))

    def parse(self, text, value):
        self.chat.return_value = value
        return self.desk.action('parse_nl',dict(text=text))

    def test_compound_question_selection_and_relative_edits(self):
        self.desk.workspace.update(accountChars=team_account())
        first = self.parse('最近不知道练谁',choices())
        self.assertEqual(first['quickReplies'][0],'先练输出')
        self.assertFalse(self.desk.workspace.data['goals'])
        self.assertIsNone(self.desk.ticket)
        with self.assertRaises(ValueError):
            self.desk.action('apply_option',dict(choiceId=first['choiceId'],index=True))
        result = self.parse('选第一个，再把体力改成120',dict(summary='三轮秘境。',resinPlan=budget(3)))
        self.assertEqual(result['resinPlan'],budget(3))
        self.assertTrue(result['plan']['goals'][0]['weapon'])
        self.assertEqual(self.chat.call_count,1)
        self.assertIsNone(self.desk.choices)
        result = self.parse('用雷国，去掉武器，加上采集',dict(summary='优先天赋。',goals=[{k:v for k,v in GOALS[0].items()
                                    if k!='weapon'}],resinPlan=budget(3,True),teamStrategy='雷国'))
        payload = json.loads(self.chat.call_args.args[0][1]['content'])
        self.assertEqual(payload['current']['goals'][0]['weapon']['name'],'渔获')
        self.assertNotIn('选第一个',str(payload['history']))
        self.assertFalse(result['plan']['goals'][0].get('weapon'))
        self.assertEqual(result['teamStrategy'],'雷国')
        self.assertEqual(result['resinPlan'],budget(3,True))
        self.assertNotIn('history',self.desk.workspace.data)
        self.single.assert_not_called()

    def test_relative_edits_preserve_other_goals(self):
        danika = {'name':'达妮卡','from':60,'to':80}
        self.desk.workspace.update(goals=[GOALS[0],GOALS[2],danika])
        for text in ('把刚才的武器去掉','改成先练达妮卡','别刷香菱了'):
            self.desk.parse_nl(text)
        goals = self.desk.workspace.data['goals']
        self.assertEqual(goals,[danika,{k:v for k,v in GOALS[0].items() if k!='weapon'}])
        self.desk.parse_nl('别刷达妮卡了')
        self.assertTrue(self.desk.parse_nl('别刷雷电将军了')['cleared'])
        self.assertFalse(self.desk.workspace.data['goals'])
        self.chat.assert_not_called()

    def test_selection_consumes_exact_card_without_asking_model_again(self):
        self.desk.workspace.update(accountChars=team_account())
        for text,index,rounds in [('选第1个',0,2),('选第 1 个',0,2),('选择第二个',1,3),
                                  ('选第３个，再把体力改为８０',2,2)]:
            with self.subTest(text=text):
                first=self.parse('最近不知道练谁',choices())
                card=first['options'][index]['patch']
                self.chat.reset_mock()
                result=self.desk.parse_nl(text)
                self.chat.assert_not_called()
                self.assertEqual(self.desk.workspace.data['goals'],card['goals'])
                self.assertEqual(result['resinPlan'],budget(rounds))
                self.assertTrue(result['ticket'])
                self.assertNotIn('options',result)
                self.assertIsNone(self.desk.choices)
                with self.assertRaises(ai_planner.PlannerError):
                    self.desk.parse_nl('选第1个')
                self.chat.assert_not_called()
        first=self.parse('最近不知道练谁',choices())
        self.chat.reset_mock()
        result=self.desk.parse_nl('最近不知道练谁',[dict(questions=first['questions'],answer='选第 2 个')])
        self.assertEqual(self.desk.workspace.data['goals'],GOALS[1:3])
        self.assertEqual(result['resinPlan'],budget(3))
        self.chat.assert_not_called()
        for text in ('选第0个','选第12个','选第四个'):
            self.parse('最近不知道练谁',choices())
            self.chat.reset_mock()
            with self.assertRaises(ai_planner.PlannerError):
                self.desk.parse_nl(text)
            self.chat.assert_not_called()
        self.single.assert_not_called()

    def test_engine_budget_positive_forms_and_collect_negation(self):
        self.desk.ai.options['provider']='off'
        for text,expected in [('雷神90，刷两次，用80体力',budget(2)),('雷神90，预算120',budget(3)),
                              ('雷神90，２００原粹，刷５轮',budget(5)),('雷神90，用1个浓缩',budget(1,False,True)),
                              ('雷神90，加上采集，40原粹',budget(1,True)),
                              ('雷神90，不用采集，40原粹',budget()),('幽境困难20原粹',budget())]:
            with self.subTest(text=text):
                result=self.desk.parse_nl(text)
                self.assertEqual(result['resinPlan'],expected)
                self.assertEqual(result['plan']['mode'],'stygian' if '幽境' in text else 'grow')
        self.chat.assert_not_called()
        self.single.assert_not_called()

    def test_c12_checks_each_card_and_preserves_existing_budget(self):
        self.desk.workspace.update(accountChars=team_account(),goals=GOALS[:1])
        for text,change,reason in [('雷神90级，40原粹',dict(resinPlan=budget(5)),'树脂'),
                                   ('雷神90级，不采集',dict(resinPlan=budget(1,True)),'采集'),
                                   ('雷神90级',dict(goals=GOALS[1:2]),'雷电将军'),
                                   ('雷神90级',dict(goals=[dict(GOALS[0],**{'from':20})]),'多少级')]:
            cards=choices()
            for card in cards['options']:
                card['patch']=dict(goals=GOALS[:1],resinPlan=budget())
            cards['options'][-1]['patch'].update(change)
            result=self.parse(text,cards)
            self.assertIn(reason,result['questions'][0])
            self.assertFalse(result['options'])
            self.assertIsNone(self.desk.choices)
            self.assertIsNone(self.desk.ticket)
        self.desk.parse_nl('只刷两轮')
        result=self.parse('安排雷神90级',dict(summary='加到五轮。',goals=GOALS[:1],resinPlan=budget(5)))
        self.assertIn('树脂',result['questions'][0])
        self.assertEqual(self.desk.intent['resinPlan'],budget(2))
        self.assertEqual(self.desk.workspace.data['goals'],GOALS[:1])
        self.single.assert_not_called()

    def test_cards_one_use_and_offline_starters(self):
        self.desk.ai.options['provider']='off'
        self.assertTrue(self.desk.parse_nl('最近不知道练谁')['needsAccount'])
        self.desk.workspace.update(accountChars={n:dict(level=65,talents=[1,4,5]) for n in TEAM})
        for query in ('最近不知道练谁','随便刷点体力','帮我规划下这周体力','帮我准备剧诗'):
            result = self.desk.parse_nl(query)
            self.assertEqual(len(result['options']),3)
            self.assertEqual(len(result['quickReplies']),3)
            for card in result['options']:
                for goal in card['patch']['goals']:
                    self.assertIn(goal['name'],TEAM)
                    self.assertEqual(goal['from'],65)
            body = dict(choiceId=result['choiceId'],index=1)
            applied = self.desk.action('apply_option',body)
            with self.assertRaises(ValueError):
                self.desk.action('apply_option',body)
        self.assertEqual(applied['theaterTarget'],18)
        self.assertEqual(applied['plan']['mode'],'theater')
        self.chat.assert_not_called()

    def test_relative_controls_append_remove_and_priority(self):
        self.desk.ai.options['provider']='off'
        self.desk.workspace.update(goals=[dict(GOALS[0],talents=[1,7,7]),{'name':'可莉','from':40,'to':80},GOALS[3]])
        parse=self.desk.parse_nl
        parse('今天先花 120 体力')
        parse('顺便把特产采了')
        parse('再把香菱加上')
        parse('天赋改成 1/9/9')
        result=parse('换成先练辅助')
        self.assertEqual(result['plan']['goals'][0]['characterName'],'班尼特')
        self.assertEqual(self.desk.workspace.data['goals'][2],GOALS[0])
        self.assertEqual(result['resinPlan'],budget(3,True))
        parse('把雷电将军去掉')
        self.assertEqual(parse('只刷一轮')['resinPlan'],budget(1,True))
        self.assertEqual(parse('用 1 个浓缩')['resinPlan'],budget(1,True,True))
        result=parse('只用原粹')
        self.assertEqual(result['resinPlan'],budget(1,True))
        self.assertEqual([g['name'] for g in self.desk.workspace.data['goals']],['班尼特','香菱','可莉'])
        self.chat.assert_not_called()

    def test_starters_use_only_known_roles_and_open_days(self):
        self.desk.workspace.update(accountChars={'行秋':dict(level=66,talents=[1,4,4])})
        result=self.parse('帮我规划下这周体力',choices())
        self.assertTrue(result['questions'])
        self.assertIn('本地规则',result['summary'])
        self.assertEqual(len(result['options']),2)
        self.chat.assert_not_called()
        result=self.parse('最近不知道练谁',choices())
        self.assertTrue(result['fallback'])
        self.assertEqual(len(result['options']),2)
        self.assertTrue(all(c['patch']['goals'][0]['name']=='行秋' for c in result['options']))
        self.assertNotEqual(result['options'][0]['patch'],result['options'][1]['patch'])
        self.desk.workspace.update(roster={'香菱':40,'雷电将军':88})
        days=service.engine(op='bookDays')['days']
        cards=ai_planner.suggest('最近不知道练谁',self.desk.workspace,days['香菱'])['options']
        self.assertEqual(cards[0]['patch']['goals'][0]['name'],'香菱')
        self.assertIn('今日开放',cards[0]['reason'])

    def test_model_card_prose_is_checked(self):
        self.desk.workspace.update(accountChars={n:dict(level=70,talents=[1,6,6]) for n in TEAM})
        bad=choices()
        bad['options'][0]['reason']='自动生成战斗循环'
        result=self.parse('最近不知道练谁',bad)
        self.assertTrue(result['fallback'])
        self.assertNotIn('生成战斗',str(result))
        self.assertEqual(len(result['options']),3)

    def test_theater_count_and_gap(self):
        period=dict(item='剧诗',state='本期',opening=['香菱'],special=['可莉'],elements=['水元素'])
        self.desk.workspace.update(roster={'香菱':20,'行秋':61,'芙宁娜':63,'可莉':58,'那维莱特':80,'雷电将军':50})
        with patch.object(desktop,'public_schedule',return_value=[period]):
            self.assertEqual(self.desk.parse_nl('帮我凑够 22 人打剧诗')['theaterTarget'],22)
            result=self.desk.parse_nl('把本期剧诗缺的 3 个补一下')
        self.assertEqual({g['characterName'] for g in result['plan']['goals']},{'行秋','芙宁娜','可莉'})
        self.assertEqual(result['theaterTarget'],22)
        self.assertFalse(result['plan']['tasks'])

    def test_theater_uses_edited_pool_and_selected_level(self):
        period=dict(item='剧诗',state='本期',opening=['香菱'],special=['可莉'],elements=['水元素'])
        self.desk.workspace.update(roster={'行秋':60,'可莉':59},
                                   accountChars={'芙宁娜':dict(level=58,talents=[1,1,1])})
        with patch.object(desktop,'public_schedule',return_value=[period]):
            result=self.desk.parse_nl('帮我凑够 8 人打剧诗')
        self.assertEqual(result['theaterTarget'],8)
        self.assertEqual([(g['characterName'],g['levelTo']) for g in result['plan']['goals']],[('可莉',60)])

    def test_unsafe_nested_options_are_atomic(self):
        valid = choices()
        valid['options'][2]['patch']['resinPlan'] = budget(5)
        self.assertEqual(ai_planner.validate(valid,self.desk.workspace,'选一个')['options'][2]['patch']['resinPlan'],budget(5))
        for unsafe in [budget(True),budget(1,1),budget(6),budget(2,False,True),dict(budget(),fragile=True),
                       dict(budget(),transient=True),dict(budget(),maxResin=999)]:
            bad = choices()
            bad['options'][2]['patch']['resinPlan'] = unsafe
            with self.assertRaises(ai_planner.PlannerError):
                ai_planner.validate(bad,self.desk.workspace,'选一个')
            self.assertTrue(self.parse('选一个',bad)['fallback'])
            self.assertIsNone(self.desk.choices)
        for patch_data in [dict(mode='stygian',resinPlan=budget(2)),dict(theaterTarget=15),
                           dict(teamStrategy='../abc'),dict(teamStrategy='abc\\x'),dict(execute=True)]:
            result = self.parse('修改',dict(summary='修改。',**patch_data))
            self.assertTrue(result['fallback'])
            self.assertNotIn('ticket',result)
            self.assertFalse(self.desk.workspace.data['goals'])
        self.single.assert_not_called()

    def test_existing_strategy_only_and_confirmation(self):
        self.desk.workspace.update(goals=GOALS)
        act=self.desk.action
        folder=self.target/'User/AutoFight'
        folder.mkdir(parents=True)
        for endpoint in ('fight_preview','fight_install'):
            with self.assertRaises((ValueError,service.Failure)):
                act(endpoint,{})
        self.assertFalse(list(folder.iterdir()))
        path=folder/'雷国.txt'
        path.write_text(TEAM_FIXTURE,'utf8')
        match=act('health',{})['env']['fight']
        self.assertEqual(match['selected'],'雷国')
        result=act('preview',dict(text='；'.join(n+'90级天赋188' for n in TEAM+['可莉']),roster={},owned={},
                                  condensed=False,inspect=True))
        review=act('prepare',dict(ticket=result['ticket'],index=0,rounds=1,collect=False))
        self.assertEqual(review['strategy'],'雷国')
        review.pop('task')
        with self.assertRaises(service.Failure):
            act('execute',dict(review,ticket=result['ticket'],confirmed=True,strategy='改名'))
        self.single.assert_not_called()

    def test_confirmed_file_must_still_match_at_dispatch(self):
        folder=self.target/'User/AutoFight'
        folder.mkdir(parents=True)
        path=folder/'雷国.txt'
        path.write_text('雷电将军 q()','utf8')
        data=service.engine(text='；'.join(n+'90级天赋188' for n in TEAM+['可莉']))
        data['fight']=service.strategy_binding(self.target,'雷国')
        path.write_text('雷电将军 e()','utf8')
        with patch.object(service,'engine',return_value=data) as engine:
            with self.assertRaises(service.Failure) as raised:
                REAL_SINGLE(data,0)
            self.assertEqual(raised.exception.code,'STRATEGY_CHANGED')
            engine.assert_called_once_with(input=data['input'])

    def test_route_failure_must_be_bound_to_completed_job(self):
        route=dict(kind='collection',material='绝云椒椒')
        request=dict(id='x',task=route,approvedResin='none')
        report=dict(id='x',task=route,resin='none',stage='evidence',action='single',delta=verified('x','none')['delta'],
                    dispatched=True,code='PATH_STUCK',status='failed')
        job=dict(id=1,kind='javascript',running=False,cancelled=False)
        for change in ({},{'delta':{}},{'task':{}},{'resin':'original'},{'stage':'dispatch'}):
            with self.assertRaises(service.Failure) as raised:
                service.validate_result(dict(report,**change),job,1,request)
            self.assertEqual(raised.exception.code,'REPORT_INVALID' if change else 'PATH_STUCK')
        with self.assertRaises(service.Failure) as raised:
            service.validate_result(report,dict(job,cancelled=True),1,request)
        self.assertEqual(raised.exception.code,'REPORT_INVALID')

    def test_only_stuck_collection_can_repeat(self):
        data=dict(report=dict(plan=dict(resin='original',mode='grow')))
        ok=verified('ok')
        route=dict(kind='collection',material='绝云椒椒')
        stuck=service.Failure('PATH_STUCK')
        stuck.evidence=dict(task=route,stage='evidence',dispatched=True,delta=verified('route','none')['delta'])
        for code in ('SPEND_MISMATCH','RESIN_REGEN_POSSIBLE','OCR_AFTER','REPORT_INVALID','PATH_STUCK'):
            self.single.reset_mock()
            failure=stuck if code=='PATH_STUCK' else service.Failure(code)
            self.single.side_effect=[ok,failure,failure]
            with self.assertRaises(service.Failure) as raised:
                service.run_steps(data,0,1,[route])
            diagnosis=raised.exception.diagnosis
            self.assertFalse(diagnosis['safe_to_retry'])
            self.assertEqual(self.single.call_count,3 if code=='PATH_STUCK' else 2)
            if code!='PATH_STUCK':
                self.assertEqual(diagnosis['kind'],'resin_uncertain')
            self.assertEqual(sum(call.kwargs['route'] is None for call in self.single.call_args_list),1)
        exc=service.Failure('PATH_STUCK')
        exc.log_root=self.target
        with patch.object(healer,'parse_recent_errors',return_value=[dict(reason='resin_uncertain')]) as logs:
            self.assertEqual(service.failure_diagnosis(exc,route)['kind'],'resin_uncertain')
            logs.assert_called_once()
        self.single.side_effect=[ok,stuck,verified('route','none')]
        self.assertEqual(len(service.run_steps(data,0,1,[route])['requestIds']),2)


def browser():
    with ExitStack() as stack:
        target=environment(stack)
        folder=target/'User/AutoFight'
        folder.mkdir(parents=True)
        (folder/'双人协同.txt').write_text('雷电将军 e()\n行秋 q()\n','utf8')
        single=stack.enter_context(patch.object(service,'single',side_effect=service.Failure('RESIN_REGEN_POSSIBLE')))
        mock=stack.enter_context(ThreadingHTTPServer(('127.0.0.1',0),MockModel))
        today = GOALS[:1]
        if not service.engine(input=dict(mode='grow',goals=today))['report']['plan']['tasks']:
            today = today + [dict(name=fixture()['pair'][0],to=90,talents=[1,8,8])]
        def answer(text,replies):
            if '剧诗' in text or '这周' in text:
                return 'invalid JSON'
            if '仆人' in text:
                return dict(summary='自动生成战斗循环',mode='grow',goals=GOALS[:1],execute=True)
            if text=='按今天开放的秘境预览':
                return dict(summary='优先今日开放的秘境。',goals=today,resinPlan=budget(3))
            if replies:
                assert replies[-1]['answer']=='先练输出'
                return dict(summary='优先雷电将军，安排两次秘境。',mode='grow',goals=GOALS[:1],resinPlan=budget(2))
            if text=='加上采集':
                return dict(summary='刷完后采集缺少的材料。',goals=today,resinPlan=budget(3,True))
            if text=='选第一个，再把体力改成120':
                return dict(summary='先练雷电将军，安排三次秘境。',resinPlan=budget(3))
            return choices()
        mock.calls,mock.answer,mock.status,mock.delay=[],answer,200,0
        threading.Thread(target=mock.serve_forever,args=(.03,),daemon=True).start()
        stack.callback(mock.shutdown)
        server=stack.enter_context(desktop.Server())
        server.desk.ai.save(dict(provider='ollama',baseUrl=f'http://127.0.0.1:{mock.server_port}',model='local'))
        server.desk.workspace.update(onboardingDone=True,theme='dark',goals=GOALS[:1],
            accountChars=team_account(),
            owned={'摩拉':800000,'天光·紫色':16,'雷霆数珠':18,'天云草实':108,'大英雄的经验':115})
        thread=threading.Thread(target=server.run)
        thread.start()
        try:
            subprocess.run(['node',str(TESTS_DIR/'test_nl_commands.js')],input=json.dumps(dict(url=server.origin+'/?token='+server.start_token)),
                           text=True,check=True,timeout=90)
            assert single.call_count==1
            assert [p.name for p in folder.iterdir()]==['双人协同.txt']
        finally:
            server.stop=True
            thread.join(5)


if __name__=='__main__':
    if sys.argv[1:]==['--browser']:
        browser()
    else:
        unittest.main()
