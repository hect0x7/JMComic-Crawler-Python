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
from jmcomic.common import Postman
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
        return self._handler('GET', url, **kwargs)

    def post(self, url, **kwargs):
        return self._handler('POST', url, **kwargs)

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

    def test_html_redirect_to_login_and_401_raise_auth_expired_sync_and_async(self):
        # 1. 重定向落到 /login -> AuthExpiredException
        redirect_resp = SimpleNamespace(
            status_code=200,
            redirect_count=2,
            url='https://html.example.com/login',
            text='<html>login</html>',
            content=b'<html>login</html>',
        )
        with self.assertRaises(AuthExpiredException):
            JmHtmlClient.require_resp_success_else_raise(redirect_resp, '/user/tester/favorite/albums')

        # 2. 本身请求 /login 发生重定向不误报；正常未重定向 200 响应通过校验
        JmHtmlClient.require_resp_success_else_raise(redirect_resp, '/login')
        ok_resp = SimpleNamespace(
            status_code=200,
            redirect_count=0,
            url='https://html.example.com/album/123',
            text='<html>ok</html>',
            content=b'<html>ok</html>',
            cookies={},
        )
        JmHtmlClient.check_html_auth_expired(ok_resp, '/album/123')
        JmHtmlClient.check_ajax_auth_expired(ok_resp, '/ajax/user_daily_sign')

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
        # 1. 同步 HTML AJAX 走 get_html_ajax -> 401 抛 AuthExpiredException 且不重试；底层 get/post 保持纯净
        sync_401_calls = []

        def sync_401(_m, url, **_kw):
            sync_401_calls.append(url)
            return SimpleNamespace(
                status_code=401,
                redirect_count=0,
                url=url,
                text='Unauthorized',
                content=b'Unauthorized',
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
            hcli_401.get_html_ajax('/ajax/custom', get=True)
        self.assertEqual(len(sync_401_calls), 3)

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

    def test_requests_postman_normalizes_redirect_count_for_html_and_ajax(self):
        from unittest.mock import patch
        import requests
        from jmcomic.common import RequestsPostman, RequestsSessionPostman

        def _make_requests_resp(final_url: str, history_count: int):
            r = requests.Response()
            r.status_code = 200
            r.url = final_url
            r._content = b'<html>login</html>'
            r.history = [requests.Response() for _ in range(history_count)]
            return r

        # 1. RequestsPostman.get / post 自动补齐 redirect_count = len(history)
        postman = RequestsPostman({})
        with patch('requests.get', return_value=_make_requests_resp('https://h1.example.com/login', 1)), \
                patch('requests.post', return_value=_make_requests_resp('https://h1.example.com/login', 2)):
            r_get = postman.get('https://h1.example.com/user/tester/favorite/albums')
            self.assertEqual(r_get.redirect_count, 1)
            r_post = postman.post('https://h1.example.com/ajax/user_daily_sign')
            self.assertEqual(r_post.redirect_count, 2)

            hcli = JmHtmlClient(postman=postman, domain_list=['h1.example.com'], retry_times=1)
            with self.assertRaises(AuthExpiredException):
                hcli.get_jm_html('/user/tester/favorite/albums')
            with self.assertRaises(AuthExpiredException):
                hcli.daily_checkin(daily_id='1')

        # 2. RequestsSessionPostman.get / post 同样补齐 redirect_count
        session_postman = RequestsSessionPostman({})
        with patch.object(session_postman.session, 'get', return_value=_make_requests_resp('https://h1.example.com/login', 1)), \
                patch.object(session_postman.session, 'post', return_value=_make_requests_resp('https://h1.example.com/ok', 0)):
            sr_get = session_postman.get('https://h1.example.com/user/tester/favorite/albums')
            self.assertEqual(sr_get.redirect_count, 1)
            sr_post = session_postman.post('https://h1.example.com/ajax/user_daily_sign')
            self.assertEqual(sr_post.redirect_count, 0)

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
                self.cookies = cffi_requests.Cookies({'AVS': 'old_async_avs'})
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
            self.assertEqual(long_lived._session.cookies['AVS'], 'fresh_async_avs')
            self.assertEqual(long_lived._user_id, '9002')

    def test_login_clears_stale_avs_and_restores_on_failure_sync_and_async(self):
        # 1. 同步 API：发 /login 时旧 AVS 已清除；成功后写入新 AVS；失败时恢复旧 AVS
        seen_cookies_in_login = []

        def sync_api_handler(_m, url, **kwargs):
            seen_cookies_in_login.append(dict(api_cli.get_meta_data('cookies') or {}))
            ts = int(kwargs['headers']['tokenparam'].split(',')[0])
            if kwargs['data']['password'] == 'bad':
                return _make_raw_json_resp(
                    url,
                    {'code': 401, 'data': [], 'errorMsg': '无效的用户名和/或密码!'},
                    status_code=401,
                )
            return _make_raw_json_resp(
                url,
                {'code': 200, 'data': _encrypt_api_data({'uid': 77, 's': 'brand_new_avs'}, ts)},
                status_code=200,
            )

        api_cli = _make_offline_api_client(sync_api_handler, domains=['api.example.com'], retry_times=0)
        api_cli['cookies'] = {'AVS': 'stale_avs', 'keep': '1'}

        # 密码错误：发 /login 时不含 AVS，失败后恢复 stale_avs
        with self.assertRaises(ResponseUnexpectedException):
            api_cli.login('u', 'bad')
        self.assertNotIn('AVS', seen_cookies_in_login[0])
        self.assertEqual(api_cli['cookies']['AVS'], 'stale_avs')

        # 正确密码：发 /login 时不含 AVS，成功后替换为 brand_new_avs
        api_cli.login('u', 'good')
        self.assertNotIn('AVS', seen_cookies_in_login[1])
        self.assertEqual(api_cli['cookies']['AVS'], 'brand_new_avs')
        self.assertEqual(api_cli._user_id, '77')

        # 2. 异步 API：发 /login 时同时清掉 meta_data 与 _session.cookies 里的旧 AVS，失败时恢复
        async_seen = []

        def async_api_handler(_m, url, **kwargs):
            async_seen.append((
                dict(acli.get_meta_data('cookies') or {}),
                dict(acli._session.cookies),
            ))
            ts = int(kwargs['headers']['tokenparam'].split(',')[0])
            if kwargs['data']['password'] == 'bad':
                return _make_raw_json_resp(
                    url,
                    {'code': 401, 'data': [], 'errorMsg': '无效的用户名和/或密码!'},
                    status_code=401,
                )
            return _make_raw_json_resp(
                url,
                {'code': 200, 'data': _encrypt_api_data({'uid': 88, 's': 'async_new_avs'}, ts)},
                status_code=200,
            )

        acli = AsyncJmApiClient(option=JmOption.default(), domain_list=['api.example.com'], retry_times=0)
        acli._session = _DummyAsyncSession(async_api_handler, cookies={'AVS': 'stale_async_avs', 'keep': '1'})
        acli.meta_data['cookies'] = {'AVS': 'stale_async_avs', 'keep': '1'}
        acli._has_setup = True

        async def _run():
            with self.assertRaises(ResponseUnexpectedException):
                await acli.login('u', 'bad')
            self.assertNotIn('AVS', async_seen[0][0])
            self.assertNotIn('AVS', async_seen[0][1])
            self.assertEqual(acli['cookies']['AVS'], 'stale_async_avs')
            self.assertEqual(acli._session.cookies.get('AVS'), 'stale_async_avs')

            await acli.login('u', 'good')
            self.assertNotIn('AVS', async_seen[1][0])
            self.assertNotIn('AVS', async_seen[1][1])
            self.assertEqual(acli['cookies']['AVS'], 'async_new_avs')
            self.assertEqual(acli._session.cookies.get('AVS'), 'async_new_avs')

        asyncio.run(_run())


if __name__ == '__main__':
    unittest.main()
