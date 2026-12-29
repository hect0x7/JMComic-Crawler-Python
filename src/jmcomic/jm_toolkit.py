import os
import tempfile
from datetime import datetime
from html import unescape as html_unescape
from html.parser import HTMLParser
from re import compile
from typing import Match
from urllib.parse import parse_qs, unquote, urlparse

from PIL import Image

from .common import shorten_dir_name
from .jm_exception import *


class JmcomicText:
    pattern_jm_domain = compile(r'https?://([\w.-]+)')
    pattern_jm_media_url = compile(r'^https?://([^/]+)(/media/.*)$')
    pattern_jm_pa_id = [
        (compile(r'(photos?|albums?)/(\d+)'), 2),
        (compile(r'id=(\d+)'), 1),
    ]
    pattern_html_jm_pub_domain = compile(r'[\w-]+\.\w+/?\w+')

    pattern_html_photo_photo_id = compile(r'<meta property="og:url" content=".*?/photo/(\d+)/?.*?">')
    pattern_html_photo_scramble_id = compile(r'var scramble_id = (\d+);')
    pattern_html_photo_name = compile(r'<title>([\s\S]*?)\|.*</title>')
    # pattern_html_photo_data_original_list = compile(r'data-original="(.*?)" id="album_photo_.+?"')
    pattern_html_photo_data_original_domain = compile(r'src="https://(.*?)/media/albums/blank')
    pattern_html_photo_data_original_0 = compile(r'data-original="(.*?)"[^>]*?id="album_photo[^>]*?data-page="0"')
    pattern_html_photo_tags = compile(r'<meta name="keywords"[\s\S]*?content="(.*?)"')
    pattern_html_photo_series_id = compile(r'var series_id = (\d+);')
    pattern_html_photo_sort = compile(r'var sort = (\d+);')
    pattern_html_photo_page_arr = compile(r'var page_arr = (.*?);')

    pattern_html_b64_decode_content = compile(r'const html = base64DecodeUtf8\("(.*?)"\)')
    pattern_html_album_album_id = compile(r'<span class="number">.*?：JM(\d+)</span>')
    pattern_html_album_scramble_id = compile(r'var scramble_id = (\d+);')
    pattern_html_album_name = compile(r'id="book-name"[^>]*?>([\s\S]*?)<')
    pattern_html_album_description = compile(r'[叙|敘]述：([\s\S]*?)</h2>')
    pattern_html_album_episode_list = compile(r'data-album="(\d+)"[^>]*>[\s\S]*?第(\d+)[话話]([\s\S]*?)<[\s\S]*?>')
    pattern_html_album_page_count = compile(r'<span class="pagecount">.*?:(\d+)</span>')
    pattern_html_album_pub_date = compile(r'>上架日期 : (.*?)</span>')
    pattern_html_album_update_date = compile(r'>更新日期 : (.*?)</span>')
    pattern_html_tag_a = compile(r'<a[^>]*?>\s*(\S*)\s*</a>')
    # 作品
    pattern_html_album_works = [
        compile(r'<span itemprop="author" data-type="works">([\s\S]*?)</span>'),
        pattern_html_tag_a,
    ]
    # 登場人物
    pattern_html_album_actors = [
        compile(r'<span itemprop="author" data-type="actor">([\s\S]*?)</span>'),
        pattern_html_tag_a,
    ]
    # 标签
    pattern_html_album_tags = [
        compile(r'<span itemprop="genre" data-type="tags">([\s\S]*?)</span>'),
        pattern_html_tag_a,
    ]
    # 作者
    pattern_html_album_authors = [
        compile(r'<span itemprop="author" data-type="author">([\s\S]*?)</span>'),
        pattern_html_tag_a,
    ]
    # 點擊喜歡
    pattern_html_album_likes = compile(r'<span id="albim_likes_\d+">(.*?)</span>')
    # 觀看
    pattern_html_album_views = compile(r'<span>(.*?)</span>\n *<span>(次觀看|观看次数|次观看次数)</span>')
    # 評論(div)
    pattern_html_album_comment_count = compile(r'<div class="badge"[^>]*?id="total_video_comments">(\d+)</div>'), 0
    # 是否已收藏 (HTML端通过主本子收藏按钮带有 btn-primary 判定)
    pattern_html_album_is_favorite = compile(
        r'<a\s+[^>]*?(id="album_favorite_\d+"[^>]*?class="[^"]*?'
        r'\bbtn-primary\b|class="[^"]*?\bbtn-primary\b[^>]*?id="album_favorite_\d+)[^>]*?>'), False
    # 是否已点赞/喜欢 (HTML端通过顶栏爱心按钮带有 style="color:red" 判定)
    pattern_html_album_liked = compile(
        r'id=[\'"]love_likes_\d+[\'"][^>]*>\s*<i[^>]+style=[\'"][^\'"]*color:\s*(red)[^\'"]*[\'"]'), False
    # 相关本子区块（提取片段后交由 JmAlbumDetail.__init__ 二次解析）
    pattern_html_album_related_list = compile(r'<div[^>]*\bid=["\']related_comics["\'][^>]*>[\s\S]*')

    # 提取接口返回值信息
    pattern_ajax_favorite_msg = compile(r'</button>(.*?)</div>')
    # 网页端收藏夹管理页面 toastr 提示脚本
    pattern_html_favorite_toastr = compile(r"""<script>\s*toastr\['(success|error)'\]\("([^"]+)"\)\s*</script>""")
    # 网页端 AJAX 写接口固定未登录提示关键字
    HTML_AJAX_ADD_FAVORITE_AUTH_MSG = '您需要登錄到喜愛的圖片'
    HTML_AJAX_DEL_FAVORITE_AUTH_MSG = '刪除漫畫，請登入'
    HTML_AJAX_DEL_WATCHLIST_AUTH_MSG = '請登入刪除圖片'
    HTML_AJAX_COMMENT_AUTH_MSG = '請登錄評論此影片'
    # Cloudflare 质询页特征（避免将风控拦截页误判为正常越界跳转）
    # 正常首页也加载 challenge-platform 下的 jsd/main.js，不能仅凭脚本路径判断。
    pattern_html_cloudflare_challenge = compile(
        r'''(?i)<title>\s*Just a moment\.\.\.\s*</title>|\bid=["']challenge-form["']'''
    )
    # 移动端加密响应体中的未登录提示关键字（服务端部分接口会返回简繁混写的「请先登入会员」）
    API_AUTH_REQUIRED_KEYWORDS = ('請先登入', '请先登入', '请先登录', '尚未登入', '尚未登录')
    # 移动端签到/补签成功提示关键字
    API_DAILY_SUCCESS_KEYWORDS = (
        'Jcoin',
        'EXP',
        '成功',
        '補簽成功',
        '补签成功',
    )
    # 提取api接口返回值里的json，防止返回值里有无关日志导致json解析报错
    pattern_api_response_json_object = compile(r'\{[\s\S]*?}')

    pattern_html_comment_next_page = compile(r'id=["\']p_album_comments_\d+_(\d+)["\']')
    # 网页端签到活动ID (data-dailyid)
    pattern_html_daily_id = compile(r'data-dailyid="(\d+)"')

    @classmethod
    def parse_to_jm_domain(cls, text: str):
        text = text.strip()
        if text.startswith(('https://', 'http://')):
            return cls.pattern_jm_domain.search(text)[1]

        return text.strip('/')

    @classmethod
    def parse_to_jm_id(cls, text) -> str:
        if isinstance(text, int):
            return str(text)

        ExceptionTool.require_true(isinstance(text, str), f"无法解析jm车号, 参数类型为: {type(text)}")

        # 43210
        if text.isdigit():
            return text

        # Jm43210
        ExceptionTool.require_true(len(text) >= 2, f"无法解析jm车号, 文本太短: {text}")

        # text: JM12341
        c0 = text[0]
        c1 = text[1]
        if (c0 == 'J' or c0 == 'j') and (c1 == 'M' or c1 == 'm'):
            # JM123456
            return text[2:]
        else:
            # https://xxx/photo/412038
            # https://xxx/album/?id=412038
            for p, i in cls.pattern_jm_pa_id:
                match = p.search(text)
                if match is not None:
                    return match[i]

            ExceptionTool.raises(f"无法解析jm车号, 文本为: {text}")

    @classmethod
    def analyse_jm_pub_html(cls, html: str, domain_keyword=('jm', 'comic')) -> List[str]:
        domain_ls = cls.pattern_html_jm_pub_domain.findall(html)

        return list(filter(
            lambda domain: any(kw in domain for kw in domain_keyword),
            domain_ls
        ))

    @classmethod
    def parse_jm_base64_html(cls, resp_text: str) -> str:
        from base64 import b64decode
        html_b64 = PatternTool.match_or_default(resp_text, cls.pattern_html_b64_decode_content, None)
        if html_b64 is None:
            return resp_text
        html = b64decode(html_b64).decode()
        return html

    @classmethod
    def analyse_jm_photo_html(cls, html: str) -> JmPhotoDetail:
        return cls.reflect_new_instance(
            html,
            "pattern_html_photo_",
            JmModuleConfig.photo_class()
        )

    @classmethod
    def analyse_jm_album_html(cls, html: str) -> JmAlbumDetail:
        return cls.reflect_new_instance(
            cls.parse_jm_base64_html(html),
            "pattern_html_album_",
            JmModuleConfig.album_class()
        )

    @classmethod
    def parse_daily_id(cls, html: str, default=None) -> Optional[str]:
        """
        从网页文本（如禁漫首页）中提取每日签到活动 ID（data-dailyid）
        """
        return PatternTool.match_or_default(
            html,
            cls.pattern_html_daily_id,
            default,
        )

    parse_html_daily_id = parse_daily_id

    @classmethod
    def parse_ajax_alert_msg(cls, raw_msg) -> Any:
        """
        解码并剥离网页端 AJAX 返回的 Bootstrap alert HTML 外壳，提取纯文本提示。
        若输入非字符串则原样返回。
        """
        if not isinstance(raw_msg, str):
            return raw_msg
        parsed = parse_unicode_escape_text(raw_msg)
        return PatternTool.match_or_default(parsed, cls.pattern_ajax_favorite_msg, parsed)

    @classmethod
    def parse_html_favorite_toastr(cls, html: str) -> Tuple[Optional[str], bool]:
        """
        解析网页端收藏夹管理页面中的 toastr 提示脚本，返回 (error_msg, has_success)。
        """
        matches = cls.pattern_html_favorite_toastr.findall(html)
        for kind, msg in matches:
            if kind == 'error':
                return msg, False
        has_success = any(
            kind == 'success' and not msg.startswith('Welcome ')
            for kind, msg in matches
        )
        return None, has_success

    @classmethod
    def reflect_new_instance(cls, html: str, cls_field_prefix: str, clazz: type):

        def match_field(field_name: str, pattern: Union[Pattern, List[Pattern]], text):

            if isinstance(pattern, list):
                # 如果是 pattern 是 List[re.Pattern]，
                # 取最后一个 pattern 用于 match field，
                # 其他的 pattern 用来给文本缩小范围（相当于多次正则匹配）
                last_pattern = pattern[len(pattern) - 1]
                # 缩小文本
                for i in range(0, len(pattern) - 1):
                    match: Match = pattern[i].search(text)
                    if match is None:
                        return None
                    text = match[0]

                return last_pattern.findall(text)

            if field_name.endswith("_list"):
                return pattern.findall(text)
            else:
                match = pattern.search(text)
                if match is not None:
                    return match[1]
                return None

        field_dict = {}
        pattern_name: str
        for pattern_name, pattern in cls.__dict__.items():
            if not pattern_name.startswith(cls_field_prefix):
                continue

            # 支持如果不匹配，使用默认值
            if isinstance(pattern, tuple):
                pattern, default = pattern
            else:
                default = None

            # 获取字段名和值
            field_name = pattern_name[pattern_name.index(cls_field_prefix) + len(cls_field_prefix):]
            field_value = match_field(field_name, pattern, html)

            if field_value is None:
                if default is None:
                    msg_tail = '' if JmModuleConfig.FLAG_DUMP_HTML_ON_REGEX_ERROR else \
                        ('，可通过设置 JmModuleConfig.FLAG_DUMP_HTML_ON_REGEX_ERROR = True '
                         '将响应文本保存到文件'
                         )
                    ExceptionTool.raises_regex(
                        f"文本没有匹配上字段：字段名为'{field_name}'，pattern: [{pattern}]"
                        + (f"\n响应文本=[{html}]" if len(html) < 200 else
                           f'响应文本过长(len={len(html)})，不打印{msg_tail}'
                           ),
                        html=html,
                        pattern=pattern,
                    )
                else:
                    field_value = default

            # 保存字段
            field_dict[field_name] = field_value

        return clazz(**field_dict)

    @classmethod
    def format_url(cls, path, domain):
        ExceptionTool.require_true(isinstance(domain, str) and len(domain) != 0, '域名为空')

        if domain.startswith(JmModuleConfig.PROT):
            return f'{domain}{path}'

        return f'{JmModuleConfig.PROT}{domain}{path}'

    @classmethod
    def format_album_url(cls, aid, domain='18comic.vip'):
        """
        把album_id变为可访问的URL，方便print打印后用浏览器访问
        """
        return cls.format_url(f'/album/{aid}/', domain)

    class DSLReplacer:

        def __init__(self):
            self.dsl_dict: Dict[Pattern, Callable[[Match], Optional[str]]] = {}

        def parse_dsl_text(self, text: str) -> str:
            for pattern, replacer in self.dsl_dict.items():
                def _sub(match: Match, _replacer=replacer) -> str:
                    res = _replacer(match)
                    if res is None:
                        ExceptionTool.raises(f'DSL解析失败，未获取到值: {match[0]}')
                    return res

                text = pattern.sub(_sub, text)
            return text

        def parse_dsl_text_optional(self, text: str) -> Optional[str]:
            for pattern, replacer in self.dsl_dict.items():
                missing = False

                def _sub(match: Match, _replacer=replacer) -> str:
                    nonlocal missing
                    res = _replacer(match)
                    if res is None:
                        missing = True
                        return ''
                    return res

                text = pattern.sub(_sub, text)
                if missing:
                    return None
            return text

        def add_dsl_and_replacer(self, dsl: str, replacer: Callable[[Match], Optional[str]]):
            pattern = compile(dsl)
            self.dsl_dict[pattern] = replacer

    @classmethod
    def match_os_env(cls, match: Match) -> Optional[str]:
        return os.getenv(match[1], None)

    dsl_replacer = DSLReplacer()

    @classmethod
    def parse_to_abspath(cls, dsl_text: str) -> str:
        return os.path.abspath(cls.parse_dsl_text(dsl_text))

    @classmethod
    def parse_dsl_text(cls, dsl_text: str) -> str:
        return cls.dsl_replacer.parse_dsl_text(dsl_text)

    @classmethod
    def parse_dsl_text_optional(cls, dsl_text: str) -> Optional[str]:
        return cls.dsl_replacer.parse_dsl_text_optional(dsl_text)

    bracket_map = {'(': ')',
                   '[': ']',
                   '【': '】',
                   '（': '）',
                   }

    @classmethod
    def parse_orig_album_name(cls, name: str, default=None):
        word_list = cls.tokenize(name)

        for word in word_list:
            if word[0] in cls.bracket_map:
                continue

            return word

        return default

    @classmethod
    def tokenize(cls, title: str) -> List[str]:
        """
        繞道#2 [暴碧漢化組] [えーすけ（123）] よりみち#2 (COMIC 快樂天 2024年1月號) [中國翻譯] [DL版]
        :return: ['繞道#2', '[暴碧漢化組]', '[えーすけ（123）]', 'よりみち#2', '(COMIC 快樂天 2024年1月號)', '[中國翻譯]', '[DL版]']
        """
        title = title.strip()
        ret = []
        bracket_map = cls.bracket_map

        char_list = []
        i = 0
        length = len(title)

        def add(w=None):
            if w is None:
                w = ''.join(char_list).strip()

            if w == '':
                return

            ret.append(w)
            char_list.clear()

        def find_right_pair(left_pair, i):
            stack = [left_pair]
            j = i + 1

            while j < length and len(stack) != 0:
                c = title[j]
                if c in bracket_map:
                    stack.append(c)
                elif c == bracket_map[stack[-1]]:
                    stack.pop()

                j += 1

            if len(stack) == 0:
                return j
            else:
                return -1

        while i < length:
            c = title[i]

            if c in bracket_map:
                # 上一个单词结束
                add()
                # 定位右括号
                j = find_right_pair(c, i)
                if j == -1:
                    # 括号未闭合
                    char_list.append(c)
                    i += 1
                    continue
                # 整个括号的单词结束
                add(title[i:j])
                # 移动指针
                i = j
            else:
                char_list.append(c)
                i += 1

        add()
        return ret

    @classmethod
    def to_zh_cn(cls, s):
        # 兼容旧接口，默认转换为简体
        return cls.to_zh(s, 'zh-cn')

    @classmethod
    def to_zh(cls, s, target=None):
        """
        通用的繁简体转换接口。

        :param s: 待转换字符串
        :param target: 目标编码: 'zh-cn'（简体）, 'zh-tw'（繁体），或 None 表示不转换
        :return: 转换后的字符串（若转换失败或未安装 zhconv，返回原始字符串）
        """
        if s is None:
            return s

        if not target:
            return s

        try:
            import zhconv
            return zhconv.convert(s, target)
        except ImportError:
            jm_log('zhconv.error', '繁简转换失败，未安装zhconv，请先使用命令安装: [pip install zhconv]')
            return s
        except Exception as e:
            # 如果 zhconv 不可用或转换失败，则回退原字符串
            jm_log('zhconv.error', f'error: [{e}], s: [{s}]')
            return s

    @classmethod
    def try_mkdir(cls, save_dir: str):
        try:
            mkdir_if_not_exists(save_dir)
        except OSError as e:
            if e.errno == 36:
                # 目录名过长：只缩短过长的路径组件，不能把整个绝对路径
                # 按字符硬截断，否则截断点落在任意位置，不同章节的长标题
                # 会被压成同一个文件夹（图片互相覆盖），且与重新计算出的
                # 未截断路径不一致，产生空文件夹。
                limit = JmModuleConfig.VAR_FILE_NAME_LENGTH_LIMIT
                jm_log('error', f'目录名过长，无法创建目录，强制缩短单个组件到{limit}个字符并重试')
                parts = str(save_dir).replace('\\', '/').split('/')
                shortened = '/'.join(
                    shorten_dir_name(part, limit) if part else part
                    for part in parts
                )
                if shortened == save_dir:
                    # 已无组件可缩短（例如总路径长度超限），避免无限递归
                    raise e
                return cls.try_mkdir(shortened)
            raise e
        return save_dir

    # noinspection PyTypeChecker
    @classmethod
    def try_parse_json_object(cls, resp_text: str) -> dict:
        import json
        text = resp_text.strip().lstrip('\ufeff')
        if text.startswith('{') and text.endswith('}'):
            # fast case
            return json.loads(text)

        for match in cls.pattern_api_response_json_object.finditer(text):
            try:
                return json.loads(match.group(0))
            except Exception as e:
                jm_log('parse_json_object.error', e)

        raise AssertionError(f'未解析出json数据: {cls.limit_text(resp_text, 200)}')

    @classmethod
    def limit_text(cls, text: str, limit: int) -> str:
        length = len(text)
        return text if length <= limit else (text[:limit] + f'...({length - limit}')

    @classmethod
    def get_album_cover_url(cls,
                            album_id: Union[str, int],
                            image_domain: Optional[str] = None,
                            size: str = '',
                            ) -> str:
        """
        根据本子id生成封面url

        :param album_id: 本子id
        :param image_domain: 图片cdn域名（可传入裸域或含协议的域名）
        :param size: 尺寸后缀，例如搜索列表页会使用 size="_3x4" 的封面图
        """
        if image_domain is None:
            import random
            image_domain = random.choice(JmModuleConfig.DOMAIN_IMAGE_LIST)

        path = f'/media/albums/{cls.parse_to_jm_id(album_id)}{size}.jpg'
        return cls.format_url(path, image_domain)

    @classmethod
    def parse_jm_media_url(cls, url: str, prefer_original: bool = True) -> Optional[Tuple[str, List[str]]]:
        """
        解析禁漫图床链接（https://<domain>/media/...）。
        仅识别路径以 /media/ 开头的禁漫图片链接，避免误改写第三方外链；
        匹配时返回 (带查询参数的相对路径, 去重候选图床域名列表)。
        prefer_original=True 时将原 URL 域名前置，保留 HTML 页面提供的图床优先级；
        API 传 False，直接使用配置列表，不将随机生成的 URL 域名前置。
        配置列表为空时兜底使用原域名。请求层仍按历史失败次数选择候选节点。
        """
        match = cls.pattern_jm_media_url.match(url)
        if match is None:
            return None
        orig_domain, media_path = match[1], match[2]
        candidates = []
        # HTML 保留页面指定的原图床；API 跳过这一步，不给随机域名额外优先级。
        if prefer_original:
            candidates.append(orig_domain)

        # 按配置顺序补齐备用图床并去重；失败次数相同时，靠前的节点优先。
        for domain in JmModuleConfig.DOMAIN_IMAGE_LIST:
            if not domain:
                continue
            domain = cls.parse_to_jm_domain(domain)
            if domain not in candidates:
                candidates.append(domain)

        # 没有配置可用候选时，仍允许请求原 URL 的图床。
        if not candidates:
            candidates.append(orig_domain)
        return media_path, candidates

    @classmethod
    def compare_versions(cls, v1: str, v2: str) -> int:
        parts1 = list(map(int, v1.split(".")))
        parts2 = list(map(int, v2.split(".")))

        # 补齐长度
        length = max(len(parts1), len(parts2))
        parts1 += [0] * (length - len(parts1))
        parts2 += [0] * (length - len(parts2))

        if parts1 > parts2:
            return 1  # v1 大
        elif parts1 < parts2:
            return -1  # v2 大
        else:
            return 0  # 相等


