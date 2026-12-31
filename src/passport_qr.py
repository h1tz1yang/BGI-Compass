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
import webbrowser
from typing import TYPE_CHECKING

from src import ai_planner
from src import mhy_sync
from src import mhy_verify
from src import offline
from src import qr_svg

if TYPE_CHECKING:
    from src.desktop_app import Desk

# https://uigf.org/zh/mihoyo-api-collection/hoyolab/login/qrcode_hoyolab.html
PASSPORT = 'https://passport-api.miyoushe.com/account/ma-cn-passport/web/'
APP_ID = 'bll8iq97cem8'
LIMIT = 128 * 1024
VERIFY_TTL = 300
MIN_PAGE_TTL = 120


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
        name, value = name.strip(), value.strip()
        if name in ('ltoken_v2', 'ltuid_v2', 'ltmid_v2'):
            if not value:
                continue
            if not re.fullmatch(r'[a-zA-Z0-9_+./%~=-]{1,4096}', value):
                raise ValueError('bad_cookie_chars')
            if name in fields and fields[name] != value:
                raise ValueError('conflicting_cookie')
            fields[name] = value
    if 'ltoken_v2' not in fields:
        raise ValueError('missing_ltoken_v2')
    aid = str(user.get('aid') or fields.get('ltuid_v2', ''))
    mid = str(user.get('mid') or fields.get('ltmid_v2', ''))
    if (not re.fullmatch('[0-9]{1,20}', aid) or not re.fullmatch('[a-zA-Z0-9_-]{1,128}', mid)
            or fields.get('ltuid_v2', aid) != aid or fields.get('ltmid_v2', mid) != mid):
        raise ValueError('bad_account_id')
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
    def __init__(self) -> None:
        self.lock = threading.RLock()
        self.current = self.timer = None

    def cancel(self, qr_id: str | None = None) -> dict:
        with self.lock:
            if self.current and (qr_id is None or self.current['id'] == qr_id):
                if self.timer:
                    self.timer.cancel()
                page = self.current.get('page')
                self.current = self.timer = None
                if page:
                    page.close()
        return dict(status='cancelled')

    def _expire(self, qr_id):
        with self.lock:
            if self.phase(qr_id) in ('waiting', 'scanned'):
                self.cancel(qr_id)

    def _expire_verification(self, qr_id, deadline):
        with self.lock:
            # A cancelled timer may already be waiting to acquire this lock.
            if self.current and self.current.get('deadline') == deadline:
                self.cancel(qr_id)

    def _ensure_verification_time(self, seconds):
        state = self.current
        now = time.monotonic()
        # Allow a full attempt near expiry, but repeated clicks must not keep a
        # confirmed login alive indefinitely.
        limit = state.setdefault('verify_limit', now + VERIFY_TTL + min(MIN_PAGE_TTL, VERIFY_TTL))
        deadline = min(now + min(seconds, VERIFY_TTL), limit)
        if state.get('deadline', 0) >= deadline:
            return
        if self.timer:
            self.timer.cancel()
        state['deadline'] = deadline
        self.timer = threading.Timer(deadline-time.monotonic(), self._expire_verification, (state['id'], deadline))
        self.timer.daemon = True
        self.timer.start()

    def _verification_status(self, message=None):
        state = self.current
        remaining = math.ceil(state['deadline'] - time.monotonic())
        if remaining <= 0:
            self.cancel(state['id'])
            return dict(status='expired')
        if state['phase'] == 'verifying':
            page = state.get('page')
            if page and page.available():
                return dict(status='verifying', expiresIn=remaining)
            if page:
                state.pop('page').close()
            state['phase'] = 'verification_required'
            message = '验证页已失效，请重新打开并手动完成验证。'
        return dict(status='verification_required', code='CAPTCHA_1034', step=state['step'],
                    expiresIn=remaining, message=message or '米游社需要安全验证（1034），请本人在浏览器中手动完成验证后继续同步。')

    def begin_verification(self, qr_id: str) -> dict:
        """Called only by the user's explicit verification action, never by a poll."""
        with self.lock:
            phase = self.phase(qr_id)
            if phase in ('opening', 'syncing'):
                return dict(status=phase)
            if phase not in ('verification_required', 'verifying'):
                return dict(status='expired')
            state = self.current
            old_page = state.get('page')
            if old_page:
                # Atomically retire the old callback, or let the next poll take
                # an already accepted result. Never open a second challenge for it.
                if not old_page.close(unless_submitted=True):
                    return self._verification_status()
                state.pop('page')
            if self.phase(qr_id) == 'expired':
                return dict(status='expired')
            self._ensure_verification_time(MIN_PAGE_TTL)
            state['phase'] = 'opening'
        try:
            gt, challenge = mhy_verify.create_challenge(state['cookie'], state['device'])
            with self.lock:
                if self.current is not state or time.monotonic() >= state['deadline']:
                    self.cancel(qr_id)
                    return dict(status='expired')
                state['page'] = page = mhy_verify.VerifyPage(gt, challenge, deadline=state['deadline'])
            if not webbrowser.open_new_tab(page.url):
                raise OSError
            with self.lock:
                if self.current is not state or time.monotonic() >= state['deadline']:
                    self.cancel(qr_id)
                    return dict(status='expired')
                self._ensure_verification_time(MIN_PAGE_TTL)
                page.extend(state['deadline'])
                state['phase'] = 'verifying'
                return self._verification_status()
        except Exception as exc:
            with self.lock:
                if self.current is not state:
                    return dict(status='expired')
                page = state.pop('page', None)
                if page:
                    page.close()
                state['phase'] = 'verification_required'
                if isinstance(exc, mhy_verify.VerificationError):
                    return self._verification_status('未能获取安全验证，请检查网络后重新打开验证页并手动完成。')
                return self._verification_status('无法打开验证页面，请检查网络及默认浏览器后重试。')

    def phase(self, qr_id: str) -> str:
        with self.lock:
            if self.current and self.current['id'] == qr_id:
                if time.monotonic() >= self.current.get('deadline', math.inf):
                    self.cancel(qr_id)
                    return 'expired'
                return self.current['phase']
            return 'expired'

    def start(self) -> dict:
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

    def poll(self, qr_id: str, desk: 'Desk') -> dict:
        # The desktop operation lock serializes polls and workspace writes.
        # Cancellation and the status probe can still run during remote I/O.
        with self.lock:
            phase = self.phase(qr_id)
            if phase in ('opening', 'syncing'):
                return dict(status=phase)
            if phase == 'expired':
                return dict(status='expired')
            if phase == 'verification_required':
                return self._verification_status()
            if phase == 'verifying':
                page = self.current.get('page')
                values = page.take() if page else None
                if not values:
                    return self._verification_status()
                self.current.pop('page').close()
                self.current['phase'] = 'syncing'
                state = self.current
            else:
                ticket, device = self.current['ticket'], self.current['device']
        if phase == 'verifying':
            return self._sync(state, desk, values)
        stage = 'status'
        try:
            reply, cookies = _post('queryQRLoginStatus', device, dict(ticket=ticket))
            with self.lock:
                code = reply.get('retcode')
                if (self.phase(qr_id) == 'expired' or time.monotonic() >= self.current['deadline']
                        or code == -3501):
                    self.cancel(qr_id)
                    return dict(status='expired')
                if code == -3505:
                    self.cancel(qr_id)
                    return dict(status='error', message='已在手机上取消登录。')
                if code != 0:
                    self.cancel(qr_id)
                    suffix = f'（错误码 {code}）' if type(code) is int else ''
                    return dict(status='error', message=f'米游社扫码状态异常{suffix}，请刷新二维码重试。')
                data = reply['data']
                if data.get('app_id', APP_ID) != APP_ID:
                    self.cancel(qr_id)
                    return dict(status='error', message='米游社返回的应用标识不匹配，请刷新二维码重试。')
                if data['status'] in ('Created', 'Scanned'):
                    self.current['phase'] = 'waiting' if data['status']=='Created' else 'scanned'
                    return dict(status=self.current['phase'])
                if data.get('need_realperson'):
                    self.cancel(qr_id)
                    return dict(status='error', message='账号需要实人核验，请先在米游社 App 完成后再试。')
                if data['status'] != 'Confirmed':
                    raise ValueError('unexpected_status')
                stage = 'credential'
                cookie = _credentials(cookies, data.get('user_info') or {})
                self.timer.cancel()
                self.current = state = dict(id=qr_id, phase='syncing', device=device, cookie=cookie,
                                            progress=mhy_sync.RecordProgress())
        except Exception:
            # Parser, transport and upstream errors may themselves contain secrets.
            self.cancel(qr_id)
            if stage == 'credential':
                return dict(status='error', message='扫码已确认，但未收到完整的登录凭据，请刷新二维码重试或展开下方手动导入。')
            return dict(status='error', message=f'登录或同步未完成（{stage}），请检查网络和角色展示设置后重试。')
        return self._sync(state, desk)

    def _sync(self, state: dict, desk: 'Desk', values: tuple | None = None) -> dict:
        qr_id, cookie, device = state['id'], state['cookie'], state['device']

        def active():
            with self.lock:
                return self.current is state and self.phase(qr_id) == 'syncing'

        try:
            header = None
            if values:
                if not active():
                    self.cancel(qr_id)
                    return dict(status='expired')
                header = mhy_verify.submit_verification(cookie, device, *values)
                if not active():
                    return dict(status='expired')
            chars, masked = mhy_sync.collect(cookie, desk.workspace, device=device, active=active,
                                             progress=state['progress'], challenge_header=header)
            with self.lock:
                if not active():
                    self.cancel(qr_id)
                    return dict(status='expired')
                result = desk.commit_login(chars, cookie, masked)
                self.cancel(qr_id)
                return dict(result, status='confirmed', uid=masked)
        except (mhy_sync.SyncError, mhy_verify.VerificationError) as exc:
            with self.lock:
                if not active():
                    self.cancel(qr_id)
                    return dict(status='expired')
                if isinstance(exc, mhy_verify.VerificationError):
                    state['phase'] = 'verification_required'
                    return self._verification_status(mhy_verify.FAILURE)
                if exc.code != 'CAPTCHA_1034' or not exc.step:
                    self.cancel(qr_id)
                    if values and exc.code not in ('ACCOUNT_SAVE_FAILED', 'ACCOUNT_RECOVERY_REQUIRED'):
                        # A post-verification failure may originate in transport
                        # code with access to all three callback fields.
                        return dict(status='error', code='SYNC_FAILED',
                                    message='手动验证后同步未完成，请检查网络和角色展示设置后重新扫码。')
                    return dict(status='error', code=exc.code or 'SYNC_FAILED', message=str(exc))
                state.update(phase='verification_required', step=exc.step)
                if 'deadline' not in state:
                    self._ensure_verification_time(VERIFY_TTL)
                return self._verification_status('米游社再次要求安全验证（1034），请重新打开验证页并手动完成。'
                                                 if values else None)
        except Exception:
            with self.lock:
                if not active():
                    return dict(status='expired')
                self.cancel(qr_id)
            return dict(status='error', message='登录成功，但同步或保存角色数据失败，请重试。')
