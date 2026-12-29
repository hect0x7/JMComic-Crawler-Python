from functools import lru_cache
from typing import Any, Generator, List, Optional, Sequence, Tuple, TypeVar, Union
from typing import Dict as Dict  # 下游模块仍通过 import * 引用 Dict 注解

from .common import *
from .jm_config import *


class Downloadable:

    def __init__(self):
        self.save_path: str = ''  # 下载保存路径
        self.exists: bool = False  # 下载前，目标是否已存在
        self.skip = False  # 是否跳过本次下载，可供外界控制
        self.cache = True  # 下载前目标已存在时，是否使用缓存，如果 exists and cache 都是 True，会跳过下载
        self.duration: Optional[float] = None  # 下载耗时，单位：秒


class JmBaseEntity:

    def to_file(self, filepath):
        PackerUtil.pack(self, filepath)

    @classmethod
    def is_image(cls):
        return False

    @classmethod
    def is_photo(cls):
        return False

    @classmethod
    def is_album(cls):
        return False

    @classmethod
    def is_page(cls):
        return False


class IndexedEntity(Sequence):
    def getindex(self, index: int):
        raise NotImplementedError

    def __len__(self):
        raise NotImplementedError

    def __getitem__(self, item) -> Any:
        if isinstance(item, slice):
            start, stop, step = item.indices(len(self))
            return [self.getindex(index) for index in range(start, stop, step)]

        elif isinstance(item, int):
            if item < 0:
                item += len(self)
            if item < 0 or item >= len(self):
                raise IndexError(f"index {item} out of range")
            return self.getindex(item)

        else:
            raise TypeError(f"Invalid item type for {self.__class__}")

    def __iter__(self):
        for index in range(len(self)):
            yield self.getindex(index)


