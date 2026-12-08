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
from jmcomic.jm_async_client import AsyncJmApiClient, AsyncJmHtmlClient


def _encrypt_api_data(payload: dict, ts: int) -> str:
    raw = json.dumps(payload, ensure_ascii=False).encode('utf-8')
    pad = 16 - (len(raw) % 16)
    raw += bytes([pad]) * pad
    key = hashlib.md5(f'{ts}{JmMagicConstants.APP_DATA_SECRET}'.encode('utf-8')).hexdigest().encode('utf-8')
    return base64.b64encode(AES.new(key, AES.MODE_ECB).encrypt(raw)).decode('ascii')


def _make_raw_json_resp(url: str, body_dict: dict, status_code: int = 200):
    text = json.dumps(body_dict, ensure_ascii=False)
    return SimpleNamespace(
        url=url,
        status_code=status_code,
        text=text,
        content=text.encode('utf-8'),
        request=SimpleNamespace(url=url),
        json=lambda: json.loads(text),
    )


class _DummyPostman:
    def __init__(self, handler):
        self._handler = handler
        self.meta_data = {'cookies': {'AVS': 'dummy'}}

    def get_meta_data(self, key=None, dv=None):
        if key is None:
            return self.meta_data
        return self.meta_data.get(key, dv)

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
    def __init__(self, handler):
        self._handler = handler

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

        # 2. 本身请求 /login 发生重定向不误报
        JmHtmlClient.require_resp_success_else_raise(redirect_resp, '/login')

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

    def test_sync_client_auth_and_login_with_option_auth_refresh_existing_clients(self):
        from unittest.mock import patch

        # 1. 同步独立客户端：login_with_option_auth(force=True, client=old_client) 原地刷新
        opt = JmOption.construct({
            'auth': {'username': 'sync_u', 'password': 'sync_p', 'cookies': {'AVS': 'old_avs'}},
            'client': {'impl': 'api', 'domain': ['api.example.com']},
        })

        def fake_sync_login(cli_self, u, p, *args, **kwargs):
            cli_self['cookies'] = {'AVS': 'fresh_sync_avs'}
            cli_self._username = u
            cli_self._user_id = '8001'

        with patch.object(JmApiClient, 'after_init', lambda s: None), \
                patch.object(JmApiClient, 'login', fake_sync_login):
            old_cli = opt.new_jm_client()
            another_cli = opt.new_jm_client()
            self.assertEqual(old_cli['cookies']['AVS'], 'old_avs')
            self.assertIsNone(old_cli._user_id)

            opt.login_with_option_auth(force=True, client=old_cli)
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

        # 2. 异步长驻客户端：原地刷新 meta_data 与已打开 _session.cookies，且无需显式传 impl
        async_opt = JmOption.construct({
            'auth': {'username': 'async_u', 'password': 'async_p', 'cookies': {'AVS': 'old_async_avs'}},
            'client': {'impl': 'html', 'domain': ['html.example.com']},
        })
        login_impls = []

        async def fake_async_api_login(cli_self, u, p, *args, **kwargs):
            login_impls.append(cli_self.client_key)
            cli_self['cookies'] = {'AVS': 'fresh_async_avs'}
            cli_self._username = u
            cli_self._user_id = '9002'

        class _FakeCookieSession:
            def __init__(self):
                self.cookies = {'AVS': 'old_async_avs'}

            async def close(self):
                pass

        with patch.object(AsyncJmApiClient, 'login', fake_async_api_login):
            async def _run():
                # 即使 option.client.impl='html'，传入 API 客户端应自动推断 impl='api'
                long_lived = async_opt.new_jm_async_client(impl='api')
                long_lived._session = _FakeCookieSession()
                await async_opt.login_with_option_auth_async(force=True, client=long_lived)
                return long_lived

            long_lived = asyncio.run(_run())
            self.assertEqual(login_impls, ['async_api'])
            self.assertEqual(long_lived['cookies']['AVS'], 'fresh_async_avs')
            self.assertEqual(long_lived._session.cookies['AVS'], 'fresh_async_avs')
            self.assertEqual(long_lived._user_id, '9002')


if __name__ == '__main__':
    unittest.main()
