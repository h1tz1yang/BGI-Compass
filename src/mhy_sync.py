"""Read only the user's binding, character list and character details."""
import base64
import hashlib
import http.client
from itertools import islice
import json
import re
import secrets
import time
import urllib.request
import uuid
from collections.abc import Callable
from pathlib import Path

from src import ai_planner
from src import offline

BIND = 'https://passport-api.mihoyo.com/binding/api/getUserGameRolesByLtoken?game_biz=hk4e_cn'
RECORD = 'https://api-takumi-record.mihoyo.com/game_record/app/genshin/api/character/'
SALT = 'xV8v4Qu54lUKrEYFZkJhB8cuOh9Asafs'
LIMIT = 4 * 1024**2


class SyncError(ValueError):
    def __init__(self, message, *, code=None, step=None):
        super().__init__(message)
        self.code = code
        self.step = step if step in ('list', 'detail') else None


def signature(body: str, query: str = '') -> str:
    now = int(time.time())
    nonce = 100001 + secrets.randbelow(99999)
    raw = f'salt={SALT}&t={now}&r={nonce}&b={body}&q={query}'
    return f'{now},{nonce},'+hashlib.md5(raw.encode()).hexdigest()


def request_data(url: str, cookie: str, device: str, payload: dict | None = None, *,
                 label: str = '米游社接口', step: str | None = None,
                 challenge_header: str | None = None, verification: bool = False) -> object:
    headers = {'Cookie':cookie, 'x-rpc-device_id':device, 'Accept':'application/json',
               'User-Agent':'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120.0.0.0 Safari/537.36 miHoYoBBS/2.71.1'}
    body = None
    if payload is None and not verification:
        headers.update(Origin='https://act.mihoyo.com', Referer='https://act.mihoyo.com/')
    else:
        text = '' if payload is None else json.dumps(payload, separators=(',', ':'))
        body = text.encode() if text else None
        parts = dict(item.strip().split('=', 1) for item in cookie.split(';') if '=' in item)
        headers.update({'Content-Type':'application/json', 'DS':signature(text, url.partition('?')[2]), 'x-rpc-client_type':'5',
                        'x-rpc-app_version':'2.71.1', 'x-rpc-app_id':'ddxf5dufpuyo',
                        'x-rpc-tool_verison':'v5.0.1-ys', 'Referer':'https://webstatic.mihoyo.com/'})
        fingerprint = parts.get('DEVICEFP', '').strip()
        if fingerprint:
            headers['x-rpc-device_fp'] = fingerprint
        if verification:
            # Snap.Hutao CardVerifiationHeaders uses the list URL for both character views.
            headers.update({'x-rpc-challenge_game':'2', 'x-rpc-challenge_path':RECORD+'list'})
        elif challenge_header is not None and step in ('list', 'detail'):
            if type(challenge_header) is not str or not re.fullmatch(r'[A-Za-z0-9._~+/-]{1,512}={0,2}', challenge_header):
                raise SyncError('安全验证结果格式异常，请重新验证。')
            headers['x-rpc-challenge'] = challenge_header
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), ai_planner._NoRedirect())
    try:
        with opener.open(urllib.request.Request(url, body, headers), timeout=12) as response:
            raw = response.read(LIMIT+1)
    except urllib.error.HTTPError as exc:
        code = exc.code
        exc.close()
        raise SyncError(f'{label}请求未通过（HTTP {code}），请检查登录状态。') from None
    except (urllib.error.URLError, TimeoutError, OSError, ValueError, http.client.HTTPException) as exc:
        raise SyncError(f'{label}网络连接失败（{type(exc).__name__}），请检查网络后重试。') from None
    if len(raw) > LIMIT:
        raise SyncError(f'{label}响应过大。')
    try:
        # An absurdly long integer in an optional relic property must not make
        # Python reject the entire detail batch. Required values still fail validation.
        result = json.loads(raw.decode('utf8'), object_pairs_hook=offline.unique_keys,
                            parse_int=(lambda s: int(s) if len(s) <= 64 else None) if step == 'detail' else int)
    except (ValueError, RecursionError):
        raise SyncError(f'{label}返回格式异常，请稍后重试。') from None
    if type(result) is not dict:
        raise SyncError(f'{label}返回格式异常，请稍后重试。')
    if type(result.get('retcode')) is int and result['retcode'] == 1034 and not verification:
        if step in ('list', 'detail'):
            message = f'米游社登录已确认，但查询角色战绩（{step}）时触发了安全验证（1034）。'
        else:
            message = f'查询{label}时触发了米游社安全验证（1034）。'
        raise SyncError(message + '请在官方米游社网页或 App 查看本人原神战绩，若出现验证请手动完成。'
                        '若未出现验证，请稍后重试或改用 GOOD 扫描/导入。', code='CAPTCHA_1034', step=step)
    if type(result.get('retcode')) is not int or result['retcode'] != 0:
        code = result.get('retcode')
        if code == 5003:
            raise SyncError(
                '米游社触发风控或设备校验未通过（5003）。请先在米游社 App 确认「战绩隐私」已开启展示角色；'
                '若仍失败，请稍后重试或改用 GOOD 扫描/导入。',
                code='RISK_5003', step=step)
        suffix = f'（错误码 {code}）' if type(code) is int else ''
        raise SyncError(f'{label}未授权或受限{suffix}，请重新扫码登录。')
    return result.get('data')


