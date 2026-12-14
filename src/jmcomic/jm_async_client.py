"""
异步 jmcomic 客户端模块

对标同步端的 jm_client_impl.py，统一提供：
- AbstractAsyncJmClient：异步客户端公共抽象基类
- AsyncJmHtmlClient：禁漫网页端异步客户端
- AsyncJmApiClient：禁漫移动端异步 API 客户端
"""
from __future__ import annotations

import asyncio
import json
from copy import deepcopy
from functools import wraps
from typing import Any, Sequence
from urllib.parse import urlencode, urlsplit

from curl_cffi import requests as curl_requests
from curl_cffi.requests import AsyncSession

from .jm_client_impl import AbstractJmClient, JmApiClient, JmHtmlClient
from .jm_client_interface import (
    JmResp, JmJsonResp, JmApiResp, JmImageResp,
    JmAlbumCommentResp, JmDailyCheckinResp, AsyncJmcomicClient,
)
from .jm_config import JmModuleConfig, JmMagicConstants, time_stamp, jm_log
from .jm_entity import (
    DetailEntity, JmAlbumDetail, JmPhotoDetail, JmSearchPage, JmCategoryPage,
    JmWeekPage, JmSerializationPage, JmFavoritePage, DetailType, JmAlbumCommentPage,
    JmTrackingPage, JmWatchListPage,
)
from .jm_exception import JmcomicException, RequestRetryAllFailException
from .jm_option import JmOption
from .jm_toolkit import (
    JmcomicText, JmCryptoTool, JmApiAdaptTool, JmPageTool,
    ExceptionTool, PatternTool,
)


class AbstractAsyncJmClient(AsyncJmcomicClient):
    """
    异步客户端公共抽象基类，对标同步端的 AbstractJmClient。
    """

    client_key = '__just_for_placeholder_do_not_use_me__'
    domain_config_key: str = ''
    func_to_cache: list[str] = []
    option: JmOption | None = None
    _username: str | None
    _user_id: str | None
    jwt_token: str | None
    _setup_lock: asyncio.Lock | None = None
    _setup_lock_loop: asyncio.AbstractEventLoop | None = None

    @staticmethod
    def _wrap_cache_method(func):
        @wraps(func)
        async def cache_wrapper(self, *args, **kwds):
            cache = self._cache
            if cache is None:
                return await func(self, *args, **kwds)

            key = (args, tuple(kwds.items())) if kwds else args
            sentinel = object()
            result = cache.get(key, sentinel)
            if result is not sentinel:
                return deepcopy(result) if isinstance(result, DetailEntity) else result

            result = await func(self, *args, **kwds)
            cache[key] = deepcopy(result) if isinstance(result, DetailEntity) else result
            return result

        return cache_wrapper

    def __init_subclass__(cls, **kwargs):
        super().__init_subclass__(**kwargs)
        cls._setup_lock = None
        cls._setup_lock_loop = None
        for func_name in cls.func_to_cache:
            func = cls.__dict__.get(func_name)
            if func is not None:
                setattr(cls, func_name, cls._wrap_cache_method(func))

    def __init__(self, option: JmOption, max_clients=None, domain_list=None, **kwargs):
        if 'domain_retry_strategy' in kwargs:
            raise TypeError('Async client does not support domain_retry_strategy')

        self.option = option
        self.meta_data: dict = deepcopy(option.client.postman.meta_data.src_dict)
        if kwargs:
            self.meta_data.update(kwargs)
        merged_cookies = option.resolve_auth_cookies(kwargs.get('cookies'))
        if merged_cookies is not None:
            self.meta_data['cookies'] = merged_cookies
        self._domain_list = self._resolve_domain_list(domain_list)
        self._retry_times = option.client.retry_times if option.client.retry_times is not None else 5
        self._timeout = option.client.get('timeout', 30) or 30
        if max_clients:
            self._max_clients_hint = int(max_clients)
        else:
            self._max_clients_hint = int(option.download.threading.image or 10)

        self._session: AsyncSession | None = None
        self._session_lock: asyncio.Lock | None = None
        self._session_lock_loop: asyncio.AbstractEventLoop | None = None
        self._cache: dict | None = None
        # 主站域名与图床 CDN 域名的请求失败次数统计，分别用于接口轮询与图片切节点重试
        self._domain_fail_count: dict[str, int] = {}
        self._image_domain_fail_count: dict[str, int] = {}
        self._username: str | None = option.auth.get('username')
        self._user_id, self.jwt_token = option._resolve_api_identity(kwargs.get('cookies'))
        self._has_setup = False

    @classmethod
    def _get_setup_lock(cls) -> asyncio.Lock:
        loop = asyncio.get_running_loop()
        if cls._setup_lock is None or cls._setup_lock_loop is not loop:
            cls._setup_lock = asyncio.Lock()
            cls._setup_lock_loop = loop
        return cls._setup_lock

    def _get_session_lock(self) -> asyncio.Lock:
        loop = asyncio.get_running_loop()
        if self._session_lock is None or self._session_lock_loop is not loop:
            self._session_lock = asyncio.Lock()
            self._session_lock_loop = loop
        return self._session_lock

    # ======================================================================
    # 域名管理
    # ======================================================================

    @staticmethod
    def _normalize_domain_list(domain_list) -> list[str]:
        if isinstance(domain_list, str):
            return [domain.strip() for domain in domain_list.splitlines() if domain.strip()]

        if isinstance(domain_list, Sequence):
            result = []
            for domain in domain_list:
                if not isinstance(domain, str):
                    raise TypeError(f'domain must be str, got {type(domain)}')
                domain = domain.strip()
                if domain:
                    result.append(domain)
            return result

        raise TypeError('domain_list must be str, Sequence[str], or None')

    def _default_domain_list(self) -> list[str]:
        raise NotImplementedError

    def _resolve_domain_list(self, domain_list=None) -> list[str]:
        if domain_list is None:
            domain = self.option.client.domain
            domain_list = domain.get(self.domain_config_key, []) if hasattr(domain, 'get') else domain

        if domain_list is not None:
            resolved = self._normalize_domain_list(domain_list)
            if resolved:
                return resolved

        return self._default_domain_list()

    def get_domain_list(self) -> list[str]:
        return self._domain_list

    def set_domain_list(self, domain_list: list[str]):
        self._domain_list = self._normalize_domain_list(domain_list)

    # ======================================================================
    # 缓存
    # ======================================================================

    def set_cache_dict(self, cache_dict: dict | None):
        self._cache = cache_dict

    def get_cache_dict(self) -> dict | None:
        return self._cache

    # ======================================================================
    # Session 与生命周期管理
    # ======================================================================

    def get_meta_data(self, key=None, dv=None):
        if key is None:
            return self.meta_data
        return self.meta_data.get(key, dv)

    def __getitem__(self, item):
        return self.get_meta_data(item)

    def __setitem__(self, key, value):
        if key == 'cookies':
            self.meta_data['cookies'] = dict(value) if value else {}
            return
        self.meta_data[key] = value

    async def _ensure_session(self):
        """懒加载 AsyncSession，确保在 event loop 中初始化"""
        if self._session is not None:
            return
        async with self._get_session_lock():
            if self._session is not None:
                return

            meta_data = self.get_meta_data()
            kwargs = {
                'timeout': meta_data.get('timeout') or self._timeout,
                'impersonate': meta_data.get('impersonate', 'chrome'),
                'max_clients': max(self._max_clients_hint, 1),
                'discard_cookies': True,
            }

            proxies = meta_data.get('proxies', None)
            if proxies is not None:
                if isinstance(proxies, str):
                    from .common import ProxyBuilder
                    proxies = ProxyBuilder.build_by_str(proxies)
                kwargs['proxies'] = proxies

            if meta_data.get('headers'):
                kwargs['headers'] = meta_data['headers']

            # noinspection PyArgumentList
            self._session = AsyncSession(**kwargs)

    async def setup(self):
        if self._has_setup:
            return
        await self._ensure_session()
        self._has_setup = True

    async def close(self):
        if self._session is not None:
            await self._session.close()
            self._session = None
        self._has_setup = False

    # ======================================================================
    # 核心请求基础设施（对齐 AbstractJmClient）
    # ======================================================================

    # noinspection PyMethodMayBeStatic
    def of_api_url(self, api_path: str, domain: str) -> str:
        return JmcomicText.format_url(api_path, domain)

    @staticmethod
    def append_params_to_url(url: str, params: dict) -> str:
        return f'{url}?{urlencode(params)}'

    # noinspection PyMethodMayBeStatic
    def decode(self, url: str) -> str:
        if not JmModuleConfig.FLAG_DECODE_URL_WHEN_LOGGING or '/search/' not in url:
            return url
        from urllib.parse import unquote
        return unquote(url.replace('+', ' '))

    def log_topic(self) -> str:
        return self.client_key

    def update_request_with_specify_domain(self, kwargs: dict, domain: str | None, is_image: bool = False):
        pass

    # noinspection PyMethodMayBeStatic,PyUnusedLocal
    def raise_if_resp_should_retry(self, resp, is_image: bool = False, **kwargs):
        if is_image:
            resp = JmImageResp(resp)
            resp.require_success()
        return resp

    # noinspection PyMethodMayBeStatic,PyUnusedLocal
    def before_retry(self, e, retry_count, url):
        jm_log('req.error', str(e), e)

    def fallback(self, url, retry_errors=None):
        tried_domains = list(dict.fromkeys(e['domain'] for e in (retry_errors or []) if e.get('domain')))
        msg = f"请求重试全部失败: [{url}], {tried_domains or self._domain_list}"
        jm_log('req.fallback', msg)
        ExceptionTool.raises(
            msg,
            {ExceptionTool.CONTEXT_KEY_RETRY_ERRORS: retry_errors or []},
            RequestRetryAllFailException,
        )

    async def _request_with_retry(self,
                                  url_path: str,
                                  headers: dict | None = None,
                                  get: bool = True,
                                  is_image: bool = False,
                                  ts=None,
                                  retry_times: int | None = None,
                                  **kwargs,
                                  ):
        await self._ensure_session()
        max_retry = self._retry_times if retry_times is None else retry_times
        if max_retry < 0:
            raise ValueError(f'retry_times must be >= 0, got {max_retry}')
        if headers is not None:
            kwargs['headers'] = headers
        params = kwargs.pop('params', None)
        if params:
            url_path = self.append_params_to_url(url_path, params)

        is_path = url_path.startswith('/')
        if is_path and not self._domain_list:
            ExceptionTool.raises(f'无可用 {self.client_key} 域名列表')

        if is_path:
            req_path, candidates, fail_dict = url_path, self._domain_list, self._domain_fail_count
        else:
            media_info = JmcomicText.parse_jm_media_url(
                url_path, prefer_original=not self.is_api(),
            ) if is_image else None
            if media_info is not None:
                req_path, candidates = media_info
                fail_dict = self._image_domain_fail_count
            else:
                req_path, candidates, fail_dict = None, None, None

        retry_errors = []
        for retry in range(max_retry + 1):
            # 每次尝试都按当前失败次数选最小值；同分按候选顺序，不修改全局图床列表。
            domain = min(candidates, key=lambda d: fail_dict.get(d, 0)) if candidates is not None else None
            req_url = self.of_api_url(req_path, domain) if domain is not None else url_path

            req_kwargs = dict(kwargs)
            self.update_request_with_specify_domain(req_kwargs, domain, is_image=is_image)

            if is_path:
                jm_log(self.log_topic(), self.decode(req_url))

            if retry != 0:
                domain_desc = f'{domain} of {candidates}' if candidates is not None else 'None'
                jm_log('req.retry',
                       ', '.join([
                           f'次数: [{retry}/{max_retry}]',
                           f'域名: [{domain_desc}]',
                           f'路径: [{req_url}]',
                           f'参数: [{AbstractJmClient._format_retry_kwargs(req_url, req_kwargs)}]',
                       ]))

            if req_kwargs.get('cookies') is None:
                cookies = self.get_meta_data('cookies')
                if cookies:
                    req_kwargs['cookies'] = cookies

            try:
                if get:
                    # noinspection PyUnresolvedReferences
                    resp = await self._session.get(req_url, **req_kwargs)
                else:
                    # noinspection PyUnresolvedReferences
                    resp = await self._session.post(req_url, **req_kwargs)

                if ts is None:
                    return self.raise_if_resp_should_retry(resp, is_image=is_image)
                return self.raise_if_resp_should_retry(resp, is_image=is_image, ts=ts)
            except (curl_requests.exceptions.RequestException, OSError, JmcomicException) as e:
                if domain is not None and fail_dict is not None:
                    fail_dict[domain] = fail_dict.get(domain, 0) + 1
                self.before_retry(e, retry, req_url)
                retry_errors.append({
                    'domain': domain,
                    'url': req_url,
                    'retry': retry,
                    'error': e,
                })

        return self.fallback(url_path, retry_errors)

    async def get(self, url, **kwargs):
        await self.setup()
        return await self._request_with_retry(url, get=True, **kwargs)

    async def post(self, url, **kwargs):
        await self.setup()
        return await self._request_with_retry(url, get=False, **kwargs)

    async def get_jm_image(self, img_url: str) -> JmImageResp:
        return await self.get(img_url, is_image=True)