# 支持dsl: #{???} -> os.getenv(???)
JmcomicText.dsl_replacer.add_dsl_and_replacer(r'\$\{(.*?)\}', JmcomicText.match_os_env)


class HtmlTextParser(HTMLParser):

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if tag.lower() == 'br':
            self.parts.append('\n')

    def handle_data(self, data):
        self.parts.append(data)


class CommentParser(HTMLParser):
    void_elements = {
        'area', 'base', 'br', 'col', 'embed', 'hr', 'img', 'input',
        'link', 'meta', 'param', 'source', 'track', 'wbr',
    }

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack = []
        self.comments = []
        self.comment_stack = []

    def _inside_class(self, class_name):
        for frame in reversed(self.stack):
            if class_name in frame['classes']:
                return True
            if frame['is_comment_root']:
                return False
        return False

    def _start_comment(self, attrs):
        parent = self.comment_stack[-1] if self.comment_stack else None
        comment = {
            'CID': (attrs.get('data-cid') or '').strip('{}'),
            'AID': None,
            'UID': attrs.get('data-userid') or None,
            'parent_CID': parent['CID'] if parent is not None else None,
            'content_parts': [],
            'username': None,
            'nickname_parts': [],
            'is_spoiler': False,
            'addtime_parts': [],
            'likes': None,
            'replys': [],
        }
        self.comment_stack.append(comment)

    def _finish_comment(self):
        comment = self.comment_stack.pop()
        comment['content'] = ''.join(comment.pop('content_parts')).strip()
        comment['nickname'] = ''.join(comment.pop('nickname_parts')).strip()
        comment['addtime'] = ''.join(comment.pop('addtime_parts')).strip()
        if self.comment_stack:
            self.comment_stack[-1]['replys'].append(comment)
        else:
            self.comments.append(comment)

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        attrs = dict(attrs)
        classes = set((attrs.get('class') or '').split())
        is_comment_root = (
                'timeline' in classes
                and attrs.get('data-cid') is not None
        )
        self.stack.append({
            'tag': tag,
            'classes': classes,
            'is_comment_root': is_comment_root,
        })

        if is_comment_root:
            self._start_comment(attrs)

        if not self.comment_stack:
            if tag in self.void_elements:
                self.stack.pop()
            return

        comment = self.comment_stack[-1]

        if 'disclose' in classes:
            comment['is_spoiler'] = True

        if tag == 'br' and self._inside_class('timeline-content'):
            comment['content_parts'].append('\n')

        if tag == 'a':
            path = urlparse(attrs.get('href') or '').path
            if self._inside_class('timeline-left') and '/user/' in path:
                username = path.split('/user/', 1)[1].split('/', 1)[0]
                comment['username'] = unquote(username)
            if self._inside_class('timeline-ft'):
                if '/photo/' in path:
                    comment['AID'] = path.split('/photo/', 1)[1].split('/', 1)[0]
                elif '/album/' in path:
                    comment['AID'] = path.split('/album/', 1)[1].split('/', 1)[0]

        if tag == 'img':
            path = urlparse(attrs.get('src') or '').path
            if self._inside_class('timeline-left') and '/media/users/' in path:
                explicit_user_id = attrs.get('data-userid')
                if explicit_user_id:
                    comment['UID'] = explicit_user_id

                filename = path.split('/media/users/', 1)[1].split('/', 1)[0]
                user_id = filename.rsplit('.', 1)[0]
                if comment['UID'] is None and user_id.isdigit():
                    comment['UID'] = user_id

        if tag in self.void_elements:
            self.stack.pop()

    def handle_endtag(self, tag):
        tag = tag.lower()
        for index in range(len(self.stack) - 1, -1, -1):
            if self.stack[index]['tag'] != tag:
                continue

            closing_frames = self.stack[index:]
            del self.stack[index:]
            for frame in reversed(closing_frames):
                if not frame['is_comment_root']:
                    continue
                self._finish_comment()
            return

    def handle_data(self, data):
        if not self.comment_stack:
            return

        comment = self.comment_stack[-1]

        if self._inside_class('timeline-username'):
            comment['nickname_parts'].append(data)
        if self._inside_class('timeline-date'):
            comment['addtime_parts'].append(data)
        if self._inside_class('timeline-content'):
            comment['content_parts'].append(data)


