import asyncio
import base64
import hashlib
import json
import unittest
from contextlib import contextmanager
from unittest.mock import patch
from urllib.parse import urlsplit

from Crypto.Cipher import AES

from jmcomic import (
    AuthExpiredException,
    JmAlbumDetail,
    JmApiClient,
    JmApiResp,
    JmHtmlClient,
    JmMagicConstants,
    JmModuleConfig,
    JmOption,
    MissingAlbumPhotoException,
    ResponseUnexpectedException,
)
from curl_cffi import requests as cffi_requests
from jmcomic.common import CurlCffiPostman, CurlCffiSessionPostman, Postman, Postmans
from jmcomic.jm_async_client import AsyncJmApiClient, AsyncJmHtmlClient
from test_jmcomic import http_response


def _encrypt_api_data(payload: dict, ts: int | str, secret: str = JmMagicConstants.APP_DATA_SECRET) -> str:
    raw = json.dumps(payload, ensure_ascii=False).encode('utf-8')
    pad = 16 - (len(raw) % 16)
    raw += bytes([pad]) * pad
    key = hashlib.md5(f'{ts}{secret}'.encode('utf-8')).hexdigest().encode('utf-8')
    return base64.b64encode(AES.new(key, AES.MODE_ECB).encrypt(raw)).decode('ascii')


def _make_raw_json_resp(url: str, body_dict: dict, status_code: int = 200, redirect_count: int = 0):
    return http_response(json.dumps(body_dict, ensure_ascii=False), url, status_code, redirect_count)


class _DummyPostman(Postman):
    def __init__(self, handler):
        super().__init__({'cookies': {'AVS': 'dummy'}})
        self._handler = handler

    def get(self, url, **kwargs):
        return self._handler('GET', url, **self.before_request(kwargs))

    def post(self, url, **kwargs):
        return self._handler('POST', url, **self.before_request(kwargs))

    def with_redirect_catching(self):
        return self


def _make_offline_api_client(handler, domains, retry_times=3):
    orig_auto = JmModuleConfig.FLAG_API_CLIENT_AUTO_UPDATE_DOMAIN
    orig_cookie = JmModuleConfig.FLAG_API_CLIENT_REQUIRE_COOKIES
    JmModuleConfig.FLAG_API_CLIENT_AUTO_UPDATE_DOMAIN = False
    JmModuleConfig.FLAG_API_CLIENT_REQUIRE_COOKIES = False
    try:
        return JmApiClient(
            postman=_DummyPostman(handler),
            domain_list=domains,
            retry_times=retry_times,
        )
    finally:
        JmModuleConfig.FLAG_API_CLIENT_AUTO_UPDATE_DOMAIN = orig_auto
        JmModuleConfig.FLAG_API_CLIENT_REQUIRE_COOKIES = orig_cookie


class _DummyAsyncSession:
    def __init__(self, handler, cookies=None):
        self._handler = handler
        self.cookies = cffi_requests.Cookies(cookies or {})

    async def get(self, url, **kwargs):
        return self._handler('GET', url, **kwargs)

    async def post(self, url, **kwargs):
        return self._handler('POST', url, **kwargs)

    async def close(self):
        pass


