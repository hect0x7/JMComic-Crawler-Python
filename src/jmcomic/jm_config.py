from __future__ import annotations

import logging
from urllib.parse import urljoin, urlsplit

from .common import time_stamp, field_cache, ProxyBuilder, str_to_list
from .jm_task_context import JM_TASK_CONTEXT, JTC

jm_logger = logging.getLogger('jmcomic')


class JmLogFormatter(logging.Formatter):
    """Format the stable correlation fields from a JM task context."""

    @staticmethod
    def _task_context_prefix(context) -> str:
        if not isinstance(context, dict):
            return ''

        fields = []
        task_id = context.get('task_id')
        if task_id is None:
            # 没有 task_id 时，默认不打印 task_context，保持日志简洁
            return ''
        fields.append(f'task_id={task_id}')

        # 内置字段
        download_type = context.get('download_type')
        jm_id = context.get('jm_id')
        if download_type is not None and jm_id is not None:
            fields.append(f'{download_type}={jm_id}')
        elif download_type is not None:
            fields.append(f'download_type={download_type}')
        elif jm_id is not None:
            fields.append(f'jm_id={jm_id}')

        return f'[{"; ".join(fields)}] ' if fields else ''

    def format(self, record):
        # noinspection PyTypeChecker
        record.jm_task_context_prefix = self._task_context_prefix(getattr(record, JM_TASK_CONTEXT.name, None))
        return super().format(record)


def shuffled(lines):
    from random import shuffle
    ls = str_to_list(lines)
    shuffle(ls)
    return ls


def setup_default_jm_logger():
    # 为了保持原有默认向下兼容，如果没有 handler，我们加一个控制台 handler
    if not jm_logger.handlers:
        import sys
        handler = logging.StreamHandler(sys.stdout)
        formatter = JmLogFormatter(JmModuleConfig.VAR_LOG_FMT, datefmt='%Y-%m-%d %H:%M:%S')
        handler.setFormatter(formatter)
        jm_logger.addHandler(handler)
        jm_logger.setLevel(logging.INFO)


def default_jm_logging(topic: str, msg, e: BaseException | None = None):
    # 支持 jm_log('topic', e) 的简写
    if isinstance(msg, BaseException):
        e = msg
        msg = str(msg)
    extra = {
        'topic': topic,
        JM_TASK_CONTEXT.name: JTC.get_context(),
    }
    if e is not None:
        jm_logger.error(msg, extra=extra, exc_info=e)
    else:
        jm_logger.info(msg, extra=extra)