class DetailEntity(JmBaseEntity, IndexedEntity):
    # title 为对外统一规范名，name 为底层实例字段与历史兼容别名，两者在读写和 ADVICE 查表时双向互通
    _FIELD_ALIAS = {
        'title': 'name',
        'name': 'title',
    }

    @property
    def id(self) -> str:
        raise NotImplementedError

    @property
    def title(self) -> str:
        return getattr(self, 'name')

    @title.setter
    def title(self, value: str):
        self.name = value

    @property
    def author(self):
        raise NotImplementedError

    @property
    def oname(self) -> str:
        """
        oname = original name

        示例:

        title："喂我吃吧 老師! [欶瀾漢化組] [BLVEFO9] たべさせて、せんせい! (ブルーアーカイブ) [中國翻譯] [無修正]"

        oname："喂我吃吧 老師!"

        :return: 返回本子的原始名称
        """
        from .jm_toolkit import JmcomicText
        oname = JmcomicText.parse_orig_album_name(self.title)
        if oname is not None:
            return oname

        jm_log('entity', f'无法提取出原album名字: {self.title}')
        return self.title

    @property
    def authoroname(self):
        """
        authoroname = author + oname

        个人认为识别度比较高的本子名称，一眼看去就能获取到本子的关键信息

        具体格式: '【author】oname'

        示例:

        Pname：喂我吃吧 老師! [欶瀾漢化組] [BLVEFO9] たべさせて、せんせい! (ブルーアーカイブ) [中國翻譯] [無修正]

        Pauthoroname：【BLVEFO9】喂我吃吧 老師!

        :return: 返回作者名+本子原始名称，格式为: '【author】oname'
        """
        return f'【{self.author}】{self.oname}'

    @property
    def idoname(self):
        """
        类似 authoroname
        
        :return: '[id] oname'
        """
        return f'[{self.id}] {self.oname}'

    def __str__(self):
        return f'''{self.__class__.__name__}({self.alias_en()}-{self.id}: "{self.title}")'''

    __repr__ = __str__

    @classmethod
    def alias_en(cls):
        # "JmAlbumDetail" -> "album" (本子)
        # "JmPhotoDetail" -> "photo" (章节)
        cls_name = cls.__name__
        return cls_name[cls_name.index("m") + 1: cls_name.rfind("Detail")].lower()

    @classmethod
    def alias_cn(cls) -> str:
        # "JmAlbumDetail" -> "album" (本子)
        # "JmPhotoDetail" -> "photo" (章节)
        return "本子" if issubclass(cls, JmAlbumDetail) else "章节"

    @classmethod
    def get_dirname(cls, detail: 'DetailEntity', ref: str) -> str:
        """
        该方法被 DirDule 调用，用于生成特定层次的文件夹

        通常调用方式如下:
        Atitle -> ref = 'title' -> DetailEntity.get_dirname(album, 'title')
        该方法需要返回 ref 对应的文件夹名，默认实现直接返回 getattr(detail, 'title')

        用户可重写此方法，来实现自定义文件夹名

        v2.4.5: 此方法支持优先从 JmModuleConfig.XFIELD_ADVICE 中获取自定义函数并调用返回结果

        :param detail: 本子/章节 实例
        :param ref: 字段名
        :returns: 文件夹名
        """

        advice_dict = (JmModuleConfig.AFIELD_ADVICE
                       if isinstance(detail, JmAlbumDetail)
                       else JmModuleConfig.PFIELD_ADVICE)
        field_alias = type(detail)._FIELD_ALIAS
        advice_func = advice_dict.get(ref, None)
        if advice_func is None and ref in field_alias:
            advice_func = advice_dict.get(field_alias[ref], None)

        if advice_func is not None:
            return advice_func(detail)

        return getattr(detail, ref)

    def get_properties_dict(self):
        import inspect

        # 自定义本子/章节子类也使用 A/P 前缀，其他实体保留原来的命名约定。
        if self.is_album():
            prefix = 'A'
        elif self.is_photo():
            prefix = 'P'
        else:
            prefix = self.__class__.__name__[2]
        result = {}

        # field
        for k, v in self.__dict__.items():
            result[prefix + k] = v

        # property
        for cls in inspect.getmro(type(self)):
            for name, attr in cls.__dict__.items():
                k = prefix + name
                if k not in result and isinstance(attr, property):
                    v = attr.__get__(self, cls)
                    result[k] = v

        # advice
        advice_dict = JmModuleConfig.AFIELD_ADVICE if self.is_album() else JmModuleConfig.PFIELD_ADVICE
        for name, func in advice_dict.items():
            value = func(self)
            result[prefix + name] = value
            # title 与 name 为等价别名：仅配置其一时同步写入另一别名，保证双边互通
            alias = self._FIELD_ALIAS.get(name)
            if alias is not None and alias not in advice_dict:
                result[prefix + alias] = value

        return result


