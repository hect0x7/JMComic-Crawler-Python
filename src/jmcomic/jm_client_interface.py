import json
from typing import AsyncGenerator

from .jm_toolkit import *

"""

Response Entity

"""


class JmResp:

    def __init__(self, resp):
        ExceptionTool.require_true(not isinstance(resp, JmResp), f'重复包装: {resp}')
        self.resp = resp

    @property
    def is_success(self) -> bool:
        return self.http_code == 200 and len(self.content) != 0

    @property
    def is_not_success(self) -> bool:
        return not self.is_success

    @property
    def content(self):
        return self.resp.content

    @property
    def http_code(self):
        return self.resp.status_code

    @property
    def text(self) -> str:
        return self.resp.text

    @property
    def url(self) -> str:
        return self.resp.url

    def require_success(self):
        if self.is_not_success:
            ExceptionTool.raises_resp(self.error_msg(), self)

    def error_msg(self):
        return self.text


class JmImageResp(JmResp):

    def error_msg(self):
        msg = f'禁漫图片获取失败: [{self.url}]'
        if self.http_code != 200:
            msg += f'，http状态码={self.http_code}'
        if len(self.content) == 0:
            msg += f'，响应数据为空'
        return msg

    def _decode_num(self,
                    scramble_id=None,
                    decode_image=True,
                    img_url=None,
                    ) -> int:
        """
        计算图片条带分割数（0 表示无需解密）。
        """
        if decode_image is False or scramble_id is None:
            return 0
        return JmImageTool.get_num_by_url(scramble_id, img_url or self.url)

    def to_decoded_image(self,
                         scramble_id=None,
                         decode_image=True,
                         img_url=None,
                         ) -> Image.Image:
        """
        在内存中解码图片并返回 PIL.Image 对象（不落盘）。
        与 transfer_to 对称：自动剥离 URL 查询参数、跳过免解密图片（如 .gif、num == 0 或未提供 scramble_id）。
        """
        num = self._decode_num(scramble_id, decode_image, img_url)
        img_src = JmImageTool.open_image(self.content)
        if num == 0:
            return img_src

        try:
            return JmImageTool.decode_image(num, img_src)
        finally:
            img_src.close()

    def transfer_to(self,
                    path,
                    scramble_id,
                    decode_image=True,
                    img_url=None,
                    ):
        img_url = img_url or self.url
        num = self._decode_num(scramble_id, decode_image, img_url)

        if num == 0:
            # 不解密图片，直接保存文件（后缀一致时跳过 PIL）
            JmImageTool.save_resp_img(
                self,
                path,
                need_convert=suffix_not_equal(img_url, path),
            )
        else:
            # 解密图片并保存文件
            img_src = JmImageTool.open_image(self.content)
            try:
                JmImageTool.decode_and_save(num, img_src, path)
            finally:
                img_src.close()


class JmJsonResp(JmResp):

    @field_cache()
    def json(self) -> Dict:
        try:
            return self.resp.json()
        except Exception as e:
            ExceptionTool.raises_resp(f'json解析失败: {e}', self, JsonResolveFailException)

    def model(self) -> AdvancedDict:
        return AdvancedDict(self.json())


class JmApiResp(JmJsonResp):
    """
    移动端 API 响应包装类。

    原始响应示例（resp.text）：
        {"code": 200, "data": "abc123XYZ..."}

    内部数据流动机制：
    1. encoded_data: 从原始响应 JSON 中提取 resp.json()['data']（服务端经 AES 加密后的 Base64 密文字符串）。
       示例: "abc123XYZ..."
    2. decoded_data: 将 encoded_data 经 Base64 解码 + AES-ECB 解密并去除 Padding 后，得到的明文字符串（通常为 JSON 字符串）。
       示例: '{"msg": "Jcoin:40 EXP:40"}'
    3. res_data: 通过 json.loads 将 decoded_data 解析为 Python 字典/列表（Any）。
       示例: {'msg': 'Jcoin:40 EXP:40'}
    4. model_data: 将 res_data 包装为便于属性访问的 AdvancedDict 字典对象。
       示例: model_data.msg -> 'Jcoin:40 EXP:40'
    """

    def __init__(self, resp, ts: str):
        super().__init__(resp)
        self.ts = ts

    # 重写json()方法，可以忽略一些非json格式的脏数据
    @field_cache()
    def json(self) -> Dict:
        try:
            return JmcomicText.try_parse_json_object(self.resp.text)
        except Exception as e:
            ExceptionTool.raises_resp(f'json解析失败: {e}', self, JsonResolveFailException)

    @property
    def is_success(self) -> bool:
        return super().is_success and self.json()['code'] == 200

    @property
    def is_auth_expired(self) -> bool:
        """
        判断是否为移动端明确返回的会话失效/未登录响应（HTTP 401 或外层 code == 401）：
        1. 加密 data 解密后为 {"type": "auth_fail"}（如 /favorite、/tags_favorite）；
        2. 加密 data 解密后为 {"status": "fail", "msg": "..."} 且 msg 命中未登录关键字（如 /album_tracking、/album_sertracking）；
        3. 明文 data == [] 且外层 errorMsg == 'Authentication fail.'（如 /watch_list 网关鉴权拦截）。

        反例：/login 账号密码错误同样返回 HTTP 401 + data == []，但 errorMsg 为密码错误提示，不会误判为会话失效。
        """
        try:
            json_data = self.json()
        except Exception:
            return False

        if not isinstance(json_data, dict):
            return False

        if self.http_code != 401 and json_data.get('code') != 401:
            return False

        data = json_data.get('data')
        if data == []:
            return json_data.get('errorMsg') == 'Authentication fail.'
        if not isinstance(data, str) or not data or not data.isascii():
            return False

        try:
            decoded = json.loads(self.decoded_data)
        except Exception:
            return False

        if not isinstance(decoded, dict):
            return False
        if decoded.get('type') == 'auth_fail':
            return True

        message = decoded.get('msg')
        return (decoded.get('status') == 'fail' and isinstance(message, str)
                and any(keyword in message for keyword in JmcomicText.API_AUTH_REQUIRED_KEYWORDS))

    def require_success(self):
        if self.is_auth_expired:
            err_msg = self.json().get('errorMsg') or '未登录或登录状态已失效'
            ExceptionTool.raises_resp(
                f'未登录或登录状态已失效: {err_msg}',
                self,
                AuthExpiredException,
            )
        super().require_success()

    @property
    @field_cache()
    def decoded_data(self) -> str:
        return JmCryptoTool.decode_resp_data(self.encoded_data, self.ts)

    @property
    def encoded_data(self) -> str:
        return self.json()['data']

    def require_have_data(self):
        data = self.json()['data']
        if data is None or data == '':
            ExceptionTool.raises_resp(f'响应数据为空: {self.text}', self)
        if not isinstance(data, (str, bool)):
            ExceptionTool.raises_resp(f'data返回值异常: {self.text}', self)

    @property
    def res_data(self) -> Any:
        self.require_success()
        self.require_have_data()
        raw = self.json()['data']
        # /album_sertracking 等接口直接返回原生布尔值或明文提示字符串，无需 AES 解密
        if not isinstance(raw, str) or not raw.isascii():
            return raw
        return json.loads(self.decoded_data)

    @property
    def model_data(self) -> AdvancedDict:
        data = self.res_data
        if not isinstance(data, dict):
            ExceptionTool.raises_resp(f'响应数据不是dict类型: {self.text}', self)
        return AdvancedDict(data)


# album-comment
class JmAlbumCommentResp(JmResp):
    """
    评论提交/回复响应类（网页端与移动端统一返回）。
    """

    def __init__(self, resp, cid=None, msg: str = '', raw_data: dict = None):
        super().__init__(resp)
        self.cid = cid
        self.msg: str = msg
        self.raw_data: dict = raw_data or {}

    def json(self) -> Dict:
        return self.raw_data

    def model(self) -> AdvancedDict:
        return AdvancedDict(self.raw_data)

    def __repr__(self):
        return f'<JmAlbumCommentResp cid={self.cid!r} msg={self.msg!r}>'


