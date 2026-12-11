import os
import tempfile
from datetime import datetime
from html.parser import HTMLParser
from re import compile
from typing import Match
from urllib.parse import unquote, urlparse

from PIL import Image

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

    # 提取接口返回值信息
    pattern_ajax_favorite_msg = compile(r'</button>(.*?)</div>')
    # 网页端收藏夹管理页面 toastr 提示脚本
    pattern_html_favorite_toastr = compile(r"""<script>\s*toastr\['(success|error)'\]\("([^"]+)"\)\s*</script>""")
    # 网页端 AJAX 写接口固定未登录提示关键字
    HTML_AJAX_ADD_FAVORITE_AUTH_MSG = '您需要登錄到喜愛的圖片'
    HTML_AJAX_DEL_FAVORITE_AUTH_MSG = '刪除漫畫，請登入'
    HTML_AJAX_COMMENT_AUTH_MSG = '請登錄評論此影片'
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
                # 目录名过长
                limit = JmModuleConfig.VAR_FILE_NAME_LENGTH_LIMIT
                jm_log('error', f'目录名过长，无法创建目录，强制缩短到{limit}个字符并重试')
                save_dir = save_dir[0:limit]
                return cls.try_mkdir(save_dir)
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
    # 用来缩减html的长度
    pattern_html_search_shorten_for = compile(r'<div class="well well-sm">([\s\S]*)<div class="row">')

    # 用来提取搜索页面的album的信息
    pattern_html_search_album_info_list = compile(
        r'<a href="/album/(\d+)/[\s\S]*?title="(.*?)"([\s\S]*?)<div class="title-truncate tags .*>([\s\S]*?)</div>'
    )

    # 用来提取分类页面的album的信息
    pattern_html_category_album_info_list = compile(
        r'<a href="/album/(\d+)/[^>]*>[^>]*?'
        r'title="(.*?)"[^>]*>[ \n]*</a>[ \n]*'
        r'<div class="label-loveicon">([\s\S]*?)'
        r'<div class="clearfix">'
    )

    # 用来查找tag列表
    pattern_html_search_tags = compile(r'<a[^>]*?>(.*?)</a>')

    # 查找错误，例如 [错误，關鍵字過短，請至少輸入兩個字以上。]
    pattern_html_search_error = compile(
        r'<fieldset>\n<legend>(.*?)</legend>\n<div class=.*?>\n(.*?)\n</div>\n</fieldset>')

    pattern_html_search_total = compile(r'class="text-white">(\d+)\+?</span>\s*(?:A漫|搜索結果|搜尋結果)'), 0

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

    @classmethod
    def parse_html_to_search_page(cls, html: str, page_number: Optional[int] = None) -> JmSearchPage:
        # 1. 检查是否失败
        PatternTool.require_not_match(
            html,
            cls.pattern_html_search_error,
            msg_func=lambda match: '{}: {}'.format(match[1], match[2])
        )

        # 2. 缩小文本范围
        html = PatternTool.require_match(
            html,
            cls.pattern_html_search_shorten_for,
            msg='未匹配到搜索结果',
        )

        # 3. 提取结果
        content = []  # content这个名字来源于api版搜索返回值
        total = int(PatternTool.match_or_default(html, *cls.pattern_html_search_total))  # 总结果数

        album_info_list = cls.pattern_html_search_album_info_list.findall(html)

        for (album_id, title, _label_category_text, tag_text) in album_info_list:
            # 从label_category_text中可以解析出label-category和label-sub
            # 这里不作解析，因为没什么用...
            tags = cls.pattern_html_search_tags.findall(tag_text)
            content.append((
                album_id, dict(name=title, tags=tags)  # 改成name是为了兼容 parse_api_resp_to_page
            ))

        return JmSearchPage(content, total, page_number)

    @classmethod
    def parse_html_to_category_page(cls, html: str, page_number: Optional[int] = None) -> JmSearchPage:
        content = []
        total = int(PatternTool.match_or_default(html, *cls.pattern_html_search_total))

        album_info_list = cls.pattern_html_category_album_info_list.findall(html)

        for (album_id, title, tag_text) in album_info_list:
            tags = cls.pattern_html_search_tags.findall(tag_text)
            content.append((
                album_id, dict(name=title, tags=tags)  # 改成name是为了兼容 parse_api_resp_to_page
            ))

        return JmSearchPage(content, total, page_number)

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
    def adapt_content(cls, content):
        def adapt_item(item: AdvancedDict):
            item: dict = item.src_dict
            item.setdefault('tags', [])
            return item

        content = [
            (item.id, adapt_item(item)) for item in content
        ]
        return content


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