class AsyncJmHtmlClient(AbstractAsyncJmClient):
    """禁漫网页端异步客户端，对标同步端 JmHtmlClient。"""

    client_key = 'async_html'
    domain_config_key = 'html'
    func_to_cache = ['search', 'fetch_detail_entity']
    API_VOTE_ALBUM = JmHtmlClient.API_VOTE_ALBUM
    API_WATCH_LIST = JmHtmlClient.API_WATCH_LIST
    API_REMOVE_WATCH_LIST = JmHtmlClient.API_REMOVE_WATCH_LIST
    API_ALBUM_TRACKING = JmHtmlClient.API_ALBUM_TRACKING
    API_USER_PROFILE = JmHtmlClient.API_USER_PROFILE
    API_DAILY_SIGN = JmHtmlClient.API_DAILY_SIGN

    API_SEARCH = JmHtmlClient.API_SEARCH
    API_CATEGORY = JmHtmlClient.API_CATEGORY
    API_SERIALIZATION = JmHtmlClient.API_SERIALIZATION
    API_WEEK = JmHtmlClient.API_WEEK
    API_ALBUM_PAGINATION = JmHtmlClient.API_ALBUM_PAGINATION
    API_FORUM = JmHtmlClient.API_FORUM

    def _default_domain_list(self) -> list[str]:
        if JmModuleConfig.DOMAIN_HTML_LIST:
            return list(JmModuleConfig.DOMAIN_HTML_LIST)
        return []

    async def get_html_url(self) -> str:
        """访问禁漫永久网域，得到可用的禁漫网址（对标 JmModuleConfig.get_html_url）"""
        await self._ensure_session()
        url = JmModuleConfig.JM_REDIRECT_URL
        while True:
            # noinspection PyUnresolvedReferences
            resp = await self._session.get(
                url,
                headers=JmModuleConfig.new_html_headers(),
                allow_redirects=False,
            )
            if resp.status_code == 301:
                url = resp.headers['Location']
                continue
            if resp.status_code == 302:
                url = resp.headers['Location']
                break
            ExceptionTool.raises_resp(f'请求失败，访问禁漫永久网域获取可用网址，HTTP状态码为: {resp.status_code}', resp)

        jm_log('module.html_url', f'获取禁漫网页URL: [{JmModuleConfig.JM_REDIRECT_URL}] → [{url}]')
        return url

    async def get_html_domain(self) -> str:
        """
        动态获取网页域名，不缓存、不修改全局域名配置。
        """
        return JmcomicText.parse_to_jm_domain(await self.get_html_url())

    async def get_html_domain_all(self) -> list[str]:
        """
        访问发布页获取全部网页域名，不缓存、不修改全局域名配置。
        """
        await self._ensure_session()
        # noinspection PyUnresolvedReferences
        resp = await self._session.get(
            JmModuleConfig.JM_PUB_URL,
            headers=JmModuleConfig.new_html_headers(),
        )
        if resp.status_code != 200:
            ExceptionTool.raises_resp(f'请求失败，访问禁漫发布页获取所有域名，HTTP状态码为: {resp.status_code}', resp)
        domain_list = JmcomicText.analyse_jm_pub_html(resp.text)
        jm_log('module.html_domain_all', f'获取禁漫网页全部域名: [{resp.url}] → {domain_list}')
        return domain_list

    async def setup(self):
        if self._has_setup:
            return

        await self._ensure_session()

        if not self._domain_list:
            async with self._get_setup_lock():
                if not self._domain_list:
                    self._domain_list = [await self.get_html_domain()]

        self._has_setup = True

    def update_request_with_specify_domain(self, kwargs: dict, domain: str | None, is_image: bool = False):
        if is_image:
            domain = self._domain_list[0] if self._domain_list else None
        latest_headers = kwargs.get('headers')
        base_headers = dict(
            self.get_meta_data('headers')
            or (JmModuleConfig.new_html_headers(domain) if domain else JmModuleConfig.new_html_headers())
        )
        if latest_headers:
            base_headers.update(latest_headers)
        kwargs['headers'] = base_headers

    async def get_jm_html(self, url, **kwargs):
        response = await self.get(url, **kwargs)
        if response.status_code != 200:
            JmHtmlClient.check_special_http_code(response)
            JmHtmlClient.raise_request_error(response)
        JmHtmlClient.require_resp_success_else_raise(response, url)
        return response

    async def fetch_detail_entity(self, jmid, prefix: str) -> DetailType:
        jmid = JmcomicText.parse_to_jm_id(jmid)
        response = await self.get_jm_html(f'/{prefix}/{jmid}')
        if prefix == 'album':
            return JmcomicText.analyse_jm_album_html(response.text)
        if prefix == 'photo':
            return JmcomicText.analyse_jm_photo_html(response.text)
        raise ValueError(f'不支持的 prefix 类型: {prefix}')

    async def get_album_detail(self, album_id, allow_redirect=True) -> JmAlbumDetail:
        return await self.fetch_detail_entity(album_id, 'album')

    async def get_photo_detail(self,
                               photo_id,
                               fetch_album=True,
                               fetch_scramble_id=True,
                               ) -> JmPhotoDetail:
        photo = await self.fetch_detail_entity(photo_id, 'photo')
        if fetch_album:
            photo.from_album = await self.get_album_detail(photo.album_id)
        return photo

    async def search(self,
                     search_query: str,
                     page: int,
                     main_tag: int,
                     order_by: str,
                     time: str,
                     category: str,
                     sub_category: str | None,
                     year: int | str | None = None,
                     month: int | str | None = None,
                     ) -> JmSearchPage:
        """
        网页搜索。year 启用按年月筛选，未提供 year 时忽略 month。
        """
        params = {
            'main_tag': main_tag,
            'search_query': search_query,
            'page': page,
            'o': order_by,
            't': time,
        }
        if year is not None:
            params.update(t='c', y=str(year), mo='0' if month is None else str(month))
        url = JmHtmlClient.build_search_url(self.API_SEARCH, category, sub_category)
        response = await self.get_jm_html(
            self.append_params_to_url(url, params),
            allow_redirects=True,
        )
        if response.redirect_count != 0 and '/album/' in str(response.url):
            album = JmcomicText.analyse_jm_album_html(response.text)
            return JmSearchPage.wrap_single_album(album, page)
        return JmPageTool.parse_html_to_search_page(response.text, page)

    async def categories_filter(self,
                                page: int,
                                time: str,
                                category: str,
                                order_by: str,
                                sub_category: str | None = None,
                                ) -> JmCategoryPage:
        params = {'page': page, 'o': order_by, 't': time}
        url = JmHtmlClient.build_search_url(self.API_CATEGORY, category, sub_category)
        response = await self.get_jm_html(
            self.append_params_to_url(url, params),
            allow_redirects=True,
        )
        return JmPageTool.parse_html_to_category_page(response.text, page)

    async def get_categories(self) -> dict[str, Any]:
        """
        仅移动端 API 客户端支持。
        """
        raise NotImplementedError('get_categories 仅移动端 API 客户端支持，请改用 impl="api"')

    async def serialization(self,
                            date: int | str = JmMagicConstants.SERIALIZATION_DATE_FINISHED,
                            ser_type: str = JmMagicConstants.SERIALIZATION_TYPE_ALL,
                            page: int = 1,
                            ) -> JmSerializationPage:
        ExceptionTool.require_true(page >= 1, f'页码必须大于等于1: {page}')
        if page > 1:
            return JmSerializationPage([], 0, page)

        resp = await self.get_jm_html(f'{self.API_SERIALIZATION}/{date}', allow_redirects=True)
        return JmPageTool.parse_html_to_serialization_page(resp.text, ser_type, page)

    async def hot_tags(self) -> list[str]:
        resp = await self.get_jm_html(self.API_CATEGORY, allow_redirects=True)
        return JmPageTool.parse_html_to_hot_tags(resp.text)

    async def latest(self, page: int = 1) -> JmSearchPage:
        ExceptionTool.require_true(page >= 1, f'页码必须大于等于1: {page}')
        return await self.categories_filter(page, JmMagicConstants.TIME_ALL, JmMagicConstants.CATEGORY_ALL,
                                            JmMagicConstants.ORDER_BY_LATEST)

    async def random_recommend(self) -> JmSearchPage:
        """
        仅移动端 API 客户端支持。
        """
        raise NotImplementedError('random_recommend 仅移动端 API 客户端支持，请改用 impl="api"')

    async def get_week(self) -> dict[str, list[dict[str, str]]]:
        response = await self.get_jm_html(self.API_WEEK, allow_redirects=True)
        return JmPageTool.parse_html_to_week_data(response.text)

    async def week_filter(self,
                          category_id: int | str | None = None,
                          week_type: str = JmMagicConstants.WEEK_TYPE_MANGA,
                          page: int = 1,
                          ) -> JmWeekPage:
        page = int(page)
        ExceptionTool.require_true(page >= 1, f'页码必须大于等于1: {page}')
        if page > 1:
            return JmWeekPage([], 0, page)

        url = JmHtmlClient.build_week_url(category_id)
        if week_type:
            url = self.append_params_to_url(url, {'type': week_type})
        response = await self.get_jm_html(url, allow_redirects=True)
        return JmPageTool.parse_html_to_week_page(response.text, page)

    async def login(self, username, password, id_remember='on', login_remember='on'):
        await self.setup()
        # 仅在本次登录请求中剥离旧 AVS，不修改客户端共享 cookies，避免服务端复用过期 session 且失败时无需回滚
        req_cookies = {
            k: v for k, v in (self.get_meta_data('cookies') or {}).items()
            if k != 'AVS'
        }

        response = await self.post(
            '/login',
            data={
                'username': username,
                'password': password,
                'id_remember': id_remember,
                'login_remember': login_remember,
                'submit_login': '',
            },
            cookies=req_cookies,
            allow_redirects=False,
        )
        if response.status_code != 200:
            JmHtmlClient.raise_request_error(response, JmHtmlClient._build_login_status_error_msg(response))
        result = response.json()
        if result.get('status') != 1:
            errors = result.get('errors') or [result.get('msg', '登录失败')]
            JmHtmlClient.raise_request_error(response, f'登录失败：{errors[0]}')

        new_cookies = dict(response.cookies)
        if not new_cookies.get('AVS'):
            JmHtmlClient.raise_request_error(response, '登录失败：响应未返回有效 AVS')

        self['cookies'] = {**req_cookies, **new_cookies}
        self._username = username
        self._user_id = self.jwt_token = None
        return response

    async def favorite_folder(self,
                              page=1,
                              order_by=JmMagicConstants.ORDER_FF_FAVORITE_TIME,
                              folder_id='0',
                              username='',
                              ) -> JmFavoritePage:
        username = JmHtmlClient._resolve_favorite_username(self, username, 'favorite_folder')
        url = f'/user/{username}/favorite/albums'
        response = await self.get_jm_html(
            url,
            params={'page': page, 'o': order_by, 'folder': folder_id},
        )
        JmHtmlClient.raise_if_auth_expired(response, url)
        return JmPageTool.parse_html_to_favorite_page(response.text, page)

    async def like_album(self, album_id) -> JmJsonResp:
        aid = JmcomicText.parse_to_jm_id(album_id)
        response = await self.post(
            self.API_VOTE_ALBUM,
            data={'album_id': aid, 'vote': 'likes'},
            retry_times=0,
        )
        return JmHtmlClient._check_ajax_vote_resp(response, self.API_VOTE_ALBUM)

    async def watch_list(self, page: int = 1, username: str = '') -> JmWatchListPage:
        ExceptionTool.require_true(page >= 1, 'page 必须大于等于 1')
        user = JmHtmlClient._resolve_favorite_username(self, username, 'watch_list')
        path = self.API_WATCH_LIST.format(username=user)
        url = self.append_params_to_url(path, {'page': page}) if page > 1 else path
        response = await self.get_jm_html(url, allow_redirects=True)
        JmHtmlClient.raise_if_auth_expired(response, url)
        if JmHtmlClient._is_out_of_range_redirect(response, path, page):
            return JmWatchListPage([], 0, page, has_next_page=False)
        return JmPageTool.parse_html_to_watch_list(response.text, page)

    async def delete_watch_list(self, album_id) -> JmJsonResp:
        """
        从观看历史中移除本子（POST /ajax/remove_album_playlist，非幂等禁重试）。
        """
        aid = JmcomicText.parse_to_jm_id(album_id)
        response = await self.post(
            self.API_REMOVE_WATCH_LIST,
            data={'video_id': aid, 'list': 'watchlist'},
            retry_times=0,
        )
        return JmHtmlClient._check_ajax_remove_watchlist_resp(response, self.API_REMOVE_WATCH_LIST)

    async def album_tracking(self, page: int = 1, username: str = '') -> JmTrackingPage:
        ExceptionTool.require_true(page >= 1, 'page 必须大于等于 1')
        user = JmHtmlClient._resolve_favorite_username(self, username, 'album_tracking')
        path = self.API_ALBUM_TRACKING.format(username=user)
        url = self.append_params_to_url(path, {'page': page}) if page > 1 else path
        response = await self.get_jm_html(url, allow_redirects=True)
        JmHtmlClient.raise_if_auth_expired(response, url)
        if JmHtmlClient._is_out_of_range_redirect(response, path, page):
            return JmTrackingPage([], 0, page, has_next_page=False)
        return JmPageTool.parse_html_to_album_tracking(response.text, page)

    async def get_user_profile(self, user_id: str | None = None, username: str = '') -> dict[str, Any]:
        """
        读取用户资料。user_id 为移动端兼容参数，本端忽略。
        """
        user = JmHtmlClient._resolve_favorite_username(self, username, 'get_user_profile')
        url = self.API_USER_PROFILE.format(username=user)
        response = await self.get_jm_html(url, allow_redirects=True)
        JmHtmlClient.raise_if_auth_expired(response, url)
        return JmPageTool.parse_html_to_user_profile(response.text)

    async def add_favorite_album(self, album_id, folder_id='0', rollback_when_mismatch: bool = True):
        aid = JmcomicText.parse_to_jm_id(album_id)
        response = await self.post(
            '/ajax/favorite_album',
            data={'album_id': aid, 'fid': str(folder_id)},
        )
        return JmHtmlClient._check_ajax_favorite_resp(
            response,
            '/ajax/favorite_album',
            JmcomicText.HTML_AJAX_ADD_FAVORITE_AUTH_MSG,
        )

    async def delete_favorite_album(self, album_id, folder_id='0', rollback_when_mismatch: bool = True):
        aid = JmcomicText.parse_to_jm_id(album_id)
        response = await self.post('/ajax/delete_favorite_album', data={'album_id': aid})
        return JmHtmlClient._check_ajax_favorite_resp(
            response,
            '/ajax/delete_favorite_album',
            JmcomicText.HTML_AJAX_DEL_FAVORITE_AUTH_MSG,
        )

    async def _edit_favorite_folder(
            self,
            data: dict[str, str],
            username: str,
            method_name: str,
            **kwargs,
    ):
        user = JmHtmlClient._resolve_favorite_username(self, username, method_name)
        url = f'/user/{user}/favorite/albums'
        response = await self.post(url, data=data, **kwargs)
        JmHtmlClient.raise_if_auth_expired(response, url)
        return JmHtmlClient._check_favorite_folder_html_resp(response)

    async def create_favorite_folder(self, folder_name: str, username: str = ''):
        """网页端新建收藏夹（POST /user/{username}/favorite/albums，非幂等操作禁用自动重试）。"""
        return await self._edit_favorite_folder(
            {'addfolder-name': folder_name},
            username,
            'create_favorite_folder',
            retry_times=0,
        )

    async def rename_favorite_folder(self, folder_id, folder_name: str, username: str = ''):
        """网页端重命名收藏夹（POST /user/{username}/favorite/albums）。"""
        return await self._edit_favorite_folder(
            {'editfolder-fid': str(folder_id), 'editfolder-name': folder_name},
            username,
            'rename_favorite_folder',
        )

    async def delete_favorite_folder(self, folder_id, username: str = ''):
        """网页端删除空收藏夹（POST /user/{username}/favorite/albums，要求收藏夹为空）。"""
        return await self._edit_favorite_folder({'deletefolder-name': str(folder_id)}, username, 'delete_favorite_folder')

    async def move_favorite_album(self, album_id, folder_id, username: str = ''):
        """网页端将已收藏的本子移动到指定收藏夹（目标 folder_id 需为真实 FID，服务端不接受 '0'）。"""
        return await self._edit_favorite_folder(
            {
                'movefolder-fid': str(folder_id),
                'movefolder-aid': JmcomicText.parse_to_jm_id(album_id),
            },
            username,
            'move_favorite_album',
        )

    async def get_or_fetch_daily_id(self, daily_id=None) -> str:
        if daily_id is None:
            response = await self.get_jm_html('/')
            daily_id = JmcomicText.parse_daily_id(response.text)
            ExceptionTool.require_true(bool(daily_id), '未能从首页获取到 daily_id，请手动传入 daily_id 参数')
        return str(daily_id)

    async def get_daily(self, user_id: str | None = None, daily_id: str | None = None) -> JmJsonResp:
        daily_id = await self.get_or_fetch_daily_id(daily_id)
        response = await self.get('/ajax/user_daily_event', params={'daily_id': daily_id})
        result = JmJsonResp(response)
        result.require_success()
        return result

    async def daily_checkin(self,
                            daily_id: str | None = None,
                            user_id: str | None = None,
                            old_step: int = 1,
                            date: str | None = None) -> JmDailyCheckinResp:
        """
        网页端每日签到（异步）。
        返回 JmDailyCheckinResp 对象（code=0 签到成功，code=1 今日已签，其余失败抛异常）。
        :param daily_id: 打卡任务ID，未提供时会自动从首页提取
        :param user_id: 移动端兼容参数，本端忽略
        :param old_step: 连续签到天数阶段，默认为 1
        :param date: 移动端兼容参数，网页端暂不支持指定日期补签，传入非 None 将抛出 NotImplementedError
        :return: JmDailyCheckinResp
        """
        if date is not None:
            raise NotImplementedError('网页端暂不支持指定日期补签，请改用 impl="api"')
        daily_id = await self.get_or_fetch_daily_id(daily_id)
        response = await self.post(
            self.API_DAILY_SIGN,
            data={'daily_id': daily_id, 'oldStep': str(old_step)},
            retry_times=0,
        )
        JmHtmlClient.raise_if_auth_expired(response, self.API_DAILY_SIGN)
        if response.status_code != 200:
            JmHtmlClient.raise_request_error(response, f'签到请求失败，HTTP状态码: {response.status_code}')
        result = response.json()
        status = result.get('status')
        error = result.get('error')
        msg = str(result.get('msg', ''))
        if status == 1:
            code = JmDailyCheckinResp.CODE_SUCCESS
        elif error == 'finished' or (
                status == 0 and any(kw in msg for kw in self.DAILY_ALREADY_CHECKED_IN_KEYWORDS)
        ):
            code = JmDailyCheckinResp.CODE_ALREADY_CHECKED_IN
        else:
            JmHtmlClient.raise_request_error(response, f'签到失败：{msg or error or status}')
        return JmDailyCheckinResp(response, code, msg, result)

    async def album_comment(self,
                            video_id,
                            comment,
                            originator='',
                            status='true',
                            comment_id=None,
                            **kwargs) -> JmAlbumCommentResp:
        aid = JmcomicText.parse_to_jm_id(video_id)
        data = {
            'video_id': aid,
            'comment': comment,
            'originator': originator,
            'status': status,
        }
        if comment_id is not None:
            data.pop('status')
            data.update({'comment_id': comment_id, 'is_reply': 1, 'forum_subject': 1})
        jm_log(
            'album.comment',
            f'{aid}: [{comment}]' + (f' to ({comment_id})' if comment_id is not None else ''),
        )
        response = await self.post('/ajax/album_comment', data=data, retry_times=0)
        result = JmHtmlClient._parse_ajax_comment_resp(response, '/ajax/album_comment')
        jm_log('album.comment', f'{aid}: [{comment}] ← ({result.cid})')
        return result

    async def album_pagination(self,
                               jm_id: str,
                               page=1,
                               series=1,
                               with_ad_wcm=1,
                               need_total=True) -> JmAlbumCommentPage:
        response = await self.post(
            self.API_ALBUM_PAGINATION,
            data={
                'video_id': JmcomicText.parse_to_jm_id(jm_id),
                'page': page,
                'series': series,
                'with_ad_wcm': with_ad_wcm,
            },
        )
        result = JmJsonResp(response)
        result.require_success()
        page_result = JmPageTool.parse_html_to_album_comment_page(result.model(), page)
        if need_total:
            album = await self.get_album_detail(jm_id)
            page_result.total = album.comment_count
        return page_result

    async def forum_pagination(self, page=1, with_ad_wcm=1) -> JmAlbumCommentPage:
        response = await self.post(
            self.API_FORUM,
            data={'page': page, 'with_ad_wcm': with_ad_wcm},
        )
        result = JmJsonResp(response)
        result.require_success()
        return JmPageTool.parse_html_to_album_comment_page(result.model(), page)


