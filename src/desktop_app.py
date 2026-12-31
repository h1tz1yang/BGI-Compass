"""Loopback desktop UI. Only service.single may dispatch a task."""
import argparse
from collections.abc import Callable, Iterable
from copy import copy
from dataclasses import dataclass
from datetime import datetime, timezone
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import re
from pathlib import Path
import secrets
import subprocess
import tempfile
import threading
import time
import webbrowser

from src import ai_planner
from src import fight_config
from src import ggscanner
from src import good
from src import good_import
from src import good_scanner
from src import installer
from src import mhy_sync
from src import passport_qr
from src import onboarding
from src import offline
from src import icon_assets
from src import service
from src import updater
from src.resources import ROOT, UI_DIR, ICONS_DIR

RELEASE_URL = 'https://github.com/Ibenlau/BetterGI-MCP/releases/latest'
AI_PRESETS = {
    'deepseek': ['https://api.deepseek.com/v1', 'deepseek-flash', 'deepseek-chat', 'deepseek-reasoner'],
    'qwen': ['https://dashscope.aliyuncs.com/compatible-mode/v1', 'qwen-flash', 'qwen-plus', 'qwen-turbo'],
    'glm': ['https://open.bigmodel.cn/api/paas/v4', 'glm-5.3-flash', 'glm-5.3', 'glm-5.2', 'glm-4.7'],
    'kimi': ['https://api.moonshot.cn/v1', 'kimi-k2.5', 'kimi-k2.6', 'kimi-k3'],
    'silicon': ['https://api.siliconflow.cn/v1', 'Qwen/Qwen2.5-72B-Instruct',
                'deepseek-ai/DeepSeek-V3', 'deepseek-ai/DeepSeek-R1'],
    'ark': ['https://ark.cn-beijing.volces.com/api/v3', 'doubao-seed-1.6-flash',
            'doubao-seed-2.1-turbo', 'doubao-seed-2.1-pro'],
}

FILES = {'/': ('index.html', 'text/html'), '/desk.css': ('desk.css', 'text/css'),
         '/desk.js': ('desk.js', 'text/javascript')}
EXAMPLE = '雷神从70级升到90级，天赋166到199，武器渔获90级'


BOSSES = {
    '奇械发条备件·歌裴莉娅': '「冰风组曲」歌裴莉娅',
    '奇械发条备件·科培琉司': '「冰风组曲」科培琉司',
    '永续机芯': '兆载永劫龙兽',
    '原海麟角': '千年珍珠骏麟',
    '导光四面体': '半永恒统辖矩阵',
    '未熟之玉': '古岩龙蜥',
    '堕天的落羽': '守望者·堕天',
    '「图比昂装置」': '实验性场力发生装置',
    '极寒之核': '急冻树',
    '恒常机关之心': '恒常机关阵列',
    '藏雷野实': '掣电树',
    '玄岩之塔': '无相之岩',
    '排异之露': '无相之水',
    '阴燃之珠': '无相之火',
    '灭诤草蔓': '无相之草',
    '雷光棱镜': '无相之雷',
    '飓风之种': '无相之风',
    '未能达成超越之水': '水形幻人',
    '龙嗣伪鳍': '深海龙蜥之群',
    '常暗圆环': '深罪浸礼者',
    '深邃纠缠的凝视': '深邃摹结株',
    '魇翼枯骸': '深黯魇语之主',
    '谜土的护符': '灵觉隐修的迷者',
    '龙像的无智核': '熔岩辉龙像',
    '常燃火种': '爆炎树',
    '秘刻金纹的源核': '秘源机兵·构型械',
    '秘源积气喉': '秘源机兵·统御械',
    '净水之心': '纯水精灵',
    '蕈王钩喙': '翠翎恐簟',
    '棱光的断尾': '蕴光月守宫',
    '承光的鳞羽': '蕴光月幻蝶',
    '过熟的火榴果': '贪食匿叶龙山王',
    '循环式军用月矩核心': '超重型陆巡舰·机动战垒',
    '符纹之齿': '遗迹巨蛇',
    '精密型月矩力冲鸭模具': '重拳出击鸭',
    '受祝所缚之印': '金焰绒翼龙暴君',
    '帝皇的决断': '铁甲熔火帝皇',
    '凝云鳞甲': '隐山猊兽',
    '雷霆数珠': '雷音权现',
    '漫光的辉角': '霜夜巡天灵主',
    '苍砾蕊羽': '风蚀沙虫',
    '金色旋律的断章': '魔像督军',
    '兽境王器': '黄金王兽',
}
ASSETS = {'/asset/'+key+'_resin.svg': UI_DIR/(key+'_resin.svg')
          for key in ('original','condensed')}


def icon_paths() -> tuple[dict, dict[str, Path]]:
    # Build the public allowlist from pinned catalogue IDs, never from directory listings.
    index = icon_assets.index()
    paths = {}
    for group in index.values():
        for item in group.values():
            name = item['file']
            path = ICONS_DIR/name
            if (icon_assets.NAME.fullmatch(name) and path.is_file() and path.resolve()==path
                    and path.stat().st_nlink==1 and path.stat().st_size<=2_000_000):
                paths['/icon/'+name] = path
            else:
                item['file'] = ''
    return index, paths


PUBLIC_INDEX, PUBLIC_ICONS = icon_paths()
def require(condition: object, message: str = '请求格式无效，请重新预览。') -> None:
    if not condition:
        raise ValueError(message)


def schedule_status(now: datetime | None = None) -> list[dict]:
    db = offline.catalog()
    local = offline.overrides()
    now = now or datetime.now(timezone.utc)
    result = []
    for key, label in offline.LABELS.items():
        rows = local.get(key, db[key])
        active = next((r for r in rows if offline.timestamp(r['Begin']) <= now < offline.timestamp(r['End'])), None)
        upcoming = min((r for r in rows if offline.timestamp(r['Begin']) > now),
                       key=lambda r: offline.timestamp(r['Begin']), default=None)
        row = active or upcoming or max(rows, key=lambda r: offline.timestamp(r['End']), default=None)
        state = service.period(rows, now).split('，')[0].split('（')[0] if rows else '无效，已停用'
        result.append(dict(item=label, state=state, source='本地导入' if key in local else '内置',
                           begin=row['Begin'] if row else '', end=row['End'] if row else ''))
        if key == 'theater' and active:
            names = {v['id']: n for n,v in db['chars'].items()}
            result[-1].update(opening=[names[i] for i in row['InitialAvatars'] if i in names],
                              special=[names[i] for i in row['SpecialAvatars'] if i in names],
                              elements=[offline.ELEMENTS[i] for i in row['Elements']])
    return result


def public_schedule() -> list[dict]:
    """Current and next periods, without imported free text, paths or IDs."""
    db = offline.catalog()
    local = offline.overrides()
    names = {v['id']: n for n,v in db['chars'].items()}
    now = datetime.now(timezone.utc)
    result = []
    for key, label in offline.LABELS.items():
        rows = sorted(local.get(key, db[key]), key=lambda r: offline.timestamp(r['Begin']))
        for row in rows:
            if offline.timestamp(row['End']) <= now:
                continue
            upcoming = offline.timestamp(row['Begin']) > now
            item = dict(item=label, state='下期' if upcoming else '本期',
                        begin=row['Begin'], end=row['End'])
            if key == 'theater':
                item.update(elements=[offline.ELEMENTS[i] for i in row['Elements']],
                            opening=[names[i] for i in row['InitialAvatars'] if i in names],
                            special=[names[i] for i in row['SpecialAvatars'] if i in names])
            result.append(item)
            if upcoming:
                break
    return result


def health() -> dict:
    try:
        result = service.health()
    except (ValueError, OSError, subprocess.SubprocessError) as exc:
        code=getattr(exc,'code','HEALTH_FAILED')
        tip=service.ERRORS.get(code,'请稍后刷新体检，仍可离线规划。')
        return dict(reason='环境体检未完成',code=code,checks=[dict(item='本机环境', state='block',
                    value='未能读取',tip=tip,code=code)])
    checks = result['checks']
    reasons = [r['item'] for r in checks if r['state'] == 'block']
    reason = ''
    if result['blocks']:
        reason = ('未连接 BetterGI-MCP' if 'BetterGI-MCP' in reasons else
                  reasons[0]+'未通过' if reasons else '环境体检未通过')
    return dict(checks=checks, reason=reason, setup=result.get('setup'),
                code=next((r['code'] for r in checks if r.get('code') and r['state']=='block'),None))


def task_label(task: dict) -> str:
    return task['domain']+' · '+task['group'] if task['kind'] == 'domain' else '幽境困难 · 首领 1'


