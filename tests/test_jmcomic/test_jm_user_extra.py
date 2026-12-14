import asyncio
import base64
import hashlib
import json
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from Crypto.Cipher import AES
from Crypto.Util.Padding import pad
from curl_cffi.requests import Cookies

from jmcomic import (
    AsyncJmApiClient,
    AsyncJmHtmlClient,
    AuthExpiredException,
    ClientProxyPlugin,
    JmApiClient,
    JmApiResp,
    JmDailyCheckinResp,
    JmHtmlClient,
    JmJsonResp,
    JmMagicConstants,
    JmModuleConfig,
    JmOption,
    JmPageTool,
    JmTrackingPage,
    JmWatchListPage,
    JmcomicException,
    RegularNotMatchException,
    ResponseUnexpectedException,
)
from jmcomic.common import Postman
from test_jmcomic import http_response


WATCHLIST_SINGLE_HTML = '''
<form method="post" id="watch_form">
  <div class="panel panel-default">
    <div class="panel-heading"><div class="pull-left">觀看紀錄</div></div>
    <div class="panel-body">
      <div id="watchlist_album_430371" class="col-xs-3 list-col">
        <div class="thumb-overlay">
          <a href="/album/430371/?series_sort=2">
            <img src="/media/albums/430371_3x4.jpg" class="img-responsive" />
            <div class="image-item-text">Alpha &amp; Beta</div>
          </a>
        </div>
      </div>
      <div id="watchlist_album_422866" class="col-xs-3 list-col">
        <div class="thumb-overlay">
          <a href="/album/422866/">
            <img data-original="/media/albums/422866_3x4.jpg" title="Fallback Title" />
            <div class="image-item-text">Jim&#039;s Story</div>
          </a>
        </div>
      </div>
    </div>
  </div>
</form>
'''

WATCHLIST_PAGED_P1_HTML = WATCHLIST_SINGLE_HTML + '''
<ul class="pagination">
  <li class="active"><span>1</span></li>
  <li><a href="/user/alice/favorite/watchlist?page=2">2</a></li>
</ul>
'''

WATCHLIST_PAGED_P2_HTML = '''
<form method="post" id="watch_form">
  <div id="watchlist_album_100001" class="list-col">
    <a href="/album/100001/">
      <img src="/media/albums/100001_3x4.jpg" />
      <div class="image-item-text">Page Two Album</div>
    </a>
  </div>
</form>
<ul class="pagination">
  <li><a href="/user/alice/favorite/watchlist?page=1">1</a></li>
  <li class="active"><span>2</span></li>
</ul>
'''

TRACKING_EMPTY_HTML = '''
<form method="post" id="watch_form">
  <div class="panel panel-default">
    <div class="panel-heading">
      <div class="pull-left">追蹤連載</div>
      <div class="pull-left m-l-10">總數 : 0 / 450</div>
    </div>
    <div class="panel-body"><div class="row"></div></div>
  </div>
</form>
'''

TRACKING_ITEMS_HTML = '''
<form method="post" id="watch_form">
  <div class="panel panel-default">
    <div class="panel-heading">
      <div class="pull-left">追蹤連載</div>
      <div class="pull-left m-l-10">總數 : 1 / 450</div>
    </div>
    <div class="panel-body">
      <div class="col-xs-3 list-col">
        <div class="thumb-overlay">
          <a href="/album/501000/">
            <img data-src="/media/albums/501000_3x4.jpg" />
            <div class="image-item-text">Tracked &quot;Series&quot;</div>
          </a>
        </div>
      </div>
    </div>
  </div>
</form>
'''

USER_PROFILE_HTML = '''
<div class="header-username">
  <a href="/user/alice">
    <img src="/media/users/avatar.gif" class="header-personal-avatar" />
  </a>
  <div class="header-right-username">@alice</div>
</div>
<div class="header-profile-rows">
  <div class="header-profile-row">
    <div class="header-profile-row-value user-current-title">
      測試稱號
      <!--comment ignored-->
    </div>
    <div class="header-profile-row-name">稱號</div>
  </div>
  <div class="header-profile-row">
    <div class="header-profile-row-value">
      3
      <span class="header-profile-exp">(630/1050)</span>
    </div>
    <div class="header-profile-row-name">等級</div>
  </div>
  <div class="header-profile-row">
    <div class="header-profile-row-value">410</div>
    <div class="header-profile-row-name"><img src="/coin.png"> J Coins</div>
  </div>
</div>
'''

CLOUDFLARE_BLOCK_HTML = '<html><head><title>Just a moment...</title></head><body>Enable JavaScript</body></html>'


def _encrypt_api_data(payload, ts: int) -> str:
    key = hashlib.md5(f'{ts}{JmMagicConstants.APP_DATA_SECRET}'.encode('utf-8')).hexdigest().encode('utf-8')
    raw = json.dumps(payload, ensure_ascii=False).encode('utf-8')
    encrypted = AES.new(key, AES.MODE_ECB).encrypt(pad(raw, AES.block_size))
    return base64.b64encode(encrypted).decode('utf-8')