def read_list(url: str, cookie: str, device: str, payload: dict | None = None, *,
              label: str = '米游社接口', step: str | None = None, challenge_header: str | None = None) -> list[dict]:
    data = request_data(url, cookie, device, payload, label=label, step=step, challenge_header=challenge_header)
    rows = data.get('list') if type(data) is dict else None
    if type(rows) is not list:
        raise SyncError(f'{label}返回的角色列表不完整。')
    if step == 'detail' and type(data.get('property_map')) is dict:
        # The numeric property IDs refer to a dictionary shared by this batch.
        return [dict(row, property_map=data['property_map']) for row in rows]
    return rows


def equipped_relics(rows: object, properties: dict | None = None) -> list[dict]:
    """Sanitize each optional field independently. Only canonical pieces reach the workspace."""
    def obj(value):
        return value if type(value) is dict else {}

    def stat(raw):
        prop = obj(raw)
        key = prop.get('property_type')
        if type(key) is int and 0 <= key <= 2**31-1:
            key = str(key)
        meta = obj(obj(properties).get(key)) if type(key) is str and len(key) <= 64 else {}
        name = next((label for label in (
            offline.artifact_label(source.get(k)) for source in (prop, obj(prop.get('info')), meta)
            for k in ('name','property_name','filter_name')) if label), '')
        return offline.artifact_stat(name, prop.get('value'), prop.get('times'))

    by_slot = {}
    for row in rows if type(rows) is list else ():
        row = obj(row)
        slot = row.get('pos_name')
        if type(slot) is not str or slot not in offline.ARTIFACT_SLOTS:
            pos = offline.artifact_number(row.get('pos'), 1, 5)
            if not pos:
                continue
            slot = offline.ARTIFACT_SLOTS[pos-1]
        subs = row.get('sub_property_list')
        if type(subs) is not list:
            subs = row.get('sub_properties')
        valid_subs = (s for p in subs if (s:=stat(p))) if type(subs) is list else ()
        piece = dict(slot=slot, name=offline.artifact_label(row.get('name')),
                     set=offline.artifact_label(obj(row.get('set')).get('name')) or
                         offline.artifact_label(row.get('set_name')),
                     rarity=offline.artifact_number(row.get('rarity'),1,5),
                     level=offline.artifact_number(row.get('level'),0,20),
                     main=stat(row.get('main_property')),
                     subs=list(islice(valid_subs, 4)))
        if piece['name'] or piece['set'] or piece['main'] or piece['subs']:
            if offline.valid_artifacts([piece]):
                by_slot.setdefault(slot, piece)
    return [by_slot[s] for s in offline.ARTIFACT_SLOTS if s in by_slot]


def avatar_id(row: dict) -> int:
    base = row.get('base') or row
    return int(base.get('id') or base.get('avatar_id'))