# 禁漫常量
class JmMagicConstants:
    # 搜索参数-排序
    ORDER_BY_LATEST = 'mr'
    ORDER_BY_OLD = 'old'  # 最旧排序，仅移动端 API 搜索生效
    ORDER_BY_VIEW = 'mv'
    ORDER_BY_PICTURE = 'mp'
    ORDER_BY_LIKE = 'tf'
    # 下面这两个目前只在网页上看到，app上没有
    ORDER_BY_SCORE = 'tr'
    ORDER_BY_COMMENT = 'md'

    # 收藏夹列表的排序参数（ff = favorite folder）
    ORDER_FF_FAVORITE_TIME = 'mr'  # 收藏时间
    ORDER_FF_UPDATE_TIME = 'mp'  # 更新时间

    ORDER_MONTH_RANKING = 'mv_m'
    ORDER_WEEK_RANKING = 'mv_w'
    ORDER_DAY_RANKING = 'mv_t'

    # 搜索参数-时间段
    TIME_TODAY = 't'
    TIME_WEEK = 'w'
    TIME_MONTH = 'm'
    TIME_ALL = 'a'

    # 分类参数API接口的category
    CATEGORY_ALL = '0'  # 全部
    CATEGORY_DOUJIN = 'doujin'  # 同人
    CATEGORY_SINGLE = 'single'  # 单本
    CATEGORY_SHORT = 'short'  # 短篇
    CATEGORY_ANOTHER = 'another'  # 其他
    CATEGORY_HANMAN = 'hanman'  # 韩漫
    CATEGORY_MEIMAN = 'meiman'  # 美漫 / 英文站（现行）
    CATEGORY_ANOTHER_COSPLAY = 'another_cosplay'  # cosplay（移动端API现行；网页端请用 CATEGORY_ANOTHER + SUB_ANOTHER_COSPLAY）
    CATEGORY_DOUJIN_COSPLAY = 'doujin_cosplay'  # cosplay（历史slug，移动端已回退为doujin，建议改用 CATEGORY_ANOTHER_COSPLAY）
    CATEGORY_3D = '3D'  # 3D
    CATEGORY_ENGLISH_SITE = 'english_site'  # 英文站（历史slug，已回退为全部，建议改用 CATEGORY_MEIMAN）

    # 副分类
    SUB_CHINESE = 'chinese'  # 汉化，通用副分类
    SUB_JAPANESE = 'japanese'  # 日语，通用副分类
    SUB_NO_MOSAIC = 'no_mosaic'  # 禁漫去码，APP 2.1.15 可能返回主分类结果
    SUB_COLORING = 'coloring'  # 禁漫上色，通用副分类

    # 其他类（CATEGORY_ANOTHER）的副分类
    SUB_ANOTHER_OTHER = 'other'  # 其他漫画
    SUB_ANOTHER_3D = '3d'  # 3D
    SUB_ANOTHER_COSPLAY = 'cosplay'  # cosplay

    # 同人（CATEGORY_DOUJIN）的副分类
    SUB_DOUJIN_CG = 'CG'  # CG
    SUB_DOUJIN_CHINESE = SUB_CHINESE
    SUB_DOUJIN_JAPANESE = SUB_JAPANESE
    SUB_DOUJIN_NO_MOSAIC = SUB_NO_MOSAIC
    SUB_DOUJIN_COLORING = SUB_COLORING

    # 短篇（CATEGORY_SHORT）的副分类
    SUB_SHORT_CHINESE = SUB_CHINESE
    SUB_SHORT_JAPANESE = SUB_JAPANESE
    SUB_SHORT_NO_MOSAIC = SUB_NO_MOSAIC
    SUB_SHORT_COLORING = SUB_COLORING

    # 单本（CATEGORY_SINGLE）的副分类
    SUB_SINGLE_CHINESE = SUB_CHINESE
    SUB_SINGLE_JAPANESE = SUB_JAPANESE
    SUB_SINGLE_YOUTH = 'youth'  # 青年漫
    SUB_SINGLE_NO_MOSAIC = SUB_NO_MOSAIC
    SUB_SINGLE_COLORING = SUB_COLORING

    # 韩漫（CATEGORY_HANMAN）的副分类
    SUB_HANMAN_CHINESE = SUB_CHINESE

    # 美漫（CATEGORY_MEIMAN）的副分类
    SUB_MEIMAN_18SCAN = '18scan'
    SUB_MEIMAN_MANHWA = 'manhwa'
    SUB_MEIMAN_COMIC = 'comic'
    SUB_MEIMAN_OTHER = 'other'
    SUB_MEIMAN_IRODORI = 'irodori'  # 仅移动端 API 生效
    SUB_MEIMAN_FAKKU = 'fakku'  # 仅移动端 API 生效

    # 每周连载更新（/serialization）
    SERIALIZATION_TYPE_ALL = 'all'
    SERIALIZATION_TYPE_MANGA = 'manga'
    SERIALIZATION_TYPE_HANMAN = 'hanman'
    SERIALIZATION_DATE_FINISHED = '0'

    # 每周必看分类（/week）
    WEEK_TYPE_MANGA = 'manga'  # 日漫
    WEEK_TYPE_ANOTHER = 'another'  # 其他

    # 图片分割参数
    SCRAMBLE_220980 = 220980
    SCRAMBLE_268850 = 268850
    SCRAMBLE_421926 = 421926  # 2023-02-08后改了图片切割算法

    # 移动端API密钥
    APP_TOKEN_SECRET = '185Hcomic3PAPP7R'
    APP_TOKEN_SECRET_2 = '18comicAPPContent'
    APP_DATA_SECRET = '185Hcomic3PAPP7R'
    API_DOMAIN_SERVER_SECRET = 'diosfjckwpqpdfjkvnqQjsik'
    APP_VERSION = '2.1.17'