class JmImageDetail(JmBaseEntity, Downloadable):

    def __init__(self,
                 aid,
                 scramble_id,
                 img_url,
                 img_file_name,
                 img_file_suffix,
                 from_photo=None,
                 query_params=None,
                 index=-1,
                 ):
        super().__init__()
        if scramble_id is None or (isinstance(scramble_id, str) and scramble_id == ''):
            from .jm_toolkit import ExceptionTool
            ExceptionTool.raises(f'图片的scramble_id不能为空')

        self.aid: str = str(aid)
        self.scramble_id: str = str(scramble_id)
        self.img_url: str = img_url
        self.img_file_name: str = img_file_name  # without suffix
        self.img_file_suffix: str = img_file_suffix

        self.from_photo: 'JmPhotoDetail' = from_photo  # type: ignore
        self.query_params: Optional[str] = query_params
        self.index = index  # 从1开始

    @property
    def filename_without_suffix(self):
        return self.img_file_name

    @property
    def filename(self):
        return self.img_file_name + self.img_file_suffix

    @property
    def is_gif(self):
        return self.img_file_suffix.lower() == '.gif'

    @property
    def download_url(self) -> str:
        """
        图片的下载路径
        与 self.img_url 的唯一不同是，在最后会带上 ?{self.query_params}
        :returns: 图片的下载路径
        """
        if self.query_params is None:
            return self.img_url

        return f'{self.img_url}?{self.query_params}'

    @classmethod
    def of(cls,
           photo_id: str,
           scramble_id: str,
           data_original: str,
           from_photo=None,
           query_params=None,
           index=-1,
           ) -> 'JmImageDetail':
        """
        该方法用于创建 JmImageDetail 对象
        """

        # /xxx.yyy
        # ↑   ↑
        # x   y
        x = data_original.rfind('/')
        y = data_original.rfind('.')

        return JmImageDetail(
            aid=photo_id,
            scramble_id=scramble_id,
            img_url=data_original,
            img_file_name=data_original[x + 1:y],
            img_file_suffix=data_original[y:],
            from_photo=from_photo,
            query_params=query_params,
            index=index,
        )

    @property
    def tag(self) -> str:
        """
        this tag is used to print pretty info when logging
        """
        return f'{self.aid}/{self.img_file_name}{self.img_file_suffix} [{self.index}/{len(self.from_photo)}]'

    @classmethod
    def is_image(cls):
        return True

    def __str__(self):
        return f'''{self.__class__.__name__}(image-[{self.download_url}])'''

    __repr__ = __str__