class PatternTool:

    @classmethod
    def match_or_default(cls, html: str, pattern: Pattern, default):
        match = pattern.search(html)
        return default if match is None else match[1]

    @classmethod
    def require_match(cls, html: str, pattern: Pattern, msg, rindex=1):
        match = pattern.search(html)
        if match is not None:
            return match[rindex] if rindex is not None else match

        ExceptionTool.raises_regex(
            msg,
            html=html,
            pattern=pattern,
        )

    @classmethod
    def require_not_match(cls, html: str, pattern: Pattern, *, msg_func):
        match = pattern.search(html)
        if match is None:
            return

        ExceptionTool.raises_regex(
            msg_func(match),
            html=html,
            pattern=pattern,
        )


class JmPageTool:
    class HtmlElement:
        """
        轻量 HTML DOM 节点，用于按卡片与区块边界提取页面元素。
        """

        def __init__(self, tag, attrs):
            self.tag = tag
            self.attrs = dict(attrs)
            self.classes = (self.attrs.get('class') or '').split()
            self.children = []

        def find_all(self, tag=None, class_name=None):
            for child in self.children:
                if isinstance(child, str):
                    continue
                if (tag is None or child.tag == tag) and (class_name is None or class_name in child.classes):
                    yield child
                yield from child.find_all(tag, class_name)

        def text(self) -> str:
            return ''.join(child if isinstance(child, str) else child.text() for child in self.children)

    class HtmlElementParser(HTMLParser):
        """
        基于标准库 HTMLParser 构建轻量元素树，自动完成字符实体解码。
        """

        def __init__(self):
            super().__init__(convert_charrefs=True)
            self.stack = [JmPageTool.HtmlElement('', [])]

        @classmethod
        def parse(cls, html: str) -> 'JmPageTool.HtmlElement':
            parser = cls()
            parser.feed(html)
            parser.close()
            return parser.stack[0]

        def handle_starttag(self, tag, attrs):
            node = JmPageTool.HtmlElement(tag, attrs)
            self.stack[-1].children.append(node)
            if tag not in CommentParser.void_elements:
                self.stack.append(node)

        def handle_endtag(self, tag):
            for index in range(len(self.stack) - 1, 0, -1):
                if self.stack[index].tag == tag:
                    del self.stack[index:]
                    break

        def handle_data(self, data):
            self.stack[-1].children.append(data)

    # 搜索/分类页骨架锚点，用于区分合法空结果页与风控拦截页
    pattern_html_search_skeleton = compile(
        r"""<div\b[^>]*\sclass=["'](?:[^"']*\s)?(?:well-sm|search-pagination-total)(?=[\s"'])"""
    )
    # 本子卡片封面链接路径中的车号（兼容 /album/123 与 /album/123/slug）
    pattern_html_album_card_href = compile(r'^/album/(\d+)(?:/|$)')
    # 新版搜索/分类页底部汇总栏中的总本子数（如 共 1,234 部）
    pattern_html_search_pagination_total = compile(r'共\s*([\d,]+)\s*部')
    # 连载更新页（/serialization）筛选栏或条目卡片骨架锚点
    pattern_html_serialization_skeleton = compile(
        r"""<(?:li\b|div\b(?=[^>]*\sclass=["'](?:[^"']*\s)?list-item(?=[\s"'])))"""
        r"""[^>]*\sdata-ctype=["'](?:all|hanman|nohanman)["']"""
    )
    # 分类页（/albums）热门搜索标签两段式正则：先匹配 tag-hot-main 块，再提取漫画搜索标签链接
    pattern_html_hot_tags_list = [
        compile(r"""<div\b[^>]*\sclass=["'](?:[^"']*\s)?tag-hot-main(?=[\s"'])[^>]*>([\s\S]*?)</div>"""),
        compile(
            r"""<a\b(?=[^>]*\sclass=["'](?:[^"']*\s)?tag-block(?=[\s"']))"""
            r"""(?=[^>]*\shref=["']/search/photos\?[^"']*["'])[^>]*>([\s\S]*?)</a>"""
        ),
    ]
    # 观看历史与追更列表页共用的 #watch_form 表单骨架锚点
    pattern_html_watch_form_skeleton = compile(r"""<form\b[^>]*\bid=["']watch_form["']""")
    # 观看历史卡片容器 id="watchlist_album_<aid>" 中的车号
    pattern_html_watch_list_album_id = compile(r'^watchlist_album_(\d+)$')
    # 追更列表页显示的总数文案（兼容繁简 總數/总数）
    pattern_html_tracking_total = compile(r'[總总][數数]\s*[:：]\s*(\d+)')
    # 个人主页（/user/<username>）头部用户名或资料行骨架锚点
    pattern_html_user_profile_skeleton = compile(
        r"""class=["'][^"']*\bheader-(?:username|profile-rows)\b[^"']*["']"""
    )
    # 从个人主页链接路径 /user/<username> 提取用户名
    pattern_html_user_profile_href = compile(r'^/user/([^/?#]+)')
    # 合并页面提取文本中的连续空白符
    pattern_html_whitespace = compile(r'\s+')
    USER_PROFILE_EXCLUDED_KEYS = frozenset({'password', 'password_confirm'})
    API_SERIALIZATION_NO_DATA = '沒有資料'

    # 用来查找tag列表
    pattern_html_search_tags = compile(r'<a[^>]*?>(.*?)</a>')

    # 查找错误，例如 [错误，關鍵字過短，請至少輸入兩個字以上。]
    pattern_html_search_error = compile(
        r'<fieldset>\n<legend>(.*?)</legend>\n<div class=.*?>\n(.*?)\n</div>\n</fieldset>')

    pattern_html_search_total = compile(r'class="text-white">(\d+)\+?</span>\s*(?:A漫|搜索[結结]果|搜[尋寻][結结]果)'), 0

    # 收藏页面的本子结果
    pattern_html_favorite_content = compile(
        r'<div id="favorites_album_[^>]*?>[\s\S]*?'
        r'<a href="/album/(\d+)/[^"]*">[\s\S]*?'
        r'<div class="video-title title-truncate">([^<]*?)'
        r'</div>'
    )

    # 收藏夹的收藏总数
    pattern_html_favorite_total = compile(r'(?:總數|总数)\s*:\s*(\d+)\s*/\s*(\d+)')

    # 所有的收藏夹
    pattern_html_favorite_folder_list = [
        compile(r'<select class="user-select" name="movefolder-fid">([\s\S]*)</select>'),
        compile(r'<option value="(\d+)">([^<]*?)</option>')
    ]

    # 每周必看（/week）期数列表、类型分栏与本子卡片
    pattern_html_week_category_list = compile(
        r'<li class="week-time-item">\s*'
        r'<a href="/week/(\d+)[^"]*">\s*'
        r'<p class="week-title">([\s\S]*?)</p>\s*'
        r'<p class="week-time">([\s\S]*?)</p>'
    )
    pattern_html_week_type_list = [
        compile(r'<ul[^>]*\bnav-pills\b[^>]*>([\s\S]*?)</ul>'),
        compile(r'<a[^>]*href="/week(?:/\d+)?\?type=([^"&]+)[^"]*"[^>]*>([\s\S]*?)</a>'),
    ]
    pattern_html_week_album_info_list = compile(
        r'<div class="video-text-block[^>]*>\s*'
        r'<div>\s*<a href="/album/(\d+)/[^"]*">\s*'
        r'<p class="video-title">([\s\S]*?)</p>\s*</a>\s*</div>\s*'
        r'<p class="title-truncate">([\s\S]*?)</p>[\s\S]*?'
        r'<div class="title-truncate tags[^>]*>([\s\S]*?)</div>'
    )

    @classmethod
    def parse_html_to_search_page(cls, html: str, page_number: int | None = None) -> JmSearchPage:
        """
        解析网页端搜索结果页为 JmSearchPage。
        先拦截站点返回的搜索错误提示框（如关键字过短），再委托 _parse_html_album_page 提取总数与卡片。
        """
        # 1. 检查是否失败
        PatternTool.require_not_match(
            html,
            cls.pattern_html_search_error,
            msg_func=lambda match: '{}: {}'.format(match[1], match[2])
        )

        # 2. 解析本子列表与总结果数
        return cls._parse_html_album_page(html, page_number)

    @classmethod
    def parse_html_to_category_page(cls, html: str, page_number: int | None = None) -> JmSearchPage:
        """
        解析网页端分类筛选页（/albums）为 JmSearchPage。
        分类页与搜索页共用本子卡片与总数结构，直接复用 _parse_html_album_page。
        """
        return cls._parse_html_album_page(html, page_number)

    @classmethod
    def _parse_html_album_page(cls, html: str, page_number: int | None) -> JmSearchPage:
        """
        解析网页端搜索页与分类页共用的本子列表结构：
        - 优先从新版 search-pagination-total 与旧版统计节点读取总结果数；
        - 未匹配到总数时先校验页面骨架（拦截风控页），再将 total 回退为当前页条目数，
          保证合法空搜索页返回 total=0、page_count=0。
        """
        root = cls.HtmlElementParser.parse(html)

        # 1. 提取总结果数；未匹配到总数时校验页面骨架，避免误判风控页
        total = None
        for pagination in root.find_all(class_name='search-pagination-total'):
            count = cls.pattern_html_search_pagination_total.search(pagination.text())
            if count is not None:
                total = int(count[1].replace(',', ''))
                break
        if total is None:
            legacy_total_pattern, _ = cls.pattern_html_search_total
            total_match = legacy_total_pattern.search(html)
            if total_match is not None:
                total = int(total_match[1])
            else:
                PatternTool.require_match(html, cls.pattern_html_search_skeleton, '未匹配到漫画列表页面', rindex=None)

        # 2. 提取结果卡片
        content = []  # content这个名字来源于api版搜索返回值
        for card in root.find_all('div', 'list-col'):
            album_id, image = cls._html_album_cover(card)
            if album_id is None:
                continue

            title = next(card.find_all(class_name='video-title'), None)
            name = title.text().strip() if title is not None else ''
            name = name or (image.get('title') or '').strip()
            # 卡片中的 label-category / label-sub 主副分类信息未在搜索结果结构中使用，这里只提取标签
            tags = [
                link.text().strip()
                for group in card.find_all('div', 'tags')
                for link in group.find_all('a')
            ]
            # 改成name是为了兼容 parse_api_to_search_page
            content.append((album_id, {'name': name, 'tags': list(filter(None, tags))}))

        if total is None:
            total = len(content)

        return JmSearchPage(content, total, page_number)

    @classmethod
    def _html_album_cover(cls, card: HtmlElement) -> tuple[str | None, dict[str, str]]:
        """
        从单个本子卡片节点中提取封面链接对应的车号与 img 属性字典。
        在 thumb-overlay-albums 容器内查找，没有该容器时查找整个卡片。找不到车号则返回 (None, {})。
        """
        overlay = next(card.find_all(class_name='thumb-overlay-albums'), card)
        for link in overlay.find_all('a'):
            match = cls.pattern_html_album_card_href.match(urlparse(link.attrs.get('href', '')).path)
            if match is not None:
                image = next(link.find_all('img'), None)
                return match[1], image.attrs if image is not None else {}
        return None, {}

    @classmethod
    def parse_html_to_related_list(cls, html: str) -> list[dict[str, str]]:
        """
        解析网页端本子详情页中的相关本子区块（#related_comics），
        返回与移动端 API related_list 对齐的字典列表（id / name / author / image）。
        传入空串或不含 #related_comics 节点时直接返回空列表。
        """
        if not html:
            return []

        root = cls.HtmlElementParser.parse(html)
        related = next((node for node in root.find_all() if node.attrs.get('id') == 'related_comics'), None)
        if related is None:
            return []

        related_list = []
        for carousel in related.find_all('ul', 'owl-comic-block'):
            for card in carousel.children:
                if isinstance(card, str) or card.tag != 'div':
                    continue
                album_id, image = cls._html_album_cover(card)
                if album_id is None:
                    continue

                title = next(card.find_all('h3'), None)
                authors = []
                for group in card.find_all('div', 'title-truncate'):
                    if 'tags' in group.classes:
                        continue
                    for link in group.find_all('a'):
                        query = urlparse(link.attrs.get('href', '')).query
                        if parse_qs(query).get('main_tag') == ['2']:
                            authors.append(link.text().strip())

                related_list.append({
                    'id': album_id,
                    'name': title.text().strip() if title is not None else '',
                    'author': ' '.join(filter(None, authors)),
                    'image': image.get('data-src') or image.get('data-original') or image.get('src', ''),
                })
        return related_list

    @classmethod
    def parse_html_to_serialization_page(cls, html: str, ser_type: str,
                                         page_number: int | None = None) -> JmSerializationPage:
        """
        解析网页端连载更新页（/serialization/<date>）为 JmSerializationPage。
        先校验页面骨架，再按 data-ctype 过滤日漫（nohanman）/韩漫（hanman）/全部并返回单页结果。
        """
        PatternTool.require_match(html, cls.pattern_html_serialization_skeleton, '未匹配到连载更新页面', rindex=None)

        target_ctype = {
            JmMagicConstants.SERIALIZATION_TYPE_MANGA: 'nohanman',
            JmMagicConstants.SERIALIZATION_TYPE_HANMAN: 'hanman',
        }.get(ser_type, ser_type)
        content = []
        for card in cls.HtmlElementParser.parse(html).find_all('div', 'list-item'):
            ctype = card.attrs.get('data-ctype')
            if not ctype or (ser_type != JmMagicConstants.SERIALIZATION_TYPE_ALL and ctype != target_ctype):
                continue

            album_id, _ = cls._html_album_cover(card)
            if album_id is None:
                continue

            info = {'tags': [], 'ctype': ctype}
            for key, class_name in (('name', 'video-title'), ('ep', 'comic-ep'), ('category', 'label-category')):
                node = next(card.find_all(class_name=class_name), None)
                info[key] = node.text().strip() if node is not None else ''
            content.append((album_id, info))

        return JmSerializationPage(content, len(content), page_number)

    @classmethod
    def parse_html_to_hot_tags(cls, html: str) -> list[str]:
        """
        解析网页端漫画分类页（/albums）中的热门搜索标签。
        通过两段式正则先截取 tag-hot-main 区块，再提取指向 /search/photos 的 tag-block 链接文本；
        未匹配到任何有效标签时抛出 RegularNotMatchException。
        """
        p_wrap, p_item = cls.pattern_html_hot_tags_list
        tags = [
            html_unescape(text).strip()
            for block in p_wrap.findall(html)
            for text in p_item.findall(block)
        ]
        tags = list(filter(None, tags))
        if not tags:
            ExceptionTool.raises_regex('未匹配到漫画热门搜索标签', html=html, pattern=p_wrap)
        return tags

    @classmethod
    def parse_html_to_favorite_page(cls, html: str, page_number: Optional[int] = None) -> JmFavoritePage:
        total = int(PatternTool.require_match(
            html,
            cls.pattern_html_favorite_total,
            '未匹配到收藏夹的本子总数',
        ))

        # 收藏夹的本子结果
        content = cls.pattern_html_favorite_content.findall(html)
        content = [
            (aid, {'name': atitle})
            for aid, atitle in content
        ]

        # 匹配收藏夹列表
        p1, p2 = cls.pattern_html_favorite_folder_list
        folder_list_text = PatternTool.require_match(html, p1, '未匹配到收藏夹列表')
        folder_list_raw = p2.findall(folder_list_text)
        folder_list = [{'name': fname, 'FID': fid} for fid, fname in folder_list_raw]

        return JmFavoritePage(content, folder_list, total, page_number)

    @classmethod
    def parse_html_to_week_data(cls, html: str) -> dict[str, list[dict[str, str]]]:
        """
        解析网页端每周必看页（/week）的期数列表与分类分栏元数据，
        返回与移动端 parse_api_to_week_data 对齐的 {'categories': [...], 'type': [...]} 结构。
        """
        raw_categories = cls.pattern_html_week_category_list.findall(html)
        if not raw_categories:
            ExceptionTool.raises_regex(
                '未匹配到每周必看期数列表',
                html=html,
                pattern=cls.pattern_html_week_category_list,
            )

        categories = [
            {
                'id': str(wid),
                'title': html_unescape(title).strip(),
                'time': cls.pattern_html_whitespace.sub(' ', html_unescape(time_text)).strip(),
            }
            for wid, title, time_text in raw_categories
        ]

        p_wrap, p_item = cls.pattern_html_week_type_list
        week_types = []
        for type_block in p_wrap.findall(html):
            matched = [
                {
                    'id': str(tid).strip(),
                    'title': html_unescape(title).strip(),
                }
                for tid, title in p_item.findall(type_block)
                if str(tid).strip() and html_unescape(title).strip()
            ]
            if matched:
                week_types = matched
                break

        if not week_types:
            ExceptionTool.raises_regex(
                '未匹配到每周必看类型列表',
                html=html,
                pattern=p_item,
            )

        return {
            'categories': categories,
            'type': week_types,
        }

    @classmethod
    def parse_html_to_week_page(cls, html: str, page_number: int | None = None) -> JmWeekPage:
        """
        解析网页端每周必看页的当期本子列表为 JmWeekPage。
        先校验期数列表骨架避免将风控拦截页误判为空页，再提取卡片中的车号、标题、作者与标签。
        """
        if cls.pattern_html_week_category_list.search(html) is None:
            ExceptionTool.raises_regex(
                '未匹配到每周必看页面内容',
                html=html,
                pattern=cls.pattern_html_week_category_list,
            )

        content = []
        for album_id, title, author_text, tag_text in cls.pattern_html_week_album_info_list.findall(html):
            authors = [html_unescape(a).strip() for a in cls.pattern_html_search_tags.findall(author_text)]
            tags = [html_unescape(t).strip() for t in cls.pattern_html_search_tags.findall(tag_text)]
            content.append((
                album_id,
                dict(
                    name=html_unescape(title).strip(),
                    author=', '.join(a for a in authors if a),
                    tags=tags,
                ),
            ))

        return JmWeekPage(content, len(content), page_number)

    @classmethod
    def parse_api_to_search_page(cls, data: AdvancedDict, page_number: Optional[int] = None) -> JmSearchPage:
        """
        model_data: {
          "search_query": "MANA",
          "total": "177",
          "content": [
            {
              "id": "441923",
              "author": "MANA",
              "description": "",
              "name": "[MANA] 神里绫华5",
              "image": "",
              "category": {
                "id": "1",
                "title": "同人"
              },
              "category_sub": {
                "id": "1",
                "title": "同人"
              }
            }
          ]
        }
        """
        total: int = int(data.total or 0)  # 2024.1.5 data.total可能为None
        content = cls.adapt_content(data.content)
        return JmSearchPage(content, total, page_number)

    @classmethod
    def parse_api_to_serialization_page(cls, data: dict[str, Any] | list[Any],
                                        page_number: int | None = None) -> JmSerializationPage:
        """
        解析移动端 /serialization 接口响应为 JmSerializationPage。
        兼容服务端无数据时返回空列表或 {'error': '沒有資料'} 的形态，均归一化为空页。
        """
        if data == [] or data.get('error') == cls.API_SERIALIZATION_NO_DATA:
            return JmSerializationPage([], 0, page_number)

        content = cls.adapt_content(data['list'])
        return JmSerializationPage(content, int(data['total']) if content else 0, page_number)

    @classmethod
    def parse_api_to_album_list_page(cls, items: list[dict[str, Any]], page_number: int) -> JmSearchPage:
        """
        将移动端直接返回本子数组的接口（如 /latest、/random_recommend）包装为 JmSearchPage，
        以当前页条目数作为 total。
        """
        content = cls.adapt_content(items)
        return JmSearchPage(content, len(content), page_number)

    @classmethod
    def parse_api_to_favorite_page(cls, data: AdvancedDict, page_number: Optional[int] = None) -> JmFavoritePage:
        """
        {
          "list": [
            {
              "id": "363859",
              "author": "紺菓",
              "description": "",
              "name": "[無邪氣漢化組] (C99) [紺色果實 (紺菓)] サレンの樂しい夢 (プリンセスコネクト!Re:Dive) [中國翻譯]",
              "latest_ep": null,
              "latest_ep_aid": null,
              "image": "",
              "category": {
                "id": "1",
                "title": "同人"
              },
              "category_sub": {
                "id": "1",
                "title": "同人"
              }
            }
          ],
          "folder_list": [
            {
              "0": "123",
              "FID": "123",
              "1": "456",
              "UID": "456",
              "2": "收藏夹名",
              "name": "收藏夹名"
            }
          ],
          "total": "87",
          "count": 20
        }
        """
        total: int = int(data.total)
        # count: int = int(data.count)
        content = cls.adapt_content(data.list)
        folder_list = data.get('folder_list', [])

        return JmFavoritePage(content, folder_list, total, page_number)

    @classmethod
    def parse_api_to_week_data(cls, data: AdvancedDict) -> dict[str, list[dict[str, str]]]:
        """
        解析移动端 /week 接口响应为 {'categories': [...], 'type': [...]}，
        并与官方 APK 前端及网页端对齐，过滤空标题占位分栏（如 hanman）。
        """
        raw_categories = data.get('categories', []) or []
        categories = [
            {
                'id': str(item.get('id', '')),
                'title': str(item.get('title', '') or ''),
                'time': str(item.get('time', '') or ''),
            }
            for item in raw_categories
        ]

        raw_types = data.get('type', []) or []
        # 与官方 APK 前端及网页端对齐，过滤空标题占位项（如 hanman）
        week_types = [
            {
                'id': str(item.get('id', '')),
                'title': str(item.get('title', '') or ''),
            }
            for item in raw_types
            if str(item.get('id', '')) != 'hanman' and str(item.get('title', '') or '').strip()
        ]

        return {
            'categories': categories,
            'type': week_types,
        }

    @classmethod
    def parse_api_to_week_page(cls, data: AdvancedDict, page_number: int | None = None) -> JmWeekPage:
        """
        解析移动端 /week/filter 接口响应为 JmWeekPage。
        """
        total: int = int(data.get('total') or 0)
        items = data.list if 'list' in data and data.list else []
        content = cls.adapt_content(items)
        return JmWeekPage(content, total, page_number)

    @classmethod
    def parse_api_to_album_comment_page(cls,
                                        data: AdvancedDict,
                                        page_number=None,
                                        ) -> JmAlbumCommentPage:
        def parse_comment(item):
            item_data = getattr(item, 'src_dict', item) or {}
            parser = HtmlTextParser()
            parser.feed(item_data.get('content') or '')
            parser.close()
            comment = JmAlbumComment(item)
            comment.content = ''.join(parser.parts).strip()
            comment.replies = [
                parse_comment(reply.raw_data)
                for reply in comment.replies
            ]
            return comment

        content = [
            parse_comment(item)
            for item in data.get('list', []) or []
        ]

        total = data.get('total')
        if total is not None:
            try:
                total = int(total)
            except (TypeError, ValueError):
                total = None

        return JmAlbumCommentPage(
            content=content,
            total=total,
            page_number=page_number,
            raw_data=data,
        )

    @classmethod
    def parse_html_to_album_comment_page(cls,
                                         data: AdvancedDict,
                                         page_number=None,
                                         ) -> JmAlbumCommentPage:
        raw_html = data.get('code')
        if raw_html is None:
            message = data.get('message', []) or []
            raw_html = ''.join(message) if isinstance(message, list) else message

        parser = CommentParser()
        parser.feed(raw_html)
        parser.close()
        content = [JmAlbumComment(item) for item in parser.comments]

        return JmAlbumCommentPage(
            content=content,
            total=None,
            page_number=page_number,
            raw_html=raw_html,
            raw_data=data,
        )

    @classmethod
    def _html_pagination_state(cls, root: HtmlElement, page_number: int | None) -> tuple[bool, bool]:
        """
        检查网页端分页栏（ul.pagination）是否存在以及是否包含下一页链接。
        返回 (has_pagination, has_next_page)，供无总数列表判断翻页终止与越界页。
        """
        has_pagination = False
        has_next_page = False
        next_page = str((page_number or 1) + 1)
        for ul in root.find_all('ul', 'pagination'):
            has_pagination = True
            for link in ul.find_all('a'):
                page_values = parse_qs(urlparse(link.attrs.get('href', '')).query).get('page', [])
                if next_page in page_values:
                    has_next_page = True
        return has_pagination, has_next_page

    @classmethod
    def _parse_html_watch_form(cls,
                               html: str,
                               page_number: int | None,
                               error_msg: str,
                               id_pattern: Pattern | None = None,
                               ) -> tuple[HtmlElement | None, list[tuple[str, dict[str, Any]]], bool]:
        """
        解析网页端观看历史与追更列表共用的 #watch_form 区块：
        - 若页面缺少 #watch_form，视为骨架不匹配并抛出 RegularNotMatchException；
        - 若请求 page_number > 1 但页面不含分页栏（服务端把越界页静默渲染为第 1 页），
          返回 (None, [], False) 通知上层直接构造空页，避免重复返回第 1 页内容；
        - 正常时返回 (watch_form_node, content, has_next_page)。
        """
        root = cls.HtmlElementParser.parse(html)
        watch_form = next((node for node in root.find_all('form') if node.attrs.get('id') == 'watch_form'), None)
        if watch_form is None:
            ExceptionTool.raises_regex(error_msg, html=html, pattern=cls.pattern_html_watch_form_skeleton)

        has_pagination, has_next_page = cls._html_pagination_state(root, page_number)
        if page_number is not None and page_number > 1 and not has_pagination:
            return None, [], False

        content = []
        for card in watch_form.find_all('div', 'list-col'):
            cover_id, image_attrs = cls._html_album_cover(card)
            id_match = id_pattern.match(card.attrs.get('id', '')) if id_pattern is not None else None
            album_id = id_match[1] if id_match is not None else cover_id
            if album_id is None:
                continue

            title_node = (
                next(card.find_all(class_name='image-item-text'), None)
                or next(card.find_all(class_name='video-title'), None)
            )
            name = title_node.text().strip() if title_node is not None else ''
            name = name or (image_attrs.get('title') or '').strip()
            image = image_attrs.get('data-original') or image_attrs.get('data-src') or image_attrs.get('src', '')
            content.append((album_id, {'name': name, 'tags': [], 'image': image}))

        return watch_form, content, has_next_page

    @classmethod
    def parse_html_to_watch_list(cls, html: str, page_number: int | None = None) -> JmWatchListPage:
        """
        解析网页端观看历史页（/user/<username>/favorite/watchlist）为 JmWatchListPage。
        网页端不返回历史总数，传入 len(content) 并配合 has_next_page 计算 page_count。
        """
        watch_form, content, has_next_page = cls._parse_html_watch_form(
            html, page_number, '未匹配到观看历史页面', cls.pattern_html_watch_list_album_id
        )
        if watch_form is None:
            return JmWatchListPage([], 0, page_number, has_next_page=False)
        return JmWatchListPage(content, len(content), page_number, has_next_page=has_next_page)

    @classmethod
    def parse_html_to_album_tracking(cls, html: str, page_number: int | None = None) -> JmTrackingPage:
        """
        解析网页端追更列表页（/user/<username>/tracking）为 JmTrackingPage。
        优先读取表单中的總數/总数文案，缺失时回退为 len(content) 并配合 has_next_page 计算页数。
        """
        watch_form, content, has_next_page = cls._parse_html_watch_form(
            html, page_number, '未匹配到追更列表页面'
        )
        if watch_form is None:
            return JmTrackingPage([], 0, page_number, has_next_page=False)
        total_match = cls.pattern_html_tracking_total.search(watch_form.text())
        if total_match is not None:
            return JmTrackingPage(content, int(total_match[1]), page_number)
        return JmTrackingPage(content, len(content), page_number, has_next_page=has_next_page)

    @classmethod
    def parse_html_to_user_profile(cls, html: str) -> dict[str, Any]:
        """
        解析网页端个人主页（/user/<username>）的用户资料，
        返回 {'username', 'avatar', 'title', 'exp', 'rows'} 并过滤敏感密码字段。
        """
        PatternTool.require_match(html, cls.pattern_html_user_profile_skeleton, '未匹配到用户资料页面', rindex=None)
        root = cls.HtmlElementParser.parse(html)

        def normalize_text(node: JmPageTool.HtmlElement | None) -> str:
            if node is None:
                return ''
            return cls.pattern_html_whitespace.sub(' ', node.text()).strip()

        username = ''
        header_user = next(root.find_all(class_name='header-username'), None)
        if header_user is not None:
            for link in header_user.find_all('a'):
                match = cls.pattern_html_user_profile_href.match(urlparse(link.attrs.get('href', '')).path)
                if match is not None:
                    username = unquote(match[1]).strip()
                    break
        if not username:
            right_user = next(root.find_all(class_name='header-right-username'), None)
            username = normalize_text(right_user).lstrip('@')

        avatar_node = next(root.find_all('img', 'header-personal-avatar'), None)
        avatar = ''
        if avatar_node is not None:
            avatar = (
                avatar_node.attrs.get('src')
                or avatar_node.attrs.get('data-src')
                or avatar_node.attrs.get('data-original')
                or ''
            ).strip()

        title = normalize_text(next(root.find_all(class_name='user-current-title'), None))
        exp = normalize_text(next(root.find_all(class_name='header-profile-exp'), None))

        rows: dict[str, str] = {}
        for row_group in root.find_all(class_name='header-profile-rows'):
            for row in row_group.find_all(class_name='header-profile-row'):
                key = normalize_text(next(row.find_all(class_name='header-profile-row-name'), None))
                if not key or key in cls.USER_PROFILE_EXCLUDED_KEYS:
                    continue
                val = normalize_text(next(row.find_all(class_name='header-profile-row-value'), None))
                rows[key] = val

        return {
            'username': username,
            'avatar': avatar,
            'title': title,
            'exp': exp,
            'rows': rows,
        }

    @classmethod
    def parse_api_to_watch_list(cls,
                                data: dict[str, Any] | list[Any],
                                page_number: int | None = None,
                                ) -> JmWatchListPage:
        """
        解析移动端 /watch_list 接口响应为 JmWatchListPage。
        兼容列表直出与 {'list', 'total'} 字典两种响应形态。
        """
        if isinstance(data, list):
            items = data
            total = len(items)
        else:
            items = data.get('list') or []
            raw_total = data.get('total')
            total = int(raw_total) if raw_total is not None and str(raw_total) != '' else len(items)
        content = cls.adapt_content(items)
        return JmWatchListPage(content, total, page_number)

    @classmethod
    def parse_api_to_album_tracking(cls,
                                    data: dict[str, Any] | list[Any],
                                    page_number: int | None = None,
                                    ) -> JmTrackingPage:
        """
        解析移动端 /album_tracking 接口响应为 JmTrackingPage。
        兼容 item / list / content 条目键与 totalCnt / total 总数键。
        """
        if isinstance(data, list):
            items = data
            total = len(items)
        else:
            items = data.get('item') or data.get('list') or data.get('content') or []
            raw_total = data.get('totalCnt') if data.get('totalCnt') is not None else data.get('total')
            total = int(raw_total) if raw_total is not None and str(raw_total) != '' else len(items)
        content = cls.adapt_content(items)
        return JmTrackingPage(content, total, page_number)

    @classmethod
    def parse_api_to_user_profile(cls, data: dict[str, Any]) -> dict[str, Any]:
        """
        解析移动端 /useredit/<uid> 接口返回的用户资料字典，剔除密码相关敏感字段。
        """
        raw = data.src_dict if isinstance(data, AdvancedDict) else data
        ExceptionTool.require_true(isinstance(raw, dict), f'用户资料响应格式异常: {type(raw)}')
        return {
            key: value
            for key, value in raw.items()
            if key not in cls.USER_PROFILE_EXCLUDED_KEYS
        }

    @classmethod
    def parse_api_to_favorite_tags(cls, data: dict[str, Any] | list[Any]) -> list[str]:
        """
        解析移动端 /tags_favorite 接口返回的收藏标签列表，提取并去除空白标签项。
        """
        raw_list = data if isinstance(data, list) else (data.get('list') or [])
        tags = []
        for item in raw_list:
            if isinstance(item, dict):
                tag = str(item.get('tag') or item.get('name') or '').strip()
            else:
                tag = str(item).strip()
            if tag:
                tags.append(tag)
        return tags

    @classmethod
    def adapt_content(cls, content):
        albums = []
        for item in content:
            if isinstance(item, AdvancedDict):
                item = item.src_dict
            item.setdefault('tags', [])
            albums.append((str(item['id']), item))
        return albums


