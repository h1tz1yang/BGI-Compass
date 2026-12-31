"""Zero-config rehearsal with a temporary workspace and pinned HTTP fixtures. No dispatch."""
from contextlib import ExitStack
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import threading
import unittest
from unittest.mock import patch

from src.resources import TESTS_DIR
from src import desktop_app as desktop
from src import fight_config as fight
from src import onboarding
from src import script_repo
from src import service
from tests.test_compass import sandbox, ROUTE
from tests.test_ui import fixture
from tests.test_v04 import TEAM_FIXTURE
from tests.test_v08 import NAME, SAMPLE, response

# Static parser fixtures from test_v04 / test_fight_config. Never sent to the game.
EXACT = TEAM_FIXTURE.encode()
GENERIC = EXACT + SAMPLE + '\n胡桃 e()\n琴 q()'.encode()
LEVELS = dict(雷电将军=90, 行秋=86, 香菱=82, 班尼特=80, 钟离=90, 胡桃=88, 琴=75)
STRATEGY = Path(NAME).stem


def rehearsal(stack):
    target, _, info = sandbox(stack)
    for folder in ('AutoFight', 'AutoPathing'):
        (target/'User'/folder).mkdir(parents=True)
    dispatch = stack.enter_context(patch.object(service, 'single', side_effect=AssertionError('no dispatch')))
    name = fixture()['pair'][0]
    goal = {'name':name, 'from':60, 'to':90, 'talents':[1,8,8]}
    plan = service.engine(input=dict(mode='grow', goals=[goal]))['report']['plan']
    paths, pins = [], {}
    route = json.dumps(ROUTE).encode()
    for material, kind in onboarding.needs(plan).items():
        category = onboarding.CATEGORIES[kind][0].name
        group = onboarding.ENEMIES.get(material, material)
        paths.append(dict(type='directory', name=category, children=[
            dict(type='directory', name=group, children=[dict(type='file', name='01.json')])]))
        pins[f'{category}/{group}/01.json'] = hashlib.sha256(route).hexdigest()
    index = json.dumps(dict(build=dict(sourceCommit='a'*40), indexes=[
        dict(type='directory', name='combat', children=[dict(type='file', name=NAME)]),
        dict(type='directory', name='pathing', children=paths)])).encode()

    def download(url, timeout):
        if url.endswith('/repo.json'):
            return response(index)
        if '/repo/combat/' in url:
            return response(GENERIC)
        if '/repo/pathing/' in url:
            return response(route)
        raise AssertionError(url)

    stack.enter_context(patch.object(onboarding, 'route_pins', return_value=pins))
    stack.enter_context(patch.dict(fight._GENERIC, {NAME:hashlib.sha256(GENERIC).hexdigest()}))
    stack.enter_context(patch.object(script_repo.urllib.request, 'build_opener')).return_value.open.side_effect = download

    def health():
        installed = (target/'User/AutoFight'/NAME).is_file()
        checks = [dict(item=k, state='ok', value=v) for k,v in [
            ('规划引擎','正常'), ('BetterGI-MCP','已连接'), ('管理员权限','已通过'),
            ('游戏连接','已连接'), ('游戏客户区','2560 × 1440'), ('游戏语言','简体中文')]]
        checks += [dict(item=k, state='warn', required=False) for k in ('地方特产路线','敌人与魔物路线')]
        checks.append(dict(item='战斗策略', state='ok' if installed else 'block', value='1 个' if installed else '0 个'))
        return dict(checks=checks, blocks=[] if installed else ['战斗策略'], setup=onboarding.options(info))

    service.health.side_effect = health
    server = stack.enter_context(desktop.Server())
    levels = {**LEVELS, name:60}
    server.desk.workspace.update(accountChars={n:dict(level=v, talents=[1,6,6]) for n,v in levels.items()},
                                 roster=levels, theme='dark', onboardingDone=True)
    return server, target, dispatch, name+'从60级到90级天赋188'


