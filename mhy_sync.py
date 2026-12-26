"""Read only the user's binding, character list and character details."""
import base64
import hashlib
import json
import re
import secrets
import string
import time
import urllib.request
import uuid

import ai_planner
import offline

BIND = 'https://passport-api.mihoyo.com/binding/api/getUserGameRolesByLtoken?game_biz=hk4e_cn'
RECORD = 'https://api-takumi-record.mihoyo.com/game_record/app/genshin/api/character/'
SALT = 'xV8v4Qu54lUKrEYFZkJhB8cuOh9Asafs'
LIMIT = 4 * 1024**2


class SyncError(ValueError):
    pass


def signature(body):
    now = int(time.time())
    nonce = ''.join(secrets.choice(string.ascii_letters+string.digits) for _ in range(6))
    raw = f'salt={SALT}&t={now}&r={nonce}&b={body}&q='
    return f'{now},{nonce},'+hashlib.md5(raw.encode()).hexdigest()


def read_list(url, cookie, device, payload=None):
    headers = {'Cookie':cookie, 'x-rpc-device_id':device, 'Accept':'application/json',
               'User-Agent':'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120.0.0.0 Safari/537.36 miHoYoBBS/2.71.1'}
    body = None
    if payload is None:
        headers.update(Origin='https://act.mihoyo.com', Referer='https://act.mihoyo.com/')
    else:
        text = json.dumps(payload, separators=(',', ':'))
        body = text.encode()
        parts = dict(item.strip().split('=', 1) for item in cookie.split(';') if '=' in item)
        headers.update({'Content-Type':'application/json', 'DS':signature(text), 'x-rpc-client_type':'5',
                        'x-rpc-app_version':'2.71.1', 'x-rpc-app_id':'ddxf5dufpuyo',
                        'x-rpc-tool_verison':'v5.0.1-ys', 'Referer':'https://webstatic.mihoyo.com/',
                        'x-rpc-device_fp':parts.get('DEVICEFP', '')})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), ai_planner._NoRedirect())
    try:
        with opener.open(urllib.request.Request(url, body, headers), timeout=12) as response:
            raw = response.read(LIMIT+1)
    except urllib.error.HTTPError as exc:
        exc.close()
        raise SyncError('米游社请求未通过，请检查登录状态。') from None
    if len(raw) > LIMIT:
        raise SyncError('米游社响应过大。')
    result = json.loads(raw.decode('utf8'), object_pairs_hook=offline.unique_keys)
    if result.get('retcode') == 1034:
        raise SyncError('触发米游社安全验证（1034），请在米游社 App 打开战绩页完成验证后再试。')
    if result.get('retcode') != 0:
        code = result.get('retcode')
        suffix = f'（错误码 {code}）' if type(code) is int else ''
        raise SyncError(f'米游社未授权或接口受限{suffix}，请重新扫码登录。')
    rows = result['data']['list']
    if type(rows) is not list:
        raise SyncError('米游社返回的角色列表不完整。')
    return rows


def avatar_id(row):
    base = row.get('base') or row
    return int(base.get('id') or base.get('avatar_id'))


def collect(cookie, ws, *, active=lambda: True, on_bound=None):
    def query_list(*args):
        if not active():
            raise SyncError('已取消同步。')
        return read_list(*args)

    device = str(uuid.uuid4()).upper()
    roles = [r for r in query_list(BIND, cookie, device) if r.get('region') in ('cn_gf01','cn_qd01')]
    if not roles:
        raise SyncError('没有找到已绑定的原神国服角色。')
    role = next((r for r in roles if r.get('is_chosen') is True), roles[0])
    uid = str(role['game_uid'])
    if not re.fullmatch('[0-9]{9,10}', uid):
        raise SyncError('未能确认游戏账号。')
    masked = uid[:3]+'***'+uid[-3:]
    if on_bound:
        on_bound(masked)
    query = dict(role_id=uid, server=role['region'], sort_type=1)
    by_id = {v['id']:name for name,v in ws.chars.items()}
    ids = list(dict.fromkeys(avatar_id(r) for r in query_list(RECORD+'list', cookie, device, query)))
    ids = [i for i in ids if i in by_id]
    if not ids:
        raise SyncError('未找到可同步角色，请检查米游社角色展示设置。')
    chars = {}
    for i in range(0, len(ids), 8):
        chunk = ids[i:i+8]
        rows = query_list(RECORD+'detail', cookie, device, dict(query, character_ids=chunk))
        if len(rows) != len(chunk) or {avatar_id(r) for r in rows} != set(chunk):
            raise SyncError('角色详情不完整，本地角色未更改。')
        for row in rows:
            name = by_id[avatar_id(row)]
            skills = {int(s['skill_type']):s for s in (row.get('skills') or []) if s.get('skill_type') in (1,2,3,'1','2','3')}
            if not all(t in skills for t in (1,2,3)):
                raise SyncError('角色天赋详情不完整，本地角色未更改。')
            talents = [skills[t].get('base_level', skills[t]['level']) for t in (1,2,3)]
            entry = dict(level=row['base']['level'], talents=talents)
            weapon = row.get('weapon') or {}
            key = weapon.get('name','').replace('「','').replace('」','')
            if key in ws.weapons and ws.weapons[key]['type'] == ws.chars[name]['weapon']:
                entry['weapon'] = dict(name=key, level=weapon['level'])
            chars[name] = entry
    ws.validate(dict(ws.data, accountChars=chars))
    return chars, masked


class Account:
    def __init__(self, folder):
        self.path = folder/'mhy_secret.json'

    def _read(self):
        data = offline.read_json(ai_planner._safe(self.path))
        return json.loads(ai_planner._dpapi(base64.b64decode(data['dpapi'], validate=True), True))

    def status(self):
        try:
            data = self._read()
            if data.get('cookie') and re.fullmatch(r'[0-9]{3}\*{3}[0-9]{3}', data['uid']):
                return dict(hasCookie=True, uid=data['uid'])
        except Exception:
            pass
        return dict(hasCookie=False, uid='')

    def clear(self):
        ai_planner._safe(self.path).unlink(missing_ok=True)
        return self.status()

    def refresh(self, ws):
        # Background requests never rewrite credentials, even if cleared in flight.
        return collect(self._read()['cookie'], ws)[0]

    def save(self, cookie, masked):
        blob = ai_planner._dpapi(json.dumps(dict(cookie=cookie, uid=masked)).encode())
        ai_planner._write(self.path, json.dumps({'dpapi':base64.b64encode(blob).decode()}).encode())

    def stage(self, cookie, masked):
        # Retain only the previous ciphertext until the role update commits.
        path = ai_planner._safe(self.path)
        previous = path.read_bytes() if path.exists() else None
        self.save(cookie, masked)

        def rollback():
            if previous is None:
                ai_planner._safe(path).unlink(missing_ok=True)
            else:
                ai_planner._write(path, previous)
        return rollback

    def sync(self, cookie, ws):
        try:
            if cookie == '':
                cookie = self._read()['cookie']
            if (type(cookie) is not str or not re.fullmatch(r'[\x20-\x7e]{3,8192}', cookie)
                    or '=' not in cookie):
                raise SyncError('请填写有效的米游社 Cookie。')
            chars, masked = collect(cookie, ws)
            self.save(cookie, masked)
            return chars
        except SyncError:
            raise
        except Exception:
            # Remote, parser and transport exceptions can contain sensitive values.
            raise SyncError('同步未完成，请检查网络、Cookie 和角色详情后再试。') from None