class JmApiAdaptTool:
    """
    本类负责把移动端的api返回值，适配为标准的实体类

    # album
    {
      "id": 123,
      "name": "[狗野叉漢化]",
      "author": [
        "AREA188"
      ],
      "images": [
        "00004.webp"
      ],
      "description": null,
      "total_views": "41314",
      "likes": "918",
      "series": [],
      "series_id": "0",
      "comment_total": "5",
      "tags": [
        "全彩",
        "中文"
      ],
      "works": [],
      "actors": [],
      "related_list": [
        {
          "id": "333718",
          "author": "been",
          "description": "",
          "name": "[been]The illusion of lies（1）[中國語][無修正][全彩]",
          "image": ""
        }
      ],
      "liked": false,
      "is_favorite": false
    }

    # photo
    {
      "id": 413446,
      "series": [
        {
          "id": "487043",
          "name": "第48話",
          "sort": "48"
        }
      ],
      "tags": "慾望 調教 NTL 地鐵 戲劇",
      "name": "癡漢成癮-第2話",
      "images": [
        "00047.webp"
      ],
      "series_id": "400222",
      "is_favorite": false,
      "liked": false
    }
    """
    field_adapter = {
        JmAlbumDetail: [
            'likes',
            'tags',
            'works',
            'actors',
            'related_list',
            'name',
            'description',
            'is_favorite',
            'liked',
            'series_id',
            ('id', 'album_id'),
            ('author', 'authors'),
            ('total_views', 'views'),
            ('comment_total', 'comment_count'),
        ],
        JmPhotoDetail: [
            'name',
            'series_id',
            'tags',
            ('id', 'photo_id'),
            ('images', 'page_arr'),

        ]
    }

    @classmethod
    def parse_entity(cls, data: dict, clazz: type):
        adapter = cls.get_adapter(clazz)

        fields = {}
        for k in adapter:
            if isinstance(k, str):
                v = data[k]
                fields[k] = v
            elif isinstance(k, tuple):
                k, rename_k = k
                v = data[k]
                fields[rename_k] = v

        if issubclass(clazz, JmAlbumDetail):
            cls.post_adapt_album(data, clazz, fields)
        else:
            cls.post_adapt_photo(data, clazz, fields)

        return clazz(**fields)

    @classmethod
    def get_adapter(cls, clazz: type):
        for k, v in cls.field_adapter.items():
            if issubclass(clazz, k):
                return v

        ExceptionTool.raises(f'不支持的类型: {clazz}')

    @classmethod
    def post_adapt_album(cls, data: dict, _clazz: type, fields: dict):
        series = data['series']
        episode_list = []
        for chapter in series:
            chapter = AdvancedDict(chapter)
            # photo_id, photo_index, photo_title, photo_pub_date
            episode_list.append(
                (chapter.id, chapter.sort, chapter.name)
            )
        fields['episode_list'] = episode_list
        fields['page_count'] = int(data['total_photos'])
        fields['pub_date'] = datetime.fromtimestamp(int(data['addtime'])).strftime('%Y-%m-%d')

        for it in 'scramble_id', 'update_date':
            fields[it] = '0'

    @classmethod
    def post_adapt_photo(cls, data: dict, _clazz: type, fields: dict):
        # 1. 获取sort字段，如果data['series']中没有，使用默认值1
        sort = 1
        series: list = data['series']  # series中的sort从1开始
        for chapter in series:
            chapter = AdvancedDict(chapter)
            if int(chapter.id) == int(data['id']):
                sort = chapter.sort
                break

        fields['sort'] = sort
        import random
        fields['data_original_domain'] = random.choice(JmModuleConfig.DOMAIN_IMAGE_LIST)