class JmDailyCheckinResp(JmResp):
    """
    每日签到打卡响应类
    """
    CODE_SUCCESS = 0  # 签到成功
    CODE_ALREADY_CHECKED_IN = 1  # 重复签到（今日已签）

    def __init__(self, resp, code: int, msg: str, raw_data: dict = None):
        super().__init__(resp)
        self.code: int = code  # 0=签到成功, 1=重复签到
        self.status: int = code  # 兼容字段，值等同于 code
        self.msg: str = msg  # 透传服务端的提示信息或奖励内容
        self.raw_data: dict = raw_data or {}

    def __repr__(self):
        return f'<JmDailyCheckinResp code={self.code} msg={self.msg!r}>'


"""

Client Interface

"""


class JmDetailClient:

    def get_album_detail(self, album_id, allow_redirect=True) -> JmAlbumDetail:
        raise NotImplementedError

    def get_photo_detail(self,
                         photo_id,
                         fetch_album=True,
                         fetch_scramble_id=True,
                         ) -> JmPhotoDetail:
        raise NotImplementedError

    def check_photo(self, photo: JmPhotoDetail):
        """
        photo来源有两种:
        1. album[?]
        2. client.get_photo_detail(?)

        其中，只有[2]是可以包含下载图片的url信息的。
        本方法会检查photo是不是[1]，
        如果是[1]，通过请求获取[2]，然后把2中的一些重要字段更新到1中

        :param photo: 被检查的JmPhotoDetail对象
        """
        # 检查 from_album
        if photo.from_album is None:
            photo.from_album = self.get_album_detail(photo.album_id)

        # 检查 page_arr 和 data_original_domain
        if photo.page_arr is None or photo.data_original_domain is None:
            new = self.get_photo_detail(photo.photo_id, False)
            new.from_album = photo.from_album
            photo.__dict__.update(new.__dict__)


class JmUserClient:
    DAILY_ALREADY_CHECKED_IN_KEYWORDS = (
        '今天已經簽到過了',
        '今天已经签到过了',
        '已完成打卡',
        '今天已经签到',
        '今日已完成',
        '已簽到',
        '簽到過',
        '已完成',
        '已签到',
        '签到过',
        '已经签到',
        '已打卡',
    )

    def like_album(self, album_id) -> JmApiResp | JmJsonResp:
        """
        给本子点赞。
        """
        raise NotImplementedError

    def watch_list(self, page: int = 1, username: str = '') -> JmWatchListPage:
        """
        读取观看历史。username 为网页端兼容参数，API 端忽略。
        """
        raise NotImplementedError

    def delete_watch_list(self, album_id) -> JmApiResp | JmJsonResp:
        """
        从观看历史中移除本子。
        """
        raise NotImplementedError

    def album_tracking(self, page: int = 1, username: str = '') -> JmTrackingPage:
        """
        读取追更列表。username 为网页端兼容参数，API 端忽略。
        """
        raise NotImplementedError

    def is_album_tracked(self, album_id) -> bool:
        """
        仅移动端 API 客户端支持。查询系列作品的追更状态，包括已完结的系列。

        对于单本（`series_id` 为 0），加入追更列表后，服务端状态接口仍返回 `False`。
        """
        raise NotImplementedError('is_album_tracked 仅移动端 API 客户端支持，请改用 impl="api"')

    def toggle_album_tracking(self, album_id) -> JmApiResp:
        """
        仅移动端 API 客户端支持。翻转本子追更状态。
        """
        raise NotImplementedError('toggle_album_tracking 仅移动端 API 客户端支持，请改用 impl="api"')

    def get_user_profile(self, user_id: str | None = None, username: str = '') -> dict[str, Any]:
        """
        读取用户资料。user_id 为 API 端兼容参数，username 为网页端兼容参数，由另一端忽略。
        """
        raise NotImplementedError

    def delete_comment(self, comment_id, album_id=None) -> JmApiResp:
        """
        仅移动端 API 客户端支持。删除评论。
        """
        raise NotImplementedError('delete_comment 仅移动端 API 客户端支持，请改用 impl="api"')

    def get_favorite_tags(self) -> list[str]:
        """
        仅移动端 API 客户端支持。读取收藏标签。
        """
        raise NotImplementedError('get_favorite_tags 仅移动端 API 客户端支持，请改用 impl="api"')

    def update_favorite_tags(self, tags: str | list[str], action: str = 'add') -> JmApiResp:
        """
        仅移动端 API 客户端支持。添加或移除收藏标签。
        """
        raise NotImplementedError('update_favorite_tags 仅移动端 API 客户端支持，请改用 impl="api"')

    def login(self,
              username: str,
              password: str,
              ):
        """
        1. 返回response响应对象
        2. 保证当前client拥有登录cookies
        """
        raise NotImplementedError

    def album_comment(self,
                      video_id,
                      comment,
                      originator='',
                      status='true',
                      comment_id=None,
                      **kwargs,
                      ) -> JmAlbumCommentResp:
        """
        评论漫画/评论回复（网页端与移动端统一返回 JmAlbumCommentResp）
        :param video_id: album_id/photo_id
        :param comment: 评论内容
        :param status: 是否 "有劇透"（网页端参数，移动端忽略）
        :param comment_id: 被回复评论的id
        :param originator: 网页端参数，移动端忽略
        :returns: JmAlbumCommentResp 对象
        """
        raise NotImplementedError

    def album_pagination(self,
                         jm_id: str,
                         page=1,
                         series=1,
                         with_ad_wcm=1,
                         need_total=True,
                         ) -> JmAlbumCommentPage:
        """
        获取本子评论分页。

        推荐直接遍历评论页，并通过 comment.replies 读取回评：

        ```
        def show_comment(comment, indent=''):
            print(
                indent,
                comment.nickname or comment.username,
                comment.content,
                '剧透' if comment.is_spoiler else '非剧透',
            )
            for reply in comment.replies:
                show_comment(reply, indent + '  ')

        comment_page = client.album_pagination('123456', page=1)
        print(comment_page.total)          # 全部分页的主评论总数
        print(comment_page.comment_count)  # 当前页主评论 + 所有层级回评
        for comment in comment_page:
            show_comment(comment)
        ```

        返回字段说明：

        - page.total：全部分页的主评论总数。
        - page.comment_count：当前页主评论加所有层级回评的数量。
        - len(page)：当前页主评论数量，不包含回评。
        - comment.raw_data、page.raw_data：统一为 AdvancedDict。
        - HTML 客户端的 comment.likes 固定为 None。
        - HTML 客户端的 comment.user_id 仅在头像地址包含数字 ID 时可用。
        - HTML 客户端的 comment.album_id 在评论 DOM 缺少本子链接时为 None。

        :param jm_id: album_id/photo_id
        :param page: 页码，从 1 开始
        :param series: 网页端评论区的系列标记，API 端忽略
        :param with_ad_wcm: 网页端广告标记，API 端忽略
        :param need_total: 网页端是否额外请求本子详情以获取评论总数；API 端忽略
        :return: JmAlbumCommentPage
        """
        raise NotImplementedError

    def forum_pagination(self,
                         page=1,
                         with_ad_wcm=1,
                         ) -> JmAlbumCommentPage:
        """
        获取全站评论分页。

        HTML 客户端使用 /ajax/forum_more；API 客户端使用不带 aid 的 /forum。
        HTML 客户端不提供评论总数，page.total 和 page.page_count 为 None；
        API 客户端返回全站主评论总数。

        :param page: 页码，从 1 开始
        :param with_ad_wcm: 网页端广告标记，API 端忽略
        :return: JmAlbumCommentPage
        """
        raise NotImplementedError

    def favorite_folder(self,
                        page=1,
                        order_by=JmMagicConstants.ORDER_FF_FAVORITE_TIME,
                        folder_id='0',
                        username='',
                        ) -> JmFavoritePage:
        """
        获取收藏了的漫画，文件夹默认是全部
        :param folder_id: 文件夹id
        :param page: 分页
        :param order_by: 排序（JmMagicConstants.ORDER_FF_FAVORITE_TIME / ORDER_FF_UPDATE_TIME）
        :param username: 用户名
        """
        raise NotImplementedError

    def add_favorite_album(self,
                           album_id,
                           folder_id='0',
                           rollback_when_mismatch: bool = True,
                           ):
        """
        把漫画加入收藏夹
        """
        raise NotImplementedError

    def delete_favorite_album(self,
                              album_id,
                              folder_id='0',
                              rollback_when_mismatch: bool = True,
                              ):
        """
        从收藏夹移除漫画
        """
        raise NotImplementedError

    def create_favorite_folder(self, folder_name: str, username: str = ''):
        """
        新建收藏夹（网页端与移动端均支持）
        :param folder_name: 收藏夹名称
        :param username: 网页端用户名，已登录可省略；移动端忽略
        """
        raise NotImplementedError

    def rename_favorite_folder(self, folder_id, folder_name: str, username: str = ''):
        """
        重命名收藏夹（网页端与移动端均支持）
        :param folder_id: 收藏夹 FID
        :param folder_name: 新的收藏夹名称
        :param username: 网页端用户名，已登录可省略；移动端忽略
        """
        raise NotImplementedError

    def delete_favorite_folder(self, folder_id, username: str = ''):
        """
        删除收藏夹（网页端与移动端均支持，要求收藏夹内无漫画）
        :param folder_id: 收藏夹 FID
        :param username: 网页端用户名，已登录可省略；移动端忽略
        """
        raise NotImplementedError

    def move_favorite_album(self, album_id, folder_id, username: str = ''):
        """
        将已收藏的漫画移动到指定收藏夹（网页端与移动端均支持）
        :param album_id: 本子 ID（支持数字、数字字符串或 JM 前缀）
        :param folder_id: 目标收藏夹真实 FID（服务端不支持 '0'）
        :param username: 网页端用户名，已登录可省略；移动端忽略
        """
        raise NotImplementedError

    def get_daily(self,
                  user_id: str | None = None,
                  daily_id: str | None = None,
                  ) -> JmApiResp | JmJsonResp:
        """
        获取每日签到信息与日历打卡记录。
        两端均返回包含活动信息、打卡记录、背景图与打卡状态的完整响应对象：
        - HTML 客户端 (JmJsonResp)：明文 JSON，可通过 resp.json() 获取字典，或 resp.model() 属性访问。
        - API 客户端 (JmApiResp)：加密响应，可通过 resp.res_data 获取解密字典，或 resp.model_data 属性访问。

        两端返回数据结构示例：

        1. HTML 客户端 (JmJsonResp.json() / JmJsonResp.model()):
        {
          "dateArray": [11],                           # 当月已签到的日期数组
          "dateMiss": [1, 2, 3, 4, 5, 6, 7, 8, 9, 10], # 当月漏签的日期数组
          "dateEvent": [                               # 特殊活动/双倍奖励日期
            "2026-09-05 00:00:00",
            "2026-09-06 00:00:00"
          ],
          "oldStep": 1,                                # 连续签到天数
          "error": "finished",                         # 今日打卡状态（若今日已签到则为 "finished"）
          "pc_img": "/media/logo/pc/9PC.jpg",          # 签到弹窗 PC 背景图
          "mb_img": "/media/logo/phone/9PH.jpg"        # 签到弹窗移动端背景图
        }

        2. API 客户端 (JmApiResp.res_data / JmApiResp.model_data):
        {
          "daily_id": 72,                              # 当前签到活动ID
          "event_name": "9月-签到活动",                # 活动标题
          "currentProgress": "14.3%",                  # 连续进度百分比
          "three_days_coin": "150",                    # 满3天奖励金币
          "three_days_exp": "150",                     # 满3天奖励经验
          "seven_days_coin": "350",                    # 满7天奖励金币
          "seven_days_exp": "350",                     # 满7天奖励经验
          "background_pc": "/media/logo/pc/9PC.jpg",   # 背景图路径
          "background_phone": "/media/logo/phone/9PH.jpg",
          "record": [                                  # 按周划分的完整签到日历矩阵
            [
              {"date": "01", "signed": false, "bonus": false},
              {"date": "02", "signed": false, "bonus": false}
            ],
            [
              {"date": "11", "signed": true, "bonus": false},
              {"date": "12", "signed": null, "bonus": true}
            ]
          ]
        }

        :param user_id: 用户ID，API 客户端默认读取当前登录用户的uid
        """
        raise NotImplementedError

    def daily_checkin(self,
                      daily_id: str | None = None,
                      user_id: str | None = None,
                      old_step: int = 1,
                      date: str | None = None,
                      ) -> JmDailyCheckinResp:
        """
        执行每日打卡签到。
        返回 JmDailyCheckinResp 对象：
        - code=0 (或 status=0): 签到成功，msg 包含奖励信息（如金币/经验）
        - code=1 (或 status=1): 重复签到（今日已完成打卡）
        - 其余非预期错误（未登录、网络失败、活动失效等）直接抛出异常

        :param daily_id: 打卡任务ID，未提供时会自动获取
        :param user_id: 用户ID，API 客户端默认读取当前登录用户的uid
        :param old_step: 网页端兼容参数，API 端忽略
        :param date: 指定补签日期，仅移动端 API 客户端支持
        :return: JmDailyCheckinResp
        """
        raise NotImplementedError