class TestAuthExpiredAndEmptyData(unittest.TestCase):

    def test_api_resp_auth_fail_raises_auth_expired_but_wrong_password_does_not(self):
        ts = 1700000000
        # 1. 明确会话失效：401 + 解密 data 为 {"type": "auth_fail"}
        raw_auth_fail = _make_raw_json_resp(
            'https://api.example.com/favorite',
            {'code': 401, 'data': _encrypt_api_data({'type': 'auth_fail'}, ts), 'errorMsg': '請先登入會員'},
            status_code=401,
        )
        api_resp = JmApiResp(raw_auth_fail, ts)
        self.assertTrue(api_resp.is_auth_expired)
        with self.assertRaises(AuthExpiredException) as ctx:
            api_resp.require_success()
        self.assertIn('請先登入會員', str(ctx.exception))

        # 2. HTTP 200 但外层 code=401 且 data 解密为 auth_fail 也识别
        raw_code_401 = _make_raw_json_resp(
            'https://api.example.com/favorite',
            {'code': 401, 'data': _encrypt_api_data({'type': 'auth_fail'}, ts), 'errorMsg': '請先登入會員'},
            status_code=200,
        )
        self.assertTrue(JmApiResp(raw_code_401, ts).is_auth_expired)

        # 3. 反例：/login 账号密码错误同样是 401 + data == []，但不是会话失效
        raw_wrong_pwd = _make_raw_json_resp(
            'https://api.example.com/login',
            {'code': 401, 'data': [], 'errorMsg': '无效的用户名和/或密码!'},
            status_code=401,
        )
        wrong_pwd_resp = JmApiResp(raw_wrong_pwd, ts)
        self.assertFalse(wrong_pwd_resp.is_auth_expired)
        with self.assertRaises(ResponseUnexpectedException) as ctx2:
            wrong_pwd_resp.require_success()
        self.assertIs(type(ctx2.exception), ResponseUnexpectedException)

    def test_watch_list_and_album_tracking_401_do_not_retry_sync_and_async(self):
        calls = []

        def handler(method, url, **kwargs):
            path = urlsplit(url).path
            calls.append((method, path))
            if path == '/watch_list':
                body = {'code': 401, 'data': [], 'errorMsg': 'Authentication fail.'}
            else:
                ts = int(kwargs['headers']['tokenparam'].split(',')[0])
                body = {
                    'code': 401,
                    'data': _encrypt_api_data({'status': 'fail', 'msg': '請先登入會員'}, ts),
                    'errorMsg': '尚未登入',
                }
            return _make_raw_json_resp(url, body, status_code=401)

        domains = ['api1.example.com', 'api2.example.com']
        sync_client = _make_offline_api_client(handler, domains, retry_times=3)
        async_client = AsyncJmApiClient(JmOption.default(), domain_list=domains)
        async_client._session = _DummyAsyncSession(handler)
        async_client._has_setup = True
        expected_calls = [('GET', '/watch_list'), ('POST', '/album_tracking')]

        for method in (sync_client.watch_list, sync_client.album_tracking):
            with self.assertRaises(AuthExpiredException):
                method()
        self.assertEqual(calls, expected_calls)
        self.assertEqual(sync_client._domain_fail_count, {})

        async def run_async():
            try:
                for method in (async_client.watch_list, async_client.album_tracking):
                    with self.assertRaises(AuthExpiredException):
                        await method()
            finally:
                await async_client.close()

        calls.clear()
        asyncio.run(run_async())
        self.assertEqual(calls, expected_calls)
        self.assertEqual(async_client._domain_fail_count, {})

    def test_api_auth_expiry_requires_exact_outer_message_or_decoded_failure(self):
        ts = 1700000000
        scenarios = [
            (401, [], 'Authentication fail.', True),
            (200, [], 'Authentication fail.', False),
            (401, _encrypt_api_data({'status': 'ok', 'msg': '請先登入會員'}, ts), '', False),
            (401, _encrypt_api_data({'status': 'fail', 'msg': '请先登录会员'}, ts), '', True),
            (401, _encrypt_api_data({'status': 'fail', 'msg': '参数错误'}, ts), '', False),
        ]
        for code, data, error_msg, expected in scenarios:
            with self.subTest(code=code, error_msg=error_msg, expected=expected):
                response = _make_raw_json_resp(
                    'https://api.example.com/album_tracking', {'code': code, 'data': data, 'errorMsg': error_msg},
                )
                self.assertIs(JmApiResp(response, ts).is_auth_expired, expected)

    def test_require_have_data_rejects_empty_list_without_type_error(self):
        ts = 1700000000
        raw_empty_list = _make_raw_json_resp(
            'https://api.example.com/daily_chk',
            {'code': 200, 'data': []},
            status_code=200,
        )
        resp = JmApiResp(raw_empty_list, ts)
        self.assertFalse(resp.is_auth_expired)
        with self.assertRaises(ResponseUnexpectedException) as ctx:
            _ = resp.res_data
        self.assertNotIsInstance(ctx.exception, AuthExpiredException)

        # fetch_detail_entity 仍优先抛出 MissingAlbumPhotoException
        client = _make_offline_api_client(
            lambda _m, url, **_kw: _make_raw_json_resp(url, {'code': 200, 'data': []}, 200),
            domains=['api.example.com'],
            retry_times=0,
        )
        with self.assertRaises(MissingAlbumPhotoException):
            client.fetch_detail_entity('999999999', JmAlbumDetail)

    def test_non_json_api_401_fails_over_to_next_domain(self):
        domains = ['api1.example.com', 'api2.example.com']
        calls = []

        def handler(_method, url, **kwargs):
            calls.append(urlsplit(url).hostname)
            if calls[-1] == domains[0]:
                return http_response('<html>401 Unauthorized</html>', url, status_code=401)
            ts = int(kwargs['headers']['tokenparam'].split(',')[0])
            data = _encrypt_api_data({'list': [], 'folder_list': [], 'total': 0}, ts)
            return _make_raw_json_resp(url, {'code': 200, 'data': data})

        client = _make_offline_api_client(handler, domains)
        self.assertEqual(len(client.favorite_folder()), 0)
        self.assertEqual(calls, domains)

        async def run_async():
            client = AsyncJmApiClient(JmOption.default(), domain_list=domains)
            client._session = _DummyAsyncSession(handler)
            client._has_setup = True
            try:
                self.assertEqual(len(await client.favorite_folder()), 0)
            finally:
                await client.close()

        calls.clear()
        asyncio.run(run_async())
        self.assertEqual(calls, domains)

    def test_html_targeted_auth_expired_boundary_sync_and_async(self):
        # 1. 受保护的入口重定向到 /login 时判定登录失效，/login 自身允许重定向。
        redirect_resp = http_response('<html>login</html>', 'https://html.example.com/login', redirect_count=1)
        with self.assertRaises(AuthExpiredException):
            JmHtmlClient.raise_if_auth_expired(redirect_resp, '/user/tester/favorite/albums')

        JmHtmlClient.raise_if_auth_expired(redirect_resp, '/login')

        # 2. 签到返回 HTTP 200 和空消息时抛出普通响应异常。
        def empty_sign(_m, url, **_kw):
            return _make_raw_json_resp(url, {'msg': ''}, status_code=200)

        hcli_sign = JmHtmlClient(postman=_DummyPostman(empty_sign), domain_list=['h1.example.com'], retry_times=0)
        with self.assertRaises(ResponseUnexpectedException) as empty_sign_ctx:
            hcli_sign.daily_checkin(daily_id='75')
        self.assertNotIsInstance(empty_sign_ctx.exception, AuthExpiredException)

        # 3. 同步与异步网页端：需登录用户操作（favorite_folder、收藏夹增删改移、加收藏、删收藏、发评论）定点抛 AuthExpiredException
        def route_unauth_html(_m, url, **_kw):
            if '/favorite/albums' in url:
                return http_response('<html>' + ('login ' * 100) + '</html>', 'https://h1.example.com/login',
                                     redirect_count=1)
            if url.endswith('/ajax/favorite_album'):
                return _make_raw_json_resp(
                    url,
                    {
                        'status': 0,
                        'msg': '<div class="alert alert-dismissable alert-danger"><button type="button" class="close">×</button>您需要登錄到喜愛的圖片！</div>',
                    },
                )
            if url.endswith('/ajax/delete_favorite_album'):
                return _make_raw_json_resp(
                    url,
                    {
                        'status': 0,
                        'msg': '<div class="alert alert-dismissable alert-danger"><button type="button" class="close">×</button>刪除漫畫，請登入。</div>',
                    },
                )
            if url.endswith('/ajax/album_comment'):
                return _make_raw_json_resp(
                    url,
                    {
                        'status': '0',
                        'msg': '<div class="alert alert-dismissable alert-danger"><button type="button" class="close">×</button>請登錄評論此影片！</div>',
                        'err': True,
                    },
                )
            raise AssertionError(f'unexpected url: {url}')

        hcli_unauth = JmHtmlClient(
            postman=_DummyPostman(route_unauth_html),
            domain_list=['h1.example.com'],
            retry_times=0,
        )
        hcli_unauth._username = 'tester'

        with self.assertRaises(AuthExpiredException):
            hcli_unauth.favorite_folder()
        with self.assertRaises(AuthExpiredException):
            hcli_unauth.rename_favorite_folder('12', '新名')
        with self.assertRaisesRegex(AuthExpiredException, '您需要登錄到喜愛的圖片'):
            hcli_unauth.add_favorite_album('422866')
        with self.assertRaisesRegex(AuthExpiredException, '刪除漫畫，請登入'):
            hcli_unauth.delete_favorite_album('422866')
        with self.assertRaisesRegex(AuthExpiredException, '^請登錄評論此影片！$'):
            hcli_unauth.album_comment('422866', '测试')

        ahcli_unauth = AsyncJmHtmlClient(
            option=JmOption.default(),
            domain_list=['h1.example.com'],
            retry_times=0,
        )
        ahcli_unauth._username = 'tester'
        ahcli_unauth._session = _DummyAsyncSession(route_unauth_html)
        ahcli_unauth._has_setup = True

        async def _run_async_checks():
            with self.assertRaises(AuthExpiredException):
                await ahcli_unauth.favorite_folder()
            with self.assertRaises(AuthExpiredException):
                await ahcli_unauth.move_favorite_album('422866', '12')
            with self.assertRaisesRegex(AuthExpiredException, '您需要登錄到喜愛的圖片'):
                await ahcli_unauth.add_favorite_album('422866')
            with self.assertRaisesRegex(AuthExpiredException, '刪除漫畫，請登入'):
                await ahcli_unauth.delete_favorite_album('422866')
            with self.assertRaisesRegex(AuthExpiredException, '^請登錄評論此影片！$'):
                await ahcli_unauth.album_comment('422866', '测试')

        asyncio.run(_run_async_checks())

        # 4. 重复收藏与评论过快仍抛出普通响应异常。
        def route_biz_html(_m, url, **_kw):
            if url.endswith('/ajax/favorite_album'):
                return _make_raw_json_resp(
                    url,
                    {
                        'status': 0,
                        'msg': '<div class="alert alert-danger"><button type="button" class="close">×</button>此圖片已經在您最喜愛的清單！</div>',
                    },
                )
            if url.endswith('/ajax/album_comment'):
                return _make_raw_json_resp(url, {'err': True, 'msg': '發言過快，請稍後再試'})
            raise AssertionError(f'unexpected url: {url}')

        hcli_biz = JmHtmlClient(postman=_DummyPostman(route_biz_html), domain_list=['h1.example.com'], retry_times=0)
        with self.assertRaises(ResponseUnexpectedException) as dup_ctx:
            hcli_biz.add_favorite_album('422866')
        self.assertNotIsInstance(dup_ctx.exception, AuthExpiredException)

        with self.assertRaises(ResponseUnexpectedException) as fast_ctx:
            hcli_biz.album_comment('422866', '刷屏')
        self.assertNotIsInstance(fast_ctx.exception, AuthExpiredException)

    def test_requests_postman_fallback_to_curl_cffi_with_warning(self):
        for legacy_key, expected_cls, expected_target in (
            ('requests', CurlCffiPostman, 'curl_cffi'),
            ('requests-session', CurlCffiSessionPostman, 'curl_cffi_session'),
        ):
            with self.assertWarns(UserWarning) as warn_ctx:
                resolved = Postmans.get_impl_clazz(legacy_key)
            self.assertIs(resolved, expected_cls)
            self.assertIn(expected_target, str(warn_ctx.warning))
            with self.assertWarns(UserWarning):
                created = Postmans.create(data={'type': legacy_key})
            self.assertIsInstance(created, expected_cls)

        with self.assertRaises(AssertionError):
            Postmans.get_impl_clazz('unknown_postman_type')

        default_postman = Postmans.create(data={})
        self.assertIsInstance(default_postman, CurlCffiPostman)

        class _CustomPostman(Postman):
            postman_key = 'test_custom_postman'

            def get(self, url: str, **kwargs):
                return self.before_request(kwargs)

            def post(self, url: str, **kwargs):
                return self.before_request(kwargs)

        try:
            Postmans.register(_CustomPostman)
            custom = Postmans.create(data={'type': 'test_custom_postman', 'meta_data': {'cookies': {'k': 'v'}}})
            self.assertIsInstance(custom, _CustomPostman)
            self.assertEqual(custom.get('https://example.com')['cookies'], {'k': 'v'})
        finally:
            Postmans.impl_clazz_dict.pop('test_custom_postman', None)

    def test_sync_client_auth_and_login_with_option_auth_refresh_existing_clients(self):
        # 1. 同步独立客户端：传入 client 时直接使用该 client 登录（优先于 impl，保留自定义域名）
        opt = JmOption.construct({
            'auth': {'username': 'sync_u', 'password': 'sync_p', 'cookies': {'AVS': 'old_avs'}},
            'client': {'impl': 'api', 'domain': ['retired.example.com']},
        })
        sync_login_clients = []

        def fake_sync_login(cli_self, u, p, *args, **kwargs):
            sync_login_clients.append(cli_self)
            cli_self['cookies'] = {'AVS': 'fresh_sync_avs'}
            cli_self._username = u
            cli_self._user_id = '8001'

        with patch.object(JmApiClient, 'after_init', lambda s: None), \
                patch.object(JmApiClient, 'login', fake_sync_login):
            old_cli = opt.new_jm_client(domain_list=['working.example.com'])
            another_cli = opt.new_jm_client()
            self.assertEqual(old_cli['cookies']['AVS'], 'old_avs')
            self.assertIsNone(old_cli._user_id)

            # 同时传 impl='html' 和 client=old_cli 时，client 优先，直接用 old_cli 及其自定义域名登录
            opt.login_with_option_auth(impl='html', force=True, client=old_cli)
            self.assertEqual(sync_login_clients, [old_cli])
            self.assertEqual(old_cli.domain_list, ['working.example.com'])
            self.assertEqual(old_cli['cookies']['AVS'], 'fresh_sync_avs')
            self.assertEqual(old_cli._user_id, '8001')
            # 未传入的独立客户端不会被静默篡改，显式调用 sync_client_auth 后才同步
            self.assertEqual(another_cli['cookies']['AVS'], 'old_avs')
            opt.sync_client_auth(another_cli)
            self.assertEqual(another_cli['cookies']['AVS'], 'fresh_sync_avs')
            self.assertEqual(another_cli._user_id, '8001')

            # 幂等跳过网络登录时，传入 client 仍会同步最新 option.auth
            stale_cli = opt.new_jm_client(cookies={'AVS': 'stale_local'})
            opt.login_with_option_auth(force=False, client=stale_cli)
            self.assertEqual(stale_cli['cookies']['AVS'], 'fresh_sync_avs')
            self.assertEqual(len(sync_login_clients), 1)

        # 2. 异步长驻客户端：传入 client 时直接使用该 client 登录并保留连接池（优先于 impl）
        async_opt = JmOption.construct({
            'auth': {'username': 'async_u', 'password': 'async_p', 'cookies': {'AVS': 'old_async_avs'}},
            'client': {'impl': 'html', 'domain': ['retired-html.example.com']},
        })
        async_login_clients = []

        async def fake_async_api_login(cli_self, u, p, *args, **kwargs):
            async_login_clients.append(cli_self)
            cli_self['cookies'] = {'AVS': 'fresh_async_avs'}
            cli_self._username = u
            cli_self._user_id = '9002'

        class _FakeCookieSession:
            def __init__(self):
                self.cookies = cffi_requests.Cookies()
                self.closed = False

            async def close(self):
                self.closed = True

        with patch.object(AsyncJmApiClient, 'login', fake_async_api_login):
            async def _run():
                # 即使 option.client.impl='html' 且显式传了 impl='html'，传入 client 时直接复用该 client
                long_lived = async_opt.new_jm_async_client(impl='api', domain_list=['working-api.example.com'])
                long_lived._session = _FakeCookieSession()
                await async_opt.login_with_option_auth_async(impl='html', force=True, client=long_lived)
                return long_lived

            long_lived = asyncio.run(_run())
            self.assertEqual(async_login_clients, [long_lived])
            self.assertEqual(long_lived._domain_list, ['working-api.example.com'])
            self.assertFalse(long_lived._session.closed)
            self.assertEqual(long_lived['cookies']['AVS'], 'fresh_async_avs')
            self.assertEqual(len(long_lived._session.cookies.jar), 0)
            self.assertEqual(long_lived._user_id, '9002')

            # 3. 已登录时，force=False 跳过网络登录。
            self.assertEqual(len(async_login_clients), 1)
            self.assertIsNone(asyncio.run(async_opt.login_with_option_auth_async(impl='api', force=False)))
            self.assertEqual(len(async_login_clients), 1)

    @staticmethod
    @contextmanager
    def _loopback_server(body=b'ok'):
        import threading
        from http.server import BaseHTTPRequestHandler, HTTPServer

        received = []

        class _Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                received.append({
                    'path': self.path,
                    'cookie': self.headers.get('Cookie', ''),
                    'authorization': self.headers.get('Authorization'),
                    'x_init': self.headers.get('X-Init'),
                    'x_dyn': self.headers.get('X-Dyn'),
                })
                self.send_response(200)
                if self.path == '/set':
                    self.send_header('Set-Cookie', 'AVS=server_pushed; Path=/')
                self.send_header('Content-Type', 'text/plain')
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, format, *args):
                pass

        server = HTTPServer(('127.0.0.1', 0), _Handler)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        base = f'http://127.0.0.1:{port}'
        try:
            yield base, received
        finally:
            server.shutdown()
            server.server_close()

    def test_api_domain_config_omits_session_credentials(self):
        domains = ['api.example.com']
        body = _encrypt_api_data({'Server': domains}, '', JmMagicConstants.API_DOMAIN_SERVER_SECRET)
        option = JmOption.construct({'client': {'impl': 'api'}, 'auth': {'cookies': {'AVS': 'test'}}})
        headers = {'Authorization': 'Bearer test'}

        async def check_async(base):
            async with option.new_jm_async_client(headers={**headers, 'Cookie': 'AVS=test'}) as client:
                self.assertEqual(client.get_domain_list(), domains)
                await client._session.get(f'{base}/check')

        with self._loopback_server(body.encode()) as (base, received), patch.multiple(
            JmModuleConfig, FLAG_API_CLIENT_AUTO_UPDATE_DOMAIN=True, DOMAIN_API_UPDATED_LIST=None,
            API_URL_DOMAIN_SERVER_LIST=[f'{base}/domains'],
        ), patch.object(AsyncJmApiClient, '_has_setup_domain', False):
            client = option.new_jm_client(headers=headers)
            self.assertEqual(client.get_domain_list(), domains)
            client.postman.get(f'{base}/check')
            JmModuleConfig.DOMAIN_API_UPDATED_LIST = None
            asyncio.run(check_async(base))

        self.assertEqual(
            [(r['path'], r['cookie'], r['authorization']) for r in received],
            [('/domains', '', None), ('/check', 'AVS=test', 'Bearer test')] * 2,
        )

    def test_session_postman_and_async_session_discard_cookies_loopback(self):
        with self._loopback_server() as (base, received):
            # 1. CurlCffiSessionPostman: discard_cookies=True，jar 始终为空，动态修改 cookies/headers 立即生效
            sp = CurlCffiSessionPostman({
                'headers': {'X-Init': 'v1'},
                'cookies': {'k': '1'},
                'proxies': None,
            })
            self.assertTrue(sp.session.discard_cookies)
            self.assertEqual(len(sp.session.cookies.jar), 0)

            r_set = sp.get(f'{base}/set')
            self.assertEqual(r_set.cookies.get('AVS'), 'server_pushed')
            self.assertEqual(len(sp.session.cookies.jar), 0)
            self.assertIn('k=1', received[-1]['cookie'])
            self.assertEqual(received[-1]['x_init'], 'v1')

            # 下一次请求不会自动携带服务端下发的 AVS；动态更新 cookies & headers 立即生效且不残留旧 header
            sp['cookies'] = {'AVS': 'explicit_avs', 'k': '2'}
            sp['headers'] = {'X-Dyn': 'v2'}
            sp.get(f'{base}/check')
            self.assertEqual(len(sp.session.cookies.jar), 0)
            self.assertIn('AVS=explicit_avs', received[-1]['cookie'])
            self.assertIn('k=2', received[-1]['cookie'])
            self.assertIsNone(received[-1]['x_init'])
            self.assertEqual(received[-1]['x_dyn'], 'v2')
            sp.session.close()

            # 2. AsyncSession: discard_cookies=True，jar 始终为空，按请求显式发送 meta_data['cookies']
            async def _run_async_loopback():
                acli = AsyncJmHtmlClient(
                    option=JmOption.default(),
                    domain_list=[urlsplit(base).netloc],
                    retry_times=0,
                )
                acli['cookies'] = {'k': 'async1'}
                try:
                    await acli.setup()
                    self.assertTrue(acli._session.discard_cookies)
                    self.assertEqual(len(acli._session.cookies.jar), 0)

                    resp_set = await acli.get(f'{base}/set')
                    self.assertEqual(resp_set.cookies.get('AVS'), 'server_pushed')
                    self.assertEqual(len(acli._session.cookies.jar), 0)
                    self.assertIn('k=async1', received[-1]['cookie'])
                    self.assertNotIn('AVS=', received[-1]['cookie'])

                    acli['cookies'] = {'AVS': 'async_explicit', 'k': 'async2'}
                    await acli.get(f'{base}/check')
                    self.assertEqual(len(acli._session.cookies.jar), 0)
                    self.assertIn('AVS=async_explicit', received[-1]['cookie'])
                    self.assertIn('k=async2', received[-1]['cookie'])
                finally:
                    await acli.close()

            asyncio.run(_run_async_loopback())

    def test_stateless_login_strips_avs_only_per_request_and_rejects_missing_avs(self):
        # 1. 同步 API：单次请求不含 AVS、请求期间不改共享 cookies；缺 s 抛异常且保留旧 cookies；成功则合并写入
        sync_api_seen = []
        sync_api_mode = {'omit_s': True}

        def sync_api_handler(_m, url, **kwargs):
            sync_api_seen.append({
                'req_cookies': dict(kwargs.get('cookies') or {}),
                'client_cookies_during': dict(api_cli['cookies']),
            })
            ts = int(kwargs['headers']['tokenparam'].split(',')[0])
            payload = {'uid': 77} if sync_api_mode['omit_s'] else {'uid': 77, 's': 'brand_new_avs'}
            return _make_raw_json_resp(
                url,
                {'code': 200, 'data': _encrypt_api_data(payload, ts)},
                status_code=200,
            )

        api_cli = _make_offline_api_client(sync_api_handler, domains=['api.example.com'], retry_times=0)
        api_cli['cookies'] = {'AVS': 'stale_avs', 'keep': '1'}

        with self.assertRaises(ResponseUnexpectedException):
            api_cli.login('u', 'good')
        self.assertEqual(sync_api_seen[-1]['req_cookies'], {'keep': '1'})
        self.assertEqual(sync_api_seen[-1]['client_cookies_during'], {'AVS': 'stale_avs', 'keep': '1'})
        self.assertEqual(api_cli['cookies'], {'AVS': 'stale_avs', 'keep': '1'})
        self.assertIsNone(api_cli._username)

        sync_api_mode['omit_s'] = False
        api_cli.login('u', 'good')
        self.assertEqual(sync_api_seen[-1]['req_cookies'], {'keep': '1'})
        self.assertEqual(api_cli['cookies'], {'keep': '1', 'AVS': 'brand_new_avs'})
        self.assertEqual(api_cli._user_id, '77')

        # 2. 同步 HTML：单次请求不含 AVS；缺 AVS 直接抛异常且不改共享 cookies；成功则合并写入
        sync_html_seen = []
        sync_html_mode = {'omit_avs': True}

        def sync_html_handler(_m, url, **kwargs):
            sync_html_seen.append({
                'req_cookies': dict(kwargs.get('cookies') or {}),
                'client_cookies_during': dict(html_cli['cookies']),
            })
            cookies = {} if sync_html_mode['omit_avs'] else {'AVS': 'new_html_avs', 'extra': '2'}
            return http_response('{"status": 1, "msg": "ok"}', url, cookies=cookies)

        html_cli = JmHtmlClient(
            postman=_DummyPostman(sync_html_handler),
            domain_list=['h1.example.com'],
            retry_times=0,
        )
        html_cli['cookies'] = {'AVS': 'stale_html_avs', 'keep': '1'}
        html_cli._user_id, html_cli._jwt_token = '77', 'old-token'

        with self.assertRaises(ResponseUnexpectedException):
            html_cli.login('alice', 'secret')
        self.assertEqual(sync_html_seen[-1]['req_cookies'], {'keep': '1'})
        self.assertEqual(sync_html_seen[-1]['client_cookies_during'], {'AVS': 'stale_html_avs', 'keep': '1'})
        self.assertEqual(html_cli['cookies'], {'AVS': 'stale_html_avs', 'keep': '1'})
        self.assertIsNone(html_cli._username)
        self.assertEqual((html_cli._user_id, html_cli._jwt_token), ('77', 'old-token'))

        sync_html_mode['omit_avs'] = False
        html_cli.login('alice', 'secret')
        self.assertEqual(sync_html_seen[-1]['req_cookies'], {'keep': '1'})
        self.assertEqual(html_cli['cookies'], {'keep': '1', 'AVS': 'new_html_avs', 'extra': '2'})
        self.assertEqual(html_cli._username, 'alice')
        self.assertIsNone(html_cli._user_id)
        self.assertIsNone(html_cli._jwt_token)

        # 3. 异步 HTML 登录仅在当前请求中去掉旧 AVS，成功后写入新 AVS。
        async_html_seen = []

        def async_html_handler(_m, url, **kwargs):
            async_html_seen.append({
                'req_cookies': dict(kwargs.get('cookies') or {}),
                'client_cookies_during': dict(ahcli['cookies']),
            })
            return http_response('{"status": 1, "msg": "ok"}', url, cookies={'AVS': 'async_html_avs'})

        ahcli = AsyncJmHtmlClient(option=JmOption.default(), domain_list=['h1.example.com'], retry_times=0)
        ahcli._session = _DummyAsyncSession(async_html_handler)
        ahcli['cookies'] = {'AVS': 'stale_ah_avs', 'keep': '1'}
        ahcli._has_setup = True

        async def _run():
            await ahcli.login('alice', 'secret')
            self.assertEqual(async_html_seen[-1]['req_cookies'], {'keep': '1'})
            self.assertEqual(ahcli['cookies'], {'keep': '1', 'AVS': 'async_html_avs'})
            self.assertEqual(ahcli._username, 'alice')
            self.assertEqual(len(ahcli._session.cookies.jar), 0)

        asyncio.run(_run())

    def test_async_login_runs_setup_before_snapshotting_cookies(self):
        seen_login_cookies = []
        setup_calls = []

        def api_handler(_m, url, **kwargs):
            seen_login_cookies.append(dict(kwargs.get('cookies') or {}))
            ts = int(kwargs['headers']['tokenparam'].split(',')[0])
            return _make_raw_json_resp(
                url,
                {'code': 200, 'data': _encrypt_api_data({'uid': 99, 's': 'fresh_after_setup_avs'}, ts)},
                status_code=200,
            )

        acli = AsyncJmApiClient(option=JmOption.default(), domain_list=['api.example.com'], retry_times=0)
        acli._session = _DummyAsyncSession(api_handler)
        acli._has_setup = False

        async def fake_setup():
            if acli._has_setup:
                return
            setup_calls.append(1)
            acli['cookies'] = {'ipcountry': 'HK', 'AVS': 'stale_from_setup'}
            acli._has_setup = True

        acli.setup = fake_setup

        asyncio.run(acli.login('u', 'good'))
        self.assertEqual(len(setup_calls), 1)
        self.assertEqual(seen_login_cookies, [{'ipcountry': 'HK'}])
        self.assertEqual(acli['cookies'], {'ipcountry': 'HK', 'AVS': 'fresh_after_setup_avs'})
        self.assertEqual(acli._user_id, '99')


if __name__ == '__main__':
    unittest.main()