def _make_api_resp(payload, ts: int = 1700000000, code: int = 200,
                   status_code: int = 200, url: str = 'https://api.example.com/',
                   encrypt: bool = True):
    data = _encrypt_api_data(payload, ts) if encrypt else payload
    return http_response(json.dumps({'code': code, 'data': data}, ensure_ascii=False), url, status_code)


class AccountPostman(Postman):
    def __init__(self, handler):
        super().__init__({})
        self.handler = handler
        self.calls = []

    def get(self, url, **kwargs):
        kwargs = self.before_request(kwargs)
        self.calls.append(('GET', url, kwargs))
        return self.handler('GET', url, kwargs)

    def post(self, url, **kwargs):
        kwargs = self.before_request(kwargs)
        self.calls.append(('POST', url, kwargs))
        return self.handler('POST', url, kwargs)


class AccountSession:
    def __init__(self, handler):
        self.handler = handler
        self.calls = []
        self.cookies = Cookies()
        self.closed = False

    async def get(self, url, **kwargs):
        self.calls.append(('GET', url, kwargs))
        return self.handler('GET', url, kwargs)

    async def post(self, url, **kwargs):
        self.calls.append(('POST', url, kwargs))
        return self.handler('POST', url, kwargs)

    async def close(self):
        self.closed = True


def _extract_ts(kwargs) -> int:
    tokenparam = kwargs['headers']['tokenparam']
    return int(tokenparam.split(',')[0])