class JmImageClient:

    # -- 下载图片 --

    def download_image(self,
                       img_url: str,
                       img_save_path: str,
                       scramble_id: Optional[int] = None,
                       decode_image=True,
                       ):
        """
        下载JM的图片
        :param img_url: 图片url
        :param img_save_path: 图片保存位置
        :param scramble_id: 图片所在photo的scramble_id
        :param decode_image: 要保存的是解密后的图还是原图
        """
        # 请求图片
        resp = self.get_jm_image(img_url)

        resp.require_success()

        return self.save_image_resp(decode_image, img_save_path, img_url, resp, scramble_id)

    # noinspection PyMethodMayBeStatic
    def save_image_resp(self, decode_image, img_save_path, img_url, resp, scramble_id):
        return resp.transfer_to(img_save_path, scramble_id, decode_image, img_url)

    def download_by_image_detail(self,
                                 image: JmImageDetail,
                                 img_save_path,
                                 decode_image=True,
                                 ):
        return self.download_image(
            image.download_url,
            img_save_path,
            int(image.scramble_id),
            decode_image=decode_image,
        )

    def get_decoded_image(self,
                          img_url: str,
                          scramble_id: Optional[int] = None,
                          decode_image: bool = True,
                          ) -> Image.Image:
        """
        获取 JM 图片并在内存中解码，直接返回 PIL.Image 对象（不落盘）。
        :param img_url: 图片 url
        :param scramble_id: 图片所在 photo 的 scramble_id；传 None 或 decode_image=False 时跳过反混淆
        :param decode_image: 是否执行条带反混淆
        """
        resp = self.get_jm_image(img_url)
        resp.require_success()
        return resp.to_decoded_image(
            scramble_id=scramble_id,
            decode_image=decode_image,
            img_url=img_url,
        )

    def get_decoded_image_by_detail(self,
                                    image: JmImageDetail,
                                    decode_image: bool = True,
                                    ) -> Image.Image:
        """
        根据 JmImageDetail 获取并在内存中解码图片，直接返回 PIL.Image 对象（不落盘）。
        """
        scramble_id = int(image.scramble_id) if image.scramble_id is not None else None
        return self.get_decoded_image(
            image.download_url,
            scramble_id=scramble_id,
            decode_image=decode_image,
        )

    def get_jm_image(self, img_url) -> JmImageResp:
        raise NotImplementedError

    @classmethod
    def img_is_not_need_to_decode(cls, data_original: str, _resp) -> bool:
        # https://cdn-msp2.18comic.vip/media/photos/498976/00027.gif?v=1697541064
        return get_file_suffix(data_original).lower() == '.gif'

    def download_album_cover(self, album_id, save_path: str, size: str = ''):
        self.download_image(
            img_url=JmcomicText.get_album_cover_url(album_id, size=size),
            img_save_path=save_path,
            scramble_id=None,
            decode_image=False,
        )