# 模块级别共用配置
class JmModuleConfig:
    # 网站相关
    PROT = "https://"
    JM_REDIRECT_URL = f'{PROT}jm365.work/3YeBdF'  # 永久網域，怕走失的小伙伴收藏起来
    JM_PUB_URL = f'{PROT}jmcomicgo.org'
    JM_CDN_IMAGE_URL_TEMPLATE = PROT + 'cdn-msp.{domain}/media/photos/{photo_id}/{index:05}{suffix}'  # index 从1开始
    JM_IMAGE_SUFFIX = ['.jpg', '.webp', '.png', '.gif']

    # JM的异常网页内容
    JM_ERROR_RESPONSE_TEXT = {
        "Could not connect to mysql! Please check your database settings!": "禁漫服务器内部报错",
        "Restricted Access!": "禁漫拒绝你所在ip地区的访问，你可以选择: 换域名/换代理",
    }

    # JM的异常网页code
    JM_ERROR_STATUS_CODE = {
        403: 'ip地区禁止访问/爬虫被识别',
        500: '500: 禁漫服务器内部异常（可能是服务器过载，可以切换ip或稍后重试）',
        520: '520: Web server is returning an unknown error (禁漫服务器内部报错)',
        524: '524: The origin web server timed out responding to this request. (禁漫服务器处理超时)',
    }

    # 分页大小
    PAGE_SIZE_SEARCH = 80
    PAGE_SIZE_FAVORITE = 20
    PAGE_SIZE_WATCH_LIST = 20
    PAGE_SIZE_TRACKING = 20
    PAGE_SIZE_WEEK = 20
    PAGE_SIZE_SERIALIZATION = 40

    # 图片分隔相关
    SCRAMBLE_CACHE = {}

    # 当本子没有作者名字时，顶替作者名字
    DEFAULT_AUTHOR = 'default_author'

    # cookies，目前只在移动端使用，因为移动端请求接口须携带，但不会校验cookies的内容。
    APP_COOKIES = None

    # 移动端图片域名
    DOMAIN_IMAGE_LIST = shuffled('''
    cdn-msp.jmdanjonproxy.vip
    cdn-msp2.jmdanjonproxy.vip
    cdn-msp3.jmdanjonproxy.vip
    cdn-msp.jmdanjonproxy.xyz
    cdn-msp12.jmdanjonproxy.xyz
    cdn-msp.jmapiproxy3.cc
    cdn-msp2.jmapiproxy3.cc
    cdn-msp3.jmapiproxy3.cc
    cdn-msp.jmapiproxy1.cc
    cdn-msp2.jmapiproxy1.cc
    cdn-msp.jmapiproxy2.cc
    ''')

    # 移动端API域名
    DOMAIN_API_LIST = shuffled('''
    www.cdnbtd.net
    www.cdnutc.cc
    www.cdngwc.net
    www.cdngwc.club
    ''')

    DOMAIN_API_UPDATED_LIST = None

    # 获取最新移动端API域名的地址
    API_URL_DOMAIN_SERVER_LIST = shuffled('''
    https://rup4a04-c01.tos-ap-southeast-1.bytepluses.com/newsvr-2025.txt
    https://rup4a04-c02.tos-cn-hongkong.bytepluses.com/newsvr-2025.txt
    https://rup4a04-c03.tos-cn-beijing.bytepluses.com.cn/newsvr-2025.txt
    ''')

    APP_HEADERS_TEMPLATE = {
        'Accept-Encoding': 'gzip, deflate',
        'user-agent': 'Mozilla/5.0 (Linux; Android 9; V1938CT Build/PQ3A.190705.11211812; wv) AppleWebKit/537.36 (KHTML, '
                      'like Gecko) Version/4.0 Chrome/91.0.4472.114 Safari/537.36',
    }

    APP_HEADERS_IMAGE = {
        'Accept': 'image/avif,image/webp,image/apng,image/svg+xml,image/*,*/*;q=0.8',
        'X-Requested-With': 'com.JMComic3.app',
        'Referer': PROT + DOMAIN_API_LIST[0],
        'Accept-Language': 'zh-CN,zh;q=0.9,en-US;q=0.8,en;q=0.7',
    }

    # 网页端headers
    HTML_HEADERS_TEMPLATE = {
        'accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,image/apng,*/*;q=0.8,'
                  'application/signed-exchange;v=b3;q=0.7',
        'accept-language': 'zh-CN,zh;q=0.9',
        'cache-control': 'no-cache',
        'dnt': '1',
        'pragma': 'no-cache',
        'priority': 'u=0, i',
        'referer': 'https://18comic.vip/',
        'sec-ch-ua': '"Chromium";v="124", "Google Chrome";v="124", "Not-A.Brand";v="99"',
        'sec-ch-ua-mobile': '?0',
        'sec-ch-ua-platform': '"Windows"',
        'sec-fetch-dest': 'document',
        'sec-fetch-mode': 'navigate',
        'sec-fetch-site': 'none',
        'sec-fetch-user': '?1',
        'upgrade-insecure-requests': '1',
        'user-agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 '
                      'Safari/537.36',
    }

    # 网页端域名配置
    # 仅供用户覆盖；为空时由各客户端发现域名，查询结果不回写全局配置。
    DOMAIN_HTML_LIST = None

    # 模块级别的可重写类配置
    CLASS_DOWNLOADER = None
    CLASS_ASYNC_DOWNLOADER = None
    CLASS_OPTION = None
    CLASS_ALBUM = None
    CLASS_PHOTO = None
    CLASS_IMAGE = None

    # 客户端注册表
    REGISTRY_CLIENT = {}
    # 异步客户端注册表（对应 REGISTRY_CLIENT，由 AsyncJmcomicClient 子类注册）
    REGISTRY_ASYNC_CLIENT = {}
    # 插件注册表
    REGISTRY_PLUGIN = {}
    # 异常监听器
    # key: 异常类
    # value: 函数，参数只有异常对象，无需返回值
    # 这个异常类（或者这个异常的子类）的实例将要被raise前，你的listener方法会被调用
    REGISTRY_EXCEPTION_LISTENER = {}

    # 执行log的函数
    EXECUTOR_LOG = default_jm_logging

    # 使用固定时间戳
    FLAG_USE_FIX_TIMESTAMP = True
    # 移动端Client初始化cookies
    FLAG_API_CLIENT_REQUIRE_COOKIES = True
    # 自动更新禁漫API域名
    FLAG_API_CLIENT_AUTO_UPDATE_DOMAIN = True
    # log开关标记
    FLAG_ENABLE_JM_LOG = True
    # log时解码url
    FLAG_DECODE_URL_WHEN_LOGGING = True
    # 当内置的版本号落后时，使用最新的禁漫app版本号
    FLAG_USE_VERSION_NEWER_IF_BEHIND = True
    # 当正则匹配异常时，将响应文本持久化到文件，方便debug定位解析失败原因
    # 文件会保存在当前工作目录下的 jmcomic_debug/ 中，路径会打印在异常信息中
    FLAG_DUMP_HTML_ON_REGEX_ERROR = False
    # 图片保存时是否启用同目录临时文件 + os.replace 原子落盘，防止写入中断留下损坏的半截图片
    FLAG_ATOMIC_SAVE_IMAGE = False

    # 关联dir_rule的自定义字段与对应的处理函数
    # 例如:
    # Amyname -> JmModuleConfig.AFIELD_ADVICE['myname'] = lambda album: "自定义名称"
    AFIELD_ADVICE = dict()
    PFIELD_ADVICE = dict()

    # 当发生 oserror: [Errno 36] File name too long 时，
    # 把文件名限制在指定个字符以内
    VAR_FILE_NAME_LENGTH_LIMIT = 100
    # 日志格式
    VAR_LOG_FMT = '[%(asctime)s] [%(threadName)s]:%(jm_task_context_prefix)s【%(topic)s】%(message)s'  # 默认不打印

    @classmethod
    def downloader_class(cls):
        if cls.CLASS_DOWNLOADER is not None:
            return cls.CLASS_DOWNLOADER

        from .jm_downloader import JmDownloader
        return JmDownloader

    @classmethod
    def async_downloader_class(cls):
        if cls.CLASS_ASYNC_DOWNLOADER is not None:
            return cls.CLASS_ASYNC_DOWNLOADER

        from .jm_async_downloader import JmAsyncDownloader
        return JmAsyncDownloader

    @classmethod
    def option_class(cls):
        if cls.CLASS_OPTION is not None:
            return cls.CLASS_OPTION

        from .jm_option import JmOption
        return JmOption

    @classmethod
    def album_class(cls):
        if cls.CLASS_ALBUM is not None:
            return cls.CLASS_ALBUM

        from .jm_entity import JmAlbumDetail
        return JmAlbumDetail

    @classmethod
    def photo_class(cls):
        if cls.CLASS_PHOTO is not None:
            return cls.CLASS_PHOTO

        from .jm_entity import JmPhotoDetail
        return JmPhotoDetail

    @classmethod
    def image_class(cls):
        if cls.CLASS_IMAGE is not None:
            return cls.CLASS_IMAGE

        from .jm_entity import JmImageDetail
        return JmImageDetail

    @classmethod
    def client_impl_class(cls, client_key: str):
        clazz_dict = cls.REGISTRY_CLIENT

        clazz = clazz_dict.get(client_key, None)
        if clazz is None:
            from .jm_toolkit import ExceptionTool
            ExceptionTool.raises(f'not found client impl class for key: "{client_key}"')

        return clazz

    @classmethod
    def async_client_impl_class(cls, client_key: str):
        """异步客户端类查找，对应 client_impl_class"""
        clazz_dict = cls.REGISTRY_ASYNC_CLIENT

        clazz = clazz_dict.get(client_key, None)
        if clazz is None:
            from .jm_toolkit import ExceptionTool
            ExceptionTool.raises(f'not found async client impl class for key: "{client_key}"')

        return clazz

    @classmethod
    def get_html_domain(cls, postman=None):
        """
        访问永久网域，获取一个当前可用的域名，不缓存、不修改全局域名配置。
        """
        from .jm_toolkit import JmcomicText
        return JmcomicText.parse_to_jm_domain(cls.get_html_url(postman))

    @staticmethod
    def _is_redirect_target_url(start_url: str, current_url: str) -> bool:
        """
        判断当前 URL 是否已离开永久网域短链并落地到目标站点。
        """
        if current_url == start_url:
            return False
        start = urlsplit(start_url)
        curr = urlsplit(current_url)
        if curr.scheme not in ('http', 'https') or not curr.netloc:
            return False
        if curr.netloc.lower() == start.netloc.lower():
            return False
        start_path = start.path.rstrip('/')
        if not start_path:
            return True
        return curr.path.rstrip('/') != start_path

    @classmethod
    def _step_html_redirect(cls, start_url: str, current_url: str, resp) -> tuple[bool, str]:
        """
        处理禁漫永久网域重定向链的单步响应。

        返回 (done, next_url)：done 为 True 时表示已确定最终可用网址。
        """
        raw_location = resp.headers.get('Location') or resp.headers.get('location')
        location = raw_location.strip() if isinstance(raw_location, str) else None
        if resp.status_code in (301, 307, 308) and location:
            return False, urljoin(current_url, location)
        if resp.status_code in (302, 303) and location:
            next_url = urljoin(current_url, location)
            return cls._is_redirect_target_url(start_url, next_url), next_url
        if resp.status_code in (200, 403) and cls._is_redirect_target_url(start_url, current_url):
            return True, current_url

        from .jm_toolkit import ExceptionTool
        ExceptionTool.raises_resp(f'请求失败，访问禁漫永久网域获取可用网址，HTTP状态码为: {resp.status_code}', resp)

    @classmethod
    def get_html_url(cls, postman=None):
        """
        访问禁漫的永久网域，从而得到一个可用的禁漫网址
        :returns: https://jm-comic2.cc
        """
        postman = postman or cls.new_postman(session=True)

        start_url = cls.JM_REDIRECT_URL
        url = start_url
        resp = None
        for _ in range(10):
            resp = postman.get(url, allow_redirects=False)
            done, url = cls._step_html_redirect(start_url, url, resp)
            if done:
                cls.jm_log('module.html_url', f'获取禁漫网页URL: [{start_url}] → [{url}]')
                return url

        from .jm_toolkit import ExceptionTool
        ExceptionTool.raises_resp(f'请求失败，访问禁漫永久网域重定向次数过多: {url}', resp)

    @classmethod
    def get_html_domain_all(cls, postman=None):
        """
        访问禁漫发布页，得到所有的禁漫网页域名，不缓存、不修改全局域名配置。

        :returns: ['18comic.vip', ..., 'jm365.xyz/ZNPJam'], 最后一个是【APP軟件下載】
        """
        postman = postman or cls.new_postman(session=True)

        resp = postman.get(cls.JM_PUB_URL)
        if resp.status_code != 200:
            from .jm_toolkit import ExceptionTool
            ExceptionTool.raises_resp(f'请求失败，访问禁漫发布页获取所有域名，HTTP状态码为: {resp.status_code}', resp)

        from .jm_toolkit import JmcomicText
        domain_list = JmcomicText.analyse_jm_pub_html(resp.text)

        cls.jm_log('module.html_domain_all', f'获取禁漫网页全部域名: [{resp.url}] → {domain_list}')
        return domain_list

    @classmethod
    def register_image_domain(cls, img_host: str | None) -> str | None:
        """
        将最新图床域名（如 /setting 返回的 img_host）去重前置加入 DOMAIN_IMAGE_LIST。
        """
        if not img_host or not isinstance(img_host, str):
            return None
        from .jm_toolkit import JmcomicText
        domain = JmcomicText.parse_to_jm_domain(img_host)
        if not domain:
            return None
        if not cls.DOMAIN_IMAGE_LIST or cls.DOMAIN_IMAGE_LIST[0] != domain:
            cls.DOMAIN_IMAGE_LIST = [domain] + [d for d in cls.DOMAIN_IMAGE_LIST if d != domain]
            cls.jm_log('api.setting.img_host', f'收录最新图床域名至首位: [{domain}]')
        return domain

    @classmethod
    def new_html_headers(cls, domain='18comic.vip'):
        """
        网页端的headers
        """
        headers = cls.HTML_HEADERS_TEMPLATE.copy()
        headers.update({
            'authority': domain,
            'origin': f'https://{domain}',
            'referer': f'https://{domain}',
        })
        return headers

    @classmethod
    @field_cache()
    def get_fix_ts_token_tokenparam(cls):
        ts = time_stamp()
        from .jm_toolkit import JmCryptoTool
        token, tokenparam = JmCryptoTool.token_and_tokenparam(ts)
        return ts, token, tokenparam

    @classmethod
    def jm_log(cls, topic: str, msg, e: BaseException | None = None):
        if cls.FLAG_ENABLE_JM_LOG:
            executor = cls.EXECUTOR_LOG
            if e is None:
                executor(topic, msg)
            else:
                import inspect
                try:
                    sig = inspect.signature(executor)
                    params_count = len(sig.parameters)
                except (ValueError, TypeError):
                    params_count = 2

                if params_count >= 3:
                    executor(topic, msg, e)
                else:
                    import warnings
                    warnings.warn(
                        'jmcomic已升级到标准logging，建议将EXECUTOR_LOG重新定义为3个参数以接收异常对象 (topic, msg, e)',
                        stacklevel=2
                    )
                    executor(topic, msg)

    @classmethod
    def disable_jm_log(cls):
        cls.FLAG_ENABLE_JM_LOG = False

    @classmethod
    def new_postman(cls, session=False, **kwargs):
        kwargs.setdefault('impersonate', 'chrome')
        kwargs.setdefault('headers', JmModuleConfig.new_html_headers())
        kwargs.setdefault('proxies', JmModuleConfig.DEFAULT_PROXIES)

        from .common import Postmans

        if session:
            return Postmans.new_session(**kwargs)

        return Postmans.new_postman(**kwargs)

    # option 相关的默认配置
    # 一般情况下，建议使用option配置文件来定制配置
    # 而如果只想修改几个简单常用的配置，也可以下方的DEFAULT_XXX属性
    JM_OPTION_VER = '2.1'
    DEFAULT_CLIENT_IMPL = 'api'  # 默认Client实现类型为移动端
    DEFAULT_CLIENT_CACHE = None  # 默认关闭Client缓存。缓存的配置详见 CacheRegistry
    DEFAULT_PROXIES = ProxyBuilder.system_proxy()  # 默认使用系统代理

    DEFAULT_OPTION_DICT: dict = {
        'log': None,
        'auth': {
            'username': None,
            'password': None,
            'cookies': None,
            'user_id': None,
            'jwt_token': None,
        },
        'dir_rule': {'rule': 'Bd / [JM{Pid}] {Ptitle}', 'base_dir': None, 'normalize_zh': None, 'replace': None},
        'download': {
            'cache': True,
            'image': {'decode': True, 'suffix': None, 'allowed_suffix': None},
            'threading': {
                'image': 20,
                'photo': None,
            },
            'metadata': None,
            'cover': None,
            'progress': None,
        },
        'client': {
            'cache': None,  # see CacheRegistry
            'domain': [],
            'postman': {
                'type': 'curl_cffi',
                'meta_data': {
                    'impersonate': 'chrome',
                    'headers': None,
                    'proxies': None,
                }
            },
            'impl': None,
            'async_impl': None,  # 异步客户端实现类型，默认跟随 impl
            'retry_times': 5,
        },
        'plugins': {
            # 如果插件抛出参数校验异常，只log。（全局配置，可以被插件的局部配置覆盖）
            # 可选值：ignore（忽略），log（打印日志），raise（抛异常）。
            'valid': 'log',
            # 插件依赖处理策略。可选值：failed-fast（快速失败），auto-install（自动安装），ignore-only-log（只记录日志不报错）。
            'dependencies_strategy': 'failed-fast',
        },
    }

    @classmethod
    def option_default_dict(cls) -> dict:
        """
        返回JmOption.default()的默认配置字典。
        这样做是为了支持外界自行覆盖option默认配置字典
        """
        from copy import deepcopy

        option_dict = deepcopy(cls.DEFAULT_OPTION_DICT)

        # log
        if option_dict['log'] is None:
            option_dict['log'] = cls.FLAG_ENABLE_JM_LOG

        # dir_rule.base_dir
        dir_rule = option_dict['dir_rule']
        if dir_rule['base_dir'] is None:
            import os
            dir_rule['base_dir'] = os.getcwd()

        # client cache
        client = option_dict['client']
        if client['cache'] is None:
            client['cache'] = cls.DEFAULT_CLIENT_CACHE

        # client impl
        if client['impl'] is None:
            client['impl'] = cls.DEFAULT_CLIENT_IMPL

        # postman proxies
        meta_data = client['postman']['meta_data']
        if meta_data['proxies'] is None:
            # use system proxy by default
            meta_data['proxies'] = cls.DEFAULT_PROXIES

        # threading photo
        dt = option_dict['download']['threading']
        if dt['photo'] is None:
            import os
            dt['photo'] = os.cpu_count()

        return option_dict

    @classmethod
    def register_plugin(cls, plugin_class):
        from .jm_toolkit import ExceptionTool
        ExceptionTool.require_true(getattr(plugin_class, 'plugin_key', None) is not None,
                                   f'未配置plugin_key, class: {plugin_class}')
        cls.REGISTRY_PLUGIN[plugin_class.plugin_key] = plugin_class

    @classmethod
    def register_client(cls, client_class):
        from .jm_toolkit import ExceptionTool
        ExceptionTool.require_true(getattr(client_class, 'client_key', None) is not None,
                                   f'未配置client_key, class: {client_class}')
        cls.REGISTRY_CLIENT[client_class.client_key] = client_class

    @classmethod
    def register_async_client(cls, client_class):
        """注册异步客户端类，对标 register_client"""
        from .jm_toolkit import ExceptionTool
        ExceptionTool.require_true(getattr(client_class, 'client_key', None) is not None,
                                   f'未配置client_key, class: {client_class}')
        cls.REGISTRY_ASYNC_CLIENT[client_class.client_key] = client_class

    @classmethod
    def register_exception_listener(cls, etype, listener):
        cls.REGISTRY_EXCEPTION_LISTENER[etype] = listener