class JmPhotoDetail(DetailEntity, Downloadable):

    def __init__(self,
                 photo_id,
                 name,
                 series_id,
                 sort,
                 tags='',
                 scramble_id='',
                 page_arr=None,
                 data_original_domain=None,
                 data_original_0=None,
                 author=None,
                 from_album=None,
                 ):
        super().__init__()
        self.photo_id: str = str(photo_id)
        self.scramble_id: str = str(scramble_id)
        self.name: str = str(name).strip()
        self.sort: int = int(sort)
        self._tags: str = tags
        self._series_id: int = int(series_id)

        self._author: Optional[str] = author
        self.from_album: JmAlbumDetail = from_album  # type: ignore

        # 下面的属性和图片url有关
        if isinstance(page_arr, str):
            import json
            page_arr = json.loads(page_arr)

        # page_arr存放了该photo的所有图片文件名 img_name
        self.page_arr: List[str] = page_arr
        # 图片的cdn域名
        self.data_original_domain: Optional[str] = data_original_domain
        # 第一张图的URL
        self.data_original_0 = data_original_0

        # 2023-07-14
        # 禁漫的图片url加上了一个参数v，如果没有带上这个参数v，图片会返回空数据
        # 参数v的特点：
        # 1. 值似乎是该photo的更新时间的时间戳，因此所有图片都使用同一个值
        # 2. 值目前在网页端只在photo页面的图片标签的data-original属性出现
        # 这里的模拟思路是，获取到第一个图片标签的data-original，
        # 取出其query参数 → self.data_original_query_params, 该值未来会传递给 JmImageDetail
        # self.data_original_query_params = self.get_data_original_query_params(data_original_0)
        self.data_original_query_params = None

    @property
    def is_single_album(self) -> bool:
        return self._series_id == 0

    @property
    def tags(self) -> List[str]:
        if self.from_album is not None:
            return self.from_album.tags

        tag_str = self._tags
        if ',' in tag_str:
            # html
            return tag_str.split(',')
        else:
            # api
            return tag_str.split()

    @property
    def indextitle(self):
        return f'第{self.album_index}話 {self.name}'

    @property
    def album_id(self) -> str:
        return self.photo_id if self.is_single_album else str(self._series_id)

    @property
    def index(self) -> int:
        """
        返回这个章节在本子中的连续序号（从 1 开始），等价于 album_index。
        """
        return self.album_index

    @property
    def album_index(self) -> int:
        """
        返回这个章节在本子中的序号，从1开始。

        优先按所属本子去重排序后的章节列表（from_album.episode_list）中的 1-based 位置计算，
        避免服务端多个章节共用相同 sort 值时序号冲突；
        未关联 from_album 或列表中未命中时回退至服务端 sort 字段。
        """
        if self.from_album is not None:
            pid = str(self.photo_id)
            for idx, ep in enumerate(self.from_album.episode_list, 1):
                if str(ep[0]) == pid:
                    return idx

        # 如果是单章本子，JM给的sort为2。
        # 这里返回1比较符合语义定义
        if self.is_single_album and self.sort == 2:
            return 1

        return self.sort

    @property
    def author(self) -> str:
        # 优先使用 from_album
        if self.from_album is not None:
            return self.from_album.author

        if self._author is not None and self._author != '':
            return self._author.strip()

        # 使用默认
        return JmModuleConfig.DEFAULT_AUTHOR

    def create_image_detail(self, index) -> JmImageDetail:
        # 校验参数
        length = len(self.page_arr)
        if index >= length:
            raise IndexError(f'image index out of range for photo-{self.photo_id}: {index} >= {length}')

        data_original = self.get_img_data_original(self.page_arr[index])

        return JmModuleConfig.image_class().of(
            self.photo_id,
            self.scramble_id,
            data_original,
            from_photo=self,
            query_params=self.data_original_query_params,
            index=index + 1,
        )

    def get_img_data_original(self, img_name: str) -> str:
        """
        根据图片名，生成图片的完整请求路径 URL
        例如：img_name = 01111.webp
        返回：https://cdn-msp2.18comic.org/media/photos/147643/01111.webp
        """
        domain = self.data_original_domain

        from .jm_toolkit import ExceptionTool
        ExceptionTool.require_true(domain is not None, f'图片域名为空: {domain}')

        return f'{JmModuleConfig.PROT}{domain}/media/photos/{self.photo_id}/{img_name}'

    # noinspection PyMethodMayBeStatic
    def get_data_original_query_params(self, data_original_0: Optional[str]) -> str:
        if data_original_0 is None:
            return f'v={time_stamp()}'

        index = data_original_0.rfind('?')
        if index == -1:
            return f'v={time_stamp()}'

        return data_original_0[index + 1:]

    @property
    def id(self):
        return self.photo_id

    @lru_cache(None)
    def getindex(self, index) -> JmImageDetail:
        return self.create_image_detail(index)

    def __getitem__(self, item) -> Union[JmImageDetail, List[JmImageDetail]]:
        return super().__getitem__(item)

    def __len__(self):
        return len(self.page_arr)

    def __iter__(self) -> Generator[JmImageDetail, None, None]:
        return super().__iter__()

    @classmethod
    def is_photo(cls):
        return True


