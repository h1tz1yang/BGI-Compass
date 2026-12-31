"""One visible, user-operated GeeTest v3 challenge. No credentials enter the page."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import re
import secrets
import threading
import time

from src import mhy_sync
from src import offline

CARD = 'https://api-takumi-record.mihoyo.com/game_record/app/card/wapi/'
FIELDS = ('geetest_challenge', 'geetest_validate', 'geetest_seccode')
FAILURE = '米游社安全验证未通过，请重新打开验证页面后手动完成。'


class VerificationError(ValueError):
    pass


def _field(value, *, seccode=False):
    pattern = r'[A-Za-z0-9._~+/=|-]{1,1024}' if seccode else r'[A-Za-z0-9._~+/-]{1,512}={0,2}'
    if type(value) is not str or not re.fullmatch(pattern, value):
        raise VerificationError(FAILURE)
    return value


def _request(method, cookie, device, payload=None):
    if (type(cookie) is not str or not re.fullmatch(r'[\x20-\x7e]{1,8192}', cookie)
            or type(device) is not str or not re.fullmatch(r'[\x21-\x7e]{1,256}', device)):
        raise VerificationError(FAILURE)
    try:
        data = mhy_sync.request_data(CARD+method, cookie, device, payload, verification=True,
                                     label='米游社安全验证')
    except (ValueError, OSError, RuntimeError):
        raise VerificationError(FAILURE) from None
    if type(data) is not dict:
        raise VerificationError(FAILURE)
    return data


def create_challenge(cookie, device):
    """Return (gt, challenge) for a private, short-lived page."""
    data = _request('createVerification?is_high=true', cookie, device)
    return _field(data.get('gt')), _field(data.get('challenge'))


def submit_verification(cookie, device, challenge, validate, seccode):
    """Forward only the three values returned by the widget, never derive them."""
    payload = dict(geetest_challenge=_field(challenge), geetest_validate=_field(validate),
                   geetest_seccode=_field(seccode, seccode=True))
    data = _request('verifyVerification', cookie, device, payload)
    return _field(data.get('challenge'))


def render_verify_page(gt, challenge, callback_url, csrf_token, *, nonce=None):
    """Serve on the same IPv4 loopback origin as the callback, with no caching."""
    match = (re.fullmatch(r'http://127\.0\.0\.1:([1-9][0-9]{0,4})/[a-zA-Z0-9_/-]+', callback_url)
             if type(callback_url) is str else None)
    if not match or int(match[1]) > 65535:
        raise VerificationError('验证回调地址无效。')
    config = json.dumps(dict(gt=_field(gt), challenge=_field(challenge), callback=callback_url,
                             csrf=_field(csrf_token)), separators=(',', ':'))
    nonce = _field(nonce or secrets.token_urlsafe(24))
    return """<!doctype html>