class JmImageTool:

    @classmethod
    def _atomic_save(cls, filepath: str, content: Optional[bytes] = None, image: Optional[Image.Image] = None):
        dirpath = os.path.dirname(filepath) or '.'
        ext = get_file_suffix(filepath)
        tmp_path = None
        try:
            with tempfile.NamedTemporaryFile(
                dir=dirpath,
                prefix='.jm_tmp_',
                suffix=ext,
                delete=False,
            ) as tmp_file:
                tmp_path = tmp_file.name
                if content is not None:
                    tmp_file.write(content)
            if image is not None:
                # Windows 下必须先关闭临时文件句柄再交由 PIL 按路径写入
                image.save(tmp_path)
            os.replace(tmp_path, filepath)
        except BaseException:
            if tmp_path is not None:
                try:
                    os.remove(tmp_path)
                except OSError:
                    pass
            raise

    @classmethod
    def save_image_bytes(cls, content: bytes, filepath: str, need_convert=True):
        """
        将图片原始字节保存到文件。
        当 need_convert=False 时直接落盘，跳过 PIL 解析；
        当 need_convert=True 时经 PIL 解析并按目标后缀转换后保存，显式关闭临时 Image。
        """
        if need_convert is False:
            mkdir_if_not_exists(os.path.dirname(filepath))
            if JmModuleConfig.FLAG_ATOMIC_SAVE_IMAGE:
                cls._atomic_save(filepath, content=content)
            else:
                with open(filepath, 'wb') as f:
                    f.write(content)
        else:
            img = cls.open_image(content)
            try:
                cls.save_image(img, filepath)
            finally:
                img.close()

    @classmethod
    def save_resp_img(cls, resp: Any, filepath: str, need_convert=True):
        """
        接收HTTP响应对象，将其保存到图片文件.
        如果需要改变图片的文件格式，比如 .jpg → .png，则需要指定参数 need_convert=True.
        如果不需要改变图片的文件格式，使用 need_convert=False，可以跳过PIL解析图片，效率更高.

        :param resp: JmImageResp
        :param filepath: 图片文件路径
        :param need_convert: 是否转换图片
        """
        return cls.save_image_bytes(resp.content, filepath, need_convert)

    @classmethod
    def save_image(cls, image: Image.Image, filepath: str):
        """
        保存图片

        :param image: PIL.Image对象
        :param filepath: 保存文件路径
        """
        mkdir_if_not_exists(os.path.dirname(filepath))
        if JmModuleConfig.FLAG_ATOMIC_SAVE_IMAGE:
            cls._atomic_save(filepath, image=image)
        else:
            image.save(filepath)

    @classmethod
    def save_directly(cls, resp, filepath):
        return cls.save_image_bytes(resp.content, filepath, need_convert=False)

    @classmethod
    def decode_image(cls,
                     num: int,
                     img_src: Image.Image,
                     ) -> Image.Image:
        """
        在内存中解密图片并返回 PIL.Image 对象（不落盘）。
        :param num: 分割数，可以用 cls.get_num / cls.get_num_by_url 计算；为 0 时直接返回原图
        :param img_src: 原始图片
        """
        if num == 0:
            return img_src

        import math
        w, h = img_src.size

        # 创建新的解密图片
        img_decode = Image.new("RGB", (w, h))
        over = h % num
        for i in range(num):
            move = math.floor(h / num)
            y_src = h - (move * (i + 1)) - over
            y_dst = move * i

            if i == 0:
                move += over
            else:
                y_dst += over

            img_decode.paste(
                img_src.crop((
                    0, y_src,
                    w, y_src + move
                )),
                (
                    0, y_dst,
                    w, y_dst + move
                )
            )

        return img_decode

    @classmethod
    def decode_and_save(cls,
                        num: int,
                        img_src: Image.Image,
                        decoded_save_path: str
                        ) -> None:
        """
        解密图片并保存
        :param num: 分割数，可以用 cls.get_num / cls.get_num_by_url 计算
        :param img_src: 原始图片
        :param decoded_save_path: 解密图片的保存路径
        """
        img_decode = cls.decode_image(num, img_src)
        try:
            cls.save_image(img_decode, decoded_save_path)
        finally:
            if img_decode is not img_src:
                img_decode.close()

    @classmethod
    def open_image(cls, fp: Union[str, bytes]):
        from io import BytesIO
        fp = fp if isinstance(fp, str) else BytesIO(fp)
        return Image.open(fp)

    @classmethod
    def get_num(cls, scramble_id, aid, filename: str) -> int:
        """
        获得图片分割数
        """

        scramble_id = int(scramble_id)
        aid = int(aid)

        if aid < scramble_id:
            return 0
        elif aid < JmMagicConstants.SCRAMBLE_268850:
            return 10
        else:
            import hashlib
            x = 10 if aid < JmMagicConstants.SCRAMBLE_421926 else 8
            s = f"{aid}{filename}"  # 拼接
            s = s.encode()
            s = hashlib.md5(s).hexdigest()
            num = ord(s[-1])
            num %= x
            num = num * 2 + 2
            return num

    @classmethod
    def get_num_by_url(cls, scramble_id, url) -> int:
        """
        获得图片分割数；自动兼容带查询参数的 URL，动图（.gif）直接返回 0。
        """
        if get_file_suffix(url).lower() == '.gif':
            return 0
        return cls.get_num(
            scramble_id,
            aid=JmcomicText.parse_to_jm_id(url),
            filename=get_file_name(url, True),
        )

    @classmethod
    def get_num_by_detail(cls, detail: JmImageDetail) -> int:
        """
        获得图片分割数
        """
        return cls.get_num(detail.scramble_id, detail.aid, detail.img_file_name)