class RecordProgress:
    """Private to one QR login. Keep only completed work while the user verifies."""
    def __init__(self):
        self.query = self.ids = None
        self.chars = {}


def collect(cookie: str, ws: offline.Workspace, *, device: str | None = None,
            active: Callable[[], bool] = lambda: True, challenge_header: str | None = None,
            progress: RecordProgress | None = None) -> tuple[dict[str, dict], str]:
    progress = progress or RecordProgress()

    def query_list(*args, **kwargs):
        nonlocal challenge_header
        if not active():
            raise SyncError('已取消同步。')
        if step in ('list', 'detail'):
            kwargs['challenge_header'], challenge_header = challenge_header, None
        return read_list(*args, step=step, **kwargs)

    step = 'bind'
    try:
        device = device or str(uuid.uuid4()).upper()
        if progress.query is None:
            roles = [r for r in query_list(BIND, cookie, device, label='绑定角色') if r.get('region') in ('cn_gf01','cn_qd01')]
            if not roles:
                raise SyncError('没有找到已绑定的原神国服角色。')
            role = next((r for r in roles if r.get('is_chosen') is True), roles[0])
            uid = str(role['game_uid'])
            if not re.fullmatch('[0-9]{9,10}', uid):
                raise SyncError('未能确认游戏账号。')
            progress.query = dict(role_id=uid, server=role['region'], sort_type=1)
        query = progress.query
        uid = query['role_id']
        masked = uid[:3]+'***'+uid[-3:]
        by_id = {v['id']:name for name,v in ws.chars.items()}
        step = 'list'
        if progress.ids is None:
            ids = dict.fromkeys(avatar_id(r) for r in query_list(RECORD+'list', cookie, device, query, label='角色列表'))
            progress.ids = [i for i in ids if i in by_id]
        ids = progress.ids
        if not ids:
            raise SyncError('未找到可同步角色，请检查米游社角色展示设置。')
        chars = progress.chars
        step = 'detail'
        for i in range(len(chars), len(ids), 8):
            chunk = ids[i:i+8]
            rows = query_list(RECORD+'detail', cookie, device, dict(query, character_ids=chunk), label='角色详情')
            if len(rows) != len(chunk) or {avatar_id(r) for r in rows} != set(chunk):
                raise SyncError('角色详情不完整，本地角色未更改。')
            for row in rows:
                name = by_id[avatar_id(row)]
                raw_skills = [s for s in (row.get('skills') or []) if isinstance(s, dict)]
                skills = {}
                for s in raw_skills:
                    stype = s.get('skill_type')
                    if type(stype) is int or (type(stype) is str and stype.isdigit()):
                        idx = int(stype)
                        if idx in (1, 2, 3) and idx not in skills:
                            skills[idx] = s
                def _talent(slot):
                    val = slot.get('base_level') if slot else None
                    if val is None and slot:
                        val = slot.get('level')
                    if type(val) is str and val.isdigit():
                        val = int(val)
                    if type(val) is not int or val < 1:
                        return 1
                    return min(10, val)
                if not all(t in skills for t in (1, 2, 3)):
                    # Some accounts/characters omit a skill_type in detail; keep syncing the roster.
                    active_skills = [s for s in raw_skills if s.get('skill_type') in (1, 2, 3, '1', '2', '3')]
                    talents = [_talent(skills.get(t) or (active_skills[t - 1] if len(active_skills) >= t else None))
                               for t in (1, 2, 3)]
                else:
                    talents = [_talent(skills[t]) for t in (1, 2, 3)]
                level = (row.get('base') or {}).get('level')
                if type(level) is not int or not (1 <= level <= 100):
                    raise SyncError('角色等级数据异常，本地角色未更改。')
                level = min(90, level)
                entry = dict(level=level, talents=talents)
                if 'ascension' in row['base']:
                    entry['ascension'] = row['base']['ascension']
                weapon = row.get('weapon') or {}
                key = str(weapon.get('name','')).replace('「','').replace('」','')
                w_level = weapon.get('level')
                if (key in ws.weapons and ws.weapons[key]['type'] == ws.chars[name]['weapon']
                        and type(w_level) is int and 1 <= w_level <= 90):
                    entry['weapon'] = dict(name=key, level=w_level)
                    if 'ascension' in weapon:
                        entry['weapon']['ascension'] = weapon['ascension']
                if type(row.get('relics')) is list:
                    entry['artifacts'] = equipped_relics(row['relics'], row.get('property_map'))
                chars[name] = entry
        step = 'validate'
        try:
            ws.validate(dict(ws.data, accountChars=chars))
        except ValueError:
            raise SyncError('角色数据校验未通过，本地角色未更改。') from None
        return chars, masked
    except SyncError:
        raise
    except Exception:
        raise SyncError('同步中断，请检查网络和角色展示设置后重试。', code=f'SYNC_{step.upper()}_FAILED') from None