setup_default_jm_logger()

jm_log = JmModuleConfig.jm_log
disable_jm_log = JmModuleConfig.disable_jm_log


class PrettyFormatter(JmLogFormatter):
    """带 ANSI 颜色的日志格式化器，按 topic 前缀分配颜色。"""

    TOPIC_COLORS = {
        'album': '\033[1;36m',  # 青色加粗 — 本子级别
        'photo': '\033[36m',  # 青色 — 章节级别
        'image': '\033[2;37m',  # 暗灰 — 图片级别（弱化）
        'plugin': '\033[35m',  # 紫色 — 插件
        'req': '\033[33m',  # 黄色 — 网络请求
        'api': '\033[34m',  # 蓝色 — API
    }
    ERROR_COLOR = '\033[1;31m'  # 红色加粗
    WARN_COLOR = '\033[33m'  # 黄色
    RESET = '\033[0m'

    def __init__(self):
        super().__init__(
            fmt='[%(asctime)s] %(jm_task_context_prefix)s%(message)s',
            datefmt='%H:%M:%S',
        )

    def format(self, record):
        topic = getattr(record, 'topic', '')
        if record.levelno >= logging.ERROR:
            color = self.ERROR_COLOR
        elif record.levelno >= logging.WARNING:
            color = self.WARN_COLOR
        else:
            color = next(
                (c for prefix, c in self.TOPIC_COLORS.items()
                 if topic.startswith(prefix)),
                ''
            )
        formatted = super().format(record)
        return f'{color}{formatted}{self.RESET}' if color else formatted


# noinspection PyUnresolvedReferences
def enable_pretty_log():
    """开启带颜色的美化日志"""
    import sys

    # Windows 需要启用 VT100 ANSI 支持
    if sys.platform == 'win32':
        import ctypes
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.GetStdHandle(-11)  # STD_OUTPUT_HANDLE
        mode = ctypes.c_uint32()
        if kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
            kernel32.SetConsoleMode(handle, mode.value | 0x0004)  # ENABLE_VIRTUAL_TERMINAL_PROCESSING

    jm_logger.handlers.clear()
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(PrettyFormatter())
    jm_logger.addHandler(handler)
    jm_logger.setLevel(logging.INFO)