def advance_goals(goals: list[dict], chars: dict[str, dict]) -> list[dict]:
    """Advance only matching goals, preserving manual progress and target limits."""
    def advance(old: dict, actual: dict) -> dict:
        level = max(old['from'], min(old['to'], actual['level']))
        goal = {**old, 'from': level}
        if level != old['from'] or level == actual['level']:
            goal.pop('ascension', None)
        if level == actual['level'] and 'ascension' in actual:
            goal['ascension'] = actual['ascension']
        return goal

    result = []
    for old in goals:
        char = chars.get(old['name'])
        if not char:
            result.append(old)
            continue
        goal = advance(old, char)
        if 'talents' in old:
            goal['currentTalents'] = [max(a, min(b, c)) for a, b, c in zip(
                old.get('currentTalents', [1, 1, 1]), old['talents'], char['talents'])]
        weapon, equipped = old.get('weapon'), char.get('weapon')
        if weapon and equipped and weapon['name'] == equipped['name']:
            goal['weapon'] = advance(weapon, equipped)
        result.append(goal)
    return result


def dialogue_goal(goal: dict) -> dict:
    """The intent schema has no stage field. Only the local engine resolves it."""
    row = {k:v for k,v in goal.items() if k != 'ascension'}
    if 'weapon' in row:
        row['weapon'] = {k:v for k,v in row['weapon'].items() if k != 'ascension'}
    return row


@dataclass(frozen=True, slots=True, repr=False)
class SyncUndo:
    token: str
    deadline: float
    before: dict
    after: dict
    previous_source: bool
    login_changed: bool
    previous_ciphertext: bytes | None


