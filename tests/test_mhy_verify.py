"""Loopback-only verification tests. Optional --browser uses a local widget fixture."""
import contextlib
import http.client
import io
import json
import re
import socket
import subprocess
import sys
import threading
import time
import unittest
import urllib.error
import urllib.request
from unittest.mock import patch

from src.resources import TESTS_DIR
from src import mhy_sync
from src import mhy_verify
from src import offline
from src import passport_qr
from tests import test_accounts as accounts


CREATE = '/createVerification?is_high=true'
SUBMIT = '/verifyVerification'
GT, INITIAL, PASS = 'fixture-gt', 'private-initial', 'private-approved'
# A fixed mock widget event. In particular the seccode must be passed through verbatim.
EVENT = dict(geetest_challenge='private-widget', geetest_validate='private-value',
             geetest_seccode='private-code|fixture')
SECRETS = (accounts.QR_COOKIE, accounts.L_TOKEN, accounts.UID, GT, INITIAL, PASS, *EVENT.values())


class Local(accounts.Local):
    def verification(self, data):
        server = self.server
        server.calls.append(self.path)
        server.requests.append((self.path, self.headers, data))
        if server.redirect:
            self.send_response(302)
            self.send_header('Location', '/leak')
            self.end_headers()
            return
        if self.path == SUBMIT:
            server.submitted.set()
            server.resume.wait(4)
        default = dict(gt=GT, challenge=INITIAL) if self.path == CREATE else dict(challenge=PASS)
        raw = json.dumps(dict(retcode=server.retcodes.get(self.path, 0), message=''.join(SECRETS),
                              data=server.data.get(self.path, default))).encode()
        self.send_response(200)
        self.send_header('Content-Length', str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        if self.path == CREATE:
            return self.verification(None)
        return super().do_GET()

    def do_POST(self):
        if self.path not in (SUBMIT, '/list', '/detail'):
            return super().do_POST()
        data = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        if self.path == SUBMIT:
            return self.verification(data)
        server = self.server
        server.calls.append(self.path)
        server.requests.append((self.path, self.headers, data))
        if self.path == '/list':
            rows = [dict(id=i) for i in server.ids]
        else:
            rows = [dict(base=dict(id=i, level=79), skills=[dict(skill_type=t, level=5) for t in (1,2,3)])
                    for i in data['character_ids']]
        blocked = (self.path == server.block and
                   (self.path == '/list' or data['character_ids'] == server.ids[-1:]))
        if blocked and (self.headers.get('x-rpc-challenge') != PASS or server.block_again):
            server.retcodes[self.path] = 1034
        else:
            server.retcodes.pop(self.path, None)
        self.reply(rows)


class Verification(accounts.AccountFixture):
    handler = Local

    def setUp(self):
        super().setUp()
        self.mock.requests, self.mock.data = [], {}
        self.mock.redirect = self.mock.block_again = False
        self.mock.block = None
        self.mock.ids = [10000052]
        self.mock.submitted = threading.Event()
        self.browser = self.enterContext(patch.object(passport_qr.webbrowser, 'open_new_tab', return_value=True))
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        self.login = self.desk.qr

    def safe(self, obj):
        for secret in SECRETS:
            self.assertNotIn(secret, str(obj))

    def start(self, blocked='/list'):
        self.mock.block = blocked
        self.mock.steps = ['Confirmed']
        self.body = dict(qrId=self.api('mhy_qr_start')['qrId'])
        reply = self.api('mhy_qr_poll', self.body)
        self.assertEqual(reply['status'], 'verification_required')
        self.assertEqual(reply['step'], blocked[1:])
        self.safe(reply)
        self.browser.assert_not_called()
        self.assertNotIn(CREATE, self.mock.calls)
        self.assertNotIn('ticket', self.login.current)
        return self.body['qrId']

    def open_page(self):
        result = self.api('mhy_qr_verify', self.body)
        self.safe(result)
        self.assertEqual(result['status'], 'verifying')
        url = self.browser.call_args.args[0]
        self.safe(url)
        self.assertRegex(url, r'^http://127\.0\.0\.1:[0-9]+/[a-zA-Z0-9_-]+$')
        self.origin = url.rsplit('/', 1)[0]
        with self.opener.open(url, timeout=2) as response:
            self.assertEqual(response.headers['Cache-Control'], 'no-store')
            self.assertEqual(response.headers['Referrer-Policy'], 'no-referrer')
            policy = response.headers['Content-Security-Policy']
            self.assertIn("frame-ancestors 'none'", policy)
            page = response.read().decode()
        nonce = re.search(r"<script nonce='([A-Za-z0-9_-]+)'>", page)[1]
        self.assertIn("script-src 'nonce-"+nonce+"'", policy)
        self.token = re.search(r'"csrf":"([A-Za-z0-9_-]+)"', page)[1]
        self.assertNotIn(self.token, url)
        self.assertIn(INITIAL, page)
        self.assertIn(GT, page)
        for secret in (accounts.L_TOKEN, accounts.QR_COOKIE, accounts.UID, self.mock.ticket, PASS):
            self.assertNotIn(secret, page)
        self.assertEqual(re.findall(r'<script src="([^"]+)"', page),
                         ['https://static.geetest.com/static/js/gt.0.5.0.js'])
        self.assertIn('widget.getValidate()', page)
        self.assertIn('widget.onSuccess(', page)
        return url

    def callback(self, *, raw=None, **headers):
        default = {'Content-Type':'application/json', 'Origin':self.origin, 'X-Verify-CSRF':self.token}
        request = urllib.request.Request(self.origin+'/complete', raw if raw is not None else json.dumps(EVENT).encode(),
                                         {**default, **headers})
        try:
            with self.opener.open(request, timeout=2) as response:
                self.assertEqual(response.read(), b'')
                return response.status
        except urllib.error.HTTPError as exc:
            with exc:
                self.safe(exc.read())
                return exc.code

    def test_card_protocol_and_no_redirect(self):
        cookie = accounts.QR_COOKIE+'; DEVICEFP=fixture-fp'
        self.assertEqual(mhy_verify.create_challenge(cookie, 'device'), (GT, INITIAL))
        self.assertEqual(mhy_verify.submit_verification(cookie, 'device', *EVENT.values()), PASS)
        self.assertEqual(self.mock.calls, [CREATE, SUBMIT])
        for path, headers, body in self.mock.requests:
            self.assertEqual(body, None if path == CREATE else EVENT)
            self.assertEqual(headers['Cookie'], cookie)
            self.assertEqual(headers['x-rpc-device_id'], 'device')
            self.assertEqual(headers['x-rpc-device_fp'], 'fixture-fp')
            self.assertEqual(headers['x-rpc-challenge_game'], '2')
            self.assertEqual(headers['x-rpc-challenge_path'], self.url+'list')
            self.assertNotIn('x-rpc-challenge', headers)
            self.assertIn('DS', headers)
        self.mock.redirect = True
        with self.assertRaises(mhy_verify.VerificationError) as caught:
            mhy_verify.create_challenge(cookie, 'device')
        self.safe(caught.exception)
        self.assertNotIn('/leak', self.mock.calls)

    def test_reject_bad_responses_and_sensitive_errors(self):
        for path, method, args in ((CREATE, mhy_verify.create_challenge, ()),
                                   (SUBMIT, mhy_verify.submit_verification, tuple(EVENT.values()))):
            for code, data in [(1034, dict(gt=GT, challenge=PASS)), (False, dict(gt=GT, challenge=PASS)),
                               (0, None), (0, {}), (0, dict(gt=GT, challenge=INITIAL+'\r\nbad: injected'))]:
                with self.subTest(path=path, code=code):
                    self.mock.retcodes[path], self.mock.data[path] = code, data
                    with self.assertRaises(mhy_verify.VerificationError) as caught:
                        method(accounts.QR_COOKIE, 'device', *args)
                    self.safe(repr(caught.exception))
        self.mock.block = '/list'
        with self.assertRaises(mhy_sync.SyncError) as caught:
            mhy_sync.collect(accounts.QR_COOKIE, self.desk.workspace)
        self.assertEqual((caught.exception.code, caught.exception.step), ('CAPTCHA_1034','list'))
        self.safe(vars(caught.exception))
        self.safe(str(caught.exception))

    def test_page_rejects_unsafe_inputs(self):
        for url in ('https://example.invalid/collect', 'http://127.0.0.1:80@evil.invalid/complete',
                    'http://127.0.0.1:65536/complete', 'http://127.0.0.1:81/complete?x=secret',
                    'http://127.0.0.1:80/\nmalformed'):
            with self.assertRaises(mhy_verify.VerificationError):
                mhy_verify.render_verify_page(GT, INITIAL, url, 'token')
        with self.assertRaises(mhy_verify.VerificationError):
            mhy_verify.render_verify_page(GT, '</script>', self.url+'complete', 'token')

    def test_verify_requires_current_id_and_explicit_action(self):
        self.start()
        for body in ({}, {'qrId': 1}, {'qrId': ''}, {'qrId': 'x'*129}, dict(self.body, phaseOnly=True)):
            self.api('mhy_qr_verify', body, 400)
        self.api('mhy_qr_verify', self.body, 403, Origin='null')
        self.assertEqual(self.api('mhy_qr_verify', {'qrId':'stale'})['status'], 'expired')
        self.assertEqual(self.api('mhy_qr_poll', dict(self.body, phaseOnly=True))['status'], 'verification_required')
        self.browser.assert_not_called()
        self.assertNotIn(CREATE, self.mock.calls)

    def test_concurrent_callbacks_and_reopen_cannot_discard_accepted_result(self):
        qr_id = self.start()
        self.open_page()
        page = self.login.current['page']
        ready = threading.Barrier(3)
        replies = []
        def post():
            ready.wait(timeout=3)
            replies.append(self.callback())
        workers = [threading.Thread(target=post) for _ in range(2)]
        for worker in workers:
            worker.start()
        ready.wait(timeout=3)
        for worker in workers:
            worker.join(3)
        self.assertCountEqual(replies, [204,403])
        result = self.login.begin_verification(qr_id)
        self.assertEqual(result['status'],'verifying')
        self.safe(result)
        self.assertIs(self.login.current['page'],page)
        self.assertEqual(self.mock.calls.count(CREATE),1)
        self.assertNotIn(SUBMIT,self.mock.calls)
        self.assertEqual(self.api('mhy_qr_poll', self.body)['status'],'confirmed')
        self.assertEqual(self.mock.calls.count(SUBMIT),1)
        self.assertIsNone(page.take())
        self.assertEqual(page.fileno(),-1)

    def test_expired_page_rejects_get_callback_and_requires_explicit_reopen(self):
        self.start()
        url = self.open_page()
        page = self.login.current['page']
        page.deadline = 0  # The session is live, the page timer has not run.
        self.assertEqual(self.callback(),403)
        with self.assertRaises(urllib.error.HTTPError) as caught:
            self.opener.open(url,timeout=2)
        caught.exception.close()
        self.assertEqual(caught.exception.code,404)
        self.assertIsNone(page.token)
        self.assertIsNone(page.page)
        result = self.api('mhy_qr_poll',self.body)
        self.safe(result)
        self.assertEqual(result['status'],'verification_required')
        self.assertIn('失效',result['message'])
        page.close()
        self.assertEqual(page.fileno(),-1)
        self.assertEqual(self.mock.calls.count(CREATE),1)
        self.open_page()
        self.assertEqual(self.callback(),204)
        self.login.current['page'].deadline = 0
        self.assertEqual(self.api('mhy_qr_poll', self.body)['status'],'verification_required')
        self.assertNotIn(SUBMIT,self.mock.calls)
        self.assertFalse(self.desk.account.path.exists())

    def test_late_callback_body_cannot_revive_expired_page(self):
        self.start()
        self.open_page()
        page = self.login.current['page']
        original = mhy_verify._field
        def expire(value, **kwargs):
            if kwargs.get('seccode'):
                page.deadline = 0
            return original(value, **kwargs)
        with patch.object(mhy_verify,'_field',side_effect=expire):
            self.assertEqual(self.callback(),403)
        self.assertIsNone(page.take())
        self.assertIsNone(page.token)
        self.assertNotIn(SUBMIT,self.mock.calls)

    def test_double_open_expiry_probe_and_cancel_during_creation(self):
        qr_id = self.start()
        def duplicate(*args):
            self.assertEqual(self.login.begin_verification(qr_id),dict(status='opening'))
            self.login.current['deadline'] = 0
            self.assertEqual(self.login.phase(qr_id),'expired')
            return GT, INITIAL
        with patch.object(mhy_verify,'create_challenge',side_effect=duplicate) as create:
            self.assertEqual(self.login.begin_verification(qr_id),dict(status='expired'))
            create.assert_called_once()
        self.assertIsNone(self.login.current)
        qr_id = self.start()
        def cancel(*args):
            self.login.cancel(qr_id)
            return GT, INITIAL
        with patch.object(mhy_verify,'create_challenge',side_effect=cancel):
            self.assertEqual(self.login.begin_verification(qr_id),dict(status='expired'))
        self.browser.assert_not_called()
        self.assertIsNone(self.login.current)
        self.assertNotIn(SUBMIT,self.mock.calls)

    def test_reopen_has_absolute_limit_and_submit_errors_are_private(self):
        qr_id = self.start()
        state = self.login.current
        state['deadline'] = time.monotonic()+2
        state['verify_limit'] = time.monotonic()+60
        self.open_page()
        self.assertEqual(state['deadline'],state['verify_limit'])
        self.assertEqual(state['page'].deadline,state['deadline'])
        self.assertEqual(self.callback(),204)
        def fail(*args):
            self.assertEqual(self.login.begin_verification(qr_id),dict(status='syncing'))
            raise mhy_verify.VerificationError(''.join(SECRETS))
        with patch.object(mhy_verify,'submit_verification',side_effect=fail) as submit:
            reply = self.login.poll(qr_id, self.desk)
            self.safe(reply)
            self.assertEqual(reply['status'],'verification_required')
            self.assertIn('手动',reply['message'])
            self.assertEqual(self.login.poll(qr_id, self.desk)['status'],'verification_required')
            submit.assert_called_once()
        self.assertEqual(self.mock.calls.count(CREATE),1)
        self.assertNotIn('page',state)
        self.assertFalse(self.desk.account.path.exists())

    def test_after_verification_sync_error_does_not_echo_transport_details(self):
        self.start()
        self.open_page()
        self.assertEqual(self.callback(),204)
        error = mhy_sync.SyncError(''.join(SECRETS), code=PASS)
        with patch.object(mhy_sync,'collect',side_effect=error):
            result = self.api('mhy_qr_poll',self.body)
        self.safe(result)
        self.assertEqual(result['status'],'error')
        self.assertIn('重新扫码',result['message'])
        self.assertIsNone(self.login.current)
        self.assertFalse(self.desk.account.path.exists())

    def test_unsupported_callback_method_has_no_reflected_request_body(self):
        self.start()
        self.open_page()
        page = self.login.current['page']
        with contextlib.closing(http.client.HTTPConnection(page.host,timeout=2)) as client:
            client.request(PASS, '/complete')
            with client.getresponse() as response:
                self.assertEqual(response.status,501)
                self.assertEqual(response.read(),b'')
        self.assertEqual(self.callback(),204)
        self.login.cancel()
        self.assertNotIn(SUBMIT,self.mock.calls)

    def test_bad_relic_fields_do_not_abort_detail_or_erase_other_stats(self):
        props = {'23':dict(name='元素充能效率')}
        bad = dict(pos_name=[],pos='3',name='<bad>',set=dict(name=['bad']), set_name='绝缘之旗印',
                   level={},rarity=True,main_property=dict(property_type=23,value='51.8%'),
                   sub_property_list={},sub_properties=[
                       None, dict(property_type=[],value='7.8%'),
                       dict(name='攻击力',value=float('inf')),
                       dict(property_type=10**5000,info=dict(name='暴击率'),value='7.8%',times=True),
                       *[dict(name='攻击力',value=v) for v in range(1,10)]])
        detail = dict(list=[dict(base=dict(id=10000052,level=82),relics=[
            dict(pos_name={},pos={},name='无效'),bad,dict(pos=5,name='华饰之兜')])],property_map=props)
        with patch.object(mhy_sync,'request_data',side_effect=[
                dict(list=[dict(game_uid=accounts.UID,region='cn_gf01')]),
                dict(list=[dict(id=10000052)]),detail]):
            chars,_ = mhy_sync.collect(accounts.COOKIE,self.desk.workspace)
        pieces = chars['雷电将军']['artifacts']
        self.assertTrue(offline.valid_artifacts(pieces))
        self.assertEqual([p['slot'] for p in pieces],['时之沙','理之冠'])
        self.assertEqual(pieces[0]['set'],'绝缘之旗印')
        self.assertEqual(pieces[0]['main'],dict(name='元素充能效率',value='51.8%'))
        self.assertEqual(pieces[0]['subs'][0],dict(name='暴击率',value='7.8%'))
        self.assertEqual(len(pieces[0]['subs']),4)
        self.assertIsNone(pieces[0]['level'])
        self.assertIsNone(pieces[0]['rarity'])
        raw = b'{"retcode":0,"data":{"list":[{"relics":[{"pos":1,"level":'+ b'9'*5000 + b'}]}]}}'
        with patch.object(urllib.request,'build_opener') as opener:
            opener.return_value.open.return_value = io.BytesIO(raw)
            result = mhy_sync.read_list(self.url+'detail',accounts.COOKIE,'device',{},step='detail')
        self.assertIsNone(result[0]['relics'][0]['level'])

    def test_callback_one_use_and_origin_csrf(self):
        self.start()
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            url = self.open_page()
            for headers in ({'Origin':'null'}, {'Host':'example.invalid'}, {'X-Verify-CSRF':'wrong'},
                            {'Content-Type':'text/plain'}, {'Origin':'http://127.0.0.1:1'}):
                self.assertEqual(self.callback(**headers), 403)
            for raw in (b'{}', b'x'*4097, b'{"a":1,"a":2}', b'null',
                        json.dumps(dict(EVENT, extra='bad')).encode()):
                self.assertEqual(self.callback(raw=raw), 400)
            self.assertEqual(self.api('mhy_qr_poll', self.body)['status'], 'verifying')
            self.assertNotIn(SUBMIT, self.mock.calls)
            self.assertEqual(self.callback(), 204)
            self.assertEqual(self.callback(), 403)
            with self.assertRaises(urllib.error.HTTPError) as caught:
                self.opener.open(url, timeout=2)
            caught.exception.close()
            self.assertEqual(caught.exception.code, 404)
        self.assertEqual(stderr.getvalue(), '')
        self.api('mhy_qr_cancel', self.body)
        self.assertIsNone(self.login.current)
        self.assertNotIn(SUBMIT, self.mock.calls)

    def test_callback_headers_fields_and_v3_values(self):
        self.start()
        self.open_page()
        page = self.login.current['page']
        event = dict(geetest_challenge='ABCdef0123456789'*2+'iy', geetest_validate='AbCd1234'*4,
                     geetest_seccode='AbCd1234'*4+'|jordan')
        raw = json.dumps(event).encode()
        headers = {'Host':page.host, 'Origin':self.origin, 'Content-Type':'Application/JSON; charset=UTF-8',
                   'Content-Length':str(len(raw)), 'X-Verify-CSRF':self.token}

        def send(items, expected):
            # Send malformed headers and body together. On Windows a second write can
            # race the server's immediate rejection and reset the socket before the reply.
            headers = ''.join(f'{k}: {v}\r\n' for k,v in items)
            request = f'POST /complete HTTP/1.1\r\n{headers}\r\n'.encode('ascii') + raw
            with socket.create_connection(page.server_address, timeout=2) as conn:
                conn.sendall(request)
                with http.client.HTTPResponse(conn) as response:
                    response.begin()
                    self.assertEqual(response.status, expected)
                    self.assertEqual(response.read(), b'')

        for header in headers:
            with self.subTest(header=header):
                code = 400 if header == 'Content-Length' else 403
                send([(k,v) for k,v in headers.items() if k != header], code)
                send([*headers.items(), (header.lower(),headers[header])], code)
        send([*headers.items(), ('Transfer-Encoding','chunked')], 403)
        for field in event:
            for value in ('', None, 'bad\r\nvalue', '<script>', 'x'*1025):
                self.assertEqual(self.callback(raw=json.dumps({**event, field:value}).encode()), 400)
        self.assertIsNone(page.take())
        send(headers.items(), 204)
        self.assertEqual(page.take(), tuple(event.values()))
        self.assertIsNone(page.take())
        self.login.cancel()

    def test_opening_near_expiry_rearms_timer_and_ignores_stale_expiry(self):
        qr_id = self.start()
        previous = self.login.timer
        original = self.login.current['deadline']
        deadline = self.login.current['deadline'] = time.monotonic()+5

        def open_tab(url):
            self.assertEqual(self.login.poll(qr_id, self.desk), {'status':'opening'})
            self.login._expire_verification(qr_id, original)
            self.login._expire_verification(qr_id, deadline)
            return True

        self.browser.side_effect = open_tab
        result = self.login.begin_verification(qr_id)
        self.assertEqual(result['status'], 'verifying')
        self.assertGreaterEqual(result['expiresIn'], 120)
        self.assertTrue(previous.finished.is_set())
        self.assertTrue(self.login.timer.is_alive())
        self.login.cancel()

    def check_retry(self, step):
        self.start(step)
        self.open_page()
        self.assertEqual(self.api('mhy_qr_poll', self.body)['status'], 'verifying')
        self.assertEqual(self.callback(), 204)
        result = self.api('mhy_qr_poll', self.body)
        self.assertEqual(result['status'], 'confirmed', result)
        self.safe(result)
        self.assertEqual(result['characterCount'], len(self.mock.ids))
        self.assertIsNone(self.login.current)
        self.assertEqual(self.mock.calls.count('/queryQRLoginStatus'), 1)
        self.assertEqual(self.mock.calls.count('/bind'), 1)
        offset = self.mock.calls.index(CREATE)
        self.assertEqual(self.mock.calls[offset-1:offset+3], [step, CREATE, SUBMIT, step])
        index = next(i for i, request in enumerate(self.mock.requests) if request[0] == CREATE)
        blocked, _, submit, retry = self.mock.requests[index-1:index+3]
        self.assertEqual(blocked[2], retry[2])
        self.assertEqual(submit[2], EVENT)
        self.assertEqual(retry[1]['x-rpc-challenge'], PASS)
        for path, headers, body in self.mock.requests:
            self.assertEqual(headers['x-rpc-device_id'], self.mock.device)
            self.assertEqual(headers['Cookie'], accounts.QR_COOKIE)
            if headers is not retry[1]:
                self.assertNotIn('x-rpc-challenge', headers)
        self.assertNotIn('x-rpc-challenge', self.mock.sync_headers['/bind'])
        for path in (self.root/'state').iterdir():
            self.safe(path.read_bytes())

    def test_retry_list_once(self):
        self.check_retry('/list')
        self.assertEqual(self.mock.calls.count('/list'), 2)
        self.assertEqual(self.mock.calls.count('/detail'), 1)

    def test_retry_second_detail_batch_only(self):
        self.mock.ids = [c['id'] for c in self.desk.workspace.chars.values()][:9]
        self.check_retry('/detail')
        self.assertEqual(self.mock.calls.count('/list'), 1)
        self.assertEqual(self.mock.calls.count('/detail'), 3)

    def test_failed_submit_and_repeated_1034_require_new_user_action(self):
        self.start()
        self.mock.retcodes[SUBMIT] = 1034
        self.open_page()
        self.assertEqual(self.callback(), 204)
        result = self.api('mhy_qr_poll', self.body)
        self.safe(result)
        self.assertEqual(result['status'], 'verification_required')
        self.assertEqual(self.mock.calls[-1], SUBMIT)
        self.mock.retcodes[SUBMIT] = 0
        self.mock.block_again = True
        self.open_page()
        self.assertEqual(self.callback(), 204)
        self.assertEqual(self.api('mhy_qr_poll', self.body)['status'], 'verification_required')
        self.assertEqual(self.api('mhy_qr_poll', self.body)['status'], 'verification_required')
        self.assertEqual(self.mock.calls.count('/list'), 2)
        self.assertEqual(self.mock.calls.count(CREATE), 2)
        self.assertFalse(self.desk.account.path.exists())

    def test_previous_account_expiry_and_browser_failure(self):
        self.api('mhy_sync', dict(cookie=accounts.COOKIE))
        previous = self.desk.account.path.read_bytes()
        qr_id = self.start()
        self.assertEqual(self.desk.account.path.read_bytes(), previous)
        self.browser.return_value = False
        self.assertEqual(self.login.begin_verification(qr_id)['status'], 'verification_required')
        self.assertNotIn('page', self.login.current)
        self.browser.return_value = True
        self.open_page()
        page = self.login.current['page']
        self.login.current['deadline'] = 0
        self.assertEqual(self.api('mhy_qr_poll', self.body)['status'], 'expired')
        self.assertIsNone(self.login.current)
        self.assertIsNone(page.page)
        self.assertIsNone(page.token)
        self.assertEqual(page.fileno(), -1)
        self.assertEqual(self.desk.account.path.read_bytes(), previous)

    def test_cancel_during_verification_submit(self):
        self.start()
        self.open_page()
        self.assertEqual(self.callback(), 204)
        self.mock.resume.clear()
        results = []
        worker = threading.Thread(target=lambda:results.append(self.api('mhy_qr_poll', self.body)))
        worker.start()
        try:
            self.assertTrue(self.mock.submitted.wait(3))
            self.api('mhy_qr_cancel', self.body)
        finally:
            self.mock.resume.set()
            worker.join(4)
        self.assertEqual(results, [dict(status='expired')])
        self.assertEqual(self.mock.calls[-1], SUBMIT)
        self.assertFalse(self.desk.account.path.exists())
        self.assertFalse(self.desk.workspace.data['accountChars'])

    def test_replacement_page_rejects_stale_callback_and_save_rolls_back(self):
        self.api('mhy_sync', dict(cookie=accounts.COOKIE))
        previous = self.desk.account.path.read_bytes()
        self.start()
        self.open_page()
        stale_token = self.token
        old = self.login.current['page']
        self.open_page()
        self.assertEqual(old.fileno(), -1)
        self.assertEqual(self.callback(**{'X-Verify-CSRF':stale_token}), 403)
        self.assertEqual(self.callback(), 204)
        with patch.object(self.desk, 'apply_sync', side_effect=ValueError(''.join(SECRETS))):
            result = self.api('mhy_qr_poll', self.body)
        self.safe(result)
        self.assertEqual(result['status'], 'error')
        self.assertEqual(self.desk.account.path.read_bytes(), previous)
        self.assertIsNone(self.login.current)

    def test_abandoned_login_expires_without_poll(self):
        with patch.object(passport_qr, 'VERIFY_TTL', 1):
            self.start()
            self.open_page()
            page = self.login.current['page']
            self.login.timer.join(3)
        self.assertIsNone(self.login.current)
        self.assertEqual(page.fileno(), -1)
        self.assertIsNone(page.token)
        self.assertFalse(self.desk.account.path.exists())

    def browser(self):
        self.mock.block = '/list'
        self.mock.steps = ['Confirmed']
        page = mhy_verify.VerifyPage(GT, INITIAL)
        self.addCleanup(page.close)
        begin = self.login.begin_verification

        def opening(qr_id):
            self.assertEqual(begin(qr_id)['status'], 'verifying')
            return dict(status='opening')

        with patch.object(mhy_verify, 'VerifyPage', return_value=page), \
                patch.object(self.login, 'begin_verification', side_effect=opening), \
                patch.object(accounts.service, 'health', return_value=dict(checks=[], blocks=[])):
            data = dict(url=self.srv.origin+'/?token='+self.srv.start_token, callback=page.url, event=EVENT)
            subprocess.run(['node', str(TESTS_DIR/'test_mhy_verify.js')], input=json.dumps(data), text=True, check=True, timeout=45)
        self.browser.assert_called_once_with(page.url)
        self.assertEqual(self.mock.calls.count(SUBMIT), 1)
        self.assertIsNone(self.login.current)


if __name__ == '__main__':
    if sys.argv[1:] == ['--browser']:
        sys.exit(not unittest.TextTestRunner().run(Verification('browser')).wasSuccessful())
    unittest.main()
