import asyncio
import base64
import hashlib
import json
import unittest
from types import SimpleNamespace

from Crypto.Cipher import AES

import jmcomic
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


def _encrypt_api_data(payload: dict, ts: int) -> str:
    raw = json.dumps(payload, ensure_ascii=False).encode('utf-8')
    pad = 16 - (len(raw) % 16)
    raw += bytes([pad]) * pad
    key = hashlib.md5(f'{ts}{JmMagicConstants.APP_DATA_SECRET}'.encode('utf-8')).hexdigest().encode('utf-8')
    return base64.b64encode(AES.new(key, AES.MODE_ECB).encrypt(raw)).decode('ascii')


def _make_raw_json_resp(url: str, body_dict: dict, status_code: int = 200, redirect_count: int = 0):
    text = json.dumps(body_dict, ensure_ascii=False)
    return SimpleNamespace(
        url=url,
        status_code=status_code,
        redirect_count=redirect_count,
        text=text,
        content=text.encode('utf-8'),
        cookies={},
        json=lambda: json.loads(text),
    )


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


class TestAuthExpiredAndEmptyData(unittest.TestCase):

    def test_exception_hierarchy_and_export(self):
        self.assertTrue(issubclass(AuthExpiredException, ResponseUnexpectedException))
        self.assertIs(jmcomic.AuthExpiredException, AuthExpiredException)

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

        # 3. 账号密码错误登录：HTTP 401 + data=[]，不能误判为 AuthExpiredException
        raw_wrong_pwd = _make_raw_json_resp(
            'https://api.example.com/login',
            {'code': 401, 'data': [], 'errorMsg': '无效的用户名和/或密码!'},
            status_code=401,
        )
        wrong_pwd_resp = JmApiResp(raw_wrong_pwd, ts)
        self.assertFalse(wrong_pwd_resp.is_auth_expired)
        with self.assertRaises(ResponseUnexpectedException) as ctx2:
            wrong_pwd_resp.require_success()
        self.assertNotIsInstance(ctx2.exception, AuthExpiredException)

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

    def test_sync_api_401_short_circuits_without_retry(self):
        calls = []

        def handler(_method, url, **kwargs):
            calls.append(url)
            ts = int(kwargs['headers']['tokenparam'].split(',')[0])
            return _make_raw_json_resp(
                url,
                {'code': 401, 'data': _encrypt_api_data({'type': 'auth_fail'}, ts), 'errorMsg': '請先登入會員'},
                status_code=401,
            )

        client = _make_offline_api_client(
            handler,
            domains=['api1.example.com', 'api2.example.com', 'api3.example.com'],
            retry_times=3,
        )
        with self.assertRaises(AuthExpiredException):
            client.favorite_folder()
        self.assertEqual(len(calls), 1)
        self.assertEqual(client._domain_fail_count, {})

    def test_async_api_401_short_circuits_without_retry(self):
        calls = []

        def handler(_method, url, **kwargs):
            calls.append(url)
            ts = int(kwargs['headers']['tokenparam'].split(',')[0])
            return _make_raw_json_resp(
                url,
                {'code': 401, 'data': _encrypt_api_data({'type': 'auth_fail'}, ts), 'errorMsg': '請先登入會員'},
                status_code=401,
            )

        client = AsyncJmApiClient(
            option=JmOption.default(),
            domain_list=['api1.example.com', 'api2.example.com'],
            retry_times=3,
        )
        client._session = _DummyAsyncSession(handler)
        client._has_setup = True

        async def _run():
            with self.assertRaises(AuthExpiredException):
                await client.favorite_folder()

        asyncio.run(_run())
        self.assertEqual(len(calls), 1)
        self.assertEqual(client._domain_fail_count, {})

    def test_non_json_api_401_fails_over_to_next_domain_sync_and_async(self):
        def _make_plain_401(url: str):
            text = '<html>401 Unauthorized</html>'
            return SimpleNamespace(
                url=url,
                status_code=401,
                redirect_count=0,
                text=text,
                content=text.encode('utf-8'),
                cookies={},
                headers={},
                json=lambda: (_ for _ in ()).throw(ValueError('not json')),
            )

        sync_calls = []

        def sync_handler(_method, url, **kwargs):
            sync_calls.append(url)
            if 'api1.example.com' in url:
                return _make_plain_401(url)
            ts = int(kwargs['headers']['tokenparam'].split(',')[0])
            return _make_raw_json_resp(
                url,
                {'code': 200, 'data': _encrypt_api_data({'list': [], 'folder_list': [], 'total': 0}, ts)},
                status_code=200,
            )

        sync_client = _make_offline_api_client(
            sync_handler,
            domains=['api1.example.com', 'api2.example.com'],
            retry_times=2,
        )
        page = sync_client.favorite_folder()
        self.assertEqual(len(page), 0)
        self.assertEqual(len(sync_calls), 2)
        self.assertIn('api1.example.com', sync_calls[0])
        self.assertIn('api2.example.com', sync_calls[1])

        async_calls = []

        def async_handler(_method, url, **kwargs):
            async_calls.append(url)
            if 'api1.example.com' in url:
                return _make_plain_401(url)
            ts = int(kwargs['headers']['tokenparam'].split(',')[0])
            return _make_raw_json_resp(
                url,
                {'code': 200, 'data': _encrypt_api_data({'list': [], 'folder_list': [], 'total': 0}, ts)},
                status_code=200,
            )

        async_client = AsyncJmApiClient(
            option=JmOption.default(),
            domain_list=['api1.example.com', 'api2.example.com'],
            retry_times=2,
        )
        async_client._session = _DummyAsyncSession(async_handler)
        async_client._has_setup = True

        async def _run():
            return await async_client.favorite_folder()

        async_page = asyncio.run(_run())
        self.assertEqual(len(async_page), 0)
        self.assertEqual(len(async_calls), 2)
        self.assertIn('api1.example.com', async_calls[0])
        self.assertIn('api2.example.com', async_calls[1])

    def test_html_redirect_to_login_and_401_raise_auth_expired_sync_and_async(self):
        # 1. 最终落点为 /login -> AuthExpiredException（不依赖 redirect_count）
        redirect_resp = SimpleNamespace(
            status_code=200,
            redirect_count=0,
            url='https://html.example.com/login',
            text='<html>login</html>',
            content=b'<html>login</html>',
        )
        with self.assertRaises(AuthExpiredException):
            JmHtmlClient.raise_if_auth_expired(redirect_resp, '/user/tester/favorite/albums')

        # 2. 本身请求 /login 不误报；正常 200 页面/AJAX 通过校验
        JmHtmlClient.raise_if_auth_expired(redirect_resp, '/login')
        ok_resp = SimpleNamespace(
            status_code=200,
            redirect_count=0,
            url='https://html.example.com/album/123',
            text='<html>ok</html>',
            content=b'<html>ok</html>',
            cookies={},
        )
        JmHtmlClient.raise_if_auth_expired(ok_resp, '/album/123')
        JmHtmlClient.raise_if_auth_expired(ok_resp, '/ajax/user_daily_sign')

        # 3. 同步 HTML HTTP 401 -> AuthExpiredException 且不重试
        sync_calls = []

        def html_401(_m, url, **_kw):
            sync_calls.append(url)
            return SimpleNamespace(status_code=401, redirect_count=0, url=url, text='Unauthorized', content=b'Unauthorized')

        hcli = JmHtmlClient(
            postman=_DummyPostman(html_401),
            domain_list=['h1.example.com', 'h2.example.com'],
            retry_times=3,
        )
        with self.assertRaises(AuthExpiredException):
            hcli.get_jm_html('/user/tester/favorite/albums')
        self.assertEqual(len(sync_calls), 1)

        # 4. 异步 HTML 重定向到 /login 与 HTTP 401 -> AuthExpiredException
        async_calls = []

        def async_redirect(_m, url, **_kw):
            async_calls.append(url)
            return SimpleNamespace(
                status_code=200,
                redirect_count=1,
                url='https://h1.example.com/login',
                text='<html>login</html>',
                content=b'<html>login</html>',
            )

        ahcli = AsyncJmHtmlClient(
            option=JmOption.default(),
            domain_list=['h1.example.com', 'h2.example.com'],
            retry_times=3,
        )
        ahcli._session = _DummyAsyncSession(async_redirect)
        ahcli._has_setup = True

        async def _run_async():
            with self.assertRaises(AuthExpiredException):
                await ahcli.get_jm_html('/user/tester/favorite/albums')

        asyncio.run(_run_async())
        self.assertEqual(len(async_calls), 1)

    def test_html_ajax_and_raw_get_post_isolation_sync_and_async(self):
        # 1. 同步 HTML AJAX 走 get_jm_ajax / post_jm_ajax -> 401 抛 AuthExpiredException 且不重试；底层 get/post 保持纯净
        sync_401_calls = []

        def sync_401(_m, url, **_kw):
            sync_401_calls.append(url)
            return SimpleNamespace(
                status_code=401,
                redirect_count=0,
                url=url,
                text='Unauthorized',
                content=b'Unauthorized',
                headers={},
            )

        hcli_401 = JmHtmlClient(
            postman=_DummyPostman(sync_401),
            domain_list=['h1.example.com', 'h2.example.com'],
            retry_times=3,
        )
        with self.assertRaises(AuthExpiredException):
            hcli_401.daily_checkin(daily_id='1')
        self.assertEqual(len(sync_401_calls), 1)

        with self.assertRaises(AuthExpiredException):
            hcli_401.get_daily(daily_id='1')
        self.assertEqual(len(sync_401_calls), 2)

        with self.assertRaises(AuthExpiredException):
            hcli_401.get_jm_ajax('/ajax/custom')
        self.assertEqual(len(sync_401_calls), 3)

        with self.assertRaises(AuthExpiredException):
            hcli_401.post_jm_ajax('/ajax/custom', data={'a': '1'})
        self.assertEqual(len(sync_401_calls), 4)

        # 底层 get / post 保持纯净，不主动抛 AuthExpiredException
        raw_get_resp = hcli_401.get('/ajax/user_daily_event')
        self.assertEqual(raw_get_resp.status_code, 401)
        raw_post_resp = hcli_401.post('/ajax/user_daily_sign', data={'daily_id': '1'})
        self.assertEqual(raw_post_resp.status_code, 401)

        # /login 401 不误判为 AuthExpiredException
        with self.assertRaises(ResponseUnexpectedException) as login_ctx:
            hcli_401.login('tester', 'bad_pwd')
        self.assertNotIsInstance(login_ctx.exception, AuthExpiredException)

        # 2. 同步 HTML AJAX 重定向到 /login -> AuthExpiredException；底层 post 保持纯净
        def sync_redirect(_m, url, **_kw):
            return SimpleNamespace(
                status_code=200,
                redirect_count=1,
                url='https://h1.example.com/login',
                text='<html>login</html>',
                content=b'<html>login</html>',
            )

        hcli_redir = JmHtmlClient(
            postman=_DummyPostman(sync_redirect),
            domain_list=['h1.example.com'],
            retry_times=2,
        )
        with self.assertRaises(AuthExpiredException):
            hcli_redir.add_favorite_album('123456')
        self.assertEqual(hcli_redir.post('/ajax/favorite_album').url, 'https://h1.example.com/login')

        # 3. 异步 HTML AJAX 401 / 重定向到 /login / 底层 get/post 保持纯净 / login 排除
        async_401_calls = []

        def async_401(_m, url, **_kw):
            async_401_calls.append(url)
            return SimpleNamespace(
                status_code=401,
                redirect_count=0,
                url=url,
                text='Unauthorized',
                content=b'Unauthorized',
                headers={},
            )

        ahcli_401 = AsyncJmHtmlClient(
            option=JmOption.default(),
            domain_list=['h1.example.com', 'h2.example.com'],
            retry_times=3,
        )
        ahcli_401._session = _DummyAsyncSession(async_401)
        ahcli_401._has_setup = True

        ahcli_redir = AsyncJmHtmlClient(
            option=JmOption.default(),
            domain_list=['h1.example.com'],
            retry_times=2,
        )
        ahcli_redir._session = _DummyAsyncSession(sync_redirect)
        ahcli_redir._has_setup = True

        async def _run_ajax():
            with self.assertRaises(AuthExpiredException):
                await ahcli_401.daily_checkin(daily_id='1')
            self.assertEqual(len(async_401_calls), 1)

            with self.assertRaises(AuthExpiredException):
                await ahcli_401.get_daily(daily_id='1')
            self.assertEqual(len(async_401_calls), 2)

            with self.assertRaises(AuthExpiredException):
                await ahcli_401.get_jm_ajax('/ajax/custom')
            self.assertEqual(len(async_401_calls), 3)

            with self.assertRaises(AuthExpiredException):
                await ahcli_401.post_jm_ajax('/ajax/custom', data={'a': '1'})
            self.assertEqual(len(async_401_calls), 4)

            # 底层 async get/post 保持纯净
            a_raw_get = await ahcli_401.get('/ajax/user_daily_event')
            self.assertEqual(a_raw_get.status_code, 401)
            a_raw_post = await ahcli_redir.post('/ajax/favorite_album')
            self.assertEqual(a_raw_post.url, 'https://h1.example.com/login')

            with self.assertRaises(AuthExpiredException):
                await ahcli_redir.add_favorite_album('123456')

            with self.assertRaises(ResponseUnexpectedException) as a_login_ctx:
                await ahcli_401.login('tester', 'bad_pwd')
            self.assertNotIsInstance(a_login_ctx.exception, AuthExpiredException)

        asyncio.run(_run_ajax())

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

            # 显式注册覆盖 legacy key 时优先走自定义实现，不再触发回退警告
            Postmans.register(_CustomPostman, 'requests')
            self.assertIs(Postmans.get_impl_clazz('requests'), _CustomPostman)
        finally:
            Postmans.impl_clazz_dict.pop('test_custom_postman', None)
            Postmans.impl_clazz_dict.pop('requests', None)

    def test_sync_client_auth_and_login_with_option_auth_refresh_existing_clients(self):
        from unittest.mock import patch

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

            # 3. 异步幂等跳过（force=False 且已登录）：不再提前构造临时客户端
            with patch.object(async_opt, 'new_jm_async_client', side_effect=AssertionError('should not create temp client')):
                self.assertIsNone(asyncio.run(async_opt.login_with_option_auth_async(impl='api', force=False)))

    def test_session_postman_and_async_session_discard_cookies_loopback(self):
        import threading
        from http.server import BaseHTTPRequestHandler, HTTPServer

        received = []

        class _Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                received.append({
                    'path': self.path,
                    'cookie': self.headers.get('Cookie', ''),
                    'x_init': self.headers.get('X-Init'),
                    'x_dyn': self.headers.get('X-Dyn'),
                })
                self.send_response(200)
                if self.path == '/set':
                    self.send_header('Set-Cookie', 'AVS=server_pushed; Path=/')
                self.send_header('Content-Type', 'text/plain')
                self.end_headers()
                self.wfile.write(b'ok')

            def log_message(self, format, *args):
                pass

        server = HTTPServer(('127.0.0.1', 0), _Handler)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        base = f'http://127.0.0.1:{port}'
        try:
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
                    domain_list=[f'127.0.0.1:{port}'],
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
        finally:
            server.shutdown()
            server.server_close()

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
            resp = _make_raw_json_resp(url, {'status': 1, 'msg': 'ok'}, status_code=200)
            resp.cookies = {} if sync_html_mode['omit_avs'] else {'AVS': 'new_html_avs', 'extra': '2'}
            return resp

        html_cli = JmHtmlClient(
            postman=_DummyPostman(sync_html_handler),
            domain_list=['h1.example.com'],
            retry_times=0,
        )
        html_cli['cookies'] = {'AVS': 'stale_html_avs', 'keep': '1'}

        with self.assertRaises(ResponseUnexpectedException):
            html_cli.login('alice', 'secret')
        self.assertEqual(sync_html_seen[-1]['req_cookies'], {'keep': '1'})
        self.assertEqual(sync_html_seen[-1]['client_cookies_during'], {'AVS': 'stale_html_avs', 'keep': '1'})
        self.assertEqual(html_cli['cookies'], {'AVS': 'stale_html_avs', 'keep': '1'})
        self.assertIsNone(html_cli._username)

        sync_html_mode['omit_avs'] = False
        html_cli.login('alice', 'secret')
        self.assertEqual(sync_html_seen[-1]['req_cookies'], {'keep': '1'})
        self.assertEqual(html_cli['cookies'], {'keep': '1', 'AVS': 'new_html_avs', 'extra': '2'})
        self.assertEqual(html_cli._username, 'alice')

        # 3. 异步 API & 异步 HTML：单次请求不含 AVS；缺 AVS 抛异常并保持原 cookies；成功则合并写入
        async_api_seen = []
        async_api_mode = {'omit_s': True}

        def async_api_handler(_m, url, **kwargs):
            async_api_seen.append({
                'req_cookies': dict(kwargs.get('cookies') or {}),
                'client_cookies_during': dict(acli['cookies']),
            })
            ts = int(kwargs['headers']['tokenparam'].split(',')[0])
            payload = {'uid': 88} if async_api_mode['omit_s'] else {'uid': 88, 's': 'async_new_avs'}
            return _make_raw_json_resp(
                url,
                {'code': 200, 'data': _encrypt_api_data(payload, ts)},
                status_code=200,
            )

        acli = AsyncJmApiClient(option=JmOption.default(), domain_list=['api.example.com'], retry_times=0)
        acli._session = _DummyAsyncSession(async_api_handler)
        acli['cookies'] = {'AVS': 'stale_async_avs', 'keep': '1'}
        acli._has_setup = True

        async_html_seen = []
        async_html_mode = {'omit_avs': True}

        def async_html_handler(_m, url, **kwargs):
            async_html_seen.append({
                'req_cookies': dict(kwargs.get('cookies') or {}),
                'client_cookies_during': dict(ahcli['cookies']),
            })
            resp = _make_raw_json_resp(url, {'status': 1, 'msg': 'ok'}, status_code=200)
            resp.cookies = {} if async_html_mode['omit_avs'] else {'AVS': 'async_html_avs'}
            return resp

        ahcli = AsyncJmHtmlClient(option=JmOption.default(), domain_list=['h1.example.com'], retry_times=0)
        ahcli._session = _DummyAsyncSession(async_html_handler)
        ahcli['cookies'] = {'AVS': 'stale_ah_avs', 'keep': '1'}
        ahcli._has_setup = True

        async def _run():
            with self.assertRaises(ResponseUnexpectedException):
                await acli.login('u', 'good')
            self.assertEqual(async_api_seen[-1]['req_cookies'], {'keep': '1'})
            self.assertEqual(async_api_seen[-1]['client_cookies_during'], {'AVS': 'stale_async_avs', 'keep': '1'})
            self.assertEqual(acli['cookies'], {'AVS': 'stale_async_avs', 'keep': '1'})

            async_api_mode['omit_s'] = False
            await acli.login('u', 'good')
            self.assertEqual(async_api_seen[-1]['req_cookies'], {'keep': '1'})
            self.assertEqual(acli['cookies'], {'keep': '1', 'AVS': 'async_new_avs'})
            self.assertEqual(len(acli._session.cookies.jar), 0)

            with self.assertRaises(ResponseUnexpectedException):
                await ahcli.login('alice', 'secret')
            self.assertEqual(async_html_seen[-1]['req_cookies'], {'keep': '1'})
            self.assertEqual(async_html_seen[-1]['client_cookies_during'], {'AVS': 'stale_ah_avs', 'keep': '1'})
            self.assertEqual(ahcli['cookies'], {'AVS': 'stale_ah_avs', 'keep': '1'})
            self.assertIsNone(ahcli._username)

            async_html_mode['omit_avs'] = False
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