class JmAlbumDetail(DetailEntity, Downloadable):

    def __init__(self,
                 album_id,
                 scramble_id,
                 name,
                 episode_list,
                 page_count,
                 pub_date,
                 update_date,
                 likes,
                 views,
                 comment_count,
                 works,
                 actors,
                 authors,
                 tags,
                 related_list=None,
                 description='',
                 is_favorite=False,
                 liked=False,
                 series_id='0',
                 ):
        super().__init__()
        self.album_id: str = str(album_id)
        self.series_id: str = str(series_id)
        self.scramble_id: str = str(scramble_id)
        self.name: str = str(name).strip()
        self.description = str(description).strip()
        self.page_count: int = int(page_count)  # 总页数
        self.pub_date: str = pub_date  # 发布日期
        self.update_date: str = update_date  # 更新日期

        self.likes: str = likes  # [1K] 點擊喜歡
        self.views: str = views  # [40K] 次觀看
        self.comment_count: int = int(comment_count)  # 评论数
        self.works: List[str] = works  # 作品
        self.actors: List[str] = actors  # 登場人物
        self.tags: List[str] = tags  # 標籤
        self.authors: List[str] = authors  # 作者
        self.is_favorite: bool = bool(is_favorite)  # 是否已收藏
        self.liked: bool = bool(liked)  # 是否已点赞/喜欢

        # 有的 album 没有章节，则自成一章。
        episode_list: List[Tuple[str, str, str]]
        if len(episode_list) == 0:
            # photo_id, photo_index, photo_title, photo_pub_date
            episode_list = [(album_id, "1", name)]
            self._episode_sorts: dict[str, str] = {str(album_id): "1"}
        else:
            episode_list, self._episode_sorts = self._distinct_episode_with_sorts(episode_list)

        self.episode_list = episode_list
        if isinstance(related_list, list) and related_list and isinstance(related_list[0], str):
            related_list = ''.join(related_list)
        if isinstance(related_list, str):
            from .jm_toolkit import JmPageTool
            related_list = JmPageTool.parse_html_to_related_list(related_list)
        self.related_list = related_list

    @property
    def author(self):
        """
        作者
        禁漫本子的作者标签可能有多个，全部作者请使用字段 self.author_list
        """
        if len(self.authors) >= 1:
            return self.authors[0]

        return JmModuleConfig.DEFAULT_AUTHOR

    @property
    def id(self):
        return self.album_id

    @staticmethod
    def _distinct_episode_with_sorts(episode_list: list) -> tuple[list, dict[str, str]]:
        """
        按章节排序值稳定排序、按 photo_id 去重，返回归一化后的章节列表与 {photo_id: 原始 sort} 映射。
        """
        if not episode_list:
            return [], {}

        sorted_episodes = sorted(episode_list, key=lambda e: int(e[1]))
        ret = []
        raw_sorts: dict[str, str] = {}
        seen_photo_ids = set()

        for ep in sorted_episodes:
            pid = str(ep[0])
            if pid in seen_photo_ids:
                continue
            seen_photo_ids.add(pid)
            raw_sorts[pid] = str(ep[1])
            ret.append((ep[0], str(len(ret) + 1), *ep[2:]))

        return ret, raw_sorts

    @staticmethod
    def distinct_episode(episode_list: list):
        """
        按章节排序值稳定排序、按 photo_id 去重，并将章节列表序号归一化为连续的 '1'..'N'。

        说明：
        1. 网页端本子页可能重复渲染 PC/移动两套相同章节按钮（同 photo_id），需按 photo_id 去重；
        2. 服务端部分多章节本子存在不同章节共用相同 sort 值的情况（如序章+第1话、正话+公告、合集后补章节），
           按 photo_id 去重可避免误删章节，归一化后的连续序号与网页本子页展示一致。

        :param episode_list: 原始章节元组列表，元素形如 (photo_id, sort, photo_title[, ...])
        :return: 去重并归一化连续序号后的章节元组列表
        """
        return JmAlbumDetail._distinct_episode_with_sorts(episode_list)[0]

    def create_photo_detail(self, index) -> JmPhotoDetail:
        # 校验参数
        length = len(self.episode_list)

        if index >= length:
            raise IndexError(f'photo index out of range for album-{self.album_id}: {index} >= {length}')

        # ('212214', '81', '94 突然打來', '2020-08-29')
        pid, pindex, pname = self.episode_list[index][:3]
        raw_sort = self.__dict__.get('_episode_sorts', {}).get(str(pid), pindex)

        photo = JmModuleConfig.photo_class()(
            photo_id=pid,
            scramble_id=self.scramble_id,
            name=pname,
            series_id=self.album_id,
            sort=raw_sort,
            from_album=self,
        )

        return photo

    @lru_cache(None)
    def getindex(self, item) -> JmPhotoDetail:
        return self.create_photo_detail(item)

    def __getitem__(self, item) -> Union[JmPhotoDetail, List[JmPhotoDetail]]:
        return super().__getitem__(item)

    def __len__(self):
        return len(self.episode_list)

    def __iter__(self) -> Generator[JmPhotoDetail, None, None]:
        return super().__iter__()

    @classmethod
    def is_album(cls):
        return True