class JmSearchAlbumClient:
    """
    搜尋的最佳姿勢？
    【包含搜尋】
    搜尋[+]全彩[空格][+]人妻,僅顯示全彩且是人妻的本本
    範例:+全彩 +人妻

    【排除搜尋】
    搜尋全彩[空格][-]人妻,顯示全彩並排除人妻的本本
    範例:全彩 -人妻

    【我都要搜尋】
    搜尋全彩[空格]人妻,會顯示所有包含全彩及人妻的本本
    範例:全彩 人妻
    """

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
        搜索【成人A漫】
        网页端与移动端的搜索有差别：

        - 移动端不支持 category, sub_category参数，网页端支持全部参数
        - order_by='old' 仅移动端生效。移动端忽略旧 time 参数，按时间筛选请用 year/month。
        - 网页端传入 year 后启用年月筛选，省略 month 时筛选全年。
        """
        raise NotImplementedError

    @staticmethod
    def _search_date_params(year: int | str | None, month: int | str | None) -> dict[str, int | str]:
        """
        将可选的 year/month 过滤为非空关键字参数字典。
        未启用年月筛选时返回空字典，避免破坏未声明 year/month 形参的旧版自定义 search 子类。
        """
        return {key: value for key, value in (('year', year), ('month', month)) if value is not None}

    def search_site(self,
                    search_query: str,
                    page: int = 1,
                    order_by: str = JmMagicConstants.ORDER_BY_LATEST,
                    time: str = JmMagicConstants.TIME_ALL,
                    category: str = JmMagicConstants.CATEGORY_ALL,
                    sub_category: str | None = None,
                    year: int | str | None = None,
                    month: int | str | None = None,
                    ):
        """
        对应禁漫的站内搜索
        """
        return self.search(search_query, page, 0, order_by, time, category, sub_category,
                           **JmSearchAlbumClient._search_date_params(year, month))

    def search_work(self,
                    search_query: str,
                    page: int = 1,
                    order_by: str = JmMagicConstants.ORDER_BY_LATEST,
                    time: str = JmMagicConstants.TIME_ALL,
                    category: str = JmMagicConstants.CATEGORY_ALL,
                    sub_category: str | None = None,
                    year: int | str | None = None,
                    month: int | str | None = None,
                    ):
        """
        搜索album的作品 work
        """
        return self.search(search_query, page, 1, order_by, time, category, sub_category,
                           **JmSearchAlbumClient._search_date_params(year, month))

    def search_author(self,
                      search_query: str,
                      page: int = 1,
                      order_by: str = JmMagicConstants.ORDER_BY_LATEST,
                      time: str = JmMagicConstants.TIME_ALL,
                      category: str = JmMagicConstants.CATEGORY_ALL,
                      sub_category: str | None = None,
                      year: int | str | None = None,
                      month: int | str | None = None,
                      ):
        """
        搜索album的作者 author
        """
        return self.search(search_query, page, 2, order_by, time, category, sub_category,
                           **JmSearchAlbumClient._search_date_params(year, month))

    def search_tag(self,
                   search_query: str,
                   page: int = 1,
                   order_by: str = JmMagicConstants.ORDER_BY_LATEST,
                   time: str = JmMagicConstants.TIME_ALL,
                   category: str = JmMagicConstants.CATEGORY_ALL,
                   sub_category: str | None = None,
                   year: int | str | None = None,
                   month: int | str | None = None,
                   ):
        """
        搜索album的标签 tag
        """
        return self.search(search_query, page, 3, order_by, time, category, sub_category,
                           **JmSearchAlbumClient._search_date_params(year, month))

    def search_actor(self,
                     search_query: str,
                     page: int = 1,
                     order_by: str = JmMagicConstants.ORDER_BY_LATEST,
                     time: str = JmMagicConstants.TIME_ALL,
                     category: str = JmMagicConstants.CATEGORY_ALL,
                     sub_category: str | None = None,
                     year: int | str | None = None,
                     month: int | str | None = None,
                     ):
        """
        搜索album的登场角色 actor
        """
        return self.search(search_query, page, 4, order_by, time, category, sub_category,
                           **JmSearchAlbumClient._search_date_params(year, month))

    def hot_tags(self) -> list[str]:
        """
        获取漫画热门搜索标签。
        """
        raise NotImplementedError


class JmCategoryClient:
    """
    该接口可以看作是对全体禁漫本子的排行，热门排行的功能也派生于此

    月排行 = 分类【时间=月，排序=观看】
    周排行 = 分类【时间=周，排序=观看】
    日排行 = 分类【时间=周，排序=观看】
    """

    def categories_filter(self,
                          page: int,
                          time: str,
                          category: str,
                          order_by: str,
                          sub_category: str | None = None,
                          ) -> JmCategoryPage:
        """
        分类

        :param page: 页码
        :param time: 时间范围，默认是全部时间
        :param category: 类别，默认是最新，即显示最新的禁漫本子
        :param sub_category: 副分类。移动端拼接到主分类后，no_mosaic 等带下划线的值以服务端实际行为为准。
        :param order_by: 排序方式，默认是观看数
        """
        raise NotImplementedError

    def month_ranking(self,
                      page: int,
                      category: str = JmMagicConstants.CATEGORY_ALL,
                      ):
        """
        月排行 = 分类【时间=月，排序=观看】
        """
        return self.categories_filter(page,
                                      JmMagicConstants.TIME_MONTH,
                                      category,
                                      JmMagicConstants.ORDER_BY_VIEW,
                                      )

    def week_ranking(self,
                     page: int,
                     category: str = JmMagicConstants.CATEGORY_ALL,
                     ):
        """
        周排行 = 分类【时间=周，排序=观看】
        """
        return self.categories_filter(page,
                                      JmMagicConstants.TIME_WEEK,
                                      category,
                                      JmMagicConstants.ORDER_BY_VIEW,
                                      )

    def day_ranking(self,
                    page: int,
                    category: str = JmMagicConstants.CATEGORY_ALL,
                    ):
        """
        日排行 = 分类【时间=日，排序=观看】
        """
        return self.categories_filter(page,
                                      JmMagicConstants.TIME_TODAY,
                                      category,
                                      JmMagicConstants.ORDER_BY_VIEW,
                                      )

    def get_categories(self) -> dict[str, Any]:
        """
        仅移动端 API 客户端支持，返回分类目录和推荐区块。
        """
        raise NotImplementedError

    def serialization(self,
                      date: int | str = JmMagicConstants.SERIALIZATION_DATE_FINISHED,
                      ser_type: str = JmMagicConstants.SERIALIZATION_TYPE_ALL,
                      page: int = 1,
                      ) -> JmSerializationPage:
        """
        获取指定日期、分类和页码的连载更新。
        """
        raise NotImplementedError

    def latest(self, page: int = 1) -> JmSearchPage:
        """
        获取最新更新的本子，页码从 1 开始。
        """
        raise NotImplementedError

    def random_recommend(self) -> JmSearchPage:
        """
        仅移动端 API 客户端支持，获取随机推荐的本子。
        """
        raise NotImplementedError

    def get_week(self) -> dict[str, list[dict[str, str]]]:
        """
        获取每周必看专题的期数列表与分类分栏（注意与近7天阅读量周榜 week_ranking 区分）。
        返回结构: {'categories': [{'id', 'title', 'time'}, ...], 'type': [{'id', 'title'}, ...]}
        """
        raise NotImplementedError

    def week_filter(self,
                    category_id: int | str | None = None,
                    week_type: str = JmMagicConstants.WEEK_TYPE_MANGA,
                    page: int = 1,
                    ) -> JmWeekPage:
        """
        获取每周必看指定期数与分栏的本子列表（注意与近7天阅读量周榜 week_ranking 区分）。

        :param category_id: 期数ID（来自 get_week()['categories']），默认 None 表示最新一期
        :param week_type: 分栏类型，默认 WEEK_TYPE_MANGA（日漫），可选 WEEK_TYPE_ANOTHER（其他）
        :param page: 页码，默认 1
        """
        raise NotImplementedError


# noinspection PyAbstractClass
class JmcomicClient(
    JmImageClient,
    JmDetailClient,
    JmUserClient,
    JmSearchAlbumClient,
    JmCategoryClient,
    Postman,
):
    client_key: None

    def get_domain_list(self) -> List[str]:
        """
        获取当前client的域名配置
        """
        raise NotImplementedError

    def set_domain_list(self, domain_list: List[str]):
        """
        设置当前client的域名配置
        """
        raise NotImplementedError

    def set_cache_dict(self, cache_dict: Optional[Dict]):
        raise NotImplementedError

    def get_cache_dict(self) -> Optional[Dict]:
        raise NotImplementedError

    def of_api_url(self, api_path, domain):
        raise NotImplementedError

    def get_html_domain(self):
        return JmModuleConfig.get_html_domain(self.postman)

    def get_html_domain_all(self):
        return JmModuleConfig.get_html_domain_all(self.postman)

    # noinspection PyMethodMayBeStatic
    def do_page_iter(self, params: dict, page: int, get_page_method, *, until_empty: bool = False):
        from math import inf

        def update(value: dict | None, page: int, page_content: JmPageContent):
            if value is None:
                return page + 1, page_content.page_count

            ExceptionTool.require_true(isinstance(value, dict), 'require dict params')

            # 根据外界传递的参数，更新params和page
            page = value.get('page', page)
            params.update(value)

            return page, inf

        total = inf
        previous_ids = None
        while page <= total:
            params['page'] = page
            page_content = get_page_method(**params)
            if until_empty:
                album_ids = list(page_content.iter_id())
                if not album_ids or album_ids == previous_ids:
                    break
                previous_ids = album_ids
            value = yield page_content
            page, total = update(value, page, page_content)
            if value is not None:
                previous_ids = None
            if until_empty:
                total = inf

    def watch_list_gen(self, page: int = 1, username: str = '') -> Generator[JmWatchListPage, dict | None, None]:
        return self.do_page_iter({'username': username}, page, self.watch_list)

    def album_tracking_gen(self, page: int = 1, username: str = '') -> Generator[JmTrackingPage, dict | None, None]:
        return self.do_page_iter({'username': username}, page, self.album_tracking)

    def favorite_folder_gen(self,
                            page=1,
                            order_by=JmMagicConstants.ORDER_FF_FAVORITE_TIME,
                            folder_id='0',
                            username='',
                            ) -> Generator[JmFavoritePage, Dict, None]:
        """
        见 search_gen
        """
        params = {
            'order_by': order_by,
            'folder_id': folder_id,
            'username': username,
        }

        yield from self.do_page_iter(params, page, self.favorite_folder)

    def album_pagination_gen(self,
                             jm_id: str,
                             page=1,
                             series=1,
                             with_ad_wcm=1,
                             need_total=True,
                             ) -> Generator[JmAlbumCommentPage, None, None]:
        """
        逐页获取本子评论。

        ```
        for comment_page in client.album_pagination_gen('123456'):
            for comment in comment_page:
                print(comment.content, comment.is_spoiler, len(comment.replies))
        ```
        """
        first_page = True
        total = None
        while True:
            comment_page = self.album_pagination(
                jm_id,
                page=page,
                series=series,
                with_ad_wcm=with_ad_wcm,
                need_total=need_total if first_page else False,
            )

            if first_page:
                total = comment_page.total
                first_page = False
            else:
                comment_page.total = total

            yield comment_page

            if comment_page.page_count is not None:
                if page >= comment_page.page_count:
                    break
            else:
                # HTML 响应没有评论总数，通过分页按钮中是否存在下一页判断是否继续。
                has_next_page = any(
                    int(match.group(1)) == page + 1
                    for match in JmcomicText.pattern_html_comment_next_page.finditer(comment_page.raw_html or '')
                )
                if not has_next_page:
                    break

            page += 1

    def forum_pagination_gen(self,
                             page=1,
                             with_ad_wcm=1,
                             ) -> Generator[JmAlbumCommentPage, None, None]:
        """逐页获取全站评论；HTML 客户端遇到服务端重复返回的末页时停止。"""
        # 仅供 HTML 客户端使用；API 客户端通过 total 计算 page_count。
        previous_comment_ids = None
        while True:
            comment_page = self.forum_pagination(
                page=page,
                with_ad_wcm=with_ad_wcm,
            )
            comment_ids = tuple(comment.comment_id for comment in comment_page)
            if not comment_ids:
                break

            # HTML 响应没有 total/has_more，只能通过重复页识别末页。
            if comment_page.page_count is None and comment_ids == previous_comment_ids:
                break

            yield comment_page

            if comment_page.page_count is not None:
                # API 响应包含 total，page_count 可直接判断末页。
                if page >= comment_page.page_count:
                    break
            else:
                # HTML 客户端保存本页 ID，供下一次请求检测重复页。
                previous_comment_ids = comment_ids

            page += 1

    def search_gen(self,
                   search_query: str,
                   main_tag=0,
                   page: int = 1,
                   order_by: str = JmMagicConstants.ORDER_BY_LATEST,
                   time: str = JmMagicConstants.TIME_ALL,
                   category: str = JmMagicConstants.CATEGORY_ALL,
                   sub_category: str | None = None,
                   year: int | str | None = None,
                   month: int | str | None = None,
                   ) -> Generator[JmSearchPage, dict | None, None]:
        """
        搜索结果的生成器，支持下面这种调用方式：

        ```
        for page in self.search_gen('无修正'):
            # 每次循环，page为新页的结果
            pass
        ```

        同时支持外界send参数，可以改变搜索的设定，例如：

        ```
        gen = client.search_gen('MANA')
        for i, page in enumerate(gen):
            print(page.page_count)
            page = gen.send({
                'search_query': '+MANA +无修正',
                'page': 1
            })
            print(page.page_count)
            break
        ```

        """
        params = {
            'search_query': search_query,
            'main_tag': main_tag,
            'order_by': order_by,
            'time': time,
            'category': category,
            'sub_category': sub_category,
            **JmSearchAlbumClient._search_date_params(year, month),
        }

        yield from self.do_page_iter(params, page, self.search)

    def categories_filter_gen(self,
                              page: int = 1,
                              time: str = JmMagicConstants.TIME_ALL,
                              category: str = JmMagicConstants.CATEGORY_ALL,
                              order_by: str = JmMagicConstants.ORDER_BY_LATEST,
                              sub_category: Optional[str] = None,
                              ) -> Generator[JmCategoryPage, Dict, None]:
        """
        见 search_gen
        """
        params = {
            'time': time,
            'category': category,
            'order_by': order_by,
            'sub_category': sub_category,
        }

        yield from self.do_page_iter(params, page, self.categories_filter)

    def serialization_gen(self,
                          date: int | str = JmMagicConstants.SERIALIZATION_DATE_FINISHED,
                          ser_type: str = JmMagicConstants.SERIALIZATION_TYPE_ALL,
                          page: int = 1,
                          ) -> Generator[JmSerializationPage, dict | None, None]:
        """
        逐页获取连载更新，支持用 send 切换筛选条件或页码。
        """
        yield from self.do_page_iter({'date': date, 'ser_type': ser_type}, page, self.serialization)

    def latest_gen(self, page: int = 1) -> Generator[JmSearchPage, dict | None, None]:
        """
        逐页获取最新更新，移动端遇到空页或重复页时停止。
        """
        yield from self.do_page_iter({}, page, self.latest, until_empty=self.is_api())

    def week_filter_gen(self,
                        category_id: int | str | None = None,
                        week_type: str = JmMagicConstants.WEEK_TYPE_MANGA,
                        page: int = 1,
                        ) -> Generator[JmWeekPage, dict | None, None]:
        """
        每周必看分页生成器，支持通过 send 动态切换期数、分栏或页码，见 search_gen。
        """
        params = {
            'category_id': category_id,
            'week_type': week_type,
        }

        yield from self.do_page_iter(params, page, self.week_filter)

    def is_api(self) -> bool:
        """判断是否为 API 客户端，支持子类及相同 client_key 的实现。"""
        from .jm_client_impl import JmApiClient
        return isinstance(self, JmApiClient) or self.client_key == JmApiClient.client_key

    def is_html(self) -> bool:
        """判断是否为 HTML 客户端。"""
        from .jm_client_impl import JmHtmlClient
        return isinstance(self, JmHtmlClient) or self.client_key == JmHtmlClient.client_key

    def is_given_type(self, ctype: Type['JmcomicClient']) -> bool:
        """
        Client代理的此方法会被路由到内部client的方法
        即：ClientProxy(AClient()).is_given_type(AClient) is True
        但是: ClientProxy(AClient()).client_key != AClient.client_key
        """
        if isinstance(self, ctype):
            return True
        if self.client_key == ctype.client_key:
            return True
        return False


"""