class AsyncJmApiClient(AbstractAsyncJmClient):
    """
    禁漫移动端异步 API 客户端，对标同步端 JmApiClient。
    """

    client_key = 'async_api'
    domain_config_key = 'api'
    func_to_cache = ['search', 'fetch_detail_entity']

    API_LOGIN = JmApiClient.API_LOGIN
    API_LIKE = JmApiClient.API_LIKE
    API_WATCH_LIST = JmApiClient.API_WATCH_LIST
    API_ALBUM_TRACKING = JmApiClient.API_ALBUM_TRACKING
    API_ALBUM_SERTRACKING = JmApiClient.API_ALBUM_SERTRACKING
    API_USEREDIT = JmApiClient.API_USEREDIT
    API_COMMENT_DELETE = JmApiClient.API_COMMENT_DELETE
    API_TAGS_FAVORITE = JmApiClient.API_TAGS_FAVORITE
    API_TAGS_FAVORITE_UPDATE = JmApiClient.API_TAGS_FAVORITE_UPDATE

    # 核心 API 路径定义
    API_SEARCH = '/search'
    API_CATEGORIES_FILTER = '/categories/filter'
    API_CATEGORIES = JmApiClient.API_CATEGORIES
    API_SERIALIZATION = JmApiClient.API_SERIALIZATION
    API_HOT_TAGS = JmApiClient.API_HOT_TAGS
    API_LATEST = JmApiClient.API_LATEST
    API_RANDOM_RECOMMEND = JmApiClient.API_RANDOM_RECOMMEND
    API_WEEK = '/week'
    API_WEEK_FILTER = '/week/filter'
    API_ALBUM = '/album'
    API_CHAPTER = '/chapter'
    API_SCRAMBLE = '/chapter_view_template'
    API_SETTING = '/setting'
    API_FAVORITE = '/favorite'
    API_FAVORITE_FOLDER = '/favorite_folder'
    API_FORUM = '/forum'
    API_COMMENT = '/comment'
    API_DAILY = '/daily'
    API_DAILY_CHK = '/daily_chk'

    # 类级别初始化标记，防止并发重复更新域名
    _has_setup_domain = False

    def _default_domain_list(self) -> list[str]:
        return list(JmModuleConfig.DOMAIN_API_LIST)

    def update_old_api_domain(self, new_server_list: list[str]):
        if not new_server_list:
            return

        if sorted(self._domain_list) != sorted(JmModuleConfig.DOMAIN_API_LIST):
            return

        old_server_list = self._domain_list
        self._domain_list = list(new_server_list)
        jm_log(
            'api.update_domain.replace',
            f'替换异步客户端的内置API域名：(old){old_server_list} ---→ (new){self._domain_list}',
        )

    def update_request_with_specify_domain(self, kwargs: dict, domain: str | None, is_image: bool = False):
        if is_image:
            kwargs['headers'] = {**JmModuleConfig.APP_HEADERS_TEMPLATE, **JmModuleConfig.APP_HEADERS_IMAGE}

    def decide_headers_and_ts(self, kwargs: dict, url: str) -> int:
        # 异步端的自定义请求头叠加在默认模板上，签名和会话校验与同步端共用。
        if kwargs.get('headers'):
            kwargs['headers'] = {**JmModuleConfig.APP_HEADERS_TEMPLATE, **kwargs['headers']}
        return JmApiClient.decide_headers_and_ts(self, kwargs, url)

    def raise_if_resp_should_retry(self, resp, is_image: bool = False, ts=None, **kwargs):
        """校验 API 响应报文内容，复用 JmApiClient 的统一重试判定"""
        resp = super().raise_if_resp_should_retry(resp, is_image=is_image, **kwargs)
        if isinstance(resp, JmResp):
            return resp
        return JmApiClient.validate_api_resp_for_retry(resp, ts=ts)

    @classmethod
    def require_resp_success(cls, resp: JmApiResp, url: str | None = None):
        resp.require_success()

    # noinspection PyMethodMayBeStatic
    def require_resp_status_ok(self, resp: JmApiResp):
        data = resp.model_data
        if data.status != 'ok':
            ExceptionTool.raises_resp(data.msg, resp)

    async def req_api(self,
                      url: str,
                      get: bool = True,
                      require_success: bool = True,
                      params: dict | None = None,
                      **kwargs,
                      ) -> JmApiResp:
        """
        核心的 API 请求封装方法。
        """
        # /setting 是 setup() 内部初始化调用的接口，跳过 setup 防止 asyncio.Lock 不可重入死锁
        if urlsplit(url).path.rstrip('/') != self.API_SETTING:
            await self.setup()
        else:
            await self._ensure_session()

        ts = self.decide_headers_and_ts(kwargs, url)
        url_path = self.append_params_to_url(url, params) if params else url
        resp = await self._request_with_retry(url_path, get=get, ts=ts, **kwargs)

        api_resp = JmApiResp(resp, ts)
        if require_success:
            self.require_resp_success(api_resp, url)

        return api_resp

    # ======================================================================
    # 详情数据接口获取方法
    # ======================================================================

    async def fetch_detail_entity(self, jmid, clazz: type[DetailType]) -> DetailType:
        """发起详情页数据请求并解析为指定的实体类型"""
        jmid = JmcomicText.parse_to_jm_id(jmid)
        url = self.API_ALBUM if issubclass(clazz, JmAlbumDetail) else self.API_CHAPTER
        resp = await self.req_api(url, params={'id': jmid})

        if not resp.encoded_data or resp.res_data.get('name') is None:
            ExceptionTool.raise_missing(resp, jmid)

        return JmApiAdaptTool.parse_entity(resp.res_data, clazz)

    async def get_album_detail(self, album_id, allow_redirect=True) -> JmAlbumDetail:
        """获取本子详情信息"""
        album: JmAlbumDetail = await self.fetch_detail_entity(album_id, JmModuleConfig.album_class())
        if allow_redirect and album.series_id not in ('0', '', album.album_id):
            jm_log('api.album_redirect',
                   f'请求本子详情传入的ID[{album.album_id}]实为章节ID，自动重定向到所属本子ID[{album.series_id}]')
            return await self.get_album_detail(album.series_id, allow_redirect=False)
        return album

    async def get_photo_detail(self,
                               photo_id,
                               fetch_album=True,
                               fetch_scramble_id=True,
                               ) -> JmPhotoDetail:
        """获取指定图片的详细数据及其前置依赖关联信息"""
        photo = await self.fetch_detail_entity(photo_id, JmModuleConfig.photo_class())
        if fetch_album or fetch_scramble_id:
            await self.fetch_photo_additional_field(photo, fetch_album, fetch_scramble_id)
        return photo

    async def fetch_photo_additional_field(self, photo: JmPhotoDetail,
                                           fetch_album: bool,
                                           fetch_scramble_id: bool):
        """并发获取图片从属的本子信息与 scramble_id 加解密参数。"""
        tasks = {}
        if fetch_album:
            tasks['album'] = self.get_album_detail(photo.album_id)
        if fetch_scramble_id:
            tasks['scramble'] = self.get_scramble_id(photo.photo_id, photo.album_id)

        if not tasks:
            return

        keys = list(tasks.keys())
        results = await asyncio.gather(*tasks.values())
        result_map = dict(zip(keys, results))

        if 'album' in result_map:
            photo.from_album = result_map['album']
        if 'scramble' in result_map:
            photo.scramble_id = result_map['scramble']

    # ======================================================================
    # 图片解码参数 Scramble ID 获取接口
    # ======================================================================

    async def get_scramble_id(self, photo_id, album_id=None) -> str:
        """获取指定图片的 scramble_id（支持内存级缓存）"""
        cache = JmModuleConfig.SCRAMBLE_CACHE
        if photo_id in cache:
            return cache[photo_id]
        if album_id is not None and album_id in cache:
            return cache[album_id]

        scramble_id = await self.fetch_scramble_id(photo_id)
        cache[photo_id] = scramble_id
        if album_id is not None:
            cache[album_id] = scramble_id
        return scramble_id

    async def fetch_scramble_id(self, photo_id) -> str:
        """向服务端发起实时请求，提取指定图片的 scramble_id 解析参数"""
        photo_id = JmcomicText.parse_to_jm_id(photo_id)
        resp = await self.req_api(
            self.API_SCRAMBLE,
            params={
                'id': photo_id,
                'mode': 'vertical',
                'page': '0',
                'app_img_shunt': '1',
                'express': 'off',
                'v': time_stamp(),
            },
            require_success=False,
        )

        scramble_id = PatternTool.match_or_default(
            resp.text, JmcomicText.pattern_html_album_scramble_id, None
        )
        if scramble_id is None:
            jm_log('api.scramble', f'未匹配到scramble_id，响应文本：{resp.text}')
            scramble_id = str(JmMagicConstants.SCRAMBLE_220980)

        return scramble_id

    # ======================================================================
    # 环境配置与认证管理
    # ======================================================================

    async def ensure_have_cookies(self):
        """初始化基础 Cookies 信息，当不存在时从服务端的 setting 接口拉取"""
        if self.get_meta_data('cookies'):
            return
        if JmModuleConfig.APP_COOKIES is None:
            resp = await self.setting()
            JmModuleConfig.APP_COOKIES = dict(resp.resp.cookies)
        self['cookies'] = JmModuleConfig.APP_COOKIES

    async def setting(self) -> JmApiResp:
        """获取服务端的环境配置（包含应用版本等参数）"""
        resp = await self.req_api(self.API_SETTING)
        model_data = resp.model_data
        if JmModuleConfig.FLAG_API_CLIENT_AUTO_UPDATE_DOMAIN:
            JmModuleConfig.register_image_domain(model_data.get('img_host', None))

        setting_ver = str(model_data.jm3_version)
        if (
                JmModuleConfig.FLAG_USE_VERSION_NEWER_IF_BEHIND
                and JmcomicText.compare_versions(setting_ver, JmMagicConstants.APP_VERSION) == 1
        ):
            jm_log('api.setting',
                   f'change APP_VERSION from [{JmMagicConstants.APP_VERSION}] to [{setting_ver}]')
            JmMagicConstants.APP_VERSION = setting_ver

        return resp

    # ======================================================================
    # 搜索与分类接口
    # ======================================================================

    async def search(self,
                     search_query: str,
                     page: int,
                     main_tag: int,
                     order_by: str,
                     time: str,
                     category: str,
                     sub_category: str | None,
                     year: int | str | None = None,
                     month: int | str | None = None,
                     ) -> JmSearchPage:
        """
        发起全局搜索请求，提取并包装为搜索结果分页对象。
        网页端兼容参数 category、sub_category，本端忽略；服务端忽略旧 t 参数，按时间筛选请使用 year/month。
        """
        params = {
            'main_tag': main_tag,
            'search_query': search_query,
            'page': page,
            'o': order_by,
            't': time,
        }
        if year is not None:
            params['y'] = str(year)
        if month is not None:
            params['m'] = str(month)
        resp = await self.req_api(self.API_SEARCH, params=params)

        data = resp.model_data
        if data.get('redirect_aid', None) is not None:
            aid = data.redirect_aid
            return JmSearchPage.wrap_single_album(await self.get_album_detail(aid), page)

        return JmPageTool.parse_api_to_search_page(data, page)

    async def categories_filter(self,
                                page: int,
                                time: str,
                                category: str,
                                order_by: str,
                                sub_category: str | None = None,
                                ) -> JmCategoryPage:
        """
        获取指定分类下的本子列表数据。
        移动端将副分类拼接到主分类，no_mosaic 等带下划线的值以服务端实际行为为准。
        """
        o = f'{order_by}_{time}' if time != JmMagicConstants.TIME_ALL else order_by
        if sub_category and category and category != JmMagicConstants.CATEGORY_ALL:
            category = f'{category}_{sub_category}'
        params = {
            'page': page,
            'order': '',
            'c': category,
            'o': o,
        }
        resp = await self.req_api(self.API_CATEGORIES_FILTER, params=params)
        return JmPageTool.parse_api_to_search_page(resp.model_data, page)

    async def get_categories(self) -> dict[str, Any]:
        """
        仅移动端 API 客户端支持，返回原始分类目录和区块。
        """
        resp = await self.req_api(self.API_CATEGORIES)
        return resp.res_data

    async def serialization(self,
                            date: int | str = JmMagicConstants.SERIALIZATION_DATE_FINISHED,
                            ser_type: str = JmMagicConstants.SERIALIZATION_TYPE_ALL,
                            page: int = 1,
                            ) -> JmSerializationPage:
        ExceptionTool.require_true(page >= 1, f'页码必须大于等于1: {page}')
        params = {'type': ser_type, 'date': str(date), 'page': page}
        resp = await self.req_api(self.API_SERIALIZATION, params=params)
        return JmPageTool.parse_api_to_serialization_page(resp.res_data, page)

    async def hot_tags(self) -> list[str]:
        resp = await self.req_api(self.API_HOT_TAGS)
        return [str(tag) for tag in resp.res_data]

    async def latest(self, page: int = 1) -> JmSearchPage:
        ExceptionTool.require_true(page >= 1, f'页码必须大于等于1: {page}')
        resp = await self.req_api(self.API_LATEST, params={'page': page - 1})
        return JmPageTool.parse_api_to_album_list_page(resp.res_data, page)

    async def random_recommend(self) -> JmSearchPage:
        """
        仅移动端 API 客户端支持。
        """
        resp = await self.req_api(self.API_RANDOM_RECOMMEND)
        return JmPageTool.parse_api_to_album_list_page(resp.res_data, 1)

    async def get_week(self) -> dict[str, list[dict[str, str]]]:
        resp = await self.req_api(self.API_WEEK)
        return JmPageTool.parse_api_to_week_data(resp.model_data)

    async def week_filter(self,
                          category_id: int | str | None = None,
                          week_type: str = JmMagicConstants.WEEK_TYPE_MANGA,
                          page: int = 1,
                          ) -> JmWeekPage:
        page = int(page)
        ExceptionTool.require_true(page >= 1, f'页码必须大于等于1: {page}')
        params = {
            'id': '' if category_id is None else str(category_id).strip(),
            'type': week_type,
            'page': page,
        }
        resp = await self.req_api(self.API_WEEK_FILTER, params=params)
        return JmPageTool.parse_api_to_week_page(resp.model_data, page)

    # ======================================================================
    # 用户资产与登录接口
    # ======================================================================

    async def like_album(self, album_id) -> JmApiResp:
        aid = JmcomicText.parse_to_jm_id(album_id)
        resp = await self.req_api(self.API_LIKE, get=False, data={'id': aid}, retry_times=0)
        return JmApiClient._check_user_action(resp)

    async def watch_list(self, page: int = 1, username: str = '') -> JmWatchListPage:
        """
        username 为网页端兼容参数，本端忽略。
        """
        ExceptionTool.require_true(page >= 1, 'page 必须大于等于 1')
        resp = await self.req_api(self.API_WATCH_LIST, params={'page': page})
        return JmPageTool.parse_api_to_watch_list(resp.res_data, page)

    async def delete_watch_list(self, album_id) -> JmApiResp:
        """
        从观看历史中移除本子。
        """
        aid = JmcomicText.parse_to_jm_id(album_id)
        resp = await self.req_api(self.API_WATCH_LIST, get=False, data={'id': aid}, retry_times=0)
        return JmApiClient._check_user_action(resp)

    async def album_tracking(self, page: int = 1, username: str = '') -> JmTrackingPage:
        """
        username 为网页端兼容参数，本端忽略。
        """
        ExceptionTool.require_true(page >= 1, 'page 必须大于等于 1')
        resp = await self.req_api(self.API_ALBUM_TRACKING, get=False, data={'page': page})
        return JmPageTool.parse_api_to_album_tracking(resp.res_data, page)

    async def is_album_tracked(self, album_id) -> bool:
        """
        仅移动端 API 客户端支持。查询系列作品的追更状态，包括已完结的系列。

        对于单本（`series_id` 为 0），加入追更列表后，服务端状态接口仍返回 `False`。
        """
        aid = JmcomicText.parse_to_jm_id(album_id)
        resp = await self.req_api(self.API_ALBUM_SERTRACKING, params={'id': aid})
        return bool(resp.res_data)

    async def toggle_album_tracking(self, album_id) -> JmApiResp:
        """
        仅移动端 API 客户端支持。翻转本子追更状态。
        """
        aid = JmcomicText.parse_to_jm_id(album_id)
        resp = await self.req_api(self.API_ALBUM_SERTRACKING, get=False, data={'id': aid}, retry_times=0)
        return JmApiClient._check_user_action(resp)

    async def get_user_profile(self, user_id: str | None = None, username: str = '') -> dict[str, Any]:
        """
        username 为网页端兼容参数，本端忽略。
        """
        if user_id is None:
            ExceptionTool.require_true(self._user_id is not None, 'get_user_profile 需要传入 user_id 或先调用 login')
            user_id = self._user_id
        resp = await self.req_api(f'{self.API_USEREDIT}/{user_id}')
        return JmPageTool.parse_api_to_user_profile(resp.res_data)

    async def delete_comment(self, comment_id, album_id=None) -> JmApiResp:
        """
        仅移动端 API 客户端支持。删除评论。
        """
        data = {'comment_id': str(comment_id)}
        if album_id is not None:
            data['aid'] = JmcomicText.parse_to_jm_id(album_id)
        resp = await self.req_api(self.API_COMMENT_DELETE, get=False, data=data, retry_times=0)
        return JmApiClient._check_user_action(resp)

    async def get_favorite_tags(self) -> list[str]:
        """
        仅移动端 API 客户端支持。读取收藏标签。
        """
        resp = await self.req_api(self.API_TAGS_FAVORITE)
        return JmPageTool.parse_api_to_favorite_tags(resp.res_data)

    async def update_favorite_tags(self, tags: str | list[str], action: str = 'add') -> JmApiResp:
        """
        仅移动端 API 客户端支持。添加或移除收藏标签。
        """
        data = JmApiClient._build_favorite_tags_data(tags, action)
        resp = await self.req_api(self.API_TAGS_FAVORITE_UPDATE, get=False, data=data, retry_times=0)
        return JmApiClient._check_user_action(resp)

    async def login(self, username: str, password: str) -> JmApiResp:
        """使用账户密码执行系统登录"""
        await self.setup()
        # 仅在本次登录请求中剥离旧 AVS，不修改客户端共享 cookies，避免服务端原样回吐过期 session 且失败时无需回滚
        req_cookies = {
            k: v for k, v in (self.get_meta_data('cookies') or {}).items()
            if k != 'AVS'
        }
        resp = await self.req_api(self.API_LOGIN, False, data={
            'username': username,
            'password': password,
        }, cookies=req_cookies)
        res_data = resp.res_data
        avs = res_data.get('s')
        if not avs:
            ExceptionTool.raises_resp('登录失败：响应未返回有效 AVS', resp)
        self['cookies'] = {**req_cookies, **dict(resp.resp.cookies), 'AVS': avs}
        self._username = username
        self._user_id = str(res_data['uid']) if 'uid' in res_data else None
        self.jwt_token = res_data.get('jwttoken') or None
        return resp

    async def favorite_folder(self,
                              page=1,
                              order_by=JmMagicConstants.ORDER_FF_FAVORITE_TIME,
                              folder_id='0',
                              username='',
                              ) -> JmFavoritePage:
        """获取收藏夹内特定目录的本子数据分页。"""
        resp = await self.req_api(
            self.API_FAVORITE,
            params={
                'page': page,
                'folder_id': folder_id,
                'o': order_by,
            }
        )
        return JmPageTool.parse_api_to_favorite_page(resp.model_data, page)

    async def album_pagination(self,
                               jm_id: str,
                               page=1,
                               series=1,
                               with_ad_wcm=1,
                               need_total=True,
                               ) -> JmAlbumCommentPage:
        """获取本子评论分页，返回评论分页对象。"""
        resp = await self.req_api(
            self.API_FORUM,
            params={
                'mode': 'all',
                'page': page,
                'aid': JmcomicText.parse_to_jm_id(jm_id),
            },
        )
        return JmPageTool.parse_api_to_album_comment_page(resp.model_data, page)

    async def forum_pagination(self,
                               page=1,
                               with_ad_wcm=1,
                               ) -> JmAlbumCommentPage:
        """获取全站评论分页。"""
        resp = await self.req_api(
            self.API_FORUM,
            params={
                'mode': 'all',
                'page': page,
            },
        )
        return JmPageTool.parse_api_to_album_comment_page(resp.model_data, page)

    async def toggle_favorite_album(self,
                                    album_id,
                                    folder_id='0',
                                    expected_type: str | None = None,
                                    rollback_when_mismatch: bool = True,
                                    ):
        """
        切换本子的收藏状态（移动端接口底层为 Toggle 逻辑）。

        对齐官方 2.1.15 APK 行为：官方 HttpUtil.fetchPost 不执行自动重试；
        本方法首发与回滚请求均强制 retry_times=0，避免超时重发导致状态二次翻转。
        """
        aid = JmcomicText.parse_to_jm_id(album_id)
        resp = await self.req_api(
            self.API_FAVORITE,
            get=False,
            data={'aid': aid},
            retry_times=0,
        )
        self.require_resp_status_ok(resp)
        data = resp.model_data

        if expected_type is None or data.type == expected_type:
            return resp

        actual_type = data.type
        if not (rollback_when_mismatch and actual_type in ('add', 'remove')):
            ExceptionTool.raises_resp(
                f'收藏操作不符合预期，期望 [{expected_type}]，实际为 [{actual_type}]: {data.msg}',
                resp
            )

        rollback_resp = await self.req_api(
            self.API_FAVORITE,
            get=False,
            data={'aid': aid},
            retry_times=0,
        )
        rollback_data = rollback_resp.model_data
        expected_rollback_type = 'remove' if actual_type == 'add' else 'add'
        if rollback_data.status != 'ok' or rollback_data.type != expected_rollback_type:
            ExceptionTool.raises_resp(
                f'收藏操作不符合预期（期望 [{expected_type}]，实际为 [{actual_type}]），'
                f'且自动回滚失败（期望回滚为 [{expected_rollback_type}]，'
                f'实际 status=[{rollback_data.status}], type=[{rollback_data.type}]）: {rollback_data.msg}',
                rollback_resp,
            )

        ExceptionTool.raises_resp(
            f'收藏操作不符合预期，期望 [{expected_type}]，实际为 [{actual_type}]（已自动回滚还原收藏状态）: {data.msg}',
            resp
        )

    async def add_favorite_album(self, album_id, folder_id='0', rollback_when_mismatch: bool = True):
        """
        把本子加入收藏夹。

        对齐官方 2.1.15 APK 的两步收藏交互：
        1. 先调用 POST /favorite（toggle_favorite_album）将本子加入默认收藏；
        2. 当传入非默认 folder_id（非空且不等于 '0'）时，继续调用 move_favorite_album
           （POST /favorite_folder, type='move'）把本子移入指定收藏夹，最终仍返回加入收藏的响应。
           注意：服务端仅接受已创建的真实收藏夹 FID，不接受 '0'。
        """
        resp = await self.toggle_favorite_album(
            album_id,
            folder_id,
            expected_type='add',
            rollback_when_mismatch=rollback_when_mismatch,
        )
        if folder_id is not None and str(folder_id) not in ('', '0'):
            await self.move_favorite_album(album_id, folder_id)
        return resp

    async def delete_favorite_album(self, album_id, folder_id='0', rollback_when_mismatch: bool = True):
        return await self.toggle_favorite_album(album_id, folder_id, expected_type='remove',
                                                rollback_when_mismatch=rollback_when_mismatch)

    async def _edit_favorite_folder(self, data: dict[str, str], **kwargs) -> JmApiResp:
        """
        移动端 POST /favorite_folder 统一写入口。
        默认保留多域名重试，非幂等操作（如新建收藏夹）可显式传入 retry_times=0。
        """
        resp = await self.req_api(
            self.API_FAVORITE_FOLDER,
            get=False,
            data=data,
            **kwargs,
        )
        self.require_resp_status_ok(resp)
        return resp

    async def create_favorite_folder(self, folder_name: str, username: str = '') -> JmApiResp:
        """
        新建收藏夹（POST /favorite_folder, type='add'，非幂等操作禁用自动重试以防重复建夹）。
        注：接口返回仅含 status/msg，不含新夹 FID，如需 FID 可随后调用 favorite_folder() 查询；username 为网页端兼容参数，移动端忽略。
        """
        return await self._edit_favorite_folder({
            'type': 'add',
            'folder_name': folder_name,
        }, retry_times=0)

    async def rename_favorite_folder(self, folder_id, folder_name: str, username: str = '') -> JmApiResp:
        """重命名收藏夹（POST /favorite_folder, type='edit'；username 为网页端兼容参数，移动端忽略）。"""
        return await self._edit_favorite_folder({
            'type': 'edit',
            'folder_id': str(folder_id),
            'folder_name': folder_name,
        })

    async def delete_favorite_folder(self, folder_id, username: str = '') -> JmApiResp:
        """
        删除收藏夹（POST /favorite_folder, type='del'；username 为网页端兼容参数，移动端忽略）。
        注意：服务端要求收藏夹为空，若仍有漫画会返回 fail 并抛出异常。
        """
        return await self._edit_favorite_folder({
            'type': 'del',
            'folder_id': str(folder_id),
        })

    async def move_favorite_album(self, album_id, folder_id, username: str = '') -> JmApiResp:
        """
        将已收藏的本子移动到指定收藏夹（POST /favorite_folder, type='move'；username 为网页端兼容参数，移动端忽略）。
        注意：目标 folder_id 必须是已创建的真实收藏夹 FID，服务端不接受 '0'。
        """
        return await self._edit_favorite_folder({
            'type': 'move',
            'folder_id': str(folder_id),
            'aid': JmcomicText.parse_to_jm_id(album_id),
        })

    async def get_daily(self, user_id: str | None = None, daily_id: str | None = None) -> JmApiResp:
        if user_id is None:
            ExceptionTool.require_true(self._user_id is not None, '签到需要传入 user_id 参数，或者先调用 login 方法')
            user_id = self._user_id

        return await self.req_api(self.API_DAILY, params={'user_id': user_id})

    async def daily_checkin(self,
                            daily_id: str | None = None,
                            user_id: str | None = None,
                            old_step: int = 1,
                            date: str | None = None) -> JmDailyCheckinResp:
        """
        移动端每日签到（异步）。
        返回 JmDailyCheckinResp 对象（code=0 签到成功，code=1 今日已签，其余失败抛异常）。
        :param daily_id: 打卡任务ID，未提供时会自动请求 get_daily 获取
        :param user_id: 用户ID，默认读取当前登录用户的uid
        :param old_step: 网页端兼容参数，本端忽略
        :param date: 指定补签日期
        :return: JmDailyCheckinResp
        """
        if user_id is None:
            ExceptionTool.require_true(self._user_id is not None, '签到需要传入 user_id 参数，或者先调用 login 方法')
            user_id = self._user_id

        if daily_id is None:
            daily_resp = await self.get_daily(user_id)
            if 'daily_id' not in daily_resp.res_data:
                ExceptionTool.raises_resp('签到失败：签到信息缺少 daily_id', daily_resp)
            daily_id = daily_resp.res_data['daily_id']

        data = {'user_id': user_id, 'daily_id': daily_id}
        if date is not None:
            data['date'] = str(date)
        resp: JmApiResp = await self.req_api(self.API_DAILY_CHK, get=False, data=data, retry_times=0)

        res_data = resp.res_data
        msg = str(res_data.get('msg', ''))

        if any(kw in msg for kw in self.DAILY_ALREADY_CHECKED_IN_KEYWORDS):
            code = JmDailyCheckinResp.CODE_ALREADY_CHECKED_IN
        elif res_data.get('status') == 'ok' or any(kw in msg for kw in JmcomicText.API_DAILY_SUCCESS_KEYWORDS):
            code = JmDailyCheckinResp.CODE_SUCCESS
        else:
            ExceptionTool.raises_resp(f'签到失败：{msg or res_data}', resp)

        return JmDailyCheckinResp(resp.resp, code, msg, res_data)

    async def album_comment(self,
                            video_id,
                            comment,
                            originator='',
                            status='true',
                            comment_id=None,
                            **kwargs,
                            ) -> JmAlbumCommentResp:
        """
        发表本子评论或回复评论（移动端 POST /comment）。

        - 对齐官方 2.1.15 APK 行为：官方 HttpUtil.fetchPost 不执行自动重试，本方法强制 retry_times=0，
          避免网络超时重发导致重复评论或触发频率限制；
        - originator、status 为网页端兼容参数，移动端接口不使用；
        - 与网页端统一返回 JmAlbumCommentResp，可通过 resp.cid / resp.msg / resp.raw_data 访问结果。
        """
        aid = JmcomicText.parse_to_jm_id(video_id)
        data = {
            'comment': comment,
            'aid': aid,
        }
        if comment_id is not None:
            data['comment_id'] = str(comment_id)

        jm_log('album.comment',
               f'{aid}: [{comment}]' +
               (f' to ({comment_id})' if comment_id is not None else '')
               )

        resp = await self.req_api(
            self.API_COMMENT,
            get=False,
            data=data,
            retry_times=0,
        )
        self.require_resp_status_ok(resp)
        res_data = resp.res_data
        ret = JmAlbumCommentResp(
            resp.resp,
            cid=res_data.get('cid'),
            msg=str(res_data.get('msg', '')),
            raw_data=res_data,
        )
        jm_log('album.comment', f'{aid}: [{comment}] ← ({ret.cid})')
        return ret

    # ======================================================================
    # 域名与状态自动刷新
    # ======================================================================

    async def auto_update_domain(self):
        """通过查询中心服务器下发的配置动态刷新本地的接口可用域名列表"""
        if not JmModuleConfig.FLAG_API_CLIENT_AUTO_UPDATE_DOMAIN:
            return

        if JmModuleConfig.DOMAIN_API_UPDATED_LIST is not None:
            self.update_old_api_domain(JmModuleConfig.DOMAIN_API_UPDATED_LIST)
            return

        await self._ensure_session()
        for url in JmModuleConfig.API_URL_DOMAIN_SERVER_LIST:
            try:
                # AsyncSession 会合并默认请求头，用 None 仅对本次配置请求移除认证信息。
                # noinspection PyUnresolvedReferences
                resp = await self._session.get(url, timeout=10, headers={'Cookie': None, 'Authorization': None})
                text = resp.text
                while text and not text[0].isascii():
                    text = text[1:]
                res_json = JmCryptoTool.decode_resp_data(
                    text, '', JmMagicConstants.API_DOMAIN_SERVER_SECRET
                )
                res_data = json.loads(res_json)
                new_server_list = res_data.get('Server', None)
                if not new_server_list:
                    continue

                jm_log('api.update_domain.success',
                       f'获取到最新的API域名: {new_server_list}')
                JmModuleConfig.DOMAIN_API_UPDATED_LIST = new_server_list
                self.update_old_api_domain(new_server_list)
                return
            except Exception as e:
                jm_log('api.update_domain.error', f'通过[{url}]自动更新API域名失败: {e}')
                continue

        JmModuleConfig.DOMAIN_API_UPDATED_LIST = []

    async def setup(self):
        if self._has_setup:
            return

        await self._ensure_session()

        cls = self.__class__
        async with cls._get_setup_lock():
            if self._has_setup:
                return

            if not cls._has_setup_domain:
                await self.auto_update_domain()
                cls._has_setup_domain = True
            elif JmModuleConfig.FLAG_API_CLIENT_AUTO_UPDATE_DOMAIN:
                self.update_old_api_domain(JmModuleConfig.DOMAIN_API_UPDATED_LIST)

            if JmModuleConfig.FLAG_API_CLIENT_REQUIRE_COOKIES:
                await self.ensure_have_cookies()

            self._has_setup = True