class Rehearsal(unittest.TestCase):
    def setUp(self):
        self.server, self.target, self.dispatch, self.goal = rehearsal(self.enterContext(ExitStack()))
        self.desk = self.server.desk
        self.act = self.desk.action
        self.folder = self.target/'User/AutoFight'
        self.addCleanup(self.dispatch.assert_not_called)

    def adopt(self):
        cards = self.act('fight_subscribe', {})['env']['fight']['recommendations']
        card = cards[0]
        self.assertEqual(card['strategy'], STRATEGY)
        return self.act('fight_adopt', dict(team=card['team'], strategy=STRATEGY))['env']['fight']

    def preview(self):
        return self.act('preview', dict(text=self.goal, owned={}, roster=self.desk.workspace.data['roster'],
                                        inspect=True, condensed=False))['ticket']

    def test_zero_to_confirmation(self):
        self.assertFalse(list(self.folder.iterdir()))
        self.assertFalse(list((self.target/'User/AutoPathing').iterdir()))
        self.assertTrue(self.act('parse_nl', dict(text=self.goal))['plan']['tasks'])
        self.assertTrue(all(not c['strategy'] for c in self.desk.setup_health()['fight']['recommendations']))
        self.assertEqual(self.act('fight_subscribe', {})['added'], [NAME])
        self.assertEqual((self.folder/NAME).read_bytes(), GENERIC)
        for kind in ('enemy','specialty'):
            result = self.act('route_fill', dict(category=kind))
            self.assertEqual(result['downloaded'], 1, result)
        self.assertEqual(len(list((self.target/'User/AutoPathing').rglob('*.json'))), 2)
        for text in ('帮我配个挂机队','推荐自动战斗配队','自动配队'):
            self.assertEqual(self.act('parse_nl', dict(text=text))['actions'], [dict(type='recommendTeam')])
        status = self.desk.setup_health()['fight']
        self.assertEqual(len(status['recommendations']), 3)
        for card in status['recommendations']:
            self.assertEqual(len(set(card['team'])), 4)
            self.assertTrue(set(card['team']) <= set(LEVELS))
            self.assertTrue(set(card['tags']) & {'护盾','治疗'})
            self.assertEqual(sum(card['breakdown'].values()), card['score'])
        card = status['recommendations'][0]
        chosen = self.act('fight_adopt', dict(team=card['team'], strategy=STRATEGY))['env']['fight']
        self.assertEqual((chosen['status'],chosen['selected']), ('已匹配',STRATEGY))
        for rounds in (1,5):
            ticket = self.preview()
            review = self.act('prepare', dict(ticket=ticket, index=0, rounds=rounds, collect=True))
            self.assertEqual((review['team'],review['strategy']), (card['team'],STRATEGY))
            self.assertEqual((review['limit'],len(review['steps']),review['missing']), (40*rounds,rounds+2,[]))
            review.pop('task')
            body = dict(review, ticket=ticket, confirmed=True)
            for request in (dict(body, team=body['team'][::-1]), body):
                with self.assertRaises(service.Failure):
                    self.act('execute', request)

    def test_missing_roster_and_survival(self):
        self.desk.workspace.update(accountChars={}, roster={'琴':90}, goals=[{'name':'钟离','from':60,'to':90}])
        self.assertFalse(self.desk.fight_recommendations(self.target)[0])
        self.desk.workspace.update(roster=dict(行秋=80, 香菱=80, 雷电将军=90, 甘雨=90))
        cards, hint = self.desk.fight_recommendations(self.target)
        self.assertFalse(cards)
        self.assertIn('护盾或治疗', hint)
        for support in ('阿罗夏','达妮卡','钟离','芭芭拉'):
            levels = dict(self.desk.workspace.data['roster'], **{support:80})
            cards, _ = fight.recommend_teams(levels, [])
            self.assertIn(support, cards[0]['team'])
            self.assertNotIn('甘雨', cards[0]['team'])
            self.assertFalse(cards[0]['strategy'])

    def test_no_partial_or_forged_adoption(self):
        (self.folder/NAME).write_bytes(SAMPLE)
        cards, _ = self.desk.fight_recommendations(self.target)
        self.assertTrue(cards and all(not c['strategy'] for c in cards))
        for body in [dict(team=cards[0]['team'], strategy=STRATEGY),
                     dict(team=['钟离']*4, strategy='../fake'), dict(team=[], strategy='test', path='x')]:
            with self.assertRaises(ValueError):
                self.act('fight_adopt', body)
        self.assertIsNone(self.desk.afk)

    def test_exact_priority_and_stale_context(self):
        (self.folder/'雷国.txt').write_bytes(EXACT)
        cards = self.act('fight_subscribe', {})['env']['fight']['recommendations']
        self.assertEqual(cards[0]['strategy'], '雷国')
        self.assertEqual(cards[0]['kind'], 'exact')
        self.assertTrue(any(c['kind']=='generic' for c in cards))
        self.act('fight_adopt', dict(team=cards[0]['team'], strategy='雷国'))
        ticket = self.preview()
        (self.folder/'雷国.txt').write_bytes(EXACT+b'\n')
        with self.assertRaises(ValueError):
            self.act('prepare', dict(ticket=ticket, index=0, rounds=1, collect=False))
        self.assertFalse(self.desk.fight_status(self.target)['selected'])
        self.act('fight_default', {})
        self.assertIsNone(self.desk.afk)

    def test_reject_hash_mismatch_and_account_change(self):
        with patch.dict(fight._GENERIC, {NAME:'0'*64}):
            self.assertEqual(self.act('fight_subscribe', {})['failed'], [NAME])
        self.assertFalse(list(self.folder.iterdir()))
        first = self.adopt()
        self.assertTrue(first['selected'])
        self.desk.workspace.update(accountChars={}, roster={})
        self.assertFalse(self.desk.fight_status(self.target)['selected'])


def browser():
    with ExitStack() as stack:
        server, _, dispatch, goal = rehearsal(stack)
        thread = threading.Thread(target=server.run)
        thread.start()
        try:
            data = dict(url=server.origin+'/?token='+server.start_token, goal=goal, strategy=STRATEGY)
            subprocess.run(['node',str(TESTS_DIR/'test_v09.js')], input=json.dumps(data), text=True, check=True, timeout=90)
            dispatch.assert_not_called()
        finally:
            server.stop = True
            thread.join(5)


if __name__ == '__main__':
    if '--browser' in sys.argv:
        browser()
    else:
        unittest.main()