class JmCryptoTool:
    """
    禁漫加解密相关逻辑
    """

    @classmethod
    def token_and_tokenparam(cls,
                             ts,
                             ver=None,
                             secret=None,
                             ):
        """
        计算禁漫接口的请求headers的token和tokenparam

        :param ts: 时间戳
        :param ver: app版本
        :param secret: 密钥
        :return (token, tokenparam)
        """

        if ver is None:
            ver = JmMagicConstants.APP_VERSION

        if secret is None:
            secret = JmMagicConstants.APP_TOKEN_SECRET

        # tokenparam: 1700566805,1.6.3
        tokenparam = '{},{}'.format(ts, ver)

        # token: 81498a20feea7fbb7149c637e49702e3
        token = cls.md5hex(f'{ts}{secret}')

        return token, tokenparam

    @classmethod
    def decode_resp_data(cls,
                         data: str,
                         ts,
                         secret=None,
                         ) -> str:
        """
        解密接口返回值

        :param data: resp.json()['data']
        :param ts: 时间戳
        :param secret: 密钥
        :return: json格式的字符串
        """
        if secret is None:
            secret = JmMagicConstants.APP_DATA_SECRET

        # 1. base64解码
        import base64
        data_b64 = base64.b64decode(data)

        # 2. AES-ECB解密
        key = cls.md5hex(f'{ts}{secret}').encode('utf-8')
        from Crypto.Cipher import AES
        data_aes = AES.new(key, AES.MODE_ECB).decrypt(data_b64)

        # 3. 移除末尾的padding
        data = data_aes[:-data_aes[-1]]

        # 4. 解码为字符串 (json)
        res = data.decode('utf-8')

        return res

    @classmethod
    def md5hex(cls, key: str):
        ExceptionTool.require_true(isinstance(key, str), 'key参数需为字符串')

        from hashlib import md5
        return md5(key.encode("utf-8")).hexdigest()
