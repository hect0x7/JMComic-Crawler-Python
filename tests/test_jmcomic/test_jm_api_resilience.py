import asyncio
import base64
import hashlib
import json
import threading
import unittest
from types import SimpleNamespace

from Crypto.Cipher import AES

from jmcomic.jm_async_client import AsyncJmApiClient, AsyncJmHtmlClient
from jmcomic.jm_client_impl import JmApiClient, JmHtmlClient
from jmcomic.jm_config import JmMagicConstants, JmModuleConfig
from jmcomic.jm_entity import JmPhotoDetail
from jmcomic.jm_exception import RequestRetryAllFailException


def _encrypt_api_data(payload: dict, ts: int) -> str:
    raw = json.dumps(payload, ensure_ascii=False).encode('utf-8')
    pad = 16 - (len(raw) % 16)
    raw += bytes([pad]) * pad
    key = hashlib.md5(f'{ts}{JmMagicConstants.APP_DATA_SECRET}'.encode('utf-8')).hexdigest().encode('utf-8')
    return base64.b64encode(AES.new(key, AES.MODE_ECB).encrypt(raw)).decode('ascii')


def _fake_http_resp(url: str, payload: dict, ts: int, status_code: int = 200, redirect_count: int = 0):
    body = json.dumps({'code': 200, 'data': _encrypt_api_data(payload, ts)})
    return SimpleNamespace(
        url=url,
        status_code=status_code,
        redirect_count=redirect_count,
        text=body,
        content=body.encode('utf-8'),
        cookies={},
        json=lambda: json.loads(body),
    )


