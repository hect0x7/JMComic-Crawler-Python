from copy import deepcopy
from threading import Lock
from urllib.parse import unquote, urlsplit

from .jm_client_interface import *
from .jm_task_context import bind_jm_task_context


# 抽象基类，实现了域名管理，发请求，重试机制，log，缓存等功能
class AbstractJmClient(JmcomicClient):
    client_key = '__just_for_placeholder_do_not_use_me__'
    func_to_cache = []

    def __init__(self,
                 postman: Postman,
                 domain_list: List[str],
                 retry_times=0,
                 domain_retry_strategy=None,
                 ):
        """
        创建JM客户端

        :param postman: 负责实现HTTP请求的对象，持有cookies、headers、proxies等信息
        :param domain_list: 禁漫域名
        :param retry_times: 重试次数
        """
        self.postman = postman
        self.retry_times = retry_times
        self.domain_list = domain_list
        self.domain_retry_strategy = domain_retry_strategy
        # 记录 API/网页主站域名（self.domain_list）的历史请求失败次数，用于轮询时后置故障域名
        self._domain_fail_count: Dict[str, int] = {}
        # 记录图床 CDN 域名（DOMAIN_IMAGE_LIST 等）的图片下载失败次数，同一客户端多张图片共享图床健康状态
        self._image_domain_fail_count: Dict[str, int] = {}
        # 保护多线程并发下载时对上述两个失败计数字典的读写
        self._domain_fail_lock = Lock()
        self.CLIENT_CACHE = None
        self._username: str | None = None  # help for favorite_folder method
        self._user_id: str | None = None  # help for check_in / get_daily method
        self.jwt_token: str | None = None  # 移动端 API Bearer 鉴权令牌，可按需直接读写
        if domain_retry_strategy:
            domain_retry_strategy(self)
        self.enable_cache()
        self.after_init()

    def after_init(self):
        pass

    def get(self, url, **kwargs):
        return self.request_with_retry(self.postman.get, url, **kwargs)

    def post(self, url, **kwargs):
        return self.request_with_retry(self.postman.post, url, **kwargs)

    def get_meta_data(self, key=None, dv=None):
        return self.postman.get_meta_data(key, dv)

    def __getitem__(self, item):
        return self.postman[item]

    def __setitem__(self, key, value):
        self.postman[key] = value

    @staticmethod
    def _overrides_avs(cookies: dict | None, current: dict | None) -> bool:
        """
        只比较显式传入的 AVS，区分会话替换和普通 Cookie 补充。
        客户端、单次请求和 JmOption 共用此判断。
        """
        return cookies is not None and 'AVS' in cookies and cookies['AVS'] != (current or {}).get('AVS')

    def of_api_url(self, api_path, domain):
        return JmcomicText.format_url(api_path, domain)

    def get_jm_image(self, img_url) -> JmImageResp:
        return self.get(img_url, is_image=True, headers=JmModuleConfig.new_html_headers())

    def _pick_domain(self, candidates: List[str], use_image_domains: bool = False) -> str:
        """从候选域名列表中选出当前历史失败次数最少的节点（次数相同时保持原列表顺序）"""
        fail_dict = self._image_domain_fail_count if use_image_domains else self._domain_fail_count
        if not fail_dict:
            return candidates[0]
        with self._domain_fail_lock:
            snapshot = dict(fail_dict)
        return min(candidates, key=lambda d: snapshot.get(d, 0))

    def _record_domain_failure(self, domain: str, use_image_domains: bool = False) -> None:
        """记录主站域名或图床 CDN 域名的失败次数，使后续重试与后续请求自动避开故障节点"""
        fail_dict = self._image_domain_fail_count if use_image_domains else self._domain_fail_count
        with self._domain_fail_lock:
            fail_dict[domain] = fail_dict.get(domain, 0) + 1

    def request_with_retry(self,
                           request,
                           url,
                           is_image=False,
                           ts=None,
                           retry_times: Optional[int] = None,
                           **kwargs,
                           ):
        """
        统一按次数重试与切换域名机制（对齐 AbstractAsyncJmClient._request_with_retry）：
        - 单次请求最多尝试 1 + retry_times 次（retry_times=0 时仅发 1 次请求，失败立即返回）
        - 相对路径接口请求每次从 self.domain_list 中选失败次数最少的主站域名尝试，故障节点自动后置
        - 禁漫图床图片完整 URL（/media/...）每次从原图床与 DOMAIN_IMAGE_LIST 中选失败次数最少的图床节点尝试
        - 其他普通外链完整 URL 不改写域名，按 retry_times 直接重试原链接

        如果需要拿到域名进行回调处理，可以重写 self.update_request_with_specify_domain 方法，例如更新headers

        :param request: 请求方法
        :param url: 图片url / path (/album/xxx)
        :param is_image: 是否是图片请求
        :param retry_times: 可选的单次请求最大重试次数覆盖（传 0 表示禁用自动重试）
        :param kwargs: 请求方法的kwargs
        """
        max_retry = self.retry_times if retry_times is None else retry_times
        if max_retry < 0:
            raise ValueError(f'retry_times must be >= 0, got {max_retry}')

        if self.domain_retry_strategy and retry_times is None:
            return self.domain_retry_strategy(self,
                                              request,
                                              url,
                                              is_image,
                                              **kwargs,
                                              )

        is_path = url.startswith('/')
        retry_errors = []

        if is_path and not self.domain_list:
            return self.fallback(url, retry_errors)

        if is_path:
            req_path, candidates, use_image_domains = url, self.domain_list, False
        else:
            # 禁漫图床图片链接（https://<domain>/media/...）拆出路径与候选图床列表；普通外链返回 None
            media_info = JmcomicText.parse_jm_media_url(
                url, prefer_original=not self.is_api(),
            ) if is_image else None
            if media_info is not None:
                req_path, candidates = media_info
                use_image_domains = True
            else:
                req_path, candidates, use_image_domains = None, None, False

        for retry in range(max_retry + 1):
            # 每次尝试都按当前失败次数选最小值；不重排候选列表或全局图床列表。
            domain = self._pick_domain(candidates, use_image_domains) if candidates is not None else None
            req_url = self.of_api_url(req_path, domain) if domain is not None else url

            req_kwargs = dict(kwargs)
            if is_path:
                self.update_request_with_specify_domain(req_kwargs, domain, is_image)
                jm_log(self.log_topic(), self.decode(req_url))
            elif is_image:
                self.update_request_with_specify_domain(req_kwargs, domain, is_image)

            if retry != 0:
                domain_desc = f'{domain} of {candidates}' if candidates is not None else 'None'
                jm_log('req.retry',
                       ', '.join([
                           f'次数: [{retry}/{max_retry}]',
                           f'域名: [{domain_desc}]',
                           f'路径: [{req_url}]',
                           f'参数: [{self._format_retry_kwargs(req_url, req_kwargs)}]',
                       ]))

            try:
                resp = request(req_url, **req_kwargs)
                # 在最后返回之前，还可以判断resp是否重试（如图片 HTTP 非 200、非 JSON 或章节数据不完整）
                if ts is None:
                    resp = self.raise_if_resp_should_retry(resp, is_image)
                else:
                    resp = self.raise_if_resp_should_retry(resp, is_image, ts=ts)
                return resp
            except Exception as e:
                # 分别记录主站域名与图床 CDN 域名的失败次数，互不干扰
                if domain is not None:
                    self._record_domain_failure(domain, use_image_domains)
                self.before_retry(e, retry, req_url)
                retry_errors.append({
                    'domain': domain,
                    'url': req_url,
                    'retry': retry,
                    'error': e,
                })

        return self.fallback(url, retry_errors)

    @staticmethod
    def _format_retry_kwargs(req_url: str, req_kwargs: dict) -> str | dict:
        """
        登录表单整段隐藏，其余请求只遮蔽显式传入的 cookies 和认证请求头。
        只修改日志副本，保留实际重试所需的凭据。
        """
        if 'login' in req_url:
            return '#login_form#'
        if 'cookies' in req_kwargs:
            req_kwargs = {**req_kwargs, 'cookies': '***'}
        headers = req_kwargs.get('headers') or {}
        masked = {k: '***' for k in headers if k.lower() in ('authorization', 'cookie')}
        if masked:
            return {**req_kwargs, 'headers': {**headers, **masked}}
        return req_kwargs

    # noinspection PyMethodMayBeStatic,PyUnusedLocal
    def raise_if_resp_should_retry(self, resp, is_image, **kwargs):
        """
        依然是回调，在最后返回之前，还可以判断resp是否重试
        """
        if is_image is True:
            resp = JmImageResp(resp)
            resp.require_success()

        return resp

    def update_request_with_specify_domain(self, kwargs: dict, domain: Optional[str], is_image: bool = False):
        """
        域名自动切换时，用于更新请求参数的回调
        """
        pass

    # noinspection PyMethodMayBeStatic
    def log_topic(self):
        return self.client_key

    # noinspection PyMethodMayBeStatic, PyUnusedLocal
    def before_retry(self, e, retry_count, url):
        jm_log('req.error', str(e))

    def enable_cache(self):
        # noinspection PyDefaultArgument,PyShadowingBuiltins
        def make_key(args, kwds, typed,
                     kwd_mark=(object(),),
                     fasttypes={int, str},
                     tuple=tuple, type=type, len=len):
            key = args
            if kwds:
                key += kwd_mark
                for item in kwds.items():
                    key += item
            if typed:
                key += tuple(type(v) for v in args)
                if kwds:
                    key += tuple(type(v) for v in kwds.values())
            elif len(key) == 1 and type(key[0]) in fasttypes:
                return key[0]
            return hash(key)

        def wrap_func_with_cache(func_name, cache_field_name):
            if hasattr(self, cache_field_name):
                return

            func = getattr(self, func_name)

            def cache_wrapper(*args, **kwargs):
                cache = self.CLIENT_CACHE

                # Equivalent to not enable cache
                if cache is None:
                    return func(*args, **kwargs)

                key = make_key(args, kwargs, False)
                sentinel = object()  # unique object used to signal cache misses

                result = cache.get(key, sentinel)
                if result is not sentinel:
                    return deepcopy(result) if isinstance(result, DetailEntity) else result

                result = func(*args, **kwargs)
                cache[key] = deepcopy(result) if isinstance(result, DetailEntity) else result
                return result

            setattr(self, func_name, cache_wrapper)

        for func_name in self.func_to_cache:
            wrap_func_with_cache(func_name, f'__{func_name}.cache.dict__')

    def set_cache_dict(self, cache_dict: Optional[Dict]):
        self.CLIENT_CACHE = cache_dict

    def get_cache_dict(self):
        return self.CLIENT_CACHE

    def get_domain_list(self):
        return self.domain_list

    def set_domain_list(self, domain_list: List[str]):
        self.domain_list = domain_list

    def fallback(self, url, retry_errors=None):
        tried_domains = list(dict.fromkeys(e['domain'] for e in (retry_errors or []) if e.get('domain')))
        msg = f"请求重试全部失败: [{url}], {tried_domains or self.domain_list}"
        jm_log('req.fallback', msg)
        ExceptionTool.raises(
            msg,
            {ExceptionTool.CONTEXT_KEY_RETRY_ERRORS: retry_errors or []},
            RequestRetryAllFailException,
        )

    # noinspection PyMethodMayBeStatic
    def append_params_to_url(self, url, params):
        from urllib.parse import urlencode

        # 将参数字典编码为查询字符串
        query_string = urlencode(params)
        url = f"{url}?{query_string}"
        return url

    # noinspection PyMethodMayBeStatic
    def decode(self, url: str):
        if not JmModuleConfig.FLAG_DECODE_URL_WHEN_LOGGING or '/search/' not in url:
            return url

        from urllib.parse import unquote
        return unquote(url.replace('+', ' '))