Async Client Interface — 对标 sync JmcomicClient 的异步版本

"""


class AsyncJmcomicClient:
    """
    异步客户端接口基类，对标 sync 的 JmcomicClient。

    - 所有方法签名和 sync 版完全对齐
    - 通过 REGISTRY_ASYNC_CLIENT 注册（配置项: client.async_impl）
    - 由 JmOption.new_jm_async_client() 工厂方法创建
    """

    client_key = None

    # -- JmDetailClient --

    async def get_album_detail(self, album_id, allow_redirect=True) -> JmAlbumDetail:
        raise NotImplementedError

    async def get_photo_detail(self,
                               photo_id,
                               fetch_album=True,
                               fetch_scramble_id=True,
                               ) -> JmPhotoDetail:
        raise NotImplementedError

    async def check_photo(self, photo: JmPhotoDetail):
        """
        检查 photo 的 from_album / page_arr / data_original_domain 是否齐全，
        缺失则请求补全。对齐 sync JmDetailClient.check_photo。
        """
        # 检查 from_album
        if photo.from_album is None:
            photo.from_album = await self.get_album_detail(photo.album_id)

        # 检查 page_arr 和 data_original_domain
        if photo.page_arr is None or photo.data_original_domain is None:
            new = await self.get_photo_detail(photo.photo_id, False)
            new.from_album = photo.from_album
            photo.__dict__.update(new.__dict__)

    # -- JmSearchAlbumClient --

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
        raise NotImplementedError

    async def search_site(self,
                          search_query: str,
                          page: int = 1,
                          order_by: str = JmMagicConstants.ORDER_BY_LATEST,
                          time: str = JmMagicConstants.TIME_ALL,
                          category: str = JmMagicConstants.CATEGORY_ALL,
                          sub_category: str | None = None,
                          year: int | str | None = None,
                          month: int | str | None = None,
                          ):
        return await self.search(search_query, page, 0, order_by, time, category, sub_category,
                                 **JmSearchAlbumClient._search_date_params(year, month))

    async def search_work(self,
                          search_query: str,
                          page: int = 1,
                          order_by: str = JmMagicConstants.ORDER_BY_LATEST,
                          time: str = JmMagicConstants.TIME_ALL,
                          category: str = JmMagicConstants.CATEGORY_ALL,
                          sub_category: str | None = None,
                          year: int | str | None = None,
                          month: int | str | None = None,
                          ):
        return await self.search(search_query, page, 1, order_by, time, category, sub_category,
                                 **JmSearchAlbumClient._search_date_params(year, month))

    async def search_author(self,
                            search_query: str,
                            page: int = 1,
                            order_by: str = JmMagicConstants.ORDER_BY_LATEST,
                            time: str = JmMagicConstants.TIME_ALL,
                            category: str = JmMagicConstants.CATEGORY_ALL,
                            sub_category: str | None = None,
                            year: int | str | None = None,
                            month: int | str | None = None,
                            ):
        return await self.search(search_query, page, 2, order_by, time, category, sub_category,
                                 **JmSearchAlbumClient._search_date_params(year, month))

    async def search_tag(self,
                         search_query: str,
                         page: int = 1,
                         order_by: str = JmMagicConstants.ORDER_BY_LATEST,
                         time: str = JmMagicConstants.TIME_ALL,
                         category: str = JmMagicConstants.CATEGORY_ALL,
                         sub_category: str | None = None,
                         year: int | str | None = None,
                         month: int | str | None = None,
                         ):
        return await self.search(search_query, page, 3, order_by, time, category, sub_category,
                                 **JmSearchAlbumClient._search_date_params(year, month))

    async def search_actor(self,
                           search_query: str,
                           page: int = 1,
                           order_by: str = JmMagicConstants.ORDER_BY_LATEST,
                           time: str = JmMagicConstants.TIME_ALL,
                           category: str = JmMagicConstants.CATEGORY_ALL,
                           sub_category: str | None = None,
                           year: int | str | None = None,
                           month: int | str | None = None,
                           ):
        return await self.search(search_query, page, 4, order_by, time, category, sub_category,
                                 **JmSearchAlbumClient._search_date_params(year, month))

    async def hot_tags(self) -> list[str]:
        """
        获取漫画热门搜索标签。
        """
        raise NotImplementedError

    async def do_page_iter(self, params: dict, page: int, get_page_method, *,
                           until_empty: bool = False) -> AsyncGenerator[Any, dict | None]:
        from math import inf

        def update(value: dict | None, page: int, page_content):
            if value is None:
                return page + 1, page_content.page_count

            ExceptionTool.require_true(isinstance(value, dict), 'require dict params')

            # 根据外界传递的参数，更新params和page
            page = value.get('page', page)
            params.update(value)

            return page, inf

        total = inf
        previous_ids = None
        while page <= total:
            params['page'] = page
            page_content = await get_page_method(**params)
            if until_empty:
                album_ids = list(page_content.iter_id())
                if not album_ids or album_ids == previous_ids:
                    break
                previous_ids = album_ids
            value = yield page_content
            page, total = update(value, page, page_content)
            if value is not None:
                previous_ids = None
            if until_empty:
                total = inf

    def search_gen(self,
                   search_query: str,
                   main_tag=0,
                   page: int = 1,
                   order_by: str = JmMagicConstants.ORDER_BY_LATEST,
                   time: str = JmMagicConstants.TIME_ALL,
                   category: str = JmMagicConstants.CATEGORY_ALL,
                   sub_category: str | None = None,
                   year: int | str | None = None,
                   month: int | str | None = None,
                   ) -> AsyncGenerator[JmSearchPage, dict | None]:
        """
        异步搜索结果的生成器。
        使用示例:
        ```
        async for page in client.search_gen('无修正'):
            pass
        ```
        同时支持外界 asend 参数改变搜索的设定:
        ```
        gen = client.search_gen('MANA')
        page_1 = await gen.asend(None)
        page_3 = await gen.asend({'page': 3})
        ```
        """
        params = {
            'search_query': search_query,
            'main_tag': main_tag,
            'order_by': order_by,
            'time': time,
            'category': category,
            'sub_category': sub_category,
            **JmSearchAlbumClient._search_date_params(year, month),
        }

        return self.do_page_iter(params, page, self.search)

    # -- JmCategoryClient --

    async def categories_filter(self,
                                page: int,
                                time: str,
                                category: str,
                                order_by: str,
                                sub_category: str | None = None,
                                ) -> JmCategoryPage:
        raise NotImplementedError

    def categories_filter_gen(self,
                              page: int = 1,
                              time: str = JmMagicConstants.TIME_ALL,
                              category: str = JmMagicConstants.CATEGORY_ALL,
                              order_by: str = JmMagicConstants.ORDER_BY_LATEST,
                              sub_category: str | None = None,
                              ) -> AsyncGenerator[JmCategoryPage, dict | None]:
        """异步分类结果生成器，支持通过 asend 动态更新分页参数。"""
        params = {
            'time': time,
            'category': category,
            'order_by': order_by,
            'sub_category': sub_category,
        }

        return self.do_page_iter(params, page, self.categories_filter)

    async def month_ranking(self,
                            page: int = 1,
                            category: str = JmMagicConstants.CATEGORY_ALL,
                            ):
        return await self.categories_filter(page, JmMagicConstants.TIME_MONTH, category,
                                            JmMagicConstants.ORDER_BY_VIEW)

    async def week_ranking(self,
                           page: int = 1,
                           category: str = JmMagicConstants.CATEGORY_ALL,
                           ):
        return await self.categories_filter(page, JmMagicConstants.TIME_WEEK, category,
                                            JmMagicConstants.ORDER_BY_VIEW)

    async def day_ranking(self,
                          page: int = 1,
                          category: str = JmMagicConstants.CATEGORY_ALL,
                          ):
        return await self.categories_filter(page, JmMagicConstants.TIME_TODAY, category,
                                            JmMagicConstants.ORDER_BY_VIEW)

    async def get_categories(self) -> dict[str, Any]:
        """
        仅移动端 API 客户端支持，返回分类目录和推荐区块。
        """
        raise NotImplementedError

    async def serialization(self,
                            date: int | str = JmMagicConstants.SERIALIZATION_DATE_FINISHED,
                            ser_type: str = JmMagicConstants.SERIALIZATION_TYPE_ALL,
                            page: int = 1,
                            ) -> JmSerializationPage:
        """
        获取指定日期、分类和页码的连载更新。
        """
        raise NotImplementedError

    def serialization_gen(self,
                          date: int | str = JmMagicConstants.SERIALIZATION_DATE_FINISHED,
                          ser_type: str = JmMagicConstants.SERIALIZATION_TYPE_ALL,
                          page: int = 1,
                          ) -> AsyncGenerator[JmSerializationPage, dict | None]:
        """
        逐页获取连载更新，支持用 asend 切换筛选条件或页码。
        """
        return self.do_page_iter({'date': date, 'ser_type': ser_type}, page, self.serialization)

    async def latest(self, page: int = 1) -> JmSearchPage:
        """
        获取最新更新的本子，页码从 1 开始。
        """
        raise NotImplementedError

    def latest_gen(self, page: int = 1) -> AsyncGenerator[JmSearchPage, dict | None]:
        """
        逐页获取最新更新，移动端遇到空页或重复页时停止。
        """
        return self.do_page_iter({}, page, self.latest, until_empty=self.is_api())

    async def random_recommend(self) -> JmSearchPage:
        """
        仅移动端 API 客户端支持，获取随机推荐的本子。
        """
        raise NotImplementedError

    async def get_week(self) -> dict[str, list[dict[str, str]]]:
        """
        异步获取每周必看专题的期数列表与分类分栏（注意与近7天阅读量周榜 week_ranking 区分）。
        """
        raise NotImplementedError

    async def week_filter(self,
                          category_id: int | str | None = None,
                          week_type: str = JmMagicConstants.WEEK_TYPE_MANGA,
                          page: int = 1,
                          ) -> JmWeekPage:
        """
        异步获取每周必看指定期数与分栏的本子列表（注意与近7天阅读量周榜 week_ranking 区分）。
        """
        raise NotImplementedError

    def week_filter_gen(self,
                        category_id: int | str | None = None,
                        week_type: str = JmMagicConstants.WEEK_TYPE_MANGA,
                        page: int = 1,
                        ) -> AsyncGenerator[JmWeekPage, dict | None]:
        """
        异步每周必看结果生成器，支持通过 asend 动态切换期数、分栏或页码。
        """
        params = {
            'category_id': category_id,
            'week_type': week_type,
        }

        return self.do_page_iter(params, page, self.week_filter)

    # -- JmUserClient --

    DAILY_ALREADY_CHECKED_IN_KEYWORDS = JmUserClient.DAILY_ALREADY_CHECKED_IN_KEYWORDS

    async def like_album(self, album_id) -> JmApiResp | JmJsonResp:
        """
        给本子点赞。
        """
        raise NotImplementedError

    async def watch_list(self, page: int = 1, username: str = '') -> JmWatchListPage:
        """
        读取观看历史。username 为网页端兼容参数，API 端忽略。
        """
        raise NotImplementedError

    async def delete_watch_list(self, album_id) -> JmApiResp | JmJsonResp:
        """
        从观看历史中移除本子。
        """
        raise NotImplementedError

    async def album_tracking(self, page: int = 1, username: str = '') -> JmTrackingPage:
        """
        读取追更列表。username 为网页端兼容参数，API 端忽略。
        """
        raise NotImplementedError

    async def is_album_tracked(self, album_id) -> bool:
        """
        仅移动端 API 客户端支持。查询系列作品的追更状态，包括已完结的系列。

        对于单本（`series_id` 为 0），加入追更列表后，服务端状态接口仍返回 `False`。
        """
        raise NotImplementedError('is_album_tracked 仅移动端 API 客户端支持，请改用 impl="api"')

    async def toggle_album_tracking(self, album_id) -> JmApiResp:
        """
        仅移动端 API 客户端支持。翻转本子追更状态。
        """
        raise NotImplementedError('toggle_album_tracking 仅移动端 API 客户端支持，请改用 impl="api"')

    async def get_user_profile(self, user_id: str | None = None, username: str = '') -> dict[str, Any]:
        """
        读取用户资料。user_id 为 API 端兼容参数，username 为网页端兼容参数，由另一端忽略。
        """
        raise NotImplementedError

    async def delete_comment(self, comment_id, album_id=None) -> JmApiResp:
        """
        仅移动端 API 客户端支持。删除评论。
        """
        raise NotImplementedError('delete_comment 仅移动端 API 客户端支持，请改用 impl="api"')

    async def get_favorite_tags(self) -> list[str]:
        """
        仅移动端 API 客户端支持。读取收藏标签。
        """
        raise NotImplementedError('get_favorite_tags 仅移动端 API 客户端支持，请改用 impl="api"')

    async def update_favorite_tags(self, tags: str | list[str], action: str = 'add') -> JmApiResp:
        """
        仅移动端 API 客户端支持。添加或移除收藏标签。
        """
        raise NotImplementedError('update_favorite_tags 仅移动端 API 客户端支持，请改用 impl="api"')

    async def login(self, username: str, password: str):
        raise NotImplementedError

    async def favorite_folder(self,
                              page=1,
                              order_by=JmMagicConstants.ORDER_FF_FAVORITE_TIME,
                              folder_id='0',
                              username='',
                              ) -> JmFavoritePage:
        raise NotImplementedError

    def watch_list_gen(self, page: int = 1, username: str = '') -> AsyncGenerator[JmWatchListPage, dict | None]:
        return self.do_page_iter({'username': username}, page, self.watch_list)

    def album_tracking_gen(self, page: int = 1, username: str = '') -> AsyncGenerator[JmTrackingPage, dict | None]:
        return self.do_page_iter({'username': username}, page, self.album_tracking)

    def favorite_folder_gen(self,
                            page=1,
                            order_by=JmMagicConstants.ORDER_FF_FAVORITE_TIME,
                            folder_id='0',
                            username='',
                            ) -> AsyncGenerator[JmFavoritePage, Optional[Dict]]:
        """
        见 search_gen
        """
        params = {
            'order_by': order_by,
            'folder_id': folder_id,
            'username': username,
        }

        return self.do_page_iter(params, page, self.favorite_folder)

    async def add_favorite_album(self, album_id, folder_id='0', rollback_when_mismatch: bool = True):
        raise NotImplementedError

    async def delete_favorite_album(self, album_id, folder_id='0', rollback_when_mismatch: bool = True):
        raise NotImplementedError

    async def create_favorite_folder(self, folder_name: str, username: str = ''):
        """新建收藏夹（网页端与移动端均支持）"""
        raise NotImplementedError

    async def rename_favorite_folder(self, folder_id, folder_name: str, username: str = ''):
        """重命名收藏夹（网页端与移动端均支持）"""
        raise NotImplementedError

    async def delete_favorite_folder(self, folder_id, username: str = ''):
        """删除收藏夹（网页端与移动端均支持，要求收藏夹内无漫画）"""
        raise NotImplementedError

    async def move_favorite_album(self, album_id, folder_id, username: str = ''):
        """将已收藏的漫画移动到指定收藏夹（网页端与移动端均支持，目标需为真实 FID）"""
        raise NotImplementedError

    async def get_daily(self,
                        user_id: str | None = None,
                        daily_id: str | None = None,
                        ) -> JmApiResp | JmJsonResp:
        """
        获取每日签到信息与日历打卡记录
        :param user_id: 用户ID，API 客户端默认读取当前登录用户的uid；网页端忽略
        :param daily_id: 签到活动ID，网页端可选传入以跳过首页解析；API 客户端忽略
        """
        raise NotImplementedError

    async def daily_checkin(self,
                            daily_id: str | None = None,
                            user_id: str | None = None,
                            old_step: int = 1,
                            date: str | None = None,
                            ) -> JmDailyCheckinResp:
        """
        执行每日打卡签到（异步）。
        返回 JmDailyCheckinResp 对象：
        - code=0 (或 status=0): 签到成功，msg 包含奖励信息（如金币/经验）
        - code=1 (或 status=1): 重复签到（今日已完成打卡）
        - 其余非预期错误（未登录、网络失败、活动失效等）直接抛出异常

        :param daily_id: 打卡任务ID，未提供时会自动获取
        :param user_id: 用户ID，API 客户端默认读取当前登录用户的uid；网页端忽略
        :param old_step: 网页端兼容参数，API 端忽略
        :param date: 指定补签日期，仅移动端 API 客户端支持
        :return: JmDailyCheckinResp
        """
        raise NotImplementedError

    async def album_comment(self,
                            video_id,
                            comment,
                            originator='',
                            status='true',
                            comment_id=None,
                            **kwargs,
                            ) -> JmAlbumCommentResp:
        raise NotImplementedError

    async def album_pagination(self,
                               jm_id: str,
                               page=1,
                               series=1,
                               with_ad_wcm=1,
                               need_total=True,
                               ) -> JmAlbumCommentPage:
        """
        异步获取本子评论分页。

        返回值与同步客户端一致；API 客户端忽略 series、with_ad_wcm 和 need_total。
        """
        raise NotImplementedError

    async def forum_pagination(self,
                               page=1,
                               with_ad_wcm=1,
                               ) -> JmAlbumCommentPage:
        """
        异步获取全站评论分页。

        API 客户端忽略 with_ad_wcm。
        """
        raise NotImplementedError

    async def album_pagination_gen(self,
                                   jm_id: str,
                                   page=1,
                                   series=1,
                                   with_ad_wcm=1,
                                   need_total=True,
                                   ) -> AsyncGenerator[JmAlbumCommentPage, None]:
        """异步逐页获取本子评论。"""
        first_page = True
        total = None
        while True:
            comment_page = await self.album_pagination(
                jm_id,
                page=page,
                series=series,
                with_ad_wcm=with_ad_wcm,
                need_total=need_total if first_page else False,
            )

            if first_page:
                total = comment_page.total
                first_page = False
            else:
                comment_page.total = total

            yield comment_page

            if comment_page.page_count is not None:
                if page >= comment_page.page_count:
                    break
            elif comment_page.raw_html is not None:
                # HTML 响应没有评论总数，通过分页按钮中是否存在下一页判断是否继续。
                has_next_page = any(
                    int(match.group(1)) == page + 1
                    for match in JmcomicText.pattern_html_comment_next_page.finditer(comment_page.raw_html or '')
                )
                if not has_next_page:
                    break
            elif not comment_page:
                break

            page += 1

    async def forum_pagination_gen(self,
                                   page=1,
                                   with_ad_wcm=1,
                                   ) -> AsyncGenerator[JmAlbumCommentPage, None]:
        """异步逐页获取全站评论；HTML 客户端遇到服务端重复返回的末页时停止。"""
        # API 正常通过 total 计算 page_count；HTML 客户端无 total，通过重复页识别末页。
        previous_comment_ids = None
        while True:
            comment_page = await self.forum_pagination(
                page=page,
                with_ad_wcm=with_ad_wcm,
            )
            comment_ids = tuple(comment.comment_id for comment in comment_page)
            if not comment_ids:
                break

            if comment_page.page_count is None and comment_ids == previous_comment_ids:
                break

            yield comment_page

            if comment_page.page_count is not None and page >= comment_page.page_count:
                break

            previous_comment_ids = comment_ids
            page += 1

    # -- 域名 / 缓存管理 --

    def get_domain_list(self) -> List[str]:
        raise NotImplementedError

    def set_domain_list(self, domain_list: List[str]):
        raise NotImplementedError

    def set_cache_dict(self, cache_dict: Optional[Dict]):
        raise NotImplementedError

    def get_cache_dict(self) -> Optional[Dict]:
        raise NotImplementedError

    def is_api(self) -> bool:
        """判断是否为异步 API 客户端，包含其子类。"""
        from .jm_async_client import AsyncJmApiClient
        return isinstance(self, AsyncJmApiClient) or self.client_key == AsyncJmApiClient.client_key

    def is_html(self) -> bool:
        """判断是否为异步 HTML 客户端，包含其子类。"""
        from .jm_async_client import AsyncJmHtmlClient
        return isinstance(self, AsyncJmHtmlClient) or self.client_key == AsyncJmHtmlClient.client_key

    def is_given_type(self, ctype: Type['AsyncJmcomicClient']) -> bool:
        if isinstance(self, ctype):
            return True
        if self.client_key == ctype.client_key:
            return True
        return False

    # -- 生命周期 --

    async def close(self):
        raise NotImplementedError

    async def __aenter__(self):
        await self.setup()
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        await self.close()

    async def setup(self):
        pass

    async def get_jm_image(self, img_url) -> JmImageResp:
        raise NotImplementedError

    async def _run_in_decode_executor(self, func, *args, decode_executor=None):
        import asyncio
        from .jm_runtime import JmAsyncRuntime, JmRuntime
        from .jm_task_context import JTC, bind_jm_task_context

        if decode_executor is None:
            runtime = JTC.get_runtime()
            if isinstance(runtime, JmAsyncRuntime):
                decode_executor = runtime.executor(JmRuntime.LEVEL_DECODE)

        loop = asyncio.get_running_loop()
        worker = bind_jm_task_context(func)
        future = loop.run_in_executor(decode_executor, worker, *args)
        try:
            return await asyncio.shield(future)
        except asyncio.CancelledError:
            try:
                await future
            except BaseException:
                pass
            raise

    async def get_decoded_image(self,
                                img_url: str,
                                scramble_id: Optional[int] = None,
                                decode_image: bool = True,
                                decode_executor=None,
                                ) -> Image.Image:
        """
        异步获取 JM 图片并在内存中解码，直接返回 PIL.Image 对象（不落盘）。
        解码阶段在线程池中执行，避免阻塞事件循环。
        """
        resp = await self.get_jm_image(img_url)
        resp.require_success()
        return await self._run_in_decode_executor(
            resp.to_decoded_image,
            scramble_id,
            decode_image,
            img_url,
            decode_executor=decode_executor,
        )

    async def get_decoded_image_by_detail(self,
                                          image: JmImageDetail,
                                          decode_image: bool = True,
                                          decode_executor=None,
                                          ) -> Image.Image:
        """
        异步根据 JmImageDetail 获取并在内存中解码图片，直接返回 PIL.Image 对象（不落盘）。
        """
        scramble_id = int(image.scramble_id) if image.scramble_id is not None else None
        return await self.get_decoded_image(
            image.download_url,
            scramble_id=scramble_id,
            decode_image=decode_image,
            decode_executor=decode_executor,
        )

    async def download_album_cover(self, album_id, save_path: str, size: str = '', decode_executor=None):
        img_url = JmcomicText.get_album_cover_url(album_id, size=size)
        resp = await self.get_jm_image(img_url)
        resp.require_success()
        return await self._run_in_decode_executor(
            resp.transfer_to,
            save_path,
            None,
            False,
            img_url,
            decode_executor=decode_executor,
        )