<html lang="zh-CN"><meta charset="utf-8"><meta name="referrer" content="no-referrer">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>米游社安全验证</title>
<main><h1>米游社安全验证</h1>
<p>请本人按下方提示手动完成验证。无需填写密码或登录凭据。</p>
<div id="captcha"></div><p id="status" role="status">正在加载极验…</p></main>
<script src="https://static.geetest.com/static/js/gt.0.5.0.js"></script>
<script nonce='""" + nonce + """'>
(() => {
  const config = """ + config + """;
  const status = document.getElementById('status');
  const failed = reason => {status.textContent = reason+'。请返回应用重新打开验证页。'};
  if (!window.initGeetest) return failed('极验组件加载失败');
  initGeetest({gt:config.gt, challenge:config.challenge, offline:false, new_captcha:true,
               product:'embed', https:true, lang:'zh-cn'}, widget => {
    let submitting = false;
    widget.onReady(() => {if (!submitting) status.textContent = '等待您手动验证。'});
    widget.onError(() => {if (!submitting) failed('极验组件出错')});
    widget.onSuccess(async () => {
      if (submitting) return;
      let result;
      try { result = widget.getValidate(); }
      catch { return failed('无法读取极验结果'); }
      const {geetest_challenge, geetest_validate, geetest_seccode} = result || {};
      if (![geetest_challenge, geetest_validate, geetest_seccode].every(v => typeof v==='string' && v))
        return failed('缺少极验结果');
      submitting = true;
      status.textContent = '正在提交验证结果…';
      try {
        const response = await fetch(config.callback, {
          method:'POST', mode:'same-origin', credentials:'omit', redirect:'error',
          headers:{'Content-Type':'application/json', 'X-Verify-CSRF':config.csrf},
          body:JSON.stringify({geetest_challenge, geetest_validate, geetest_seccode})
        });
        if (response.status !== 204) {
          const reason = response.status === 400 ? '验证结果格式不正确' :
                         response.status === 403 ? '该页已提交、已失效或回调被拒绝' : '回调失败';
          return failed(reason+'（HTTP '+response.status+'）');
        }
        status.textContent = '已提交验证结果，请返回应用查看同步进度。';
      } catch {failed('回调连接已断开')}
    });
    widget.appendTo('#captcha');
  });
})();
</script></html>"""


class _Handler(BaseHTTPRequestHandler):
    timeout = 5

    def log_message(self, *args):
        pass

    def send_error(self, code, message=None, explain=None):
        # The default HTML error page echoes parts of malformed request lines.
        self.close_connection = True
        self._reply(code)

    def _reply(self, status, raw=b''):
        self.send_response(status)
        self.send_header('Content-Type', 'text/html; charset=utf-8')
        self.send_header('Content-Length', str(len(raw)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Referrer-Policy', 'no-referrer')
        self.send_header('X-Frame-Options', 'DENY')
        self.send_header('X-Content-Type-Options', 'nosniff')
        hosts = 'https://*.geetest.com https://*.geevisit.com https://*.gsensebot.com'
        self.send_header('Content-Security-Policy',
                         "default-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'; "
                         f"script-src 'nonce-{self.server.nonce}' {hosts}; style-src 'unsafe-inline' {hosts}; "
                         f"img-src data: blob: {hosts}; connect-src 'self' {hosts}")
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        server = self.server
        with server.lock:
            server._expire_locked()
            page = server.page
        if self.path != server.path or self.headers.get_all('Host') != [server.host] or not page:
            return self._reply(404)
        self._reply(200, page)

    def do_POST(self):
        server = self.server
        if (self.path != '/complete' or self.headers.get_all('Host') != [server.host]
                or self.headers.get_all('Origin') != [server.origin]
                or len(self.headers.get_all('Content-Type', [])) != 1
                or self.headers.get_content_type() != 'application/json' or 'Transfer-Encoding' in self.headers):
            return self._reply(403)
        tokens = self.headers.get_all('X-Verify-CSRF', [])
        with server.lock:
            server._expire_locked()
            token = server.token
        if (len(tokens) != 1 or not tokens[0].isascii() or not token
                or not secrets.compare_digest(token, tokens[0])):
            return self._reply(403)
        try:
            length, = self.headers.get_all('Content-Length', [])
            if not re.fullmatch(r'[0-9]{1,4}', length) or not 0 < int(length) <= 4096:
                raise ValueError
            raw = self.rfile.read(int(length))
            if len(raw) != int(length):
                raise ValueError
            data = json.loads(raw.decode('utf8'), object_pairs_hook=offline.unique_keys)
            if type(data) is not dict or data.keys() != set(FIELDS):
                raise ValueError
            values = tuple(_field(data[k], seccode=k == 'geetest_seccode') for k in FIELDS)
        except (ValueError, RecursionError, OSError):
            return self._reply(400)
        with server.lock:
            server._expire_locked()
            accepted = server.token is token  # A concurrent POST or cancellation may have consumed it.
            if accepted:
                server.page = server.token = None
                server.result = values
        self._reply(204 if accepted else 403)


class VerifyPage(ThreadingHTTPServer):
    """One instance per challenge. Its owner cancels it on login expiry or replacement."""
    allow_reuse_address = False

    def __init__(self, gt, challenge, *, deadline=None):
        super().__init__(('127.0.0.1', 0), _Handler)
        try:
            self.lock = threading.Lock()
            self.deadline = time.monotonic() + 300 if deadline is None else deadline
            self.closed = False
            self.result = None
            self.path = '/' + secrets.token_urlsafe(32)
            self.token = secrets.token_urlsafe(32)
            self.nonce = secrets.token_urlsafe(24)
            self.host = f'127.0.0.1:{self.server_port}'
            self.origin = 'http://' + self.host
            self.url = self.origin + self.path
            self.page = render_verify_page(gt, challenge, self.origin+'/complete', self.token, nonce=self.nonce).encode()
            threading.Thread(target=self.serve_forever, args=(.05,), daemon=True).start()
        except Exception:
            self.server_close()
            raise

    def handle_error(self, request, client_address):
        # Never log callback data, including malformed requests.
        pass

    def _expire_locked(self):
        # The timer can be late, including while a callback body is in flight.
        if time.monotonic() >= self.deadline:
            self.result = self.token = self.page = None

    def available(self):
        with self.lock:
            self._expire_locked()
            return self.token is not None or self.result is not None

    def extend(self, deadline):
        with self.lock:
            self._expire_locked()
            if self.token is not None:
                self.deadline = deadline

    def take(self):
        with self.lock:
            self._expire_locked()
            result, self.result = self.result, None
            return result

    def close(self, *, unless_submitted=False):
        with self.lock:
            if self.closed:
                return True
            self._expire_locked()
            if unless_submitted and self.result is not None:
                return False
            self.closed = True
            self.result = self.token = self.page = None
        try:
            self.shutdown()
        finally:
            self.server_close()
        return True