class Account:
    def __init__(self, folder: Path) -> None:
        self.path = folder/'mhy_secret.json'
        try:
            self._version = offline.state_version(self.path)
        except OSError:
            # Keep offline planning available. Writes also fail closed until a clean reload.
            self._version = None

    def snapshot(self) -> bytes | None:
        """Take only the encrypted envelope. Never adopt another window's new login."""
        path = ai_planner._safe(self.path)
        raw = path.read_bytes() if path.exists() else None
        if offline.state_version(path) != self._version:
            raise SyncError('登录状态已在其他窗口更改，请重新打开后再试。')
        return raw

    def _read(self) -> dict[str, str]:
        raw = self.snapshot()
        if raw is None:
            raise SyncError('尚未保存登录。')
        data = json.loads(raw, object_pairs_hook=offline.unique_keys)
        if type(data) is not dict or data.keys() != {'dpapi'} or type(data['dpapi']) is not str:
            raise SyncError('本地登录数据无效。')
        decoded = ai_planner._dpapi(base64.b64decode(data['dpapi'], validate=True), True)
        value = json.loads(decoded, object_pairs_hook=offline.unique_keys)
        if (type(value) is not dict or type(value.get('cookie')) is not str or not value['cookie']
                or type(value.get('uid')) is not str or not re.fullmatch(r'[0-9]{3}\*{3}[0-9]{3}', value['uid'])):
            raise SyncError('本地登录数据无效。')
        return value

    def status(self) -> dict:
        try:
            data = self._read()
        except (OSError, ValueError, RuntimeError):
            return dict(hasCookie=False, uid='')
        return dict(hasCookie=True, uid=data['uid'])

    def clear(self) -> dict:
        self.restore(None)
        return self.status()

    def refresh(self, ws: offline.Workspace) -> dict[str, dict]:
        # Background requests never rewrite credentials, even if cleared in flight.
        saved = self._read()
        chars, uid = collect(saved['cookie'], ws)
        if uid != saved['uid'] or offline.state_version(self.path) != self._version:
            raise SyncError('登录角色已变化，请重新同步。')
        return chars

    def save(self, cookie: str, masked: str) -> None:
        blob = ai_planner._dpapi(json.dumps(dict(cookie=cookie, uid=masked)).encode())
        self.restore(json.dumps({'dpapi':base64.b64encode(blob).decode()}).encode())

    def restore(self, ciphertext: bytes | None) -> None:
        path = ai_planner._safe(self.path)
        with offline.state_write(self._version, path):
            if ciphertext is None:
                path.unlink(missing_ok=True)
            else:
                ai_planner._write(path, ciphertext)
            # The atomic credential write is complete. A subsequent metadata failure
            # must not roll the workspace back alone or enable refresh with stale data.
            try:
                self._version = offline.state_version(path)
            except OSError:
                self._version = None

    def resolve_cookie(self, cookie: str) -> str:
        try:
            if cookie == '':
                cookie = self._read()['cookie']
            if (type(cookie) is not str or not re.fullmatch(r'[\x20-\x7e]{3,8192}', cookie)
                    or '=' not in cookie):
                raise SyncError('请填写有效的米游社 Cookie。')
            return cookie
        except SyncError:
            raise
        except (OSError, ValueError, RuntimeError):
            raise SyncError('同步未完成，请检查网络、Cookie 和角色详情后再试。') from None