class TestApiResilience(unittest.TestCase):

    def _clear_fix_token_cache(self):
        cache_attr = '__cache_get_fix_ts_token_tokenparam__'
        orig_cache = getattr(JmModuleConfig, cache_attr, None)
        if hasattr(JmModuleConfig, cache_attr):
            delattr(JmModuleConfig, cache_attr)
        return cache_attr, orig_cache

    def _restore_fix_token_cache(self, cache_attr, orig_cache):
        if orig_cache is None:
            if hasattr(JmModuleConfig, cache_attr):
                delattr(JmModuleConfig, cache_attr)
        else:
            setattr(JmModuleConfig, cache_attr, orig_cache)

    def test_sync_setting_updates_app_version_before_fix_token_cache(self):
        orig_ver = JmMagicConstants.APP_VERSION
        orig_img_domains = list(JmModuleConfig.DOMAIN_IMAGE_LIST)
        cache_attr, orig_cache = self._clear_fix_token_cache()
        seen_tokenparams = []
        try:
            JmMagicConstants.APP_VERSION = '2.1.13'

            class FakePostman:
                def get(self, url, **kwargs):
                    assert 'ts' not in kwargs
                    tokenparam = kwargs['headers']['tokenparam']
                    seen_tokenparams.append((url, tokenparam))
                    ts = int(tokenparam.split(',')[0])
                    if url.endswith('/setting'):
                        return _fake_http_resp(url, {'jm3_version': '2.1.14'}, ts)
                    return _fake_http_resp(
                        url,
                        {'id': 438516, 'name': 'demo', 'series_id': '0', 'series': [], 'tags': '', 'images': ['00001.webp']},
                        ts,
                    )

            client = object.__new__(JmApiClient)
            client.postman = FakePostman()
            client.domain_list = ['good.example']
            client.retry_times = 1
            client.domain_retry_strategy = None
            client._domain_fail_lock = threading.Lock()
            client._domain_fail_count = {}
            client._image_domain_fail_count = {}

            client.setting()
            self.assertEqual('2.1.14', JmMagicConstants.APP_VERSION)
            self.assertFalse(hasattr(JmModuleConfig, cache_attr))

            client.fetch_detail_entity('438516', JmPhotoDetail)
            self.assertTrue(hasattr(JmModuleConfig, cache_attr))
            cached = JmModuleConfig.get_fix_ts_token_tokenparam()
            self.assertTrue(cached[2].endswith(',2.1.14'))
            self.assertEqual(cached, JmModuleConfig.get_fix_ts_token_tokenparam())
            self.assertTrue(seen_tokenparams[0][1].endswith(',2.1.13'))
            self.assertTrue(seen_tokenparams[1][1].endswith(',2.1.14'))
        finally:
            JmMagicConstants.APP_VERSION = orig_ver
            JmModuleConfig.DOMAIN_IMAGE_LIST = orig_img_domains
            self._restore_fix_token_cache(cache_attr, orig_cache)

    def test_async_setting_updates_app_version_before_fix_token_cache(self):
        orig_ver = JmMagicConstants.APP_VERSION
        orig_img_domains = list(JmModuleConfig.DOMAIN_IMAGE_LIST)
        cache_attr, orig_cache = self._clear_fix_token_cache()
        seen_tokenparams = []
        try:
            JmMagicConstants.APP_VERSION = '2.1.13'

            class FakeSession:
                async def get(self, url, **kwargs):
                    assert 'ts' not in kwargs
                    tokenparam = kwargs['headers']['tokenparam']
                    seen_tokenparams.append((url, tokenparam))
                    ts = int(tokenparam.split(',')[0])
                    if url.endswith('/setting'):
                        return _fake_http_resp(url, {'jm3_version': '2.1.14'}, ts)
                    return _fake_http_resp(
                        url,
                        {'id': 438516, 'name': 'demo', 'series_id': '0', 'series': [], 'tags': '', 'images': ['00001.webp']},
                        ts,
                    )

            client = object.__new__(AsyncJmApiClient)
            client._session = FakeSession()
            client._domain_list = ['good.example']
            client._retry_times = 1
            client._domain_fail_count = {}
            client._image_domain_fail_count = {}
            client.meta_data = {}
            client._cache = None

            async def noop_setup():
                return None

            client.setup = noop_setup
            client._ensure_session = noop_setup

            async def run():
                await client.setting()
                self.assertEqual('2.1.14', JmMagicConstants.APP_VERSION)
                self.assertFalse(hasattr(JmModuleConfig, cache_attr))
                await client.fetch_detail_entity('438516', JmPhotoDetail)

            asyncio.run(run())
            self.assertTrue(hasattr(JmModuleConfig, cache_attr))
            cached = JmModuleConfig.get_fix_ts_token_tokenparam()
            self.assertTrue(cached[2].endswith(',2.1.14'))
            self.assertTrue(seen_tokenparams[0][1].endswith(',2.1.13'))
            self.assertTrue(seen_tokenparams[1][1].endswith(',2.1.14'))
        finally:
            JmMagicConstants.APP_VERSION = orig_ver
            JmModuleConfig.DOMAIN_IMAGE_LIST = orig_img_domains
            self._restore_fix_token_cache(cache_attr, orig_cache)

    def test_sync_chapter_empty_images_reuses_retry_and_recovers(self):
        called_urls = []

        class FakePostman:
            def get(self, url, **kwargs):
                assert 'ts' not in kwargs
                called_urls.append(url)
                ts = int(kwargs['headers']['tokenparam'].split(',')[0])
                if 'bad.example' in url:
                    return _fake_http_resp(
                        url,
                        {'id': 438516, 'name': 'demo', 'series_id': '0', 'series': [], 'tags': '', 'images': []},
                        ts,
                    )
                return _fake_http_resp(
                    url,
                    {'id': 438516, 'name': 'demo', 'series_id': '0', 'series': [], 'tags': '', 'images': ['00001.webp', '00002.webp']},
                    ts,
                )

        client = object.__new__(JmApiClient)
        client.postman = FakePostman()
        client.domain_list = ['bad.example', 'good.example']
        client.retry_times = 2
        client.domain_retry_strategy = None
        client._domain_fail_lock = threading.Lock()
        client._domain_fail_count = {}
        client._image_domain_fail_count = {}

        photo = client.fetch_detail_entity('438516', JmPhotoDetail)
        self.assertEqual(
            ['https://bad.example/chapter?id=438516', 'https://good.example/chapter?id=438516'],
            called_urls,
        )
        self.assertEqual(['00001.webp', '00002.webp'], photo.page_arr)
        self.assertEqual(1, client._domain_fail_count.get('bad.example', 0))

    def test_sync_chapter_all_empty_images_raises_retry_all_fail(self):
        called_urls = []

        class FakePostman:
            def get(self, url, **kwargs):
                called_urls.append(url)
                ts = int(kwargs['headers']['tokenparam'].split(',')[0])
                return _fake_http_resp(
                    url,
                    {'id': 438516, 'name': 'demo', 'series_id': '0', 'series': [], 'tags': '', 'images': []},
                    ts,
                )

        client = object.__new__(JmApiClient)
        client.postman = FakePostman()
        client.domain_list = ['d1.example', 'd2.example']
        client.retry_times = 1
        client.domain_retry_strategy = None
        client._domain_fail_lock = threading.Lock()
        client._domain_fail_count = {}
        client._image_domain_fail_count = {}

        with self.assertRaises(RequestRetryAllFailException):
            client.fetch_detail_entity('438516', JmPhotoDetail)
        self.assertEqual(
            ['https://d1.example/chapter?id=438516', 'https://d2.example/chapter?id=438516'],
            called_urls,
        )

    def test_async_chapter_empty_images_reuses_retry_and_recovers(self):
        called_urls = []

        class FakeSession:
            async def get(self, url, **kwargs):
                assert 'ts' not in kwargs
                called_urls.append(url)
                ts = int(kwargs['headers']['tokenparam'].split(',')[0])
                if 'bad.example' in url:
                    return _fake_http_resp(
                        url,
                        {'id': 438516, 'name': 'demo', 'series_id': '0', 'series': [], 'tags': '', 'images': []},
                        ts,
                    )
                return _fake_http_resp(
                    url,
                    {'id': 438516, 'name': 'demo', 'series_id': '0', 'series': [], 'tags': '', 'images': ['00001.webp']},
                    ts,
                )

        client = object.__new__(AsyncJmApiClient)
        client._session = FakeSession()
        client._domain_list = ['bad.example', 'good.example']
        client._retry_times = 2
        client._domain_fail_count = {}
        client._image_domain_fail_count = {}
        client.meta_data = {}
        client._cache = None

        async def noop_setup():
            return None

        client.setup = noop_setup
        client._ensure_session = noop_setup

        photo = asyncio.run(client.fetch_detail_entity('438516', JmPhotoDetail))
        self.assertEqual(
            ['https://bad.example/chapter?id=438516', 'https://good.example/chapter?id=438516'],
            called_urls,
        )
        self.assertEqual(['00001.webp'], photo.page_arr)
        self.assertEqual(1, client._domain_fail_count.get('bad.example', 0))

    def test_legacy_two_arg_raise_if_resp_should_retry_override_still_works(self):
        called = []

        class CustomHtmlClient(JmHtmlClient):
            def raise_if_resp_should_retry(self, resp, is_image):
                called.append(('sync', is_image))
                return super().raise_if_resp_should_retry(resp, is_image)

        class FakePostman:
            def get_meta_data(self, key=None, dv=None):
                return dv

            def get(self, url, **kwargs):
                return SimpleNamespace(url=url, status_code=200, redirect_count=0, text='<html>ok</html>', content=b'<html>ok</html>', cookies={})

        sync_client = object.__new__(CustomHtmlClient)
        sync_client.postman = FakePostman()
        sync_client.domain_list = ['html.example']
        sync_client.retry_times = 1
        sync_client.domain_retry_strategy = None
        sync_client._domain_fail_lock = threading.Lock()
        sync_client._domain_fail_count = {}
        sync_client._image_domain_fail_count = {}

        sync_resp = sync_client.get('/album/438516')
        self.assertEqual(200, sync_resp.status_code)

        class CustomAsyncHtmlClient(AsyncJmHtmlClient):
            def raise_if_resp_should_retry(self, resp, is_image=False):
                called.append(('async', is_image))
                return super().raise_if_resp_should_retry(resp, is_image=is_image)

        class FakeSession:
            async def get(self, url, **kwargs):
                return SimpleNamespace(url=url, status_code=200, redirect_count=0, text='<html>ok</html>', content=b'<html>ok</html>', cookies={})

        async_client = object.__new__(CustomAsyncHtmlClient)
        async_client._session = FakeSession()
        async_client._domain_list = ['html.example']
        async_client._retry_times = 1
        async_client._domain_fail_count = {}
        async_client._image_domain_fail_count = {}
        async_client.meta_data = {}
        async_client._cache = None

        async def noop():
            return None

        async_client.setup = noop
        async_client._ensure_session = noop

        async_resp = asyncio.run(async_client._request_with_retry('/album/438516', get=True))
        self.assertEqual(200, async_resp.status_code)
        self.assertEqual([('sync', False), ('async', False)], called)

    def test_api_raise_if_resp_should_retry_accepts_extra_kwargs(self):
        fake_resp = _fake_http_resp(
            'https://good.example/album?id=438516',
            {'id': 438516, 'name': 'demo'},
            1700000000,
        )
        sync_client = object.__new__(JmApiClient)
        async_client = object.__new__(AsyncJmApiClient)

        self.assertIs(fake_resp, sync_client.raise_if_resp_should_retry(fake_resp, False, ts=1700000000, extra_ctx='ok'))
        self.assertIs(fake_resp, async_client.raise_if_resp_should_retry(fake_resp, is_image=False, ts=1700000000, extra_ctx='ok'))

    def test_decide_headers_and_ts_matches_scramble_with_query_sync_and_async(self):
        from jmcomic import JmCryptoTool, JmMagicConstants, ResponseUnexpectedException

        sync_client = object.__new__(JmApiClient)
        async_client = object.__new__(AsyncJmApiClient)
        urls = (
            '/chapter_view_template',
            '/chapter_view_template/',
            '/chapter_view_template?id=438516&mode=vertical&page=0&app_img_shunt=1&express=off',
        )
        for client in (sync_client, async_client):
            for url in urls:
                kwargs = {}
                ts = client.decide_headers_and_ts(kwargs, url)
                expected_token, expected_param = JmCryptoTool.token_and_tokenparam(
                    ts, secret=JmMagicConstants.APP_TOKEN_SECRET_2
                )
                self.assertEqual(kwargs['headers']['token'], expected_token, url)
                self.assertEqual(kwargs['headers']['tokenparam'], expected_param, url)

        fake_non_json_resp = SimpleNamespace(
            status_code=200,
            url='https://api.example.com/search?search_query=/chapter_view_template',
            text='<html>not json</html>',
        )
        with self.assertRaises(ResponseUnexpectedException):
            JmApiClient.validate_api_resp_for_retry(fake_non_json_resp)


if __name__ == '__main__':
    unittest.main()