class JmPageContent(JmBaseEntity, IndexedEntity):
    ContentItem = tuple[str, dict[str, Any]]

    def __init__(self,
                 content: list[ContentItem],
                 total: int,
                 page_number: int | None = None,
                 has_next_page: bool | None = None,
                 ):

        """
        content:
        [
          album_id, {title, tags, ...}
        ]
        :param content: 分页数据
        :param total: 总结果数
        :param page_number: 当前页码
        :param has_next_page: 是否存在下一页（供网页端未提供总数但含分页栏的列表使用）
        """
        self.content = content
        self.total = total
        self.page_number = page_number  # 当前页码，独立解析分页内容时可能为空
        self.has_next_page = has_next_page

    @property
    def page_count(self) -> int:
        """
        页数
        """
        if self.has_next_page is not None:
            page_number = self.page_number or 1
            if not self.content and not self.has_next_page and page_number == 1:
                return 0
            return page_number + int(self.has_next_page)
        import math
        return math.ceil(int(self.total) / self.page_size)

    @property
    def page_size(self) -> int:
        """
        页大小
        """
        raise NotImplementedError

    def iter_id(self) -> Generator[str, None, None]:
        """
        返回 album_id 的迭代器
        """
        for aid, ainfo in self.content:
            yield aid

    def iter_id_title(self) -> Generator[Tuple[str, str], None, None]:
        """
        返回 album_id, album_title 的迭代器
        """
        for aid, ainfo in self.content:
            yield aid, ainfo['name']

    def iter_id_title_tag(self) -> Generator[Tuple[str, str, List[str]], None, None]:
        """
        返回 album_id, album_title, album_tags 的迭代器
        """
        for aid, ainfo in self.content:
            ainfo.setdefault('tags', [])
            yield aid, ainfo['name'], ainfo['tags']

    # 下面的方法实现方便的元素访问

    def __len__(self):
        return len(self.content)

    def __iter__(self):
        return self.iter_id_title()

    def __getitem__(self, item) -> Union[ContentItem, List[ContentItem]]:
        return super().__getitem__(item)

    def getindex(self, index: int):
        return self.content[index]

    @classmethod
    def is_page(cls):
        return True


class JmAlbumComment(JmBaseEntity):
    """
    本子评论实体。

    raw_data 始终为 AdvancedDict。

    网页端字段说明：
    - likes：评论分页 HTML 不提供，值为 None。
    - user_id：优先读取评论节点的用户 ID，否则尝试从头像地址解析。
    - album_id：从评论中的本子或章节链接解析，链接缺失时为 None。
    """

    def __init__(self, raw_data):
        self.raw_data = AdvancedDict.wrap(raw_data or {})
        data = self.raw_data

        self.comment_id = data.get('CID')
        self.album_id = data.get('AID')
        self.user_id = data.get('UID')
        parent_comment_id = data.get('parent_CID')
        self.parent_comment_id = None if str(parent_comment_id) == '0' else parent_comment_id
        self.content = data.get('content')
        self.username = data.get('username')
        self.nickname = data.get('nickname')
        is_spoiler = data.get('is_spoiler')
        if is_spoiler is None:
            is_spoiler = str(data.get('spoiler')) == '2'
        elif not isinstance(is_spoiler, bool):
            is_spoiler = str(is_spoiler).lower() in {'1', '2', 'true'}
        self.is_spoiler = is_spoiler
        self.created_at = data.get('addtime')

        likes = data.get('likes')
        if likes is None:
            self.likes = None
        else:
            try:
                self.likes = int(likes)
            except (TypeError, ValueError):
                self.likes = None

        self.replies = [
            JmAlbumComment(reply)
            for reply in data.get('replys', []) or []
        ]

    def __str__(self):
        author = self.nickname or self.username or ''
        spoiler = '（剧透）' if self.is_spoiler else ''
        return f'[{self.comment_id}] {author}{spoiler}: {self.content or ""}'

    __repr__ = __str__