class Desk:
    def __init__(self, smoke=False, state_dir=None, operation=None):
        self.smoke = smoke
        self.updater = updater.Updater(operation=operation)
        require(not smoke or state_dir is not None)
        self.workspace = offline.Workspace(state_dir if state_dir is not None else offline.local_dir('state'))
        self.ai = ai_planner.Planner(self.workspace.path.parent)
        self.workspace_revision = 0
        self.draft_source = None
        self.ai_revision = 0
        self.recovery_notified = False
        self.closing = False
        self.training_offer = None
        self.training_undo = {}
        self.qr = passport_qr.Login()
        self.account = mhy_sync.Account(self.workspace.path.parent)
        self.next_refresh = 0
        self.refresh_lock = threading.Lock()
        self.scan_lock = service.GAME.lock
        self.scan_thread = None
        self.scan_cache = {}
        self.manual_ocr = good_scanner.OCRWorker()
        self.manual_idle = None
        self.gg = ggscanner.Session()
        self.auto_scan = None
        self.mhy_selected = False
        self.refresh_result = None
        self.step_worker = None
        self.step_result = None
        self.account_epoch = 0
        self.undo_sync: SyncUndo | None = None
        self.installer = installer.Installer(remember=lambda path: ai_planner._write(
            self.workspace.path.parent/'mcp-install.json', json.dumps(dict(path=str(path))).encode()))
        self.resources = onboarding.Resources()
        self.launch_sid = None
        self.template = None
        self.strategy = ''
        self.afk = None  # Session only. Never write party metadata into a user's draft.
        self.reset_dialogue()
        self.reset()

    def reset_dialogue(self) -> None:
        self.choices = None
        self.follow_up = None
        self.history = []
        self.intent = None

    def reset(self) -> None:
        self.data = self.ticket = self.approval = None
        self.reason = '请先体检并预览'

    def _plan(self, **request) -> dict:
        # Provide only levels and stages to the local planner. Its canonical input
        # retains only matching goals, so the full account never reaches dispatch.
        chars = self.workspace.data['accountChars']
        if chars:
            request['accountChars'] = {name:{k:v for k,v in row.items() if k in ('level','ascension','weapon')}
                                       for name,row in chars.items()}
        return service.engine(**request)

    def preview(self, body: dict) -> dict:
        self.reset()
        require(body.keys() == {'text', 'owned', 'roster', 'condensed', 'inspect'})
        require(type(body['inspect']) is bool and type(body['condensed']) is bool)
        require(isinstance(body['text'], str) and 0 < len(body['text'].strip()) <= 2048, '请填写养成目标。')
        for key in ('owned', 'roster'):
            values = body[key]
            require(isinstance(values, dict) and len(values) <= 500 and
                    all(len(k) <= 100 and type(v) is int and 0 <= v <= 2**53-1 for k, v in values.items()),
                    '请核对材料数量或角色等级。')
        require(body['inspect'] or not body['condensed'], '改用浓缩树脂后请体检并预览。')
        self.workspace.validate({**self.workspace.data, 'roster': body['roster']})
        data = self._plan(breakdown=True, text=body['text'], owned=body['owned'], roster=body['roster'],
                              inventory=self.workspace.data['owned'], condensed=body['condensed'])
        parsed = data['input']
        if self.intent and (parsed['mode'] != self.intent['mode'] or
                            parsed['goals'] != self.intent['goals']):
            self.reset_dialogue()
        if parsed['mode'] == 'grow':
            self.workspace.update(goals=parsed['goals'], roster=body['roster'],
                                  owned={**self.workspace.data['owned'], **body['owned']})
        elif parsed['mode'] == 'theater':
            self.workspace.update(roster={**body['roster'], **{g['name']:g['from'] for g in parsed['goals'] if 'from' in g}})
        return self.present(data, body['inspect'])

    def present(self, data: dict, inspect: bool = False) -> dict:
        plan = data['report']['plan']
        env = health() if inspect and not self.smoke else None
        if plan['mode'] == 'theater':
            self.reason = '剧诗仅供规划'
        elif not plan['tasks']:
            self.reason = '赛季或爆发期不满足条件' if plan['mode'] == 'stygian' else '今天没有可执行的秘境任务'
        elif env:
            self.reason = env['reason']
        self.data = data
        self.fight_root = (env.get('setup') or {}).get('target') if env else None
        self.ticket = secrets.token_urlsafe()
        return dict(plan=plan, breakdown=data.get('breakdown', []), ticket=self.ticket, reason=self.reason, env=env,
                    tasks=[task_label(t) for t in plan['tasks']], schedules=schedule_status())

    def parse_nl(self, text: str, replies: list | None = None, controls: dict | None = None) -> dict:
        self.reset()
        workspace = copy(self.workspace)
        workspace.data = dict(self.workspace.data, goals=[dialogue_goal(g) for g in self.workspace.data['goals']])
        current = dict(self.intent or dict(mode='grow', goals=workspace.data['goals']))
        if current['mode'] == 'grow':
            current['goals'] = workspace.data['goals']
        if controls is not None:
            current['resinPlan'] = ai_planner.resin_plan(controls, current['mode'])
        if replies and self.follow_up:
            current = self.follow_up
        choices = [c['patch'] for c in self.choices[1]] if self.choices else []
        self.choices = self.follow_up = None
        intent = self.ai.parse_nl(text, workspace, public_schedule(), replies,
                                  current=current, history=self.history, choices=choices)
        if intent.get('actions'):
            return dict(intent, schedules=schedule_status())
        if intent.get('cleared'):
            self.action('clear', {})
            return intent
        if intent['options'] or intent['questions']:
            if intent['questions']:
                self.follow_up = {k:v for k,v in intent.items() if k in ai_planner.FIELDS}
                if not intent['goals'] and current['mode']==intent['mode']:
                    self.follow_up['goals'] = current['goals']
            result = {k:intent[k] for k in ('summary','questions','options','quickReplies')}
            if intent.get('needsAccount'):
                result['needsAccount'] = True
            if intent.get('fallback'):
                result['fallback'] = True
            if intent['options']:
                for option in intent['options']:
                    self.plan_intent(option['patch'])
                result['choiceId'] = secrets.token_urlsafe()
                self.choices = (result['choiceId'], intent['options'])
            return result
        result = self.apply_intent(intent, intent['summary'])
        if intent.get('fallback'):
            result['fallback'] = True
        return result

    def plan_intent(self, intent: dict) -> dict:
        mode, goals = intent['mode'], intent['goals']
        request = dict(mode=mode, goals=goals, condensed=intent.get('resinPlan', {}).get('condensed', False))
        if mode == 'theater':
            request['roster'] = self.workspace.data['roster']
        try:
            return self._plan(input=request, inventory=self.workspace.data['owned'], breakdown=True)
        except service.Failure as exc:
            if exc.code == 'INVALID_PLAN':
                raise ai_planner.PlannerError('PLAN', '规划校验未通过。'+str(exc)[:120]) from None
            raise

    def apply_intent(self, intent: dict, summary: str) -> dict:
        data = self.plan_intent(intent)
        if intent['mode'] == 'grow':
            self.workspace.update(goals=data['input']['goals'])
        self.intent = {k:v for k,v in intent.items() if k in ai_planner.FIELDS}
        # Only normalized goals and numeric controls survive a turn. Never replay raw chat.
        self.history = self.history[-3:] + [{k:v for k,v in self.intent.items() if k!='teamStrategy'}]
        requested = intent.get('teamStrategy', '')
        self.strategy = requested if service.valid_strategy(requested) else ''
        if self.strategy:
            self.afk = None
        return dict(self.present(data), summary=summary, questions=[],
                    **{k:v for k,v in self.intent.items() if k not in ('mode','goals')})

    def after_step(self) -> None:
        # A verified step has returned control. Coalesce overlapping checks and
        # keep network latency out of the execution / emergency-stop path.
        if self.closing or (self.step_worker and self.step_worker.is_alive()):
            return

        def check():
            try:
                result = self.progress()
                if result['status'] == 'busy':
                    return
                if result['status'] == 'cooldown' and self.step_result:
                    result.update({k:v for k,v in self.step_result.items() if k in ('status', 'refresh')})
                self.step_result = result
            except Exception:
                self.step_result = dict(status='failed', code='REFRESH_FAILED')

        self.step_worker = threading.Thread(target=check, daemon=True)
        try:
            self.step_worker.start()
        except RuntimeError:
            self.step_worker = None

    def poll_progress(self, manual: bool) -> dict:
        if self.step_worker and self.step_worker.is_alive():
            return dict(status='busy')
        result, self.step_result = self.step_result, None
        if result and not manual:
            # Long runs can outlast a normal application ticket. Start its
            # lifetime when the UI actually receives it after the last step.
            pending = self.refresh_result
            if (pending and result.get('refresh') == pending[0] and pending[1] == self.account_epoch):
                self.refresh_result = (*pending[:2], time.monotonic() + 60, pending[3])
            return result
        return self.progress(manual)

    def progress(self, manual: bool = False) -> dict:
        # No game interaction. Fetch outside the operation lock, then use a
        # one-use ticket so a later import, logout or edit always wins.
        require(not self.smoke)
        if not self.refresh_lock.acquire(False):
            return dict(status='busy')
        try:
            found = ggscanner.latest()
            data = self.workspace.data
            stamp = found[0] // 1_000_000 if found else 0
            result = dict(status='local', lastSync=data['lastSync'],
                          available=stamp > data['goodStamp'], stamp=stamp)
            epoch = self.account_epoch
            if not self.mhy_selected or result['available'] or not self.account.status()['hasCookie']:
                return result
            now = time.monotonic()
            undo = self.undo_sync
            if not manual and (now < self.next_refresh or (undo and now <= undo.deadline)):
                return dict(result, status='cooldown')
            self.next_refresh = now + 600
            try:
                chars = self.account.refresh(self.workspace)
                if self.closing or not chars or epoch != self.account_epoch:
                    return dict(result, status='failed')
                token = secrets.token_urlsafe()
                self.refresh_result = (token, epoch, time.monotonic() + 60, chars)
                return dict(result, status='ready', refresh=token)
            except Exception:
                return dict(result, status='failed', code='REFRESH_FAILED')
        finally:
            self.refresh_lock.release()

    def account_state(self) -> dict:
        return dict(lastSync=self.workspace.data['lastSync'], accountChars=self.workspace.data['accountChars'], owned=self.workspace.data['owned'],
                    roster=self.workspace.data['roster'], revision=self.workspace_revision, mhy=self.account.status())

    def commit_login(self, chars: dict[str, dict], cookie: str, masked: str) -> dict:
        """The only publication boundary for manual and QR logins."""
        try:
            result = self.apply_sync(chars, {}, login=(cookie, masked))
        except mhy_sync.SyncError:
            raise
        except Exception:
            # Exceptions from storage and DPAPI must never carry credentials to the UI.
            raise mhy_sync.SyncError('同步保存失败，原有登录未更改，请检查本地存储。',
                                     code='ACCOUNT_SAVE_FAILED') from None
        self.next_refresh = time.monotonic() + 600
        return result

    def _write_sync(self, fields: dict, publish: Callable[[], None] | None) -> None:
        try:
            self.workspace.update(after_write=publish, **fields)
        except offline.WorkspaceRecoveryError:
            self.mhy_selected = False
            self.undo_sync = self.refresh_result = self.step_result = None
            self.account_epoch += 1
            self.reset()
            self.advance_revision()
            raise mhy_sync.SyncError('工作区回滚失败，已停用后台刷新。请保留 state 中的备份并重新核对登录。',
                                     code='ACCOUNT_RECOVERY_REQUIRED') from None

    def apply_sync(self, chars: dict[str, dict], items: dict[str, int], good_stamp: int | None = None,
                   *, silent: bool = False, partial: bool = False, login: tuple[str, str] | None = None) -> dict:
        old = self.workspace.data
        # A GOOD export without equipment must not erase the last known details.
        # Explicit empty relics from a complete account refresh do clear them.
        if good_stamp is not None:
            chars = {name:dict(row, artifacts=old['accountChars'][name]['artifacts'])
                     if 'artifacts' not in row and 'artifacts' in old['accountChars'].get(name,{})
                     else row for name,row in chars.items()}
        roster = {n:v for n,v in old['roster'].items() if partial or n not in old['accountChars']}
        if chars:
            roster.update({n:c['level'] for n,c in chars.items()})
        else:
            roster = old['roster']
        if partial or silent:
            # Incomplete sources may omit stages. Never carry a stage across a
            # level change or attach it to a different equipped weapon.
            chars = {name:dict(row) for name,row in chars.items()}
            for name, row in chars.items():
                prior = old['accountChars'].get(name, {})
                if row['level'] == prior.get('level') and 'ascension' in prior:
                    row.setdefault('ascension', prior['ascension'])
                weapon, old_weapon = row.get('weapon'), prior.get('weapon', {})
                if (weapon and weapon['name'] == old_weapon.get('name') and weapon['level'] == old_weapon['level']
                        and 'ascension' in old_weapon):
                    row['weapon'] = {'ascension': old_weapon['ascension'], **weapon}
        goals = advance_goals(old['goals'], chars)
        if silent and chars == old['accountChars'] and goals == old['goals'] and roster == old['roster']:
            self.workspace.update(lastSync=int(time.time() * 1000))
            return dict(lastSync=self.workspace.data['lastSync'], unchanged=True)
        account = chars or old['accountChars']
        if partial:
            account = old['accountChars'].copy()
            for name, row in chars.items():
                account[name] = {**account.get(name, {}), **row}
                if 'ascension' not in row:
                    account[name].pop('ascension', None)
        fields = dict(accountChars=account, roster=roster, owned={**old['owned'], **items}, goals=goals,
                      goodStamp=old['goodStamp'] if good_stamp is None else good_stamp, lastSync=int(time.time()*1000))
        previous = self.account.snapshot() if login else None
        self._write_sync(fields, (lambda: self.account.save(*login)) if login else None)
        self.account_epoch += 1
        self.refresh_result = self.step_result = None
        self.reset()
        self.advance_revision()
        if silent:
            self.undo_sync = None
            return dict(self.account_state(), goalsChanged=goals != old['goals'])
        token = secrets.token_urlsafe()
        self.undo_sync = SyncUndo(token, time.monotonic()+5, old, self.workspace.data, self.mhy_selected,
                                  login is not None, previous)
        self.mhy_selected = login is not None
        return dict(self.account_state(), undo=token, goalsChanged=goals != old['goals'], characterCount=len(chars), materialCount=len(items))

    def revert_sync(self, token: str) -> dict:
        undo = self.undo_sync
        if undo and time.monotonic() > undo.deadline:
            self.undo_sync = undo = None
        require(undo and undo.token == token, '已超过撤回时间。')
        before, after = undo.before, undo.after
        fields = dict(accountChars=before['accountChars'], lastSync=before['lastSync'], goodStamp=before['goodStamp'])
        if self.workspace.data['goals'] == after['goals']:
            fields['goals'] = before['goals']
        for key in ('owned','roster'):
            values = self.workspace.data[key].copy()
            for name in before[key].keys() | after[key].keys():
                if values.get(name) != after[key].get(name):
                    continue  # Keep subsequent manual edits.
                if name in before[key]:
                    values[name] = before[key][name]
                else:
                    values.pop(name, None)
            fields[key] = values
        changed = fields.get('goals', after['goals']) != after['goals']
        try:
            self._write_sync(fields, (lambda: self.account.restore(undo.previous_ciphertext)) if undo.login_changed else None)
        except mhy_sync.SyncError:
            raise
        except Exception:
            raise mhy_sync.SyncError('撤回保存失败，已保留当前同步结果。请检查本地存储。',
                                     code='ACCOUNT_UNDO_FAILED') from None
        self.mhy_selected = undo.previous_source
        self.account_epoch += 1
        self.undo_sync = self.refresh_result = self.step_result = None
        self.reset()
        self.advance_revision()
        return dict(self.account_state(), goalsChanged=changed)

    def fight_levels(self) -> dict[str, int]:
        saved = self.workspace.data
        return {**{n:c['level'] for n,c in saved['accountChars'].items()}, **saved['roster']}

    def fight_team(self) -> list[str]:
        if self.afk:
            return list(self.afk[0])
        saved = self.workspace.data
        levels = self.fight_levels()
        goals = [g['name'] for g in saved['goals']]
        by_level = sorted(levels, key=lambda n: -levels[n])
        return list(dict.fromkeys(goals + by_level))

    @staticmethod
    def fight_candidates(root: str | Path | None, pool: Iterable[str], domain: str | None = None) -> list[dict]:
        # The native API appends .txt to a basename directly under AutoFight.
        return [c for c in fight_config.match_strategies(root, pool, domain)
                if Path(c['relative']).parent == Path('User/AutoFight') and service.valid_strategy(c['name'])]

    def fight_recommendations(self, root: str | Path | None) -> tuple[list[dict], str]:
        levels = self.fight_levels()
        candidates = self.fight_candidates(root, levels) if len(levels)>=4 else []
        return fight_config.recommend_teams(levels, candidates)

    def fight_status(self, root: str | Path | None, domain: str | None = None) -> dict:
        pool = self.fight_team()
        candidates = self.fight_candidates(root, pool, domain)
        if self.afk:
            team, binding = self.afk
            name = binding['name']
            valid = (set(team) <= self.fight_levels().keys() and root and Path(root)==binding['root']
                     and any(c['name']==name and c['digest']==binding['digest'] and not c['uncovered']
                             and c['kind'] in ('exact','generic') for c in candidates))
            return dict(team=pool, adopted=True, requested=name, installed=bool(root), name=name,
                        status='已匹配' if valid else '需重新选择', selected=name if valid else '',
                        hint='' if valid else '角色池或策略已变化，请重新选择挂机配队或恢复默认。',
                        matched=pool if valid else [], missing=[])
        if self.strategy:
            candidates.sort(key=lambda c: c['name'] != self.strategy)
        best = candidates[0] if candidates else None
        exact = bool(best and best['kind']=='exact' and
                     (not self.strategy or self.strategy==best['name']))
        generic = bool(best and best['kind']=='generic')
        team = [n for n in pool if n in best['matched']] if exact else pool[:4]
        return dict(team=team, requested=self.strategy, installed=bool(root),
                    status='已匹配' if exact else '通用兜底' if generic else '部分匹配' if best else '无现成策略',
                    hint=fight_config.SUBSCRIPTION_HINT if pool and not (exact or generic) else '',
                    name=best['name'] if best else '', selected=best['name'] if exact else '',
                    matched=best['matched'] if best else [], missing=best['missing'] if best and not generic else [])

    def setup_health(self) -> dict:
        env = health()
        saved = self.workspace.data
        target = (env.get('setup') or {}).get('target')
        env['fight'] = self.fight_status(target)
        cards, hint = self.fight_recommendations(target)
        for card in cards:
            card.pop('digest')
        env['fight'].update(recommendations=cards, recommendationHint=hint)
        categories = {'地方特产路线':'specialty','敌人与魔物路线':'enemy'}
        route_rows = [row for row in env['checks'] if row['item'] in categories]
        engine_blocked = any(row['item']=='规划引擎' and row['state']=='block' for row in env['checks'])
        if saved['goals'] and route_rows and not engine_blocked:
            plan = self._plan(input=dict(mode='grow',goals=saved['goals']),inventory=saved['owned'])['report']['plan']
            wanted = onboarding.needs(plan)
            _,missing = onboarding.select_routes(Path(target) if target else None,plan)
            for row in route_rows:
                kind = categories[row['item']]
                if kind in wanted.values():
                    need = [name for name in missing if wanted[name]==kind]
                    row.update(state='warn' if need else 'ok',value='待补齐' if need else '已覆盖',
                               tip=onboarding.route_hint(kind, need) if need else '')
        return env

    def theater_budget(self, body: dict) -> dict:
        require(body.keys()=={'roster','target'} and type(body['target']) is int
                and body['target'] in (0,8,10,12,14,16,18,22))
        saved = self.workspace.data
        self.workspace.validate({**saved,'roster':body['roster']})
        period = schedule_status()[0]
        require(period.get('opening'), '暂无本期名单，请更新排期。')
        result = self._plan(op='theaterBudget',roster=body['roster'],target=body['target'],
                                goals=saved['goals'],inventory=saved['owned'],period=period)
        result.pop('schedules',None)
        token = secrets.token_urlsafe()
        offers = {r['name']:{'name':r['name'],'from':r['from'],'to':result['level']}
                  for r in result['candidates'] if not r['plannedTo']}
        self.training_offer = (token,period,body['roster'],saved['goals'],saved['owned'],offers,result['picks'])
        return dict(result,period=period,offer=token)

    def training(self, body: dict, undo: bool) -> dict:
        saved = self.workspace.data
        token = body.get('token')
        require(type(token) is str)
        if undo:
            require(body.keys()=={'token'} and token in self.training_undo, '撤回已失效。')
            added = self.training_undo[token]
            goals = [g for g in saved['goals'] if g not in added]
            require(len(goals)<len(saved['goals']), '新增目标已修改或移除，保留当前计划。')
        else:
            require(body.keys()=={'token','names'} and self.training_offer, '请重新核对推荐。')
            key,period,roster,prior,owned,offers,picks = self.training_offer
            require(token==key and saved['roster']==roster and saved['goals']==prior and saved['owned']==owned
                    and schedule_status()[0]==period, '排期、角色池或计划已更新，请重新核对。')
            names = body['names']
            require(type(names) is list and names and (len(names)==1 or names==picks)
                    and all(type(n) is str and n in offers for n in names), '角色已加入或不在推荐中。')
            added = [offers[n] for n in names]
            goals = prior+added
            require(len(goals)<=32, '计划最多容纳 32 人，请先整理已有目标。')
        data = self._plan(input=dict(mode='grow',goals=goals,condensed=False),
                              inventory=saved['owned'],breakdown=True) if goals else None
        self.workspace.update(goals=goals)
        self.reset_dialogue()
        self.reset()
        self.training_offer = None
        if undo:
            del self.training_undo[token]
        else:
            if len(self.training_undo)>=32:
                self.training_undo.pop(next(iter(self.training_undo)))
            self.training_undo[token] = added
        return self.present(data) if data else {}

    def advance_revision(self) -> None:
        self.workspace_revision += 1
        self.draft_source = None

    def save_draft(self, body: dict, base: int) -> dict:
        # A final pagehide may overtake the same page's pending write. Only that
        # writer can extend its own batch. Import, undo and preview end the batch.
        revision = body.get('revision')
        writer = body.get('writer', '')
        require(type(writer) is str and len(writer) <= 64)
        if 'revision' in body:
            require(body.keys() in ({'owned','roster','revision'}, {'owned','roster','revision','writer'})
                    and type(revision) is int and 0 < revision <= 2**53-1)
            if revision <= self.workspace_revision and not writer:
                return {}
            fields = dict(owned=body['owned'], roster=body['roster'])
        else:
            require(body and body.keys() <= {'owned','roster'})
            fields = body
        source = (writer, base) if revision is not None else None
        require(type(base) is int and (base == self.workspace_revision or
                (source is not None and source == self.draft_source)),
                '库存已在其他页面更新，请刷新页面后再编辑。')
        if revision is not None and revision <= self.workspace_revision:
            require(revision == self.workspace_revision and source == self.draft_source
                    and all(self.workspace.data[k] == v for k,v in fields.items()),
                    '库存已有更新，请刷新页面后再编辑。')
            return {}
        self.workspace.update(**fields)
        self.workspace_revision = revision if revision is not None else self.workspace_revision + 1
        self.draft_source = source
        self.reset()
        return {}

    def stop_manual(self) -> None:
        if self.manual_idle:
            self.manual_idle.cancel()
            self.manual_idle = None
        self.manual_ocr.stop.set()
        self.manual_ocr.close()

    @staticmethod
    def _run_scan(job: good_scanner.AutoScan, lease: service.ScanLease) -> None:
        try:
            job.run(lease)
        except Exception:
            job.finish('扫描意外中断，请检查游戏窗口后重试。')
        finally:
            # Covers an early return or an error before the scanner's own finally.
            lease.release()

    def _start_scan(self, body: dict) -> dict:
        lease = service.GAME.acquire_scan()
        try:
            body = body.copy()
            force = body.pop('force', False)
            require(type(force) is bool)
            require(not body or (body.keys()=={'mode','missingOnly'} and body['mode']=='bag'
                                 and type(body['missingOnly']) is bool))
            targets = None
            if body and body['missingOnly']:
                saved = self.workspace.data
                require(saved['goals'], '请先添加养成目标，或取消勾选提速模式以扫描全部材料。')
                plan = self._plan(input=dict(mode='grow', goals=saved['goals'], condensed=False),
                                  inventory=saved['owned'])['report']['plan']
                targets = good_scanner.bag_targets(plan['gaps'])
                require(any(targets.values()), '当前养成目标没有材料缺口，无需扫描。')
            self.reset()
            self.stop_manual()
            job = good_scanner.BagScan(targets, force=force) if body else good_scanner.AutoScan(force=force)
            thread = threading.Thread(target=self._run_scan, args=(job, lease), daemon=True)
            self.auto_scan = job
            try:
                thread.start()
            except RuntimeError:
                self.auto_scan = None
                raise
        except Exception:
            lease.release()
            raise
        self.scan_thread = thread
        return job.status()

    def action(self, name: str, body: dict) -> dict:
        if not self.smoke:
            if name in ('prepare', 'execute', 'auto_start', 'good_scan') and self.gg.watch:
                raise service.Failure('SCAN_BUSY', '请先停止 GGScanner 扫描和监听。')
            if name in ('prepare', 'execute'):
                with service.GAME.task():
                    return self._action(name, body)
            if name in ('good_scan', 'gg_launch'):
                lease = service.GAME.acquire_scan()
                try:
                    return self._action(name, body)
                finally:
                    lease.release()
        return self._action(name, body)

    def _action(self, name: str, body: dict) -> dict:
        # Handler holds Server.operation from version check through publication.
        if name in ('workspace','preview','good','good_latest','good_generate','ai_save','ai_clear'):
            body = body.copy()
            base = body.pop('baseRevision', 0)
            if name in ('ai_save','ai_clear'):
                require(type(base) is int and base == self.ai_revision, 'AI 设置已更改，请刷新后再保存。')
            elif name != 'workspace' and not (name == 'good' and 'scope' not in body):
                require(type(base) is int and base == self.workspace_revision, '库存已更改，请刷新后再试。')
        if name == 'preview':
            before = self.workspace.data
            try:
                result = self.preview(body)
            finally:
                if any(before[k] != self.workspace.data[k] for k in ('owned','roster')):
                    self.advance_revision()
            return dict(result, revision=self.workspace_revision)
        if name == 'info' and not body:
            chars = offline.catalog()['chars']
            weapons = {1:'单手剑', 10:'法器', 11:'双手剑', 12:'弓', 13:'长柄武器'}
            profiles = {k:dict(element=v['element'], weapon=weapons.get(v['weapon'], '')) for k,v in chars.items()}
            if not self.smoke and not self.gg.installed:
                self.gg.installed = bool(ggscanner.detect())
            info = dict(gg=self.gg.status(), update=self.updater.status(),
                        names=list(chars), profiles=profiles, bosses=BOSSES, theme=self.workspace.data['theme'],
                        ai=self.ai.config(), presets=AI_PRESETS, releaseUrl=RELEASE_URL, isAdmin=service.is_admin(),
                        installPath='' if self.smoke else str(installer.default_path()), install=self.installer.status(),
                        dotnetUrl=installer.DOTNET, mhy=self.account.status(),
                        workspace=self.workspace.data, workspaceRevision=self.workspace_revision,
                        writer=secrets.token_urlsafe(), aiRevision=self.ai_revision,
                        recovered=self.workspace.recovered and not self.recovery_notified,
                        aiRecovered=self.ai.recovered and not self.recovery_notified, errorHints=service.ERRORS,
                        schedules=schedule_status(), example=EXAMPLE)
            self.recovery_notified = True
            return info
        if name == 'template' and not body:
            self.template = offline.group_template()
            return self.template
        require(not self.smoke, '自检模式禁止写入与执行。')
        if name == 'update_status' and not body:
            return self.updater.status()
        if name == 'update_cancel' and not body:
            return self.updater.cancel()
        if name == 'update_check' and not body:
            return self.updater.start()
        if name in ('update_install', 'update_restart'):
            require(not self.scan_lock.locked() and not self.gg.watch
                    and not any(t and t.is_alive() for t in (self.installer.thread, self.gg.thread, self.step_worker)),
                    '请等待扫描、安装或任务结束后再试。')
            if name == 'update_install':
                require(body.keys() == {'confirmed'} and type(body['confirmed']) is bool)
                return self.updater.start(install=True, confirmed=body['confirmed'])
            require(not body and self.updater.status()['phase'] == 'ready', '请先完成更新。')
            subprocess.Popen(service.launch_command(), cwd=ROOT)
            return dict(relaunched=True)
        if name == 'relaunch_admin':
            require(not body)
            require(self.auto_scan and self.auto_scan.stop.is_set() and self.auto_scan.can_relaunch_admin,
                    '当前无需以管理员重启。')
            require(not self.scan_lock.locked() and not (self.installer.thread and self.installer.thread.is_alive()),
                    '请等待扫描或安装结束后再重试。')
            service.relaunch_admin()
            return dict(relaunched=True)
        if name == 'schedules' and not body:
            return dict(schedules=schedule_status())
        if name == 'theater_budget':
            return self.theater_budget(body)
        if name in ('training_add','training_undo'):
            return self.training(body, name=='training_undo')
        if name == 'install_start':
            require(body.keys() == {'path','confirmed'} and body['confirmed'] is True
                    and type(body['path']) is str and len(body['path']) <= 240)
            self.reset()
            return self.installer.start(body['path'])
        if name == 'install_status' and not body:
            return self.installer.status()
        if name == 'install_cancel' and not body:
            return self.installer.cancel()
        if name == 'progress_apply':
            pending = self.refresh_result
            require(body.keys() == {'refresh', 'revision'} and pending and body['refresh'] == pending[0]
                    and type(body['revision']) is int and body['revision'] == self.workspace_revision
                    and pending[1] == self.account_epoch and time.monotonic() < pending[2])
            self.refresh_result = None
            return self.apply_sync(pending[3], {}, silent=True)
        if name == 'mhy_qr_start' and not body:
            return self.qr.start()
        if name in ('mhy_qr_poll', 'mhy_qr_verify', 'mhy_qr_cancel'):
            if name == 'mhy_qr_cancel' and not body:
                return self.qr.cancel()
            require(type(body.get('qrId')) is str and 0 < len(body['qrId']) <= 128)
            if name == 'mhy_qr_poll' and body == dict(qrId=body['qrId'], phaseOnly=True):
                return dict(status=self.qr.phase(body['qrId']))
            require(body.keys() == {'qrId'})
            if name == 'mhy_qr_cancel':
                return self.qr.cancel(body['qrId'])
            if name == 'mhy_qr_verify':
                return self.qr.begin_verification(body['qrId'])
            return self.qr.poll(body['qrId'], self)
        if name == 'mhy_sync':
            require(body.keys() == {'cookie'} and type(body['cookie']) is str)
            self.qr.cancel()
            cookie = self.account.resolve_cookie(body['cookie'])
            chars, masked = mhy_sync.collect(cookie, self.workspace)
            return self.commit_login(chars, cookie, masked)
        if name == 'mhy_clear' and not body:
            self.qr.cancel()
            self.mhy_selected = False
            self.account_epoch += 1
            self.undo_sync = self.refresh_result = self.step_result = None
            return self.account.clear()
        if name == 'sync_undo' and body.keys() == {'token'}:
            return self.revert_sync(body['token'])
        if name == 'mcp_focus' and not body:
            return service.focus_bettergi()
        if name == 'fight_adopt':
            require(body.keys()=={'team','strategy'} and type(body['team']) is list
                    and service.valid_strategy(body['strategy']))
            target, _ = onboarding.installations(service.windows())
            cards, _ = self.fight_recommendations(target)
            chosen = next((c for c in cards if c['team']==body['team'] and c['strategy']==body['strategy']), None)
            require(chosen, '推荐已变化，请重新检查角色和策略。')
            binding = service.strategy_binding(Path(target), body['strategy'])
            require(binding['digest']==chosen['digest'], '战斗策略已变化，请重新选择。')
            self.afk = (tuple(chosen['team']), binding)
            if self.intent:
                self.intent.pop('teamStrategy', None)
            self.strategy = ''
            self.reset()
            return dict(env=self.setup_health())
        if name == 'fight_default' and not body:
            self.afk = None
            self.reset()
            return dict(env=self.setup_health())
        if name == 'fight_subscribe' and not body:
            self.reset()
            target, _ = onboarding.installations(service.windows())
            result = fight_config.subscribe(target)
            return dict(result, env=self.setup_health())
        if name == 'route_fill':
            require(body.keys()=={'category'} and body['category'] in ('specialty','enemy'))
            saved = self.workspace.data
            require(saved['goals'], '请先在养成页预览目标。')
            data = self._plan(input=dict(mode='grow',goals=saved['goals'],condensed=False),
                                  inventory=saved['owned'])
            self.reset()
            return onboarding.fill(service.windows(),data['report']['plan'],body['category'])
        if name == 'mcp_launch' and not body:
            self.reset()
            self.launch_sid = None
            info = service.windows()
            setup = onboarding.options(info)
            if setup['installed'] and setup['running'] and info.get('runningPath'):
                if not setup['runningTarget']:
                    return dict(conflict=True, message='请先从系统托盘退出当前的 BetterGI，再启动增强版。')
                result = dict(message='增强版已在运行，正在等待连接…')
            else:
                result = onboarding.launch(info)
            self.launch_sid = info.get('sid')
            return result
        if name == 'mcp_status' and not body:
            return dict(available=service.pipe_available(self.launch_sid))
        if name == 'mcp_frame' and not body:
            return service.read_frame()
        if name == 'gg_get' and not body:
            return self.gg.get()
        if name == 'gg_launch' and not body:
            return self.gg.launch(self.workspace_revision)
        if name == 'gg_status' and not body:
            return self.gg.status()
        if name == 'gg_cancel' and not body:
            return self.gg.cancel()
        if name == 'gg_import' and not body:
            require(self.gg.watch and self.gg.watch.pending, '尚未发现新的 GOOD 导出。')
            stamp_ns, raw = self.gg.watch.pending
            self.gg.watch = None
            require(self.gg.revision == self.workspace_revision, '扫描期间库存已更改，请核对后手动导入。')
            parsed = good_import.parse(raw, self.workspace)
            return dict(self.apply_sync(parsed['accountChars'], parsed['items'], stamp_ns // 1_000_000, partial=True),
                        skipped=parsed['skipped'], capped=parsed['capped'])
        if name == 'good_stop' and not body:
            self.stop_manual()
            return {}
        if name == 'auto_start':
            return self._start_scan(body)
        if name in ('auto_status','auto_cancel') and self.auto_scan:
            require(body.keys()=={'offset'} and type(body['offset']) is int and body['offset']>=0)
            if name=='auto_cancel':
                self.auto_scan.finish('已取消自动扫描。')
            return self.auto_scan.status(body['offset'])
        if name == 'good_scan' and not body:
            if self.manual_idle:
                self.manual_idle.cancel()
            if self.manual_ocr.stop.is_set():
                self.manual_ocr = good_scanner.OCRWorker()
            worker = self.manual_ocr
            try:
                with worker.bind():
                    return good_scanner.capture(self.scan_cache)
            finally:
                if not worker.stop.is_set():
                    self.manual_idle = threading.Timer(30, worker.close)
                    self.manual_idle.daemon = True
                    self.manual_idle.start()
        if name == 'good_generate' and body.keys() == {'rows'}:
            snapshot, parsed = good_scanner.generate(body['rows'], self.workspace)
            return dict(self.apply_sync(parsed['accountChars'], parsed['items'], partial=True), snapshot=snapshot)
        if name == 'resource_preview' and not body:
            return self.resources.preview(service.windows())
        if name == 'resource_import':
            self.reset()
            return self.resources.copy(service.windows(), body)
        if name in ('good', 'good_latest'):
            if name == 'good_latest':
                require(body.keys() == {'scope'})
                found = ggscanner.latest()
                require(found, '下载、桌面和文档中未找到 GOOD 文件，请手动选择。')
                stamp, raw = found[0] // 1_000_000, found[1]
            else:
                require(body.keys() in ({'content'}, {'content','scope'}, {'content','scope','modified'})
                        and type(body['content']) is str)
                stamp = body.get('modified', int(time.time() * 1000))
                require(type(stamp) is int and 0 <= stamp <= 2**53-1)
                raw = body['content'].encode('utf-8')
            parsed = good_import.parse(raw, self.workspace)
            if 'scope' not in body:
                return parsed
            scope = body['scope']
            items = parsed['items']
            if scope != 'account':
                require(type(scope) is list and len(scope) <= 500 and all(type(n) is str for n in scope))
                items = {n:items[n] for n in scope if n in items}
                require(items or parsed['accountChars'], '背包中没有当前计划所需的材料。')
            return dict(self.apply_sync(parsed['accountChars'], items, stamp, partial=parsed['partial']),
                        skipped=parsed['skipped'], capped=parsed['capped'])
        if name == 'schedule_refresh' and body.keys() == {'url'}:
            message = offline.refresh_schedule(body['url'])
            self.reset()
            return dict(message=message, schedules=schedule_status())
        if name == 'ai_config' and not body:
            return self.ai.config()
        if name == 'ai_save':
            result = self.ai.save(body)
            self.ai_revision += 1
            self.reset_dialogue()
            return result
        if name == 'ai_clear' and not body:
            result = self.ai.clear()
            self.ai_revision += 1
            self.reset_dialogue()
            return result
        if name == 'ai_test':
            return self.ai.test(body)
        if (name == 'ai_models' and body.get('provider') == 'openai' and
                body.keys() <= {'provider', 'baseUrl', 'apiKey'}):
            return self.ai.online_models(body)
        if name == 'ai_models' and body.keys() <= {'baseUrl'}:
            return self.ai.models(body.get('baseUrl'))
        if name == 'parse_nl' and 'text' in body and body.keys() <= {'text','replies','controls'}:
            return self.parse_nl(body['text'], body.get('replies'), body.get('controls'))
        if name == 'apply_option':
            pending = self.choices
            index = body.get('index')
            require(body.keys()=={'choiceId','index'} and pending and body['choiceId']==pending[0]
                    and type(index) is int and 0<=index<len(pending[1]), '请重新选择方案。')
            self.choices = self.follow_up = None
            self.reset()
            card = pending[1][index]
            return self.apply_intent(card['patch'], card['title']+' · '+card['reason'])
        if name == 'theme':
            require(body.keys() == {'value'})
            self.workspace.update(theme=body['value'])
            return {}
        if name == 'workspace':
            if body.keys() == {'onboardingDone'}:
                require(type(body['onboardingDone']) is bool)
                self.workspace.update(**body)
                return {}
            return self.save_draft(body, base)
        if name == 'clear' and not body:
            self.reset_dialogue()
            self.strategy = ''
            self.afk = None
            self.reset()
            self.workspace.update(goals=[])
            return {}
        if name in ('restore','reorder'):
            self.reset()
            saved = self.workspace.data
            goals = saved['goals']
            require(goals, '暂无可恢复的养成目标。')
            if name == 'reorder':
                order = body.get('order')
                by_name = {g['name']:g for g in goals}
                require(body.keys() == {'order'} and type(order) is list and len(order) == len(goals)
                        and all(type(k) is str for k in order) and set(order) == by_name.keys(),
                        '请按新顺序提供全部角色，每人仅一次。')
                goals = [by_name[k] for k in order]
            else:
                require(not body)
            data = self._plan(input=dict(mode='grow', goals=goals, condensed=False),
                                  inventory=saved['owned'], breakdown=True)
            if name == 'reorder':
                self.workspace.update(goals=goals)
            return self.present(data)
        if name == 'health' and not body:
            self.reset()
            env = self.setup_health()
            return dict(env=env, schedules=schedule_status())
        if name == 'export' and not body:
            require(self.template is not None, '请先预览配置组。')
            return dict(path=str(offline.export_group(self.template)))
        if name == 'import':
            require(body.keys() == {'content'} and isinstance(body['content'], str))
            raw = body['content'].encode('utf-8')
            require(len(raw) <= offline.MAX_BYTES, '文件不能超过 512 KiB。')
            # Never accept filesystem paths from the browser. Reuse the original file validator.
            with tempfile.TemporaryDirectory() as folder:
                path = Path(folder)/'schedule.json'
                path.write_bytes(raw)
                message = offline.import_schedule(path)
            self.reset()
            return dict(message=message, schedules=schedule_status())
        if not self.data or body.get('ticket') != self.ticket:
            raise service.Failure('STALE_PREVIEW', '预览已失效，请重新体检并预览。')
        if name == 'save' and body.keys() == {'ticket'}:
            reports = offline.local_dir('reports')
            service.save_plan(self.data)
            return dict(path=str(reports))
        require(not self.reason, self.reason)
        plan = self.data['report']['plan']
        require(plan['mode'] in ('grow', 'stygian'))
        if name == 'prepare':
            self.approval = None
            index = body.get('index')
            legacy = body.keys()=={'ticket','index'}
            require(not (legacy and self.afk), '请使用完整确认框核对挂机配队。')
            require(legacy or body.keys()=={'ticket','index','rounds','collect'})
            require(type(index) is int and 0 <= index < len(plan['tasks']))
            task = plan['tasks'][index]
            rounds, collect = body.get('rounds',1),body.get('collect',False)
            require(type(rounds) is int and rounds in service.DOMAIN_ROUNDS and type(collect) is bool)
            require(plan['resin']=='original' or rounds==1)
            require(task['kind']=='domain' or (rounds==1 and not collect))
            routes, missing = [], []
            if collect:
                info = service.windows()
                target,_ = onboarding.installations(info)
                require(target and info.get('runningPath') and Path(info['runningPath'])==target/'BetterGI.exe',
                        '请先切到当前的增强版安装目录。')
                routes, missing = onboarding.select_routes(target,plan)
                require(routes, '请在准备页自动备齐路线。缺少 '+'、'.join(missing))
            token = secrets.token_urlsafe()
            steps = [task_label(task)]*rounds + [r['material']+' · '+Path(r['file']).name+' · 0 体力' for r in routes]
            review = dict(rounds=rounds,collect=collect,steps=steps,missing=missing,
                          limit=rounds*service.ORIGINAL_COST[task['kind']] if plan['resin']=='original' else 1)
            review['equivalent'] = service.CONDENSED_VALUE if plan['resin']=='condensed' else review['limit']
            if not legacy:
                match = self.fight_status(self.fight_root, task.get('domain'))
                if self.afk:
                    require(match['selected'], match['hint'])
                    review['team'] = match['team']
                review['strategy'] = match['selected']
                review['strategyStatus'] = match['status']
                if match['hint']:
                    review['strategyHint'] = match['hint']
                if match['selected']:
                    self.data['fight'] = service.strategy_binding(Path(self.fight_root), match['selected'])
                    require(not self.afk or self.data['fight']==self.afk[1], '战斗策略已变化，请重新选择。')
                else:
                    self.data.pop('fight', None)
            else:
                self.data.pop('fight', None)
            self.approval = (token,index,time.monotonic()+60,review,routes,legacy)
            return dict(approval=token,task=task_label(task),resin=plan['resin'],**review)
        if name != 'execute' or not self.approval:
            raise service.Failure('APPROVAL_INVALID')
        approval, self.approval = self.approval, None
        if len(approval)!=6 or time.monotonic()>=approval[2]:
            raise service.Failure('APPROVAL_INVALID')
        token,index,_,review,routes,legacy = approval
        expected = dict(ticket=self.ticket,approval=token,confirmed=True,resin=plan['resin'])
        if not legacy:
            expected.update(review)
        if (body!=expected or any(type(body[k]) is not type(val) for k,val in expected.items())):
            raise service.Failure('APPROVAL_INVALID')
        data = self.data
        self.reset()
        offline.local_dir('reports')
        return service.run_steps(data,index,review['rounds'],routes,on_step=self.after_step)


class Server(ThreadingHTTPServer):
    daemon_threads = False  # Let an in-flight single() finish its report and cleanup.
    allow_reuse_address = False
    timeout = 0.5

    def __init__(self, smoke=False):
        super().__init__(('127.0.0.1', 0), Handler)
        self.origin = f'http://127.0.0.1:{self.server_port}'
        self.start_token = secrets.token_urlsafe()
        self.session = None
        self.stop = False
        self.leaving = False
        self.deadline = time.monotonic()+120
        self.guard = threading.Lock()
        self.operation = threading.Lock()
        self.observer = threading.Lock()
        self.sandbox = tempfile.TemporaryDirectory() if smoke else None
        try:
            self.desk = Desk(smoke, Path(self.sandbox.name).resolve()/'state' if smoke else None, self.operation)
        except Exception:
            super().server_close()
            if self.sandbox:
                self.sandbox.cleanup()
            raise

    def server_close(self) -> None:
        if not hasattr(self, 'desk'):
            return super().server_close()
        if self.desk.closing:
            return
        self.stop = self.desk.closing = True
        self.desk.updater.cancel()
        if self.desk.auto_scan:
            self.desk.auto_scan.finish('已退出。')
        self.desk.gg.cancel()
        self.desk.stop_manual()
        timer = self.desk.qr.timer
        try:
            self.desk.qr.cancel()
        finally:
            # A failed login cleanup must not leave a listening socket.
            self.desk.installer.cancel()
            super().server_close()  # Drain request and scan threads first.
            if self.desk.updater.thread and not self.desk.updater.thread.daemon:
                self.desk.updater.thread.join()
            if timer and timer.is_alive():
                timer.join()
            if self.desk.scan_thread:
                self.desk.scan_thread.join()
            if self.desk.step_worker:
                self.desk.step_worker.join()
            if self.desk.installer.thread:
                self.desk.installer.thread.join()
            if self.desk.gg.thread:
                self.desk.gg.thread.join()
            self.desk.stop_manual()
            self.desk.scan_cache.clear()
            if self.sandbox:
                self.sandbox.cleanup()

    def run(self) -> None:
        try:
            while not self.stop and (self.operation.locked() or time.monotonic() < self.deadline):
                self.handle_request()
        finally:
            self.server_close()

    def handle_error(self, request, client_address) -> None:
        # Never log URLs, session headers, local paths or request bodies.
        pass


class Handler(BaseHTTPRequestHandler):
    timeout = 5

    def log_message(self, *args: object) -> None:
        pass

    def finish(self) -> None:
        # Windows may reset a connection with an unread body before the client
        # gets its 403. Drain only short, explicitly sized bodies outside guard.
        if getattr(self, '_rejected_post', False):
            lengths = self.headers.get_all('Content-Length', [])
            if (len(lengths)==1 and 'Transfer-Encoding' not in self.headers and
                    lengths[0].isascii() and lengths[0].isdigit() and len(lengths[0])<=4):
                try:
                    self.connection.settimeout(.2)
                    self.rfile.read(int(lengths[0]))
                except OSError:
                    pass
        super().finish()

    def send_data(self, status: int, content: object, mime: str = 'application/json') -> None:
        self._rejected_post = status==403 and self.command=='POST'
        if not isinstance(content, bytes):
            content = json.dumps(content, ensure_ascii=False).encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', mime if mime == 'image/png' else mime+'; charset=utf-8')
        self.send_header('Content-Length', str(len(content)))
        self.send_header('Cache-Control', 'no-store')
        # Keep the launch query out of Referer, while allowing a non-null Origin on POST.
        self.send_header('Referrer-Policy', 'strict-origin')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Cross-Origin-Resource-Policy', 'same-origin')
        self.send_header('Content-Security-Policy', "default-src 'none'; script-src 'self'; style-src 'self'; "
                         "connect-src 'self'; img-src 'self' data:; base-uri 'none'; frame-ancestors 'none'; form-action 'none'")
        self.end_headers()
        self.wfile.write(content)

    def local(self) -> bool:
        return (self.headers.get_all('Host') == [self.server.origin[7:]] and
                self.headers.get('Sec-Fetch-Site', 'none') in ('same-origin', 'none'))

    def do_GET(self) -> None:
        # Match known URLs only. Never join a request path to disk.
        path = self.path.partition('?')[0]
        if not self.local():
            return self.send_data(404, {})
        if path == '/icon/manifest.json':
            return self.send_data(200, PUBLIC_INDEX)
        if path in ASSETS or path in PUBLIC_ICONS:
            icon = ASSETS.get(path) or PUBLIC_ICONS[path]
            try:
                if icon.resolve(strict=True) != icon or not icon.is_file() or icon.stat().st_nlink != 1:
                    return self.send_data(404, {})
                data = icon.read_bytes()
            except (OSError, RuntimeError):
                return self.send_data(404, {})
            if path in ASSETS:
                return self.send_data(200, data, 'image/svg+xml')
            if not data.startswith(b'\x89PNG\r\n\x1a\n'):
                return self.send_data(404, {})
            return self.send_data(200, data, 'image/png')
        if path not in FILES:
            return self.send_data(404, {})
        filename, mime = FILES[path]
        self.send_data(200, (UI_DIR/filename).read_bytes(), mime)

    def do_POST(self) -> None:
        srv = self.server
        if (not self.local() or self.headers.get_all('Origin') != [srv.origin] or
                not self.path.startswith('/api/') or self.headers.get_content_type() != 'application/json'
                or 'Transfer-Encoding' in self.headers or len(self.headers.get_all('Content-Length', [])) != 1):
            return self.send_data(403, {})
        name = self.path[5:]
        with srv.guard:
            key = srv.start_token if name == 'start' else srv.session
            if not key or self.headers.get_all('X-Desk-Key') != [key] or srv.stop:
                return self.send_data(403, {})
            if name == 'start':
                srv.start_token = None
                srv.session = secrets.token_urlsafe()
            if name == 'leave':
                srv.leaving = True
                srv.deadline = time.monotonic() + 10
            elif name in ('info','ping') or not srv.leaving:
                srv.leaving = False
                srv.deadline = time.monotonic() + 180
        try:
            length = int(self.headers['Content-Length'])
            limit = {'import':2*offline.MAX_BYTES+128, 'good':2*good.MAX_BYTES+128}.get(name, 65536)
            if limit < length <= limit+65536:
                # Drain bounded excess so Windows can deliver the error before closing the socket.
                self.rfile.read(length)
            require(0 < length <= limit)
            raw = self.rfile.read(length)
            require(len(raw) == length)
            body = json.loads(raw.decode('utf-8'), object_pairs_hook=offline.unique_keys)
            require(isinstance(body, dict))
            if name == 'leave':
                if srv.desk.auto_scan:
                    srv.desk.auto_scan.finish('已关闭进度窗口。')
                srv.desk.qr.cancel()
                if body:
                    require({'writer','revision','baseRevision'} <= body.keys())
                    name = 'workspace'
            if name in ('auto_status','auto_cancel','update_status','update_cancel') and not srv.desk.smoke:
                return self.send_data(200, srv.desk.action(name,body))
            if name == 'mhy_qr_cancel' or (name == 'mhy_qr_poll' and body.get('phaseOnly') is True):
                return self.send_data(200, srv.desk.action(name, body))
            if name in ('start', 'ping', 'leave') and not body:
                return self.send_data(200, dict(session=srv.session) if name == 'start' else {})
            if name == 'progress' and not srv.desk.smoke:
                require(body.keys() == {'manual'} and type(body['manual']) is bool)
                if srv.operation.locked():
                    return self.send_data(200, dict(status='busy'))
                return self.send_data(200, srv.desk.poll_progress(body['manual']))
            if name == 'good_scan' and not body and not srv.desk.smoke:
                # A cancelled frame can finish in isolation, never delaying import or undo.
                return self.send_data(200, srv.desk.action(name, body))
            if name=='observe' and not body and not srv.desk.smoke:
                # Read-only sampling must not invalidate a plan or block a click.
                if not srv.observer.acquire(False):
                    return self.send_data(409,dict(code='BUSY'))
                try:
                    return self.send_data(200,dict(env=srv.desk.setup_health()))
                finally:
                    srv.observer.release()
            # A keepalive draft can race the previous save or recalculation on close.
            # Queue it under the same operation lock. Execution still fails fast when busy.
            if not srv.operation.acquire(timeout=10 if name in ('workspace','info') else 0):
                if name in ('auto_start','prepare','execute','gg_launch') and service.GAME.lock.locked():
                    raise service.GAME.busy()
                return self.send_data(409, dict(code='BUSY',error='上次操作尚未结束，请稍候。'))
            try:
                require(not srv.stop)
                if name == 'exit' and not body:
                    srv.stop = True
                    result = {}
                else:
                    result = srv.desk.action(name, body)
                    if name in ('relaunch_admin', 'update_restart') and result.get('relaunched'):
                        srv.stop = True
            finally:
                srv.operation.release()
            self.send_data(200, result)
        except (UnicodeError, RecursionError, json.JSONDecodeError):
            self.send_data(400, dict(code='INVALID_JSON',error='请检查 JSON 格式和 UTF-8 编码。'))
        except ai_planner.PlannerError as exc:
            self.send_data(400, dict(code=exc.code,error=str(exc),fallback=name=='parse_nl'))
        except mhy_sync.SyncError as exc:
            self.send_data(400, dict(code=exc.code or 'SYNC_FAILED', error=str(exc)))
        except service.Failure as exc:
            diagnosis = getattr(exc, 'diagnosis', None)
            request_id = exc.request_id if re.fullmatch('[0-9a-f]{32}', str(exc.request_id)) else None
            code = 'OPERATION_FAILED' if diagnosis and exc.code not in service.ERRORS else exc.code
            self.send_data(409 if code in ('TASK_BUSY', 'SCAN_BUSY') else 400, dict(code=code,requestId=request_id,
                                     error=diagnosis['summary'] if diagnosis else str(exc)[:500],
                                     diagnosis=diagnosis))
        except ValueError as exc:
            self.send_data(400, dict(code='INVALID_REQUEST',error=str(exc)[:500]))
        except OSError:
            self.send_data(500, dict(code='IO_FAILURE',error=service.ERRORS['IO_FAILURE']))
        except Exception:
            self.send_data(500, dict(code='OPERATION_FAILED',error=service.ERRORS['OPERATION_FAILED']))


def launch(url: str) -> None:
    for relative in ('Microsoft/Edge/Application/msedge.exe', 'Google/Chrome/Application/chrome.exe'):
        for env in ('ProgramFiles(x86)', 'ProgramFiles', 'LOCALAPPDATA'):
            folder = os.getenv(env)
            if folder and (exe := Path(folder)/relative).is_file():
                try:
                    subprocess.Popen([str(exe), '--app='+url, '--window-size=1180,840', '--no-first-run'])
                    return
                except OSError:
                    continue
    if not webbrowser.open(url):
        raise RuntimeError('无法打开浏览器，请使用 --tk 启动备用窗口。')


def request(server: Server, path: str, key: str | None = None, body: dict | bytes | None = None,
            **headers: str) -> tuple[int, dict | bytes]:
    """Offline loopback probe, shared with tests. No proxy or external requests."""
    conn = HTTPConnection('127.0.0.1', server.server_port, timeout=12)
    try:
        if key is not None:
            headers.setdefault('Origin', server.origin)
            headers.setdefault('Content-Type', 'application/json')
            headers['X-Desk-Key'] = key
            payload = body if isinstance(body, bytes) else json.dumps(body or {}).encode()
            conn.request('POST', '/api/'+path, payload, headers)
        else:
            conn.request('GET', path, headers=headers)
        response = conn.getresponse()
        data = response.read()
        return response.status, json.loads(data) if key is not None else data
    finally:
        conn.close()


def smoke(server: Server) -> None:
    thread = threading.Thread(target=server.run)
    thread.start()
    try:
        for path in FILES:
            status, data = request(server, path)
            require(status == 200 and data)
        start = server.start_token
        status, auth = request(server, 'start', start)
        require(status == 200 and request(server, 'start', start)[0] == 403)
        key = auth['session']
        require(request(server, 'info', key, Origin='null')[0] == 403)
        info = request(server, 'info', key)[1]
        require(len(info['schedules']) == 3 and not info['mhy']['hasCookie']
                and info['update']['current'] == updater.CURRENT and info['update']['phase'] == 'idle'
                and info['install']['stage'] == 'idle' and info['workspace']['accountChars'] == {})
        for endpoint in ('update_check', 'update_install', 'update_cancel', 'update_restart'):
            require(request(server, endpoint, key)[0] == 400)
        for endpoint in ('gg_get','gg_launch','gg_status','gg_cancel','gg_import','good_stop','install_start', 'good_scan', 'auto_start', 'relaunch_admin', 'fight_subscribe', 'fight_adopt', 'fight_default', 'good_generate', 'mhy_sync', 'mhy_clear', 'mhy_qr_start', 'mhy_qr_poll', 'mhy_qr_verify', 'mhy_qr_cancel', 'sync_undo'):
            require(request(server, endpoint, key)[0] == 400)
        require(request(server, 'template', key)[1]['projects'][0]['status'] == 'Disabled')
        status, result = request(server, 'preview', key, dict(text=EXAMPLE, owned={}, roster={}, condensed=False, inspect=False))
        require(status == 200 and result['plan']['gaps'] and result['plan']['resin'] == 'original')
        require(request(server, 'execute', key)[0] == 400)
        require(server.desk.workspace.path.parent == Path(server.sandbox.name).resolve()/'state')
        require(offline.Workspace(server.desk.workspace.path.parent).data['goals'])
        print('Web smoke OK · 静态资源、同源校验、一次性令牌、排期、禁用模板与离线规划均通过')
    finally:
        server.stop = True
        thread.join()


def main() -> None:
    service.enable_dpi_awareness()
    parser = argparse.ArgumentParser()
    parser.add_argument('--smoke', action='store_true')
    args = parser.parse_args()
    with Server(args.smoke) as server:
        if args.smoke:
            smoke(server)
        else:
            server.desk.updater.start()
            launch(server.origin+'/?token='+server.start_token)
            print('BGI Compass 已在本机启动。请从右上角退出，或关闭窗口后等待服务自动结束。')
            server.run()