# 基于网页实现的JmClient
class JmHtmlClient(AbstractJmClient):
    client_key = 'html'

    func_to_cache = ['search', 'fetch_detail_entity']
    API_VOTE_ALBUM = '/ajax/vote_album'
    API_WATCH_LIST = '/user/{username}/favorite/watchlist'
    API_REMOVE_WATCH_LIST = '/ajax/remove_album_playlist'
    API_ALBUM_TRACKING = '/user/{username}/tracking'
    API_USER_PROFILE = '/user/{username}'
    API_DAILY_SIGN = '/ajax/user_daily_sign'

    API_SEARCH = '/search/photos'
    API_CATEGORY = '/albums'
    API_SERIALIZATION = '/serialization'
    API_WEEK = '/week'
    API_ALBUM_PAGINATION = '/ajax/album_pagination'
    API_FORUM = '/ajax/forum_more'

    @classmethod
    def _check_ajax_favorite_resp(cls, resp, url: str, auth_keyword: str):
        cls.raise_if_auth_expired(resp, url)
        res = resp.json()
        if res['status'] != 1:
            error_msg = JmcomicText.parse_ajax_alert_msg(res['msg'])
            etype = AuthExpiredException if auth_keyword in error_msg else ResponseUnexpectedException
            cls.raise_request_error(resp, error_msg, etype=etype)
        return resp

    @classmethod
    def _check_ajax_vote_resp(cls, resp, url: str) -> JmJsonResp:
        """
        校验网页端点赞接口（/ajax/vote_album）响应（同步与异步客户端共用）：
        先检查登录重定向与 HTTP/JSON 成功状态，若业务返回 status=0 或 err=True，
        解析 Bootstrap alert 提示并抛出响应异常。
        """
        cls.raise_if_auth_expired(resp, url)
        json_resp = JmJsonResp(resp)
        json_resp.require_success()
        res = json_resp.json()
        if not isinstance(res, dict):
            cls.raise_request_error(resp, f'点赞响应格式异常: {resp.text}')
        if res.get('status') in (0, '0') or res.get('err') is True:
            error_msg = JmcomicText.parse_ajax_alert_msg(res.get('msg'))
            cls.raise_request_error(resp, error_msg)
        return json_resp

    @classmethod
    def _check_ajax_remove_watchlist_resp(cls, resp, url: str) -> JmJsonResp:
        """
        校验网页端移除观看历史接口（/ajax/remove_album_playlist）响应（同步与异步客户端共用）：
        成功要求返回 status=1；失败时若提示命中未登录文案则抛出 AuthExpiredException，
        否则抛出 ResponseUnexpectedException。
        """
        cls.raise_if_auth_expired(resp, url)
        json_resp = JmJsonResp(resp)
        json_resp.require_success()
        res = json_resp.json()
        if not isinstance(res, dict) or res.get('status') not in (1, '1'):
            raw_msg = res.get('msg') if isinstance(res, dict) else None
            error_msg = JmcomicText.parse_ajax_alert_msg(raw_msg) if raw_msg else '移除观看历史失败'
            etype = (
                AuthExpiredException
                if JmcomicText.HTML_AJAX_DEL_WATCHLIST_AUTH_MSG in error_msg
                else ResponseUnexpectedException
            )
            cls.raise_request_error(resp, error_msg, etype=etype)
        return json_resp

    @classmethod
    def _parse_ajax_comment_resp(cls, resp, url: str) -> JmAlbumCommentResp:
        cls.raise_if_auth_expired(resp, url)
        json_resp = JmJsonResp(resp)
        json_resp.require_success()
        res = json_resp.json()
        if not isinstance(res, dict) or res.get('err') is not False:
            msg = JmcomicText.parse_ajax_alert_msg(res.get('msg') if isinstance(res, dict) else None)
            etype = (
                AuthExpiredException
                if isinstance(msg, str) and JmcomicText.HTML_AJAX_COMMENT_AUTH_MSG in msg
                else ResponseUnexpectedException
            )
            cls.raise_request_error(resp, msg, etype=etype)

        return JmAlbumCommentResp(
            resp,
            cid=res.get('cid'),
            msg=str(res.get('msg', '')),
            raw_data=res,
        )

    def add_favorite_album(self,
                           album_id,
                           folder_id='0',
                           ):
        aid = JmcomicText.parse_to_jm_id(album_id)
        resp = self.post(
            '/ajax/favorite_album',
            data={
                'album_id': aid,
                'fid': str(folder_id),
            },
        )
        return self._check_ajax_favorite_resp(
            resp,
            '/ajax/favorite_album',
            JmcomicText.HTML_AJAX_ADD_FAVORITE_AUTH_MSG,
        )

    def delete_favorite_album(self,
                              album_id,
                              folder_id='0',
                              ):
        aid = JmcomicText.parse_to_jm_id(album_id)
        resp = self.post(
            '/ajax/delete_favorite_album',
            data={
                'album_id': aid,
            },
        )
        return self._check_ajax_favorite_resp(
            resp,
            '/ajax/delete_favorite_album',
            JmcomicText.HTML_AJAX_DEL_FAVORITE_AUTH_MSG,
        )

    @classmethod
    def _resolve_favorite_username(cls, client, username: str, method_name: str) -> str:
        if username == '':
            ExceptionTool.require_true(
                client._username is not None,
                f'{method_name}方法需要传username参数或先调用login方法',
            )
            return client._username
        return username

    @classmethod
    def _check_favorite_folder_html_resp(cls, resp):
        if resp.status_code != 200:
            cls.raise_request_error(resp, f'收藏夹操作失败，状态码为{resp.status_code}')
        error_msg, has_success = JmcomicText.parse_html_favorite_toastr(resp.text)
        if error_msg is not None:
            cls.raise_request_error(resp, error_msg)
        if not has_success:
            cls.raise_request_error(resp, '收藏夹操作失败（请检查参数是否合法，例如目标 folder_id 不能为 0）')
        return resp

    def _edit_favorite_folder(self,
                              data: Dict[str, str],
                              username: str,
                              method_name: str,
                              **kwargs,
                              ):
        user = self._resolve_favorite_username(self, username, method_name)
        url = f'/user/{user}/favorite/albums'
        resp = self.post(url, data=data, **kwargs)
        self.raise_if_auth_expired(resp, url)
        return self._check_favorite_folder_html_resp(resp)

    def create_favorite_folder(self, folder_name: str, username: str = ''):
        """
        网页端新建收藏夹（POST /user/{username}/favorite/albums，非幂等操作禁用自动重试）。
        注：若尚未调用 login()，需显式传入 username。
        """
        return self._edit_favorite_folder(
            {'addfolder-name': folder_name},
            username,
            'create_favorite_folder',
            retry_times=0,
        )

    def rename_favorite_folder(self, folder_id, folder_name: str, username: str = ''):
        """
        网页端重命名收藏夹（POST /user/{username}/favorite/albums）。
        """
        return self._edit_favorite_folder(
            {'editfolder-fid': str(folder_id), 'editfolder-name': folder_name},
            username,
            'rename_favorite_folder',
        )

    def delete_favorite_folder(self, folder_id, username: str = ''):
        """
        网页端删除空收藏夹（POST /user/{username}/favorite/albums）。
        注意：服务端要求收藏夹为空，若仍有漫画会返回错误并抛异常。
        """
        return self._edit_favorite_folder({'deletefolder-name': str(folder_id)}, username, 'delete_favorite_folder')

    def move_favorite_album(self, album_id, folder_id, username: str = ''):
        """
        网页端将已收藏的本子移动到指定收藏夹（POST /user/{username}/favorite/albums）。
        注意：目标 folder_id 必须是已创建的真实收藏夹 FID，服务端不接受 '0'。
        """
        return self._edit_favorite_folder(
            {
                'movefolder-fid': str(folder_id),
                'movefolder-aid': JmcomicText.parse_to_jm_id(album_id),
            },
            username,
            'move_favorite_album',
        )

    def get_album_detail(self, album_id, allow_redirect=True) -> JmAlbumDetail:
        return self.fetch_detail_entity(album_id, 'album')

    def get_photo_detail(self,
                         photo_id,
                         fetch_album=True,
                         fetch_scramble_id=True,
                         ) -> JmPhotoDetail:
        photo: JmPhotoDetail = self.fetch_detail_entity(photo_id, 'photo')

        # 一并获取该章节的所处本子
        if fetch_album:
            photo.from_album = self.get_album_detail(photo.album_id)

        return photo

    def fetch_detail_entity(self, jmid, prefix) -> DetailType:
        # 参数校验
        jmid = JmcomicText.parse_to_jm_id(jmid)

        # 请求
        resp = self.get_jm_html(f"/{prefix}/{jmid}")

        # 用 JmcomicText 解析 html，返回实体类
        if prefix == 'album':
            return JmcomicText.analyse_jm_album_html(resp.text)

        if prefix == 'photo':
            return JmcomicText.analyse_jm_photo_html(resp.text)

        raise ValueError(f"不支持的 prefix 类型: {prefix}")

    def search(self,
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

        url = self.build_search_url(self.API_SEARCH, category, sub_category)

        resp = self.get_jm_html(
            self.append_params_to_url(url, params),
            allow_redirects=True,
        )

        # 检查是否发生了重定向
        # 因为如果搜索的是禁漫车号，会直接跳转到本子详情页面
        if resp.redirect_count != 0 and '/album/' in resp.url:
            album = JmcomicText.analyse_jm_album_html(resp.text)
            return JmSearchPage.wrap_single_album(album, page)
        else:
            return JmPageTool.parse_html_to_search_page(resp.text, page)

    @classmethod
    def build_search_url(cls, base: str, category: str, sub_category: Optional[str]):
        """
        构建网页搜索/分类的URL

        示例：
        :param base: "/search/photos"
        :param category CATEGORY_DOUJIN
        :param sub_category SUB_DOUJIN_CG
        :return "/search/photos/doujin/sub/CG"
        """
        if category == JmMagicConstants.CATEGORY_ALL:
            return base

        if sub_category is None:
            return f'{base}/{category}'
        else:
            return f'{base}/{category}/sub/{sub_category}'

    def categories_filter(self,
                          page: int,
                          time: str,
                          category: str,
                          order_by: str,
                          sub_category: str | None = None,
                          ) -> JmCategoryPage:
        params = {
            'page': page,
            'o': order_by,
            't': time,
        }

        url = self.build_search_url(self.API_CATEGORY, category, sub_category)

        resp = self.get_jm_html(
            self.append_params_to_url(url, params),
            allow_redirects=True,
        )

        return JmPageTool.parse_html_to_category_page(resp.text, page)

    def get_categories(self) -> dict[str, Any]:
        """
        仅移动端 API 客户端支持。
        """
        raise NotImplementedError('get_categories 仅移动端 API 客户端支持，请改用 impl="api"')

    def serialization(self,
                      date: int | str = JmMagicConstants.SERIALIZATION_DATE_FINISHED,
                      ser_type: str = JmMagicConstants.SERIALIZATION_TYPE_ALL,
                      page: int = 1,
                      ) -> JmSerializationPage:
        ExceptionTool.require_true(page >= 1, f'页码必须大于等于1: {page}')
        if page > 1:
            return JmSerializationPage([], 0, page)

        resp = self.get_jm_html(f'{self.API_SERIALIZATION}/{date}', allow_redirects=True)
        return JmPageTool.parse_html_to_serialization_page(resp.text, ser_type, page)

    def hot_tags(self) -> list[str]:
        resp = self.get_jm_html(self.API_CATEGORY, allow_redirects=True)
        return JmPageTool.parse_html_to_hot_tags(resp.text)

    def latest(self, page: int = 1) -> JmSearchPage:
        ExceptionTool.require_true(page >= 1, f'页码必须大于等于1: {page}')
        return self.categories_filter(page, JmMagicConstants.TIME_ALL, JmMagicConstants.CATEGORY_ALL,
                                      JmMagicConstants.ORDER_BY_LATEST)

    def random_recommend(self) -> JmSearchPage:
        """
        仅移动端 API 客户端支持。
        """
        raise NotImplementedError('random_recommend 仅移动端 API 客户端支持，请改用 impl="api"')

    @classmethod
    def build_week_url(cls, category_id: int | str | None) -> str:
        cid = '' if category_id is None else str(category_id).strip()
        return f'{cls.API_WEEK}/{cid}' if cid else cls.API_WEEK

    def get_week(self) -> dict[str, list[dict[str, str]]]:
        resp = self.get_jm_html(self.API_WEEK, allow_redirects=True)
        return JmPageTool.parse_html_to_week_data(resp.text)

    def week_filter(self,
                    category_id: int | str | None = None,
                    week_type: str = JmMagicConstants.WEEK_TYPE_MANGA,
                    page: int = 1,
                    ) -> JmWeekPage:
        page = int(page)
        ExceptionTool.require_true(page >= 1, f'页码必须大于等于1: {page}')
        if page > 1:
            # 网页端每周必看单页返回当期全部内容且忽略 page 参数，page > 1 返回空页防止翻页死循环
            return JmWeekPage([], 0, page)

        url = self.build_week_url(category_id)
        if week_type:
            url = self.append_params_to_url(url, {'type': week_type})
        resp = self.get_jm_html(url, allow_redirects=True)
        return JmPageTool.parse_html_to_week_page(resp.text, page)

    # -- 帐号管理 --

    @staticmethod
    def _build_login_status_error_msg(resp) -> str:
        msg = f'登录失败，状态码为{resp.status_code}'
        location = resp.headers.get('Location') or resp.headers.get('location')
        if location:
            msg += f'（重定向至 {location}，请更换可用网页域名或改用 API 客户端）'
        return msg

    def login(self,
              username,
              password,
              id_remember='on',
              login_remember='on',
              ):
        """
        返回response响应对象
        """

        data = {
            'username': username,
            'password': password,
            'id_remember': id_remember,
            'login_remember': login_remember,
            'submit_login': '',
        }

        # 仅在本次登录请求中剥离旧 AVS，不修改客户端共享 cookies，避免服务端复用过期 session 且失败时无需回滚
        req_cookies = {
            k: v for k, v in (self.get_meta_data('cookies') or {}).items()
            if k != 'AVS'
        }

        resp = self.post('/login',
                         data=data,
                         cookies=req_cookies,
                         allow_redirects=False,
                         )

        if resp.status_code != 200:
            self.raise_request_error(resp, self._build_login_status_error_msg(resp))

        res = resp.json()
        if res.get('status') != 1:
            errors = res.get('errors') or [res.get('msg', '登录失败')]
            self.raise_request_error(resp, f'登录失败：{errors[0]}')

        new_cookies = dict(resp.cookies)
        if not new_cookies.get('AVS'):
            self.raise_request_error(resp, '登录失败：响应未返回有效 AVS')

        self['cookies'] = {**req_cookies, **new_cookies}
        self._username = username
        self._user_id = self.jwt_token = None

        return resp

    def favorite_folder(self,
                        page=1,
                        order_by=JmMagicConstants.ORDER_FF_FAVORITE_TIME,
                        folder_id='0',
                        username='',
                        ) -> JmFavoritePage:
        username = self._resolve_favorite_username(self, username, 'favorite_folder')

        url = f'/user/{username}/favorite/albums'
        resp = self.get_jm_html(
            url,
            params={
                'page': page,
                'o': order_by,
                'folder': folder_id,
            }
        )
        self.raise_if_auth_expired(resp, url)

        return JmPageTool.parse_html_to_favorite_page(resp.text, page)

    def like_album(self, album_id) -> JmJsonResp:
        aid = JmcomicText.parse_to_jm_id(album_id)
        resp = self.post(
            self.API_VOTE_ALBUM,
            data={'album_id': aid, 'vote': 'likes'},
            retry_times=0,
        )
        return self._check_ajax_vote_resp(resp, self.API_VOTE_ALBUM)

    def watch_list(self, page: int = 1, username: str = '') -> JmWatchListPage:
        ExceptionTool.require_true(page >= 1, 'page 必须大于等于 1')
        user = self._resolve_favorite_username(self, username, 'watch_list')
        path = self.API_WATCH_LIST.format(username=user)
        url = self.append_params_to_url(path, {'page': page}) if page > 1 else path
        resp = self.get_jm_html(url, allow_redirects=True)
        self.raise_if_auth_expired(resp, url)
        if self._is_out_of_range_redirect(resp, path, page):
            return JmWatchListPage([], 0, page, has_next_page=False)
        return JmPageTool.parse_html_to_watch_list(resp.text, page)

    def delete_watch_list(self, album_id) -> JmJsonResp:
        """
        从观看历史中移除本子（POST /ajax/remove_album_playlist，非幂等禁重试）。
        """
        aid = JmcomicText.parse_to_jm_id(album_id)
        resp = self.post(
            self.API_REMOVE_WATCH_LIST,
            data={'video_id': aid, 'list': 'watchlist'},
            retry_times=0,
        )
        return self._check_ajax_remove_watchlist_resp(resp, self.API_REMOVE_WATCH_LIST)

    def album_tracking(self, page: int = 1, username: str = '') -> JmTrackingPage:
        ExceptionTool.require_true(page >= 1, 'page 必须大于等于 1')
        user = self._resolve_favorite_username(self, username, 'album_tracking')
        path = self.API_ALBUM_TRACKING.format(username=user)
        url = self.append_params_to_url(path, {'page': page}) if page > 1 else path
        resp = self.get_jm_html(url, allow_redirects=True)
        self.raise_if_auth_expired(resp, url)
        if self._is_out_of_range_redirect(resp, path, page):
            return JmTrackingPage([], 0, page, has_next_page=False)
        return JmPageTool.parse_html_to_album_tracking(resp.text, page)

    def get_user_profile(self, user_id: str | None = None, username: str = '') -> dict[str, Any]:
        """
        读取用户资料。user_id 为移动端兼容参数，本端忽略。
        """
        user = self._resolve_favorite_username(self, username, 'get_user_profile')
        url = self.API_USER_PROFILE.format(username=user)
        resp = self.get_jm_html(url, allow_redirects=True)
        self.raise_if_auth_expired(resp, url)
        return JmPageTool.parse_html_to_user_profile(resp.text)

    # noinspection PyTypeChecker
    def get_username_from_cookies(self) -> str:
        # cookies = self.get_meta_data('cookies', None)
        # if not cookies:
        #     ExceptionTool.raises('未登录，无法获取到对应的用户名，请给favorite方法传入username参数')
        # 解析cookies，可能需要用到 phpserialize，比较麻烦，暂不实现
        pass

    def get_or_fetch_daily_id(self, daily_id: str | None = None) -> str:
        if daily_id is None:
            resp_home = self.get_jm_html('/')
            daily_id = JmcomicText.parse_daily_id(resp_home.text)
            ExceptionTool.require_true(bool(daily_id), '未能从首页获取到 daily_id，请手动传入 daily_id 参数')
        return str(daily_id)

    def get_daily(self,
                  user_id: str | None = None,
                  daily_id: str | None = None
                  ) -> JmJsonResp:
        """
        网页端获取每日签到信息与日历打卡记录。
        返回值格式参考 JmUserClient.get_daily 文档。
        :param user_id: 兼容参数，网页端不需要
        :param daily_id: 如果外界提前获取了，可直接传递参数，使得本方法内部少一次网络请求查询。
        :return: JmJsonResp
        """
        daily_id = self.get_or_fetch_daily_id(daily_id)
        resp = self.get(
            '/ajax/user_daily_event',
            params={'daily_id': daily_id},
        )
        ret = JmJsonResp(resp)
        ret.require_success()
        return ret

    def daily_checkin(self,
                      daily_id: str | None = None,
                      user_id: str | None = None,
                      old_step: int = 1,
                      date: str | None = None,
                      ) -> JmDailyCheckinResp:
        """
        网页端每日签到。
        返回 JmDailyCheckinResp 对象：
        - code=0 (或 status=0): 签到成功
        - code=1 (或 status=1): 重复签到（今日已完成打卡）
        - 其余失败情况直接抛出异常
        :param daily_id: 打卡任务ID，未提供时会自动从首页提取
        :param user_id: 移动端兼容参数，本端忽略
        :param old_step: 连续签到天数阶段，默认为 1
        :param date: 移动端兼容参数，网页端暂不支持指定日期补签，传入非 None 将抛出 NotImplementedError
        :return: JmDailyCheckinResp
        """
        if date is not None:
            raise NotImplementedError('网页端暂不支持指定日期补签，请改用 impl="api"')
        daily_id = self.get_or_fetch_daily_id(daily_id)
        resp = self.post(
            self.API_DAILY_SIGN,
            data={
                'daily_id': daily_id,
                'oldStep': str(old_step),
            },
            retry_times=0,
        )
        self.raise_if_auth_expired(resp, self.API_DAILY_SIGN)
        if resp.status_code != 200:
            self.raise_request_error(resp, f'签到请求失败，HTTP状态码: {resp.status_code}')

        res = resp.json()
        status = res.get('status')
        error = res.get('error')
        msg = str(res.get('msg', ''))

        # 网页端 /ajax/user_daily_sign 实测返回格式：
        # - 重复签到: {"msg": "", "error": "finished"} 或 {"status": 0, "msg": "...已签到..."}
        # - 签到成功: {"status": 1, "msg": "..."}
        if status == 1:
            code = JmDailyCheckinResp.CODE_SUCCESS
        elif error == 'finished' or (status == 0 and any(kw in msg for kw in self.DAILY_ALREADY_CHECKED_IN_KEYWORDS)):
            code = JmDailyCheckinResp.CODE_ALREADY_CHECKED_IN
        else:
            self.raise_request_error(resp, f'签到失败：{msg or error or status}')

        return JmDailyCheckinResp(resp, code, msg, res)

    def get_jm_html(self, url, **kwargs):
        """
        请求禁漫网页的入口
        """
        resp = self.get(url, **kwargs)

        if resp.status_code != 200:
            # 检查是否是特殊的状态码（JmModuleConfig.JM_ERROR_STATUS_CODE）
            # 如果是，直接抛出异常
            self.check_special_http_code(resp)
            # 运行到这里说明上一步没有抛异常，说明是未知状态码，抛异常兜底处理
            self.raise_request_error(resp)

        # 检查请求是否成功
        self.require_resp_success_else_raise(resp, url)

        return resp

    def update_request_with_specify_domain(self, kwargs: dict, domain: Optional[str], is_image=False):
        if is_image:
            return

        latest_headers = kwargs.get('headers', None)
        base_headers = dict(self.get_meta_data('headers', None) or JmModuleConfig.new_html_headers(domain))
        base_headers.update(latest_headers or {})
        kwargs['headers'] = base_headers

    @classmethod
    def raise_request_error(cls, resp, msg: Optional[str] = None, etype=ResponseUnexpectedException):
        """
        请求如果失败，统一由该方法抛出异常
        """
        if msg is None:
            msg_tail = '' if JmModuleConfig.FLAG_DUMP_HTML_ON_REGEX_ERROR else ('，可通过设置 '
                                                                                'JmModuleConfig.FLAG_DUMP_HTML_ON_REGEX_ERROR = '
                                                                                'True 将响应文本保存到文件')
            msg = f"请求失败，" \
                  f"响应状态码为{resp.status_code}，" \
                  f"URL=[{resp.url}]，" \
                  + (f"响应文本=[{resp.text}]" if len(resp.text) < 200 else
                     f'响应文本过长(len={len(resp.text)})，不打印{msg_tail}'
                     )

            # 当 flag 开启时，将过长的响应文本持久化到文件，方便debug
            if len(resp.text) >= 200 and JmModuleConfig.FLAG_DUMP_HTML_ON_REGEX_ERROR:
                dump_path = ExceptionTool.dump_html_to_file(resp.text, msg)
                if dump_path is not None:
                    msg += f'\n已将响应文本持久化到文件: [{dump_path}]'

        ExceptionTool.raises_resp(msg, resp, etype)

    def album_comment(self,
                      video_id,
                      comment,
                      originator='',
                      status='true',
                      comment_id=None,
                      **kwargs,
                      ) -> JmAlbumCommentResp:
        aid = JmcomicText.parse_to_jm_id(video_id)
        data = {
            'video_id': aid,
            'comment': comment,
            'originator': originator,
            'status': status,
        }

        # 处理回复评论
        if comment_id is not None:
            data.pop('status')
            data['comment_id'] = comment_id
            data['is_reply'] = 1
            data['forum_subject'] = 1

        jm_log('album.comment',
               f'{aid}: [{comment}]' +
               (f' to ({comment_id})' if comment_id is not None else '')
               )

        resp = self.post('/ajax/album_comment', data=data, retry_times=0)
        ret = self._parse_ajax_comment_resp(resp, '/ajax/album_comment')
        jm_log('album.comment', f'{aid}: [{comment}] ← ({ret.cid})')

        return ret

    def album_pagination(self,
                         jm_id: str,
                         page=1,
                         series=1,
                         with_ad_wcm=1,
                         need_total=True,
                         ) -> JmAlbumCommentPage:
        resp = self.post(
            self.API_ALBUM_PAGINATION,
            data={
                'video_id': JmcomicText.parse_to_jm_id(jm_id),
                'page': page,
                'series': series,
                'with_ad_wcm': with_ad_wcm,
            }
        )

        ret = JmJsonResp(resp)
        ret.require_success()
        comment_page = JmPageTool.parse_html_to_album_comment_page(ret.model(), page)
        if need_total:
            album = self.get_album_detail(jm_id)
            comment_page.total = album.comment_count

        return comment_page

    def forum_pagination(self,
                         page=1,
                         with_ad_wcm=1,
                         ) -> JmAlbumCommentPage:
        resp = self.post(
            self.API_FORUM,
            data={
                'page': page,
                'with_ad_wcm': with_ad_wcm,
            },
        )
        ret = JmJsonResp(resp)
        ret.require_success()
        return JmPageTool.parse_html_to_album_comment_page(ret.model(), page)

    @staticmethod
    def _is_out_of_range_redirect(resp, path: str, page: int) -> bool:
        """
        判断网页端观看历史/追更列表翻页（page > 1）是否触发了服务端的页码越界 302 重定向。
        服务端在页码越界时可能跳回首页、/albums，甚至保留 /tracking 后缀但丢掉路径中的用户名，
        因此按完整请求路径比对最终 URL；同时显式排除 Cloudflare 质询响应（cf-mitigated 头或质询页 HTML），
        防止把反爬拦截页误判为正常越界空页而静默吞掉。
        """
        if page <= 1 or resp.redirect_count == 0:
            return False

        # 越界跳转也可能保留 /tracking 后缀，但丢掉路径里的用户名。
        final_path = unquote(urlsplit(str(resp.url)).path).rstrip('/')
        return (final_path.casefold() != path.rstrip('/').casefold()
                and resp.headers.get('cf-mitigated') != 'challenge'
                and not JmcomicText.pattern_html_cloudflare_challenge.search(resp.text))

    @classmethod
    def raise_if_auth_expired(cls, resp, url: str):
        """
        检查网页端受保护页面请求是否因未登录或登录态已失效而被重定向到 /login。
        """
        req_path = urlsplit(str(url)).path.rstrip('/')
        if req_path == '/login':
            return

        resp_url: str = str(resp.url)
        resp_path = urlsplit(resp_url).path.rstrip('/')
        if resp_path == '/login':
            ExceptionTool.raises_resp(
                f'未登录或登录状态已失效，请求 [{url}] 被重定向到登录页 [{resp_url}]',
                resp,
                AuthExpiredException,
            )

    @classmethod
    def require_resp_success_else_raise(cls, resp, url: str):
        """
        :param resp: 响应对象
        :param url: /photo/12412312
        """
        resp_url: str = str(resp.url)

        # 1. 是否是特殊的内容
        cls.check_special_text(resp)

        # 2. 检查响应是否重定向到了错误网页（/error/xxx）
        if resp.redirect_count == 0 or '/error/' not in resp_url:
            return

        # 3. 检查错误类型
        def match_case(error_path):
            return resp_url.endswith(error_path) and not url.endswith(error_path)

        # 3.1 album_missing
        if match_case('/error/album_missing'):
            ExceptionTool.raise_missing(resp, JmcomicText.parse_to_jm_id(url))

        # 3.2 user_missing
        if match_case('/error/user_missing'):
            ExceptionTool.raises_resp('此用戶名稱不存在，或者你没有登录，請再次確認使用名稱', resp)

        # 3.3 invalid_module
        if match_case('/error/invalid_module'):
            ExceptionTool.raises_resp('發生了無法預期的錯誤。若問題持續發生，請聯繫客服支援', resp)

    @classmethod
    def check_special_text(cls, resp):
        html = resp.text
        url = resp.url

        if len(html) > 500:
            return

        for content, reason in JmModuleConfig.JM_ERROR_RESPONSE_TEXT.items():
            if content not in html:
                continue

            cls.raise_request_error(
                resp,
                f'{reason}({content})'
                + (f': {url}' if url is not None else '')
            )

    @classmethod
    def check_special_http_code(cls, resp):
        code = resp.status_code
        url = resp.url

        error_msg = JmModuleConfig.JM_ERROR_STATUS_CODE.get(int(code), None)
        if error_msg is None:
            return

        cls.raise_request_error(
            resp,
            f"请求失败，"
            f"响应状态码为{code}，"
            f'原因为: [{error_msg}], '
            + (f'URL=[{url}]' if url is not None else '')
        )


# 基于禁漫移动端（APP）实现的JmClient
class JmApiClient(AbstractJmClient):
    client_key = 'api'
    func_to_cache = ['search', 'fetch_detail_entity']

    API_LOGIN = '/login'
    API_LIKE = '/like'
    API_WATCH_LIST = '/watch_list'
    API_ALBUM_TRACKING = '/album_tracking'
    API_ALBUM_SERTRACKING = '/album_sertracking'
    API_USEREDIT = '/useredit'
    API_COMMENT_DELETE = '/comment_delete'
    API_TAGS_FAVORITE = '/tags_favorite'
    API_TAGS_FAVORITE_UPDATE = '/tags_favorite_update'

    API_SEARCH = '/search'
    API_CATEGORIES_FILTER = '/categories/filter'
    API_CATEGORIES = '/categories'
    API_SERIALIZATION = '/serialization'
    API_HOT_TAGS = '/hot_tags'
    API_LATEST = '/latest'
    API_RANDOM_RECOMMEND = '/random_recommend'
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

    def search(self,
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
        网页端兼容参数 category、sub_category，本端忽略。
        服务端忽略旧 t 参数，按时间筛选请使用 year/month。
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

        resp = self.req_api(self.append_params_to_url(self.API_SEARCH, params))

        # 直接搜索禁漫车号，发生重定向的响应数据 resp.model_data
        # {
        #   "search_query": "310311",
        #   "total": 1,
        #   "redirect_aid": "310311",
        #   "content": []
        # }
        data = resp.model_data
        if data.get('redirect_aid', None) is not None:
            aid = data.redirect_aid
            return JmSearchPage.wrap_single_album(self.get_album_detail(aid), page)

        return JmPageTool.parse_api_to_search_page(data, page)

    def categories_filter(self,
                          page: int,
                          time: str,
                          category: str,
                          order_by: str,
                          sub_category: str | None = None,
                          ) -> JmCategoryPage:
        """
        移动端将副分类拼接到主分类。no_mosaic 等带下划线的值以服务端实际行为为准。
        """
        # o: mv, mv_m, mv_w, mv_t
        o = f'{order_by}_{time}' if time != JmMagicConstants.TIME_ALL else order_by
        if sub_category and category and category != JmMagicConstants.CATEGORY_ALL:
            category = f'{category}_{sub_category}'

        params = {
            'page': page,
            'order': '',  # 该参数为空
            'c': category,
            'o': o,
        }

        resp = self.req_api(self.append_params_to_url(self.API_CATEGORIES_FILTER, params))

        return JmPageTool.parse_api_to_search_page(resp.model_data, page)

    def get_categories(self) -> dict[str, Any]:
        """
        仅移动端 API 客户端支持，返回原始分类目录和区块。
        """
        return self.req_api(self.API_CATEGORIES).res_data

    def serialization(self,
                      date: int | str = JmMagicConstants.SERIALIZATION_DATE_FINISHED,
                      ser_type: str = JmMagicConstants.SERIALIZATION_TYPE_ALL,
                      page: int = 1,
                      ) -> JmSerializationPage:
        ExceptionTool.require_true(page >= 1, f'页码必须大于等于1: {page}')
        params = {'type': ser_type, 'date': str(date), 'page': page}
        resp = self.req_api(self.API_SERIALIZATION, params=params)
        return JmPageTool.parse_api_to_serialization_page(resp.res_data, page)

    def hot_tags(self) -> list[str]:
        resp = self.req_api(self.API_HOT_TAGS)
        return [str(tag) for tag in resp.res_data]

    def latest(self, page: int = 1) -> JmSearchPage:
        ExceptionTool.require_true(page >= 1, f'页码必须大于等于1: {page}')
        resp = self.req_api(self.API_LATEST, params={'page': page - 1})
        return JmPageTool.parse_api_to_album_list_page(resp.res_data, page)

    def random_recommend(self) -> JmSearchPage:
        """
        仅移动端 API 客户端支持。
        """
        resp = self.req_api(self.API_RANDOM_RECOMMEND)
        return JmPageTool.parse_api_to_album_list_page(resp.res_data, 1)

    def get_week(self) -> dict[str, list[dict[str, str]]]:
        resp = self.req_api(self.API_WEEK)
        return JmPageTool.parse_api_to_week_data(resp.model_data)

    def week_filter(self,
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
        resp = self.req_api(self.append_params_to_url(self.API_WEEK_FILTER, params))
        return JmPageTool.parse_api_to_week_page(resp.model_data, page)

    def get_album_detail(self, album_id, allow_redirect=True) -> JmAlbumDetail:
        album: JmAlbumDetail = self.fetch_detail_entity(
            album_id,
            JmModuleConfig.album_class(),
        )
        if allow_redirect and album.series_id not in ('0', '', album.album_id):
            jm_log('api.album_redirect',
                   f'请求本子详情传入的ID[{album.album_id}]实为章节ID，自动重定向到所属本子ID[{album.series_id}]')
            return self.get_album_detail(album.series_id, allow_redirect=False)
        return album

    def get_photo_detail(self,
                         photo_id,
                         fetch_album=True,
                         fetch_scramble_id=True,
                         ) -> JmPhotoDetail:
        photo: JmPhotoDetail = self.fetch_detail_entity(photo_id,
                                                        JmModuleConfig.photo_class(),
                                                        )
        if fetch_album or fetch_scramble_id:
            self.fetch_photo_additional_field(photo, fetch_album, fetch_scramble_id)

        return photo

    def get_scramble_id(self, photo_id, album_id=None):
        """
        带有缓存的fetch_scramble_id，缓存位于 JmModuleConfig.SCRAMBLE_CACHE
        """
        cache = JmModuleConfig.SCRAMBLE_CACHE
        if photo_id in cache:
            return cache[photo_id]

        if album_id is not None and album_id in cache:
            return cache[album_id]

        scramble_id = self.fetch_scramble_id(photo_id)
        cache[photo_id] = scramble_id
        if album_id is not None:
            cache[album_id] = scramble_id

        return scramble_id

    def fetch_detail_entity(self, jmid, clazz: Type[DetailType]) -> DetailType:
        """
        Fetches a JM entity (album or chapter) by its JM ID and returns it as an instance of `clazz`.
        
        Parameters:
            jmid (str | int): JM ID or value parseable to a JM ID.
            clazz (type): Entity class to parse the response into (e.g., `JmAlbumDetail` or a chapter/detail class).
        
        Returns:
            object: An instance of `clazz` populated from the API response data.
        
        Raises:
            Exception: Raised via ExceptionTool.raise_missing if the API response lacks required data.
        """
        jmid = JmcomicText.parse_to_jm_id(jmid)
        url = self.API_ALBUM if issubclass(clazz, JmAlbumDetail) else self.API_CHAPTER
        resp = self.req_api(self.append_params_to_url(
            url,
            {
                'id': jmid
            })
        )

        if not resp.encoded_data or resp.res_data.get('name') is None:
            ExceptionTool.raise_missing(resp, jmid)

        return JmApiAdaptTool.parse_entity(resp.res_data, clazz)

    def fetch_scramble_id(self, photo_id):
        """
        请求scramble_id
        """
        photo_id: str = JmcomicText.parse_to_jm_id(photo_id)
        resp = self.req_api(self.append_params_to_url(
            self.API_SCRAMBLE,
            params={
                'id': photo_id,
                'mode': 'vertical',
                'page': '0',
                'app_img_shunt': '1',
                'express': 'off',
                'v': time_stamp(),
            }),
            require_success=False,
        )

        scramble_id = PatternTool.match_or_default(resp.text,
                                                   JmcomicText.pattern_html_album_scramble_id,
                                                   None,
                                                   )
        if scramble_id is None:
            jm_log('api.scramble', f'未匹配到scramble_id，响应文本：{resp.text}')
            scramble_id = str(JmMagicConstants.SCRAMBLE_220980)

        return scramble_id

    def fetch_photo_additional_field(self, photo: JmPhotoDetail, fetch_album: bool, fetch_scramble_id: bool):
        """
        获取章节的额外信息
        1. scramble_id
        2. album
        如果都需要获取，会排队，效率低

        todo: 改进实现 (had polished by FutureClientProxy)
        1. 直接开两个线程跑
        2. 开两个线程，但是开之前检查重复性
        3. 线程池，也要检查重复性
        23做法要改不止一处地方
        """
        if fetch_album:
            photo.from_album = self.get_album_detail(photo.album_id)

        if fetch_scramble_id:
            # 同album的scramble_id相同
            photo.scramble_id = self.get_scramble_id(photo.photo_id, photo.album_id)

    def setting(self) -> JmApiResp:
        """
        禁漫app的setting请求
        """
        resp = self.req_api(self.API_SETTING)
        model_data = resp.model_data
        if JmModuleConfig.FLAG_API_CLIENT_AUTO_UPDATE_DOMAIN:
            JmModuleConfig.register_image_domain(model_data.get('img_host', None))

        # 检查禁漫最新的版本号
        setting_ver = str(model_data.jm3_version)
        # 禁漫接口的版本 > jmcomic库内置版本
        if (
                JmModuleConfig.FLAG_USE_VERSION_NEWER_IF_BEHIND
                and JmcomicText.compare_versions(setting_ver, JmMagicConstants.APP_VERSION) == 1
        ):
            jm_log('api.setting', f'change APP_VERSION from [{JmMagicConstants.APP_VERSION}] to [{setting_ver}]')
            JmMagicConstants.APP_VERSION = setting_ver

        return resp

    def like_album(self, album_id) -> JmApiResp:
        aid = JmcomicText.parse_to_jm_id(album_id)
        resp = self.req_api(self.API_LIKE, get=False, data={'id': aid}, retry_times=0)
        return self._check_user_action(resp)

    def watch_list(self, page: int = 1, username: str = '') -> JmWatchListPage:
        """
        username 为网页端兼容参数，本端忽略。
        """
        ExceptionTool.require_true(page >= 1, 'page 必须大于等于 1')
        resp = self.req_api(self.API_WATCH_LIST, params={'page': page})
        return JmPageTool.parse_api_to_watch_list(resp.res_data, page)

    def delete_watch_list(self, album_id) -> JmApiResp:
        """
        从观看历史中移除本子。
        """
        aid = JmcomicText.parse_to_jm_id(album_id)
        resp = self.req_api(self.API_WATCH_LIST, get=False, data={'id': aid}, retry_times=0)
        return self._check_user_action(resp)

    def album_tracking(self, page: int = 1, username: str = '') -> JmTrackingPage:
        """
        username 为网页端兼容参数，本端忽略。
        """
        ExceptionTool.require_true(page >= 1, 'page 必须大于等于 1')
        resp = self.req_api(self.API_ALBUM_TRACKING, get=False, data={'page': page})
        return JmPageTool.parse_api_to_album_tracking(resp.res_data, page)

    def is_album_tracked(self, album_id) -> bool:
        """
        仅移动端 API 客户端支持。查询系列作品的追更状态，包括已完结的系列。

        对于单本（`series_id` 为 0），加入追更列表后，服务端状态接口仍返回 `False`。
        """
        aid = JmcomicText.parse_to_jm_id(album_id)
        resp = self.req_api(self.API_ALBUM_SERTRACKING, params={'id': aid})
        return bool(resp.res_data)

    def toggle_album_tracking(self, album_id) -> JmApiResp:
        """
        仅移动端 API 客户端支持。翻转本子追更状态。
        """
        aid = JmcomicText.parse_to_jm_id(album_id)
        resp = self.req_api(self.API_ALBUM_SERTRACKING, get=False, data={'id': aid}, retry_times=0)
        return self._check_user_action(resp)

    def get_user_profile(self, user_id: str | None = None, username: str = '') -> dict[str, Any]:
        """
        username 为网页端兼容参数，本端忽略。
        """
        if user_id is None:
            ExceptionTool.require_true(self._user_id is not None, 'get_user_profile 需要传入 user_id 或先调用 login')
            user_id = self._user_id
        resp = self.req_api(f'{self.API_USEREDIT}/{user_id}')
        return JmPageTool.parse_api_to_user_profile(resp.res_data)

    def delete_comment(self, comment_id, album_id=None) -> JmApiResp:
        """
        仅移动端 API 客户端支持。删除评论。
        """
        data = {'comment_id': str(comment_id)}
        if album_id is not None:
            data['aid'] = JmcomicText.parse_to_jm_id(album_id)
        resp = self.req_api(self.API_COMMENT_DELETE, get=False, data=data, retry_times=0)
        return self._check_user_action(resp)

    def get_favorite_tags(self) -> list[str]:
        """
        仅移动端 API 客户端支持。读取收藏标签。
        """
        resp = self.req_api(self.API_TAGS_FAVORITE)
        return JmPageTool.parse_api_to_favorite_tags(resp.res_data)

    @staticmethod
    def _build_favorite_tags_data(tags: str | list[str], action: str) -> dict[str, str]:
        """
        校验并构造移动端收藏标签变更接口（/tags_favorite_update）的表单参数（同步与异步共用）。
        支持逗号分隔字符串或标签列表，过滤空白项并校验 action 仅允许 'add' 或 'remove'。
        """
        ExceptionTool.require_true(action in ('add', 'remove'), f'不支持的标签收藏操作: {action}，仅支持 add 或 remove')
        if isinstance(tags, str):
            tag_list = [t.strip() for t in tags.split(',') if t.strip()]
        else:
            tag_list = [str(t).strip() for t in tags if str(t).strip()]
        ExceptionTool.require_true(len(tag_list) > 0, 'tags 不能为空')
        return {'type': action, 'tags': ','.join(tag_list)}

    def update_favorite_tags(self, tags: str | list[str], action: str = 'add') -> JmApiResp:
        """
        仅移动端 API 客户端支持。添加或移除收藏标签。
        """
        data = self._build_favorite_tags_data(tags, action)
        resp = self.req_api(self.API_TAGS_FAVORITE_UPDATE, get=False, data=data, retry_times=0)
        return self._check_user_action(resp)

    @staticmethod
    def _check_user_action(resp: JmApiResp) -> JmApiResp:
        """
        校验移动端用户写操作（点赞、删观看历史、追更翻转、删评、改收藏标签）的响应（同步与异步共用）。
        先执行 require_success（含 401 会话失效判定）；若 data 为空则视作外层 code=200 已确认成功，
        否则进一步检查解密字典中的 status/code/error 字段，异常时抛出带业务提示的响应错误。
        """
        resp.require_success()
        # 部分动作只用外层 code 确认成功。
        if resp.json().get('data') in (None, '', []):
            return resp
        data = resp.res_data
        if isinstance(data, dict) and (
                data.get('status', 'ok') not in ('ok', 'success', 1, '1')
                or data.get('code', 200) not in (200, '200')
                or data.get('error')
        ):
            ExceptionTool.raises_resp(data.get('msg') or data.get('error') or '账号操作失败', resp)
        return resp

    def login(self,
              username,
              password,
              ) -> JmApiResp:
        """
        {
          "uid": "123",
          "username": "x",
          "email": "x",
          "emailverified": "yes",
          "photo": "x",
          "fname": "",
          "gender": "x",
          "message": "Welcome x!",
          "coin": 123,
          "album_favorites": 123,
          "s": "x",
          "level_name": "x",
          "level": 1,
          "nextLevelExp": 123,
          "exp": "123",
          "expPercent": 123,
          "badges": [],
          "album_favorites_max": 123
        }

        """
        # 仅在本次登录请求中剥离旧 AVS，不修改客户端共享 cookies，避免服务端原样回吐过期 session 且失败时无需回滚
        req_cookies = {
            k: v for k, v in (self.get_meta_data('cookies') or {}).items()
            if k != 'AVS'
        }
        resp = self.req_api(self.API_LOGIN, False, data={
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

    def favorite_folder(self,
                        page=1,
                        order_by=JmMagicConstants.ORDER_FF_FAVORITE_TIME,
                        folder_id='0',
                        username='',
                        ) -> JmFavoritePage:
        resp = self.req_api(
            self.API_FAVORITE,
            params={
                'page': page,
                'folder_id': folder_id,
                'o': order_by,
            }
        )

        return JmPageTool.parse_api_to_favorite_page(resp.model_data, page)

    def album_comment(self,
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

        resp = self.req_api(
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

    def album_pagination(self,
                         jm_id: str,
                         page=1,
                         series=1,
                         with_ad_wcm=1,
                         need_total=True,
                         ) -> JmAlbumCommentPage:
        resp = self.req_api(
            self.API_FORUM,
            params={
                'mode': 'all',
                'page': page,
                'aid': JmcomicText.parse_to_jm_id(jm_id),
            },
        )
        return JmPageTool.parse_api_to_album_comment_page(resp.model_data, page)

    def forum_pagination(self,
                         page=1,
                         with_ad_wcm=1,
                         ) -> JmAlbumCommentPage:
        resp = self.req_api(
            self.API_FORUM,
            params={
                'mode': 'all',
                'page': page,
            },
        )
        return JmPageTool.parse_api_to_album_comment_page(resp.model_data, page)

    def toggle_favorite_album(self,
                              album_id,
                              folder_id='0',
                              expected_type: Optional[str] = None,
                              rollback_when_mismatch: bool = True,
                              ):
        """
        切换本子的收藏状态（移动端接口底层为 Toggle 逻辑）。

        移动端 POST /favorite 实测返回格式（resp.res_data）：
        - 加入收藏: {"status": "ok", "msg": "漫畫添加到您最喜愛的清單！", "type": "add"}
        - 移除收藏: {"status": "ok", "msg": "已移除收藏", "type": "remove"}

        对齐官方 2.1.15 APK 行为：官方 HttpUtil.fetchGet 会自动重试，但 HttpUtil.fetchPost
        完全不重试；鉴于 /favorite 属于非幂等 Toggle 写接口，本方法首发与回滚请求均强制
        retry_times=0，避免超时重发导致服务端状态被二次翻转。

        :param album_id: 本子ID
        :param folder_id: 移动端 /favorite 本身不接收 folder_id，保留参数兼容（分组移动请用 move_favorite_album 或 add_favorite_album）
        :param expected_type: 期望的操作类型 ('add' | 'remove')，如果不匹配则抛异常
        :param rollback_when_mismatch: 当实际操作与 expected_type 不匹配时，是否再次请求回滚还原收藏状态
        """
        aid = JmcomicText.parse_to_jm_id(album_id)
        resp = self.req_api(
            self.API_FAVORITE,
            get=False,
            data={
                'aid': aid,
            },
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

        # 移动端 /favorite 为 Toggle 接口，不匹配说明服务端已翻转了收藏状态，需再次请求回滚还原
        rollback_resp = self.req_api(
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

    def add_favorite_album(self,
                           album_id,
                           folder_id='0',
                           rollback_when_mismatch: bool = True,
                           ):
        """
        把本子加入收藏夹。

        对齐官方 2.1.15 APK 的两步收藏交互：
        1. 先调用 POST /favorite（toggle_favorite_album）将本子加入默认收藏；
           如果当前已收藏，将回滚并抛出异常以保证收藏语义明确；
        2. 当传入非默认 folder_id（非空且不等于 '0'）时，继续调用 move_favorite_album
           （POST /favorite_folder, type='move'）把该本子移入指定收藏夹，最终仍返回加入收藏的响应。
           注意：服务端仅接受已创建的真实收藏夹 FID，传入不存在的 FID 将在第二步抛错（本子保留在默认收藏中）。
        """
        resp = self.toggle_favorite_album(
            album_id,
            folder_id,
            expected_type='add',
            rollback_when_mismatch=rollback_when_mismatch,
        )
        if folder_id is not None and str(folder_id) not in ('', '0'):
            self.move_favorite_album(album_id, folder_id)
        return resp

    def delete_favorite_album(self,
                              album_id,
                              folder_id='0',
                              rollback_when_mismatch: bool = True,
                              ):
        """
        从收藏夹移除本子。
        如果当前未收藏，将回滚并抛出异常以保证取消收藏语义明确。
        """
        return self.toggle_favorite_album(album_id, folder_id, expected_type='remove',
                                          rollback_when_mismatch=rollback_when_mismatch)

    def _edit_favorite_folder(self, data: Dict[str, str], **kwargs) -> JmApiResp:
        """
        移动端 POST /favorite_folder 统一写入口。
        默认保留多域名重试，非幂等操作（如新建收藏夹）可显式传入 retry_times=0。
        """
        resp = self.req_api(
            self.API_FAVORITE_FOLDER,
            get=False,
            data=data,
            **kwargs,
        )
        self.require_resp_status_ok(resp)
        return resp

    def create_favorite_folder(self, folder_name: str, username: str = '') -> JmApiResp:
        """
        新建收藏夹（POST /favorite_folder, type='add'，非幂等操作禁用自动重试以防重复建夹）。
        注：接口返回仅含 status/msg，不含新夹 FID，如需 FID 可随后调用 favorite_folder() 查询；username 为网页端兼容参数，移动端忽略。
        """
        return self._edit_favorite_folder({
            'type': 'add',
            'folder_name': folder_name,
        }, retry_times=0)

    def rename_favorite_folder(self, folder_id, folder_name: str, username: str = '') -> JmApiResp:
        """
        重命名收藏夹（POST /favorite_folder, type='edit'；username 为网页端兼容参数，移动端忽略）。
        """
        return self._edit_favorite_folder({
            'type': 'edit',
            'folder_id': str(folder_id),
            'folder_name': folder_name,
        })

    def delete_favorite_folder(self, folder_id, username: str = '') -> JmApiResp:
        """
        删除收藏夹（POST /favorite_folder, type='del'；username 为网页端兼容参数，移动端忽略）。
        注意：服务端要求收藏夹为空，若仍有漫画会返回 fail 并抛出异常。
        """
        return self._edit_favorite_folder({
            'type': 'del',
            'folder_id': str(folder_id),
        })

    def move_favorite_album(self, album_id, folder_id, username: str = '') -> JmApiResp:
        """
        将已收藏的本子移动到指定收藏夹（POST /favorite_folder, type='move'；username 为网页端兼容参数，移动端忽略）。
        注意：目标 folder_id 必须是已创建的真实收藏夹 FID，服务端不接受 '0'。
        """
        return self._edit_favorite_folder({
            'type': 'move',
            'folder_id': str(folder_id),
            'aid': JmcomicText.parse_to_jm_id(album_id),
        })

    def get_daily(self,
                  user_id: str | None = None,
                  daily_id: str | None = None) -> JmApiResp:
        """
        移动端获取每日签到信息与日历打卡记录。
        返回值格式参考 JmUserClient.get_daily 文档。
        :param user_id: 用户ID，默认读取当前登录用户的uid
        :return: JmApiResp
        """
        if user_id is None:
            ExceptionTool.require_true(self._user_id is not None, '签到需要传入 user_id 参数，或者先调用 login 方法')
            user_id = self._user_id

        return self.req_api(self.API_DAILY, params={'user_id': user_id})

    def daily_checkin(self,
                      daily_id: str | None = None,
                      user_id: str | None = None,
                      old_step: int = 1,
                      date: str | None = None,
                      ) -> JmDailyCheckinResp:
        """
        执行每日打卡签到。

        移动端 POST /daily_chk 实测返回格式：
        外层 JSON 固定为 {"code": 200, "data": "..."}，解密后的 resp.res_data 仅有 msg 字段，无内层状态码：
        - 签到成功: {"msg": "Jcoin:10 EXP:10"}
        - 重复签到: {"msg": "今天已經簽到過了"} 或 {"msg": "今天已经签到过了"}

        返回 JmDailyCheckinResp 对象：
        - code=0 (或 status=0): 签到成功
        - code=1 (或 status=1): 重复签到（今日已完成打卡）
        - 其余失败情况直接抛出异常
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
            daily_resp = self.get_daily(user_id)
            if 'daily_id' not in daily_resp.res_data:
                ExceptionTool.raises_resp('签到失败：签到信息缺少 daily_id', daily_resp)
            daily_id = daily_resp.res_data['daily_id']

        data = {'user_id': user_id, 'daily_id': daily_id}
        if date is not None:
            data['date'] = str(date)
        resp: JmApiResp = self.req_api(self.API_DAILY_CHK, get=False, data=data, retry_times=0)

        res_data = resp.res_data
        msg = str(res_data.get('msg', ''))

        if any(kw in msg for kw in self.DAILY_ALREADY_CHECKED_IN_KEYWORDS):
            code = JmDailyCheckinResp.CODE_ALREADY_CHECKED_IN
        elif res_data.get('status') == 'ok' or any(kw in msg for kw in JmcomicText.API_DAILY_SUCCESS_KEYWORDS):
            code = JmDailyCheckinResp.CODE_SUCCESS
        else:
            ExceptionTool.raises_resp(f'签到失败：{msg or res_data}', resp)

        return JmDailyCheckinResp(resp.resp, code, msg, res_data)

    # noinspection PyMethodMayBeStatic
    def require_resp_status_ok(self, resp: JmApiResp):
        """
        检查返回数据中的status字段是否为ok
        """
        data = resp.model_data
        if data.status != 'ok':
            ExceptionTool.raises_resp(data.msg, resp)

    def req_api(self, url, get=True, require_success=True, **kwargs) -> JmApiResp:
        ts = self.decide_headers_and_ts(kwargs, url)

        if get:
            resp = self.get(url, ts=ts, **kwargs)
        else:
            resp = self.post(url, ts=ts, **kwargs)

        resp = JmApiResp(resp, ts)

        if require_success:
            self.require_resp_success(resp, url)

        return resp

    def update_request_with_specify_domain(self, kwargs: dict, domain: Optional[str], is_image=False):
        if is_image:
            # 设置APP端的图片请求headers
            kwargs['headers'] = {**JmModuleConfig.APP_HEADERS_TEMPLATE, **JmModuleConfig.APP_HEADERS_IMAGE}

    def decide_headers_and_ts(self, kwargs: dict, url: str) -> int:
        target = urlsplit(url)
        path = target.path.rstrip('/')
        # 获取时间戳
        if path == self.API_SCRAMBLE:
            # /chapter_view_template
            # 这个接口很特殊，用的密钥 APP_TOKEN_SECRET_2 (18comicAPPContent) 而不是 APP_TOKEN_SECRET (185Hcomic3PAPP7R)
            ts = time_stamp()
            token, tokenparam = JmCryptoTool.token_and_tokenparam(ts, secret=JmMagicConstants.APP_TOKEN_SECRET_2)

        elif JmModuleConfig.FLAG_USE_FIX_TIMESTAMP and path != self.API_SETTING:
            # /setting 会动态更新 APP_VERSION，不走固定缓存以免提前锁死旧版本号
            ts, token, tokenparam = JmModuleConfig.get_fix_ts_token_tokenparam()

        else:
            ts = time_stamp()
            token, tokenparam = JmCryptoTool.token_and_tokenparam(ts)

        # 设置headers
        headers = dict(kwargs.get('headers') or JmModuleConfig.APP_HEADERS_TEMPLATE)
        headers.update({
            'token': token,
            'tokenparam': tokenparam,
        })
        kwargs['headers'] = headers

        if (
                self.jwt_token
                and path != self.API_LOGIN
                and not AbstractJmClient._overrides_avs(kwargs.get('cookies'), self.get_meta_data('cookies'))
                and not any(name.lower() == 'authorization' for name in headers)
        ):
            headers['Authorization'] = f'Bearer {self.jwt_token}'

        return ts

    @classmethod
    def require_resp_success(cls, resp: JmApiResp, url: Optional[str] = None):
        """

        :param resp: 响应对象
        :param url: 请求路径，例如 /setting
        """
        resp.require_success()

        # 1. 检查是否 album_missing
        # json: {'code': 200, 'data': []}
        # 最新api已不存在这种情况，无需检查
        # 2. 是否是特殊的内容
        # 暂无

    @classmethod
    def validate_api_resp_for_retry(cls, resp, ts=None):
        """
        同步/异步 API 客户端共用的响应重试校验：
        1. 5xx 服务端异常触发重试；
        2. 除 /chapter_view_template 外，非 JSON 响应触发重试；
        3. /chapter 返回空图片列表（name 存在但 images 为空）时触发切域名重试。
        """
        code = resp.status_code
        if code >= 500:
            msg = JmModuleConfig.JM_ERROR_STATUS_CODE.get(code, f'HTTP状态码: {code}')
            ExceptionTool.raises_resp(f"禁漫API异常响应, {msg}", resp)

        url_path = urlsplit(str(resp.url)).path.rstrip('/')
        if url_path == cls.API_SCRAMBLE:
            # /chapter_view_template 这个接口不是返回json数据，不做检查
            return resp

        try:
            JmcomicText.try_parse_json_object(resp.text)
        except Exception:
            ExceptionTool.raises_resp(
                f'请求不是json格式，强制重试！响应文本: [{JmcomicText.limit_text(resp.text, 200)}]',
                resp,
            )

        if ts is not None and url_path == cls.API_CHAPTER:
            api_resp = JmApiResp(resp, ts)
            if api_resp.is_success and api_resp.encoded_data:
                try:
                    res_data = api_resp.res_data
                except Exception:
                    res_data = None
                if isinstance(res_data, dict) and res_data.get('name') is not None and not res_data.get('images'):
                    ExceptionTool.raises_resp('章节返回数据不完整，强制重试！', resp)

        return resp

    def raise_if_resp_should_retry(self, resp, is_image, ts=None, **kwargs):
        """
        该方法会判断resp返回值是否满足重试条件（非 JSON、5xx 或章节数据不完整）
        """
        resp = super().raise_if_resp_should_retry(resp, is_image, **kwargs)

        if isinstance(resp, JmResp):
            # 不对包装过的resp对象做校验，包装者自行校验
            # 例如图片请求
            return resp

        return self.validate_api_resp_for_retry(resp, ts=ts)

    def after_init(self):
        # 自动更新禁漫API域名
        if JmModuleConfig.FLAG_API_CLIENT_AUTO_UPDATE_DOMAIN:
            new_server_list = self.fetch_latest_api_domain_for_module()
            self.update_old_api_domain(new_server_list)

        # 保证拥有cookies，因为移动端要求必须携带cookies，否则会直接跳转同一本子【禁漫娘】
        if JmModuleConfig.FLAG_API_CLIENT_REQUIRE_COOKIES:
            self.ensure_have_cookies()

    client_update_domain_lock = Lock()

    def req_api_domain_server(self, url):
        # 公共域名配置请求不继承 Postman 中的登录 Cookie 和请求头。
        resp = self.postman.get(url, cookies={}, headers={})
        text: str = resp.text
        # 去掉开头非ascii字符
        while text and not text[0].isascii():
            text = text[1:]
        res_json = JmCryptoTool.decode_resp_data(text, '', JmMagicConstants.API_DOMAIN_SERVER_SECRET)
        res_data = json.loads(res_json)

        # 检查返回值
        if not res_data.get('Server', None):
            jm_log('api.update_domain.empty',
                   f'获取禁漫最新API域名失败, 返回值: {res_json}')
            return None
        else:
            return res_data['Server']

    def update_old_api_domain(self, new_server_list: List[str]):
        if new_server_list and sorted(self.domain_list) == sorted(JmModuleConfig.DOMAIN_API_LIST):
            self.domain_list = new_server_list

    def fetch_latest_api_domain_for_module(self):
        if JmModuleConfig.DOMAIN_API_UPDATED_LIST is not None:
            return JmModuleConfig.DOMAIN_API_UPDATED_LIST

        with self.client_update_domain_lock:
            # double check
            if JmModuleConfig.DOMAIN_API_UPDATED_LIST is not None:
                return JmModuleConfig.DOMAIN_API_UPDATED_LIST

            # 遍历多个域名服务器
            for url in JmModuleConfig.API_URL_DOMAIN_SERVER_LIST:
                try:
                    # 获取域名列表
                    new_server_list = self.req_api_domain_server(url)
                    if new_server_list is None:
                        continue
                    old_server_list = JmModuleConfig.DOMAIN_API_LIST
                    jm_log('api.update_domain.success',
                           f'获取到最新的API域名，替换jmcomic内置域名：(new){new_server_list} ---→ (old){old_server_list}'
                           )
                    JmModuleConfig.DOMAIN_API_UPDATED_LIST = new_server_list
                    return new_server_list
                except Exception as e:
                    jm_log('api.update_domain.error',
                           f'通过[{url}]自动更新API域名失败，尝试下一个地址。'
                           f'可通过代码[JmModuleConfig.FLAG_API_CLIENT_AUTO_UPDATE_DOMAIN=False]关闭自动更新API域名. 异常： {e}'
                           )
                    continue

            # 走到这里，说明没有获取到域名更新
            # 为了本方法不被重复执行，把新域名字段修改为空列表
            # 空列表相当于一个done标识
            JmModuleConfig.DOMAIN_API_UPDATED_LIST = []
            return JmModuleConfig.DOMAIN_API_UPDATED_LIST

    client_init_cookies_lock = Lock()

    def ensure_have_cookies(self):
        if self.get_meta_data('cookies'):
            return

        with self.client_init_cookies_lock:
            if self.get_meta_data('cookies'):
                return

            self['cookies'] = dict(self.get_cookies())

    @field_cache("APP_COOKIES", obj=JmModuleConfig)
    def get_cookies(self):
        resp = self.setting()
        cookies = dict(resp.resp.cookies)
        return cookies


class PhotoConcurrentFetcherProxy(JmcomicClient):
    """
    为了解决 JmApiClient.get_photo_detail 方法的排队调用问题，
    即在访问完photo的接口后，需要另外排队访问获取album和scramble_id的接口。

    这三个接口可以并发请求，这样可以提高效率。

    此Proxy代理了get_photo_detail，实现了并发请求这三个接口，然后组装返回值返回photo。

    可通过插件 ClientProxyPlugin 启用本类，配置如下:
    ```yml
    plugins:
      after_init:
        - plugin: client_proxy
          kwargs:
            proxy_client_key: photo_concurrent_fetcher_proxy
    ```
    """
    client_key = 'photo_concurrent_fetcher_proxy'
    # 代理自身持有的实例属性；其余属性写入统一转发给内层 client，避免在代理实例上产生遮蔽
    _proxy_attrs = frozenset({'client', 'executors', 'future_dict', 'lock'})

    class FutureWrapper:
        def __init__(self, future, after_done_callback):
            from concurrent.futures import Future
            future: Future
            self.future = future
            self.done = False
            self._result = None
            self.after_done_callback = after_done_callback

        def result(self):
            if not self.done:
                result = self.future.result()
                self._result = result
                self.done = True
                self.future = None  # help gc
                self.after_done_callback()

            return self._result

    def __init__(self,
                 client: JmcomicClient,
                 max_workers=None,
                 executors=None,
                 ):
        self.client = client
        self.route_notimpl_method_to_internal_client(client)

        if executors is None:
            from concurrent.futures import ThreadPoolExecutor
            executors = ThreadPoolExecutor(max_workers)

        self.executors = executors
        self.future_dict: Dict[str, PhotoConcurrentFetcherProxy.FutureWrapper] = {}
        from threading import Lock
        self.lock = Lock()

    def route_notimpl_method_to_internal_client(self, client):

        proxy_methods = str_to_set('''
        get_album_detail
        get_photo_detail
        ''')

        # 获取对象的所有属性和方法的名称列表
        attributes_and_methods = dir(client)
        # 遍历属性和方法列表，并访问每个方法
        for method in attributes_and_methods:
            # 判断是否为方法（可调用对象）
            if (not method.startswith('_')
                    and callable(getattr(client, method))
                    and method not in proxy_methods
            ):
                object.__setattr__(self, method, getattr(client, method))

    def get_album_detail(self, album_id, allow_redirect=True) -> JmAlbumDetail:
        album_id = JmcomicText.parse_to_jm_id(album_id)
        cache_key = f'album_{album_id}'
        future = self.get_future(cache_key,
                                 task=lambda: self.client.get_album_detail(album_id, allow_redirect=allow_redirect))
        return future.result()

    def get_future(self, cache_key, task):
        if cache_key in self.future_dict:
            # cache hit, means that a same task is running
            return self.future_dict[cache_key]

        with self.lock:
            if cache_key in self.future_dict:
                return self.future_dict[cache_key]

            # after future done, remove it from future_dict.
            # cache depends on self.client instead of self.future_dict
            future = self.FutureWrapper(self.executors.submit(bind_jm_task_context(task)),
                                        after_done_callback=lambda: self.future_dict.pop(cache_key, None)
                                        )

            self.future_dict[cache_key] = future
            return future

    # noinspection PyTypeChecker
    def get_photo_detail(self, photo_id, fetch_album=True, fetch_scramble_id=True) -> JmPhotoDetail:
        photo_id = JmcomicText.parse_to_jm_id(photo_id)
        client: JmcomicClient = self.client
        futures = [None, None, None]
        results = [None, None, None]

        # photo_detail
        photo_future = self.get_future(f'photo_{photo_id}',
                                       lambda: client.get_photo_detail(photo_id,
                                                                       False,
                                                                       False)
                                       )
        futures[0] = photo_future

        # fetch_album
        if fetch_album:
            album_future = self.get_future(f'album_{photo_id}',
                                           lambda: client.get_album_detail(photo_id))
            futures[1] = album_future
        else:
            results[1] = None

        # fetch_scramble_id
        if fetch_scramble_id and isinstance(client, JmApiClient):
            client: JmApiClient
            scramble_future = self.get_future(f'scramble_id_{photo_id}',
                                              lambda: client.get_scramble_id(photo_id))
            futures[2] = scramble_future
        else:
            results[2] = ''

        # wait finish
        for i, f in enumerate(futures):
            if f is None:
                continue
            # noinspection PyUnresolvedReferences
            results[i] = f.result()

        # compose
        photo: JmPhotoDetail = results[0]
        album = results[1]
        scramble_id = results[2]

        if album is not None:
            photo.from_album = album
        if scramble_id != '':
            photo.scramble_id = scramble_id

        return photo

    def __getattr__(self, item):
        return getattr(self.client, item)

    def __setattr__(self, key, value):
        if key in self._proxy_attrs or 'client' not in self.__dict__:
            object.__setattr__(self, key, value)
            return
        if key in self.__dict__:
            # 覆盖已绑定到代理实例上的路由方法时同步更新，避免旧方法遮蔽内层改动
            object.__setattr__(self, key, value)
        setattr(self.client, key, value)

    def __getitem__(self, item):
        return self.client[item]

    def __setitem__(self, key, value):
        self.client[key] = value