class JmAlbumCommentPage(JmBaseEntity, IndexedEntity):
    """
    本子评论分页。

    total 是全部分页的主评论总数；comment_count 是当前页主评论
    加所有层级回评的数量；len(page) 只统计当前页主评论。
    page_number 是当前页码；raw_data 始终为 AdvancedDict。
    """

    def __init__(self,
                 content: List[JmAlbumComment],
                 total: Optional[int] = None,
                 raw_html: Optional[str] = None,
                 raw_data=None,
                 *,
                 page_number: Optional[int] = None,
                 ):
        self.content = content
        self.total = total
        self.page_number = page_number
        self.raw_html = raw_html
        self.raw_data = AdvancedDict.wrap(raw_data or {})

    @property
    def page_size(self) -> int:
        return 10

    @property
    def page_count(self) -> Optional[int]:
        if self.total is None:
            return None

        return (self.total + self.page_size - 1) // self.page_size

    @property
    def comment_count(self) -> int:
        def count_comment(comment):
            return 1 + sum(count_comment(reply) for reply in comment.replies)

        return sum(count_comment(comment) for comment in self.content)

    def __len__(self):
        return len(self.content)

    def getindex(self, index: int) -> JmAlbumComment:
        return self.content[index]

    @classmethod
    def is_page(cls):
        return True


class JmSearchPage(JmPageContent):

    @property
    def page_size(self) -> int:
        return JmModuleConfig.PAGE_SIZE_SEARCH

    # 下面的方法是对单个album的包装

    @property
    def is_single_album(self):
        return hasattr(self, 'album')

    @property
    def single_album(self) -> JmAlbumDetail:
        return getattr(self, 'album')

    @classmethod
    def wrap_single_album(cls, album: JmAlbumDetail, page_number: Optional[int] = None) -> 'JmSearchPage':
        page = JmSearchPage([(
            album.album_id, {
            'name': album.name,
            'tags': album.tags,
        }
        )], 1, page_number)
        setattr(page, 'album', album)
        return page


JmCategoryPage = JmSearchPage


class JmWeekPage(JmPageContent):

    @property
    def page_size(self) -> int:
        return max(JmModuleConfig.PAGE_SIZE_WEEK, len(self.content))


class JmSerializationPage(JmPageContent):

    @property
    def page_size(self) -> int:
        return max(JmModuleConfig.PAGE_SIZE_SERIALIZATION, len(self.content))


class JmWatchListPage(JmPageContent):

    @property
    def page_size(self) -> int:
        return max(JmModuleConfig.PAGE_SIZE_WATCH_LIST, len(self.content))


class JmTrackingPage(JmPageContent):

    @property
    def page_size(self) -> int:
        return max(JmModuleConfig.PAGE_SIZE_TRACKING, len(self.content))


class JmFavoritePage(JmPageContent):

    def __init__(self, content, folder_list, total, page_number: Optional[int] = None):
        """

        :param content: 收藏夹一页数据
        :param folder_list: 所有的收藏夹的信息
        :param total: 收藏夹的收藏总数
        :param page_number: 当前页码
        """
        super().__init__(content, total, page_number)
        self.folder_list = folder_list

    @property
    def page_size(self) -> int:
        return JmModuleConfig.PAGE_SIZE_FAVORITE

    def iter_folder_id_name(self) -> Generator[Tuple[str, str], None, None]:
        """
        用户文件夹的迭代器
        """
        for folder_info in self.folder_list:
            fid, fname = folder_info['FID'], folder_info['name']
            yield fid, fname


DetailType = TypeVar('DetailType', bound='DetailEntity')
