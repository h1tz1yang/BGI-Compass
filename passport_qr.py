"""One in-memory MiYouShe web passport login, scoped to one desktop session."""
import json
import math
import re
import secrets
import threading
import time
import urllib.parse
import urllib.request
import uuid

import ai_planner
import mhy_sync
import offline
import qr_svg

# https://uigf.org/zh/mihoyo-api-collection/hoyolab/login/qrcode_hoyolab.html
PASSPORT = 'https://passport-api.miyoushe.com/account/ma-cn-passport/web/'
APP_ID = 'bll8iq97cem8'
LIMIT = 128 * 1024


def _post(method, device, body):
    headers = {'x-rpc-app_id': APP_ID, 'x-rpc-device_id': device,
               'Content-Type': 'application/json', 'Accept': 'application/json',
               'Origin': 'https://www.miyoushe.com', 'Referer': 'https://www.miyoushe.com/',
               'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120.0.0.0 Safari/537.36'}
    request = urllib.request.Request(PASSPORT+method, json.dumps(body).encode(), headers)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), ai_planner._NoRedirect())
    try:
        with opener.open(request, timeout=10) as response:
            raw = response.read(LIMIT+1)
            cookies = response.headers.get_all('Set-Cookie', [])
    except urllib.error.HTTPError as exc:
        exc.close()
        raise ValueError from None
    if len(raw) > LIMIT:
        raise ValueError
    return json.loads(raw.decode('utf8'), object_pairs_hook=offline.unique_keys), cookies


def _credentials(headers, user):
    # The web endpoint exchanges the confirmed ticket directly for V2 cookies.
    # Discard unrelated cookies (including any additional login tokens).
    fields = {}
    for header in headers:
        name, _, value = header.partition(';')[0].partition('=')
        if name in ('ltoken_v2', 'ltuid_v2', 'ltmid_v2'):
            if not re.fullmatch(r'[a-zA-Z0-9_+./%~=-]{1,4096}', value) or name in fields:
                raise ValueError
            fields[name] = value
    aid = str(user.get('aid') or fields.get('ltuid_v2', ''))
    mid = user.get('mid') or fields.get('ltmid_v2', '')
    if (not re.fullmatch('[0-9]{1,20}', aid) or not re.fullmatch('[a-zA-Z0-9_-]{1,128}', mid)
            or fields.get('ltuid_v2', aid) != aid or fields.get('ltmid_v2', mid) != mid):
        raise ValueError
    return f"ltuid_v2={aid}; ltmid_v2={mid}; ltoken_v2={fields['ltoken_v2']}"


def _validate(data):
    url, ticket = data['url'], data['ticket']
    parts = urllib.parse.urlsplit(url)
    query = urllib.parse.parse_qs(parts.query, keep_blank_values=True)
    if (parts.scheme != 'https' or parts.netloc not in ('user.mihoyo.com', 'user.miyoushe.com')
            or parts.path != '/login-platform/mobile.html' or parts.fragment != '/login/qr'
            or not re.fullmatch('[a-zA-Z0-9_-]{8,128}', ticket) or query.get('tk') != [ticket]
            or not re.fullmatch(r'[\x21-\x7e]+', url)
            or set(query) - {'tk', 'expire', 'token_types'}):
        raise ValueError
    return url, ticket, min(300, int(query['expire'][0])-time.time())


class Login:
    def __init__(self):
        self.lock = threading.RLock()
        self.current = self.timer = None

    def cancel(self, qr_id=None):
        with self.lock:
            if self.current and (qr_id is None or self.current['id'] == qr_id):
                if self.timer:
                    self.timer.cancel()
                rollback = self.current.get('rollback')
                self.current = self.timer = None
                if rollback:
                    rollback()
        return dict(status='cancelled')

    def _expire(self, qr_id):
        with self.lock:
            if self.phase(qr_id) in ('waiting', 'scanned'):
                self.cancel(qr_id)

    def phase(self, qr_id):
        with self.lock:
            if self.current and self.current['id'] == qr_id:
                return self.current['phase']
            return 'expired'

    def start(self):
        qr_id, device = secrets.token_urlsafe(), str(uuid.uuid4()).upper()
        with self.lock:
            self.cancel()
            self.current = dict(id=qr_id, device=device, phase='waiting')
        try:
            reply, _ = _post('createQRLogin', device, {})
            if reply['retcode'] != 0:
                raise ValueError
            url, ticket, ttl = _validate(reply['data'])
            deadline = time.monotonic()+ttl
            image = qr_svg.data_uri(url)
            with self.lock:
                left = deadline-time.monotonic()
                if self.phase(qr_id) == 'expired' or left <= 0:
                    self.cancel(qr_id)
                    return dict(status='expired')
                self.current.update(ticket=ticket, deadline=deadline)
                self.timer = threading.Timer(left, self._expire, (qr_id,))
                self.timer.daemon = True
                self.timer.start()
                return dict(status='waiting', qrId=qr_id, image=image, expiresIn=math.ceil(left))
        except Exception:
            self.cancel(qr_id)
            return dict(status='error', message='无法获取二维码，请检查网络后重试。')

    def poll(self, qr_id, desk):
        # The desktop operation lock serializes polls and workspace writes.
        # Cancellation and the status probe can still run during remote I/O.
        with self.lock:
            if self.phase(qr_id) == 'expired' or time.monotonic() >= self.current['deadline']:
                self.cancel(qr_id)
                return dict(status='expired')
            ticket, device = self.current['ticket'], self.current['device']
        try:
            reply, cookies = _post('queryQRLoginStatus', device, dict(ticket=ticket))
            with self.lock:
                if (self.phase(qr_id) == 'expired' or time.monotonic() >= self.current['deadline']
                        or reply['retcode'] == -3501):
                    self.cancel(qr_id)
                    return dict(status='expired')
                if reply['retcode'] == -3505:
                    self.cancel(qr_id)
                    return dict(status='error', message='已在手机上取消登录。')
                if reply['retcode'] != 0:
                    raise ValueError
                data = reply['data']
                if data.get('app_id', APP_ID) != APP_ID:
                    raise ValueError
                if data['status'] in ('Created', 'Scanned'):
                    self.current['phase'] = 'waiting' if data['status']=='Created' else 'scanned'
                    return dict(status=self.current['phase'])
                if data['status'] != 'Confirmed' or data.get('need_realperson'):
                    raise ValueError
                cookie = _credentials(cookies, data.get('user_info') or {})
                self.timer.cancel()
                self.current = dict(id=qr_id, phase='syncing')
            def active():
                return self.phase(qr_id) == 'syncing'

            def on_bound(masked):
                with self.lock:
                    if not active():
                        raise ValueError
                    self.current['rollback'] = desk.account.stage(cookie, masked)

            chars, masked = mhy_sync.collect(cookie, desk.workspace, active=active, on_bound=on_bound)
            with self.lock:
                if self.phase(qr_id) != 'syncing':
                    return dict(status='expired')
                result = desk.apply_sync(chars, {})
                self.current.pop('rollback')
                desk.next_refresh = time.monotonic()+600
                self.cancel(qr_id)
                return dict(result, status='confirmed', uid=masked)
        except Exception:
            # Parser, transport and upstream errors may themselves contain secrets.
            self.cancel(qr_id)
            return dict(status='error', message='登录或同步未完成，请检查网络和角色展示设置后重试。')