class Test_Jm_User_Extra(unittest.TestCase):
    def setUp(self):
        self._orig_auto_update = JmModuleConfig.FLAG_API_CLIENT_AUTO_UPDATE_DOMAIN
        self._orig_require_cookies = JmModuleConfig.FLAG_API_CLIENT_REQUIRE_COOKIES
        self._orig_dump_html = JmModuleConfig.FLAG_DUMP_HTML_ON_REGEX_ERROR
        JmModuleConfig.FLAG_API_CLIENT_AUTO_UPDATE_DOMAIN = False
        JmModuleConfig.FLAG_API_CLIENT_REQUIRE_COOKIES = False
        JmModuleConfig.FLAG_DUMP_HTML_ON_REGEX_ERROR = False

    def tearDown(self):
        JmModuleConfig.FLAG_API_CLIENT_AUTO_UPDATE_DOMAIN = self._orig_auto_update
        JmModuleConfig.FLAG_API_CLIENT_REQUIRE_COOKIES = self._orig_require_cookies
        JmModuleConfig.FLAG_DUMP_HTML_ON_REGEX_ERROR = self._orig_dump_html

    def _new_sync_api(self, handler, retry_times=2):
        postman = AccountPostman(handler)
        client = JmApiClient(postman, domain_list=['api1.example.com', 'api2.example.com'], retry_times=retry_times)
        return client, postman

    def _new_sync_html(self, handler, retry_times=2):
        postman = AccountPostman(handler)
        client = JmHtmlClient(postman, domain_list=['h1.example.com', 'h2.example.com'], retry_times=retry_times)
        return client, postman

    def _new_async_api(self, handler, retry_times=2):
        opt = JmOption.default()
        opt.client.src_dict['impl'] = 'api'
        opt.client.src_dict['domain'] = {'api': ['api1.example.com', 'api2.example.com']}
        opt.client.src_dict['retry_times'] = retry_times
        client = AsyncJmApiClient(opt)
        session = AccountSession(handler)
        client._session = session
        client._has_setup = True
        return client, session

    def _new_async_html(self, handler, retry_times=2):
        opt = JmOption.default()
        opt.client.src_dict['impl'] = 'html'
        opt.client.src_dict['domain'] = {'html': ['h1.example.com', 'h2.example.com']}
        opt.client.src_dict['retry_times'] = retry_times
        client = AsyncJmHtmlClient(opt)
        session = AccountSession(handler)
        client._session = session
        client._has_setup = True
        return client, session

    def test_jm_api_resp_native_bool_and_empty_data_contract(self):
        resp_false = JmApiResp(_make_api_resp(False, encrypt=False), 1700000000)
        self.assertIs(resp_false.res_data, False)
        with self.assertRaises(ResponseUnexpectedException):
            _ = resp_false.model_data

        resp_true = JmApiResp(_make_api_resp(True, encrypt=False), 1700000000)
        self.assertIs(resp_true.res_data, True)

        # /album_sertracking 等接口会在 data 中直接返回明文中文提示字符串
        resp_plain = JmApiResp(_make_api_resp('已取消追蹤!', encrypt=False), 1700000000)
        self.assertEqual(resp_plain.res_data, '已取消追蹤!')
        with self.assertRaises(ResponseUnexpectedException):
            _ = resp_plain.model_data

        bad_resp = JmApiResp(_make_api_resp([], encrypt=False), 1700000000)
        with self.assertRaises(ResponseUnexpectedException):
            _ = bad_resp.res_data

    def test_api_login_jwt_bearer_injection_sync_and_async(self):
        login_calls = {'count': 0}

        def handler(method, url, kwargs):
            ts = _extract_ts(kwargs)
            if url.endswith('/login'):
                login_calls['count'] += 1
                payload = {'uid': '10086', 's': f'avs_{login_calls["count"]}'}
                if login_calls['count'] == 1:
                    payload['jwttoken'] = 'jwt-token-abc'
                return _make_api_resp(payload, ts=ts, url=url)
            return _make_api_resp({'list': ['tagA']}, ts=ts, url=url)

        # Sync
        client, postman = self._new_sync_api(handler)
        client.login('user_a', 'pass_a')
        self.assertEqual(client.jwt_token, 'jwt-token-abc')
        self.assertEqual(client.get_favorite_tags(), ['tagA'])
        self.assertEqual(postman.calls[1][2]['headers']['Authorization'], 'Bearer jwt-token-abc')
        self.assertEqual(postman.calls[1][2]['cookies']['AVS'], 'avs_1')
        # 自定义反代站或非内置域名完整 URL 仍应正常附带 Bearer；直接改 client.jwt_token 立即生效
        client.req_api('http://proxy.example.com:8080/tags_favorite')
        self.assertEqual(postman.calls[-1][2]['headers']['Authorization'], 'Bearer jwt-token-abc')
        client.jwt_token = 'jwt-manual'
        client.req_api('/tags_favorite')
        self.assertEqual(postman.calls[-1][2]['headers']['Authorization'], 'Bearer jwt-manual')
        # 单次请求覆盖不同 AVS 不附带旧 Bearer，且不修改客户端 jwt_token
        client.req_api('/tags_favorite', cookies={'AVS': 'other'})
        self.assertNotIn('Authorization', postman.calls[-1][2]['headers'])
        self.assertEqual(client.jwt_token, 'jwt-manual')
        # Re-login does not send stale Bearer and resets jwt_token when omitted
        client.login('user_a', 'pass_a')
        self.assertNotIn('Authorization', postman.calls[-1][2]['headers'])
        self.assertIsNone(client.jwt_token)

        # Async
        login_calls['count'] = 0

        async def run_async():
            aclient, session = self._new_async_api(handler)
            try:
                await aclient.login('user_a', 'pass_a')
                self.assertEqual(aclient.jwt_token, 'jwt-token-abc')
                self.assertEqual(await aclient.get_favorite_tags(), ['tagA'])
                self.assertEqual(session.calls[1][2]['headers']['Authorization'], 'Bearer jwt-token-abc')
                await aclient.req_api('/tags_favorite', cookies={'AVS': 'other'})
                self.assertNotIn('Authorization', session.calls[-1][2]['headers'])
                self.assertEqual(aclient.jwt_token, 'jwt-token-abc')
                await aclient.login('user_a', 'pass_a')
                self.assertNotIn('Authorization', session.calls[-1][2]['headers'])
                self.assertIsNone(aclient.jwt_token)
            finally:
                await aclient.close()

        asyncio.run(run_async())

    def test_option_auth_syncs_jwt_token_sync_and_async(self):
        option = JmOption.construct({
            'auth': {'username': 'alice', 'password': 'password'},
            'client': {'impl': 'api', 'domain': ['api.example.com']},
        })

        def api_login(_method, url, kwargs):
            data = {'uid': '7001', 's': 'api-session', 'jwttoken': 'api-token'}
            return _make_api_resp(data, ts=_extract_ts(kwargs), url=url)

        def html_login(_method, url, _kwargs):
            return http_response('{"status": 1}', url, cookies={'AVS': 'html-session'})

        api, _ = self._new_sync_api(api_login)
        option.login_with_option_auth(client=api)
        self.assertNotIn('jwt_token', option.deconstruct()['auth'])
        cached = option.build_jm_client()
        self.assertEqual(cached.jwt_token, 'api-token')

        async def run_async():
            html = option.new_jm_async_client(impl='html')
            html._session = AccountSession(html_login)
            html._has_setup = True
            try:
                self.assertEqual(html.jwt_token, 'api-token')
                await option.login_with_option_auth_async(client=html, force=True)
                self.assertFalse(option._is_auth_logged_in(is_api=True))
                self.assertEqual(cached['cookies']['AVS'], 'html-session')
                self.assertIsNone(cached.jwt_token)
            finally:
                await html.close()

            # 切回移动端时无需 force，网页登录态不能跳过 API 登录。
            async_api, _ = self._new_async_api(api_login)
            try:
                await option.login_with_option_auth_async(client=async_api)
                self.assertEqual(cached.jwt_token, 'api-token')
            finally:
                await async_api.close()

        asyncio.run(run_async())
        html, _ = self._new_sync_html(html_login)
        option.sync_client_auth(html)
        option.login_with_option_auth(client=html, force=True)
        self.assertIsNone(option.auth.user_id)
        self.assertIsNone(option.auth.jwt_token)

    def test_api_identity_follows_avs(self):
        option = JmOption.default()
        option.update_auth({'AVS': 'original'}, user_id='7001', jwt_token='api-token')
        other = option.new_jm_client(cookies={'AVS': 'other'})
        self.assertIsNone(other._user_id)
        self.assertIsNone(other.jwt_token)
        async_other = option.new_jm_async_client(cookies={'AVS': 'other'})
        try:
            self.assertIsNone(async_other._user_id)
            self.assertIsNone(async_other.jwt_token)
        finally:
            asyncio.run(async_other.close())

        ClientProxyPlugin.build(option).invoke(proxy_client_key='photo_concurrent_fetcher_proxy')
        proxy = option.build_jm_client()
        self.addCleanup(proxy.executors.shutdown)
        cached = proxy.client
        # 代理对象的属性读写与下标访问统一透传到内层 client，不产生代理层遮蔽
        proxy.jwt_token = 'proxy-manual-token'
        self.assertEqual(cached.jwt_token, 'proxy-manual-token')
        self.assertEqual(proxy.jwt_token, 'proxy-manual-token')
        self.assertNotIn('jwt_token', proxy.__dict__)
        self.assertNotIn('future_dict', cached.__dict__)
        # 直接写 proxy['cookies'] 只更新内层传输层 Cookie，不耦合篡改 jwt_token
        proxy['cookies'] = {'AVS': 'other'}
        self.assertEqual(cached['cookies'], {'AVS': 'other'})
        self.assertEqual(proxy['cookies'], {'AVS': 'other'})
        self.assertEqual(cached.jwt_token, 'proxy-manual-token')
        # 验证代理发出的请求实际使用透传更新后的令牌
        req_kwargs = {}
        proxy.decide_headers_and_ts(req_kwargs, '/tags_favorite')
        self.assertEqual(req_kwargs['headers']['Authorization'], 'Bearer proxy-manual-token')
        # 恢复内层令牌并验证 option.update_cookies / update_auth 透传到代理内层客户端
        option.sync_client_auth(proxy)
        self.assertEqual(cached.jwt_token, 'api-token')
        option.update_cookies({'lang': 'zh'})
        self.assertEqual(cached.jwt_token, 'api-token')
        option.update_cookies({'AVS': 'other'})
        self.assertIsNone(cached._user_id)
        self.assertIsNone(cached.jwt_token)
        self.assertEqual(cached['cookies']['lang'], 'zh')
        # 老配置只提供 cookies 和 user_id 也能复用。
        option.update_auth({'AVS': 'legacy'}, user_id='7002')
        self.assertTrue(option._is_auth_logged_in(is_api=True))
        self.assertIsNone(cached.jwt_token)

    def test_format_retry_kwargs_masks_session_headers_sync_and_async(self):
        bearer = 'Bearer example.jwt.signature'
        headers = {'Authorization': bearer, 'Cookie': 'AVS=secret-cookie', 'X-Test': 'visible'}
        cookies = {'AVS': 'secret-session'}
        retry_logs = []

        def handler(_method, url, _kwargs):
            status = 500 if urlsplit(url).hostname == 'api1.example.com' else 200
            return _make_api_resp(True, status_code=status, url=url, encrypt=False)

        def capture_log(topic, message, _error=None):
            if topic == 'req.retry':
                retry_logs.append(message)

        async def run_async():
            client, _ = self._new_async_api(handler)
            try:
                await client.req_api('/album_sertracking', headers=headers, cookies=cookies)
            finally:
                await client.close()

        sync_client, postman = self._new_sync_api(handler)
        with patch.object(JmModuleConfig, 'FLAG_ENABLE_JM_LOG', True), \
                patch.object(JmModuleConfig, 'EXECUTOR_LOG', capture_log):
            sync_client.req_api('/album_sertracking', headers=headers, cookies=cookies)
            asyncio.run(run_async())

        self.assertEqual(len(retry_logs), 2)
        for log in retry_logs:
            self.assertIn("'Authorization': '***'", log)
            self.assertIn("'Cookie': '***'", log)
            self.assertIn("'X-Test': 'visible'", log)
            self.assertNotIn('secret', log)
        # 遮蔽只作用于日志副本，实际重试请求仍携带原始请求头
        self.assertEqual(postman.calls[-1][2]['headers']['Authorization'], bearer)
        self.assertEqual(postman.calls[-1][2]['cookies']['AVS'], 'secret-session')

        plain_kwargs = {'headers': {'X-Test': 'visible'}}
        self.assertIs(JmApiClient._format_retry_kwargs('https://api.example.com/album', plain_kwargs), plain_kwargs)
        self.assertEqual(JmApiClient._format_retry_kwargs('https://api.example.com/login', plain_kwargs), '#login_form#')

    def test_like_album_four_quadrants_and_no_retry(self):
        # Sync & Async API (accepts status='success' and 'ok', raises on failure, retry_times=0)
        def api_handler(method, url, kwargs):
            ts = _extract_ts(kwargs)
            aid = kwargs['data']['id']
            if aid == '999999':
                raise OSError('network down')
            if aid == '888888':
                return _make_api_resp({'code': 200, 'status': 'fail', 'msg': '点赞失败'}, ts=ts, url=url)
            return _make_api_resp({'code': 200, 'status': 'success', 'msg': '感謝您的投票'}, ts=ts, url=url)

        sync_api, pm_api = self._new_sync_api(api_handler, retry_times=3)
        resp = sync_api.like_album('JM430371')
        self.assertIsInstance(resp, JmApiResp)
        self.assertEqual(pm_api.calls[0][0], 'POST')
        self.assertTrue(pm_api.calls[0][1].endswith('/like'))
        self.assertEqual(pm_api.calls[0][2]['data'], {'id': '430371'})
        with self.assertRaises(ResponseUnexpectedException):
            sync_api.like_album(888888)
        before_err = len(pm_api.calls)
        with self.assertRaises(JmcomicException):
            sync_api.like_album(999999)
        self.assertEqual(len(pm_api.calls) - before_err, 1)

        async def run_async_api():
            client, session = self._new_async_api(api_handler, retry_times=3)
            try:
                aresp = await client.like_album('https://18comic.ink/album/430371/')
                self.assertIsInstance(aresp, JmApiResp)
                self.assertEqual(session.calls[0][2]['data'], {'id': '430371'})
            finally:
                await client.close()

        asyncio.run(run_async_api())

        # Sync & Async HTML (real /ajax/vote_album JSON without status field, auth redirect, retry_times=0)
        def html_handler(method, url, kwargs):
            aid = kwargs['data']['album_id']
            if aid == '999999':
                raise OSError('timeout')
            if aid == '777777':
                return http_response('<html>login</html>', url='https://h1.example.com/login', redirect_count=1)
            if aid == '888888':
                return http_response(json.dumps({'status': 0, 'msg': '<div></button>投票失败</div>'}), url=url)
            body = {'msg': '評價成功 !', 'likes': None, 'debug': '', 'construct': ''}
            return http_response(json.dumps(body), url)

        sync_html, pm_html = self._new_sync_html(html_handler, retry_times=3)
        hresp = sync_html.like_album('JM430371')
        self.assertIsInstance(hresp, JmJsonResp)
        self.assertEqual(pm_html.calls[0][2]['data'], {'album_id': '430371', 'vote': 'likes'})
        with self.assertRaises(AuthExpiredException):
            sync_html.like_album(777777)
        with self.assertRaises(ResponseUnexpectedException):
            sync_html.like_album(888888)
        before_err = len(pm_html.calls)
        with self.assertRaises(JmcomicException):
            sync_html.like_album(999999)
        self.assertEqual(len(pm_html.calls) - before_err, 1)

        async def run_async_html():
            client, _ = self._new_async_html(html_handler, retry_times=3)
            try:
                self.assertIsInstance(await client.like_album(430371), JmJsonResp)
            finally:
                await client.close()

        asyncio.run(run_async_html())

    def test_watch_list_and_delete_four_quadrants(self):
        # API watch_list + watch_list_gen + delete_watch_list
        def api_handler(method, url, kwargs):
            ts = _extract_ts(kwargs)
            if method == 'GET' and '/watch_list' in url:
                page = kwargs['params']['page'] if 'params' in kwargs else int(url.split('page=')[1])
                if page == 1:
                    items = [{'id': str(1000 + i), 'name': f'Book {i}'} for i in range(20)]
                    return _make_api_resp({'list': items, 'total': 22}, ts=ts, url=url)
                items = [{'id': '2001', 'name': 'Book 21'}, {'id': '2002', 'name': 'Book 22'}]
                return _make_api_resp({'list': items, 'total': 22}, ts=ts, url=url)
            if method == 'POST' and url.endswith('/watch_list'):
                if kwargs['data']['id'] == '999999':
                    raise OSError('no retry')
                if kwargs['data']['id'] == '401401':
                    return _make_api_resp({'type': 'auth_fail'}, ts=ts, code=401, status_code=401, url=url)
                if kwargs['data']['id'] == '888888':
                    return _make_api_resp({'status': 0, 'msg': '刪除失敗'}, ts=ts, url=url)
                return _make_api_resp({'status': 1, 'msg': '刪除成功'}, ts=ts, url=url)
            raise AssertionError(f'unexpected {method} {url}')

        sync_api, pm_api = self._new_sync_api(api_handler, retry_times=2)
        pages = list(sync_api.watch_list_gen())
        self.assertEqual([len(p) for p in pages], [20, 2])
        self.assertIsInstance(pages[0], JmWatchListPage)
        self.assertEqual(pages[0].page_count, 2)
        del_resp = sync_api.delete_watch_list('JM430371')
        self.assertIsInstance(del_resp, JmApiResp)
        self.assertEqual(del_resp.res_data, {'status': 1, 'msg': '刪除成功'})
        self.assertEqual(pm_api.calls[-1][2]['data'], {'id': '430371'})
        with self.assertRaises(ResponseUnexpectedException):
            sync_api.delete_watch_list(888888)
        with self.assertRaises(AuthExpiredException):
            sync_api.delete_watch_list(401401)
        before_err = len(pm_api.calls)
        with self.assertRaises(JmcomicException):
            sync_api.delete_watch_list(999999)
        self.assertEqual(len(pm_api.calls) - before_err, 1)

        async def run_async_api():
            client, _ = self._new_async_api(api_handler, retry_times=2)
            try:
                apages = [p async for p in client.watch_list_gen()]
                self.assertEqual([len(p) for p in apages], [20, 2])
                adel_resp = await client.delete_watch_list('JM430371')
                self.assertEqual(adel_resp.res_data, {'status': 1, 'msg': '刪除成功'})
            finally:
                await client.close()

        asyncio.run(run_async_api())

        # HTML watch_list (single page vs paged vs block page) + delete_watch_list
        mode = {'paged': False, 'block': False}

        def html_handler(method, url, kwargs):
            if method == 'GET':
                if mode['block']:
                    return http_response(CLOUDFLARE_BLOCK_HTML, url=url)
                if mode['paged']:
                    html = WATCHLIST_PAGED_P2_HTML if 'page=2' in url else WATCHLIST_PAGED_P1_HTML
                    return http_response(html, url)
                return http_response(WATCHLIST_SINGLE_HTML, url=url)
            if method == 'POST' and url.endswith('/ajax/remove_album_playlist'):
                vid = kwargs['data']['video_id']
                if vid == '999999':
                    raise OSError('no retry')
                if vid == '401401':
                    msg = '<div class="alert"><button>×</button>請登入刪除圖片從您最喜愛的清單！</div>'
                    return http_response(json.dumps({'status': 0, 'msg': msg}), url=url)
                return http_response(json.dumps({'status': 1, 'msg': '已移除'}), url=url)
            raise AssertionError(f'unexpected {method} {url}')

        sync_html, pm_html = self._new_sync_html(html_handler, retry_times=2)
        sync_html._username = 'alice'
        single_pages = list(sync_html.watch_list_gen())
        self.assertEqual(len(single_pages), 1)
        self.assertEqual(list(single_pages[0].iter_id()), ['430371', '422866'])
        self.assertEqual(single_pages[0][0][1]['name'], 'Alpha & Beta')
        self.assertEqual(single_pages[0][1][1]['name'], "Jim's Story")
        # Direct page=2 on single-page HTML returns empty page instead of duplicating page 1
        self.assertEqual(len(sync_html.watch_list(page=2)), 0)

        mode['paged'] = True
        paged_pages = list(sync_html.watch_list_gen())
        self.assertEqual([list(p.iter_id()) for p in paged_pages], [['430371', '422866'], ['100001']])

        mode['block'] = True
        with self.assertRaises(RegularNotMatchException):
            sync_html.watch_list()
        mode['block'] = False

        hdel = sync_html.delete_watch_list('JM430371')
        self.assertIsInstance(hdel, JmJsonResp)
        self.assertEqual(pm_html.calls[-1][2]['data'], {'video_id': '430371', 'list': 'watchlist'})
        with self.assertRaises(AuthExpiredException):
            sync_html.delete_watch_list(401401)
        before_err = len(pm_html.calls)
        with self.assertRaises(JmcomicException):
            sync_html.delete_watch_list(999999)
        self.assertEqual(len(pm_html.calls) - before_err, 1)

        async def run_async_html():
            client, session = self._new_async_html(html_handler, retry_times=2)
            client._username = 'alice'
            try:
                apages = [p async for p in client.watch_list_gen()]
                self.assertEqual([list(p.iter_id()) for p in apages], [['430371', '422866'], ['100001']])
                await client.delete_watch_list('JM430371')
                self.assertEqual(session.calls[-1][2]['data'], {'video_id': '430371', 'list': 'watchlist'})
            finally:
                await client.close()

        asyncio.run(run_async_html())

    def test_html_account_list_redirects_distinguish_empty_auth_and_challenge(self):
        # 正常越界跳回的页面也会加载 Cloudflare 的通用脚本。
        fallback = """<html><script>c.src='/cdn-cgi/challenge-platform/scripts/jsd/main.js';</script></html>"""
        scenarios = (
            ('/', None, fallback),
            ('/login', AuthExpiredException, '<html>Login</html>'),
            ('/albums', RegularNotMatchException, CLOUDFLARE_BLOCK_HTML),
        )
        for method_name, page_type in (('watch_list', JmWatchListPage), ('album_tracking', JmTrackingPage)):
            for final_path, error, body in scenarios:
                with self.subTest(method=method_name, final_path=final_path):
                    resp = http_response(body, f'https://h1.example.com{final_path}', redirect_count=1)
                    sync_client, _ = self._new_sync_html(lambda _m, _u, _kw: resp)
                    sync_method = getattr(sync_client, method_name)
                    if error is not None:
                        with self.assertRaises(error):
                            sync_method(page=2, username='alice')
                        continue
                    page = sync_method(page=2, username='alice')
                    self.assertIsInstance(page, page_type)
                    self.assertEqual((page.content, page.total, page.page_number, page.has_next_page),
                                     ([], 0, 2, False))

    def test_html_tracking_page_count_prefers_total(self):
        pagination = '<ul class="pagination"><li><a href="?page=2">2</a></li></ul>'
        html = TRACKING_ITEMS_HTML.replace('總數 : 1', '總數 : 81') + pagination
        page = JmPageTool.parse_html_to_album_tracking(html, 1)
        self.assertEqual((page.total, page.page_count), (81, 5))

        html = html.replace('總數 : 81 / 450', '')
        page = JmPageTool.parse_html_to_album_tracking(html, 1)
        self.assertEqual((page.total, page.page_count), (1, 2))

    def test_album_tracking_is_tracked_and_toggle(self):
        state = {'empty': True}

        def api_handler(method, url, kwargs):
            ts = _extract_ts(kwargs)
            if url.endswith('/album_tracking'):
                if state['empty']:
                    return _make_api_resp({'totalCnt': '0'}, ts=ts, url=url)
                return _make_api_resp({'item': [{'id': '501000', 'name': 'Series A'}], 'totalCnt': '1'}, ts=ts, url=url)
            if '/album_sertracking' in url and method == 'GET':
                # 同步客户端透传 params，异步客户端把 params 拼进 URL 查询串
                query = kwargs['params'] if 'params' in kwargs else {
                    k: v[0] for k, v in parse_qs(urlsplit(url).query).items()}
                return _make_api_resp(query == {'id': '501000'} and not state['empty'],
                                      ts=ts, encrypt=False, url=url)
            if '/album_sertracking' in url and method == 'POST':
                if kwargs['data']['id'] == '999999':
                    raise OSError('no retry')
                return _make_api_resp('已取消追蹤!', ts=ts, encrypt=False, url=url)
            raise AssertionError(f'unexpected {method} {url}')

        sync_api, pm_api = self._new_sync_api(api_handler, retry_times=2)
        empty_page = sync_api.album_tracking()
        self.assertIsInstance(empty_page, JmTrackingPage)
        self.assertEqual(len(empty_page), 0)
        self.assertEqual(empty_page.total, 0)
        self.assertIs(sync_api.is_album_tracked('JM501000'), False)

        state['empty'] = False
        pages = list(sync_api.album_tracking_gen())
        self.assertEqual(len(pages), 1)
        self.assertEqual(list(pages[0].iter_id()), ['501000'])
        self.assertIs(sync_api.is_album_tracked(501000), True)
        self.assertIs(sync_api.is_album_tracked(430371), False)
        tresp = sync_api.toggle_album_tracking('JM501000')
        self.assertIsInstance(tresp, JmApiResp)
        before_err = len(pm_api.calls)
        with self.assertRaises(JmcomicException):
            sync_api.toggle_album_tracking(999999)
        self.assertEqual(len(pm_api.calls) - before_err, 1)

        async def run_async_api():
            client, _ = self._new_async_api(api_handler, retry_times=2)
            try:
                self.assertIs(await client.is_album_tracked(501000), True)
            finally:
                await client.close()

        asyncio.run(run_async_api())

        # HTML album_tracking + NotImplementedError for API-only methods
        html_body = {'html': TRACKING_EMPTY_HTML}
        sync_html, _ = self._new_sync_html(lambda m, u, kw: http_response(html_body['html'], url=u))
        sync_html._username = 'alice'
        self.assertEqual(len(sync_html.album_tracking()), 0)
        html_body['html'] = TRACKING_ITEMS_HTML
        tpage = sync_html.album_tracking()
        self.assertEqual(list(tpage.iter_id()), ['501000'])
        self.assertEqual(tpage[0][1]['name'], 'Tracked "Series"')
        self.assertEqual(tpage.total, 1)
        self.assertEqual(len(sync_html.album_tracking(page=2)), 0)

        html_body['html'] = CLOUDFLARE_BLOCK_HTML
        with self.assertRaises(RegularNotMatchException):
            sync_html.album_tracking()

        with self.assertRaisesRegex(NotImplementedError, 'impl="api"'):
            sync_html.is_album_tracked(430371)
        with self.assertRaisesRegex(NotImplementedError, 'impl="api"'):
            sync_html.toggle_album_tracking(430371)

        async def run_async_html():
            html_body['html'] = TRACKING_ITEMS_HTML
            client, _ = self._new_async_html(lambda m, u, kw: http_response(html_body['html'], url=u))
            client._username = 'alice'
            try:
                self.assertEqual(list((await client.album_tracking()).iter_id()), ['501000'])
            finally:
                await client.close()

        asyncio.run(run_async_html())

    def test_get_user_profile_strips_passwords_four_quadrants(self):
        api_profile_payload = {
            'nickName': 'demo',
            'password': 'secret_value',
            'password_confirm': 'secret_value',
            'city': 'Tokyo',
            'status': '0',
        }

        def api_handler(method, url, kwargs):
            return _make_api_resp(api_profile_payload, ts=_extract_ts(kwargs), url=url)

        sync_api, pm_api = self._new_sync_api(api_handler)
        with self.assertRaises(JmcomicException):
            sync_api.get_user_profile()
        sync_api._user_id = '10086'
        prof = sync_api.get_user_profile()
        self.assertEqual(prof['nickName'], 'demo')
        self.assertEqual(prof['city'], 'Tokyo')
        self.assertNotIn('password', prof)
        self.assertNotIn('password_confirm', prof)
        self.assertTrue(pm_api.calls[0][1].endswith('/useredit/10086'))

        async def run_async_api():
            client, _ = self._new_async_api(api_handler)
            client._user_id = '10086'
            try:
                aprof = await client.get_user_profile()
                self.assertNotIn('password', aprof)
                self.assertNotIn('password_confirm', aprof)
                self.assertEqual(aprof['nickName'], 'demo')
            finally:
                await client.close()

        asyncio.run(run_async_api())

        # HTML profile
        html_state = {'html': USER_PROFILE_HTML}
        sync_html, _ = self._new_sync_html(lambda m, u, kw: http_response(html_state['html'], url=u))
        hprof = sync_html.get_user_profile(username='alice')
        self.assertEqual(hprof['username'], 'alice')
        self.assertEqual(hprof['avatar'], '/media/users/avatar.gif')
        self.assertEqual(hprof['title'], '測試稱號')
        self.assertEqual(hprof['exp'], '(630/1050)')
        self.assertEqual(hprof['rows']['J Coins'], '410')

        html_state['html'] = CLOUDFLARE_BLOCK_HTML
        with self.assertRaises(RegularNotMatchException):
            sync_html.get_user_profile(username='alice')

    def test_daily_checkin_makeup_date_and_no_retry(self):
        def api_handler(method, url, kwargs):
            ts = _extract_ts(kwargs)
            if kwargs['data'].get('daily_id') == 'err':
                raise OSError('no retry')
            return _make_api_resp({'msg': '補簽成功！獲得經驗'}, ts=ts, url=url)

        sync_api, pm_api = self._new_sync_api(api_handler, retry_times=3)
        res = sync_api.daily_checkin(daily_id='72', user_id='10086', date='2026-12-01')
        self.assertEqual(res.code, JmDailyCheckinResp.CODE_SUCCESS)
        self.assertEqual(pm_api.calls[0][2]['data'], {'user_id': '10086', 'daily_id': '72', 'date': '2026-12-01'})
        before_err = len(pm_api.calls)
        with self.assertRaises(JmcomicException):
            sync_api.daily_checkin(daily_id='err', user_id='10086', date='2026-12-01')
        self.assertEqual(len(pm_api.calls) - before_err, 1)

        # HTML rejects date parameter without network call
        sync_html, pm_html = self._new_sync_html(lambda m, u, kw: http_response('{}', url=u))
        with self.assertRaisesRegex(NotImplementedError, 'impl="api"'):
            sync_html.daily_checkin(daily_id='72', date='2026-12-01')
        self.assertEqual(len(pm_html.calls), 0)

    def test_delete_comment_and_favorite_tags_api_only(self):
        def api_handler(method, url, kwargs):
            ts = _extract_ts(kwargs)
            if url.endswith('/comment_delete'):
                if kwargs['data']['comment_id'] == '999999':
                    raise OSError('no retry')
                return _make_api_resp({'status': 'ok', 'msg': '刪除成功'}, ts=ts, url=url)
            if url.endswith('/tags_favorite'):
                return _make_api_resp({'list': ['純愛', '漢化']}, ts=ts, url=url)
            if url.endswith('/tags_favorite_update'):
                if kwargs['data']['tags'] == 'boom':
                    raise OSError('no retry')
                return _make_api_resp({'status': 'ok', 'msg': '更新成功'}, ts=ts, url=url)
            raise AssertionError(f'unexpected {method} {url}')

        sync_api, pm_api = self._new_sync_api(api_handler, retry_times=3)
        sync_api.delete_comment(9527, 'JM430371')
        self.assertEqual(pm_api.calls[-1][2]['data'], {'comment_id': '9527', 'aid': '430371'})
        sync_api.delete_comment(9527)
        self.assertEqual(pm_api.calls[-1][2]['data'], {'comment_id': '9527'})
        before_err = len(pm_api.calls)
        with self.assertRaises(JmcomicException):
            sync_api.delete_comment(999999)
        self.assertEqual(len(pm_api.calls) - before_err, 1)

        self.assertEqual(sync_api.get_favorite_tags(), ['純愛', '漢化'])
        sync_api.update_favorite_tags(['純愛', '漢化'], action='add')
        self.assertEqual(pm_api.calls[-1][2]['data'], {'type': 'add', 'tags': '純愛,漢化'})
        sync_api.update_favorite_tags('純愛', action='remove')
        self.assertEqual(pm_api.calls[-1][2]['data'], {'type': 'remove', 'tags': '純愛'})
        with self.assertRaises(JmcomicException):
            sync_api.update_favorite_tags('純愛', action='invalid')
        with self.assertRaises(JmcomicException):
            sync_api.update_favorite_tags([], action='add')
        before_err = len(pm_api.calls)
        with self.assertRaises(JmcomicException):
            sync_api.update_favorite_tags('boom', action='add')
        self.assertEqual(len(pm_api.calls) - before_err, 1)

        async def run_async_api():
            client, session = self._new_async_api(api_handler, retry_times=3)
            try:
                await client.delete_comment(9527, 'JM430371')
                self.assertEqual(session.calls[-1][2]['data'], {'comment_id': '9527', 'aid': '430371'})
                self.assertEqual(await client.get_favorite_tags(), ['純愛', '漢化'])
                await client.update_favorite_tags(['純愛'], action='remove')
                self.assertEqual(session.calls[-1][2]['data'], {'type': 'remove', 'tags': '純愛'})
            finally:
                await client.close()

        asyncio.run(run_async_api())

        # HTML raises NotImplementedError for all API-only user methods
        sync_html, _ = self._new_sync_html(lambda m, u, kw: http_response('{}', url=u))
        for call in (
            lambda: sync_html.delete_comment(1),
            lambda: sync_html.get_favorite_tags(),
            lambda: sync_html.update_favorite_tags('tag'),
        ):
            with self.assertRaisesRegex(NotImplementedError, 'impl="api"'):
                call()


if __name__ == '__main__':
    unittest.main()
