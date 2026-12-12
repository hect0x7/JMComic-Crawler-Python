# 常用类和方法

## 下载本子/章节

```python
from jmcomic import *

# 下载id为438696的本子 (https://18comic.vip/album/438696)
download_album(438696)

# 下载章节 (https://18comic.vip/photo/438696)
download_photo(438696)

# 同时下载多个本子
download_album([123, 456, 789])

# 查看本子/章节下载位置和耗时
result: DownloadResult = download_album(123)
album: JmAlbumDetail = result.detail # detail是实体类，download_album 返回 album，download_photo 返回 photo
print(f'本子-JM{album.id}，下载保存文件夹: {album.save_path}, 下载耗时: {result.duration:.3f}秒')
# DownloadResult 里还包含大量字段，更多用法请查阅下方章节【下载返回值】
```

## 使用option定制化下载本子

如果你在下载本子时有一些定制化需求，

例如指定禁漫域名，使用代理，登录禁漫，图片格式转换等等，

那么，你可以试试看jmcomic提供的option机制

```python
from jmcomic import *

# 1. 在调用下载api前，通过创建和使用option对象，可以定制化下载行为。
# 推荐使用配置文件的方式来创建option对象，
# 你可以配置很多东西，比如代理、cookies、下载规则等等。
# 配置文件的语法参考: https://jmcomic.readthedocs.io/zh-cn/latest/option_file_syntax/
option = create_option_by_file('op.yml')  # 通过配置文件来创建option对象

# 2. 调用下载api，把option作为参数传递 
download_album(123, option)
# 也可以使用下面这种面向对象的方式，是一样的
option.download_album(123)
```

## 获取本子/章节/图片的实体类，下载图片/封面图

```python
from jmcomic import *

# 客户端
client = JmOption.default().new_jm_client()

# 本子实体类
album: JmAlbumDetail = client.get_album_detail('427413')

# 下载本子封面图，保存为 cover.png （图片后缀可指定为jpg、webp等）
client.download_album_cover('427413', './cover.png')


def fetch(photo: JmPhotoDetail):
    # 章节实体类
    photo = client.get_photo_detail(photo.photo_id, False)
    print(f'章节id: {photo.photo_id}')

    # 图片实体类
    image: JmImageDetail
    for image in photo:
        print(f'图片url: {image.img_url}')

    # 下载单个图片
    client.download_by_image_detail(image, './a.jpg')
    # 如果是已知未混淆的图片，也可以直接使用url来下载
    random_image_domain = JmModuleConfig.DOMAIN_IMAGE_LIST[0]
    client.download_image(f'https://{random_image_domain}/media/albums/416130.jpg', './a.jpg')

    # 如果不想落盘，也可以直接在内存中拿到解密后的 PIL.Image 对象（适合在线阅读/图片代理/二次转码）
    img = client.get_decoded_image_by_detail(image)
    # 或按 URL + scramble_id 直接获取内存解码图：
    # img = client.get_decoded_image(image.download_url, int(image.scramble_id))


# 多线程发起请求
multi_thread_launcher(
    iter_objs=album,
    apply_each_obj_func=fetch
)
```

## jmcomic异常处理示例

```python
from jmcomic import *

# 客户端
client = JmOption.default().new_jm_client()

# 捕获获取本子/章节详情时可能出现的异常
try:
    # 请求本子实体类
    album: JmAlbumDetail = client.get_album_detail('427413')
except MissingAlbumPhotoException as e:
    print(f'id={e.error_jmid}的本子不存在')

except AuthExpiredException as e:
    # 移动端 API 返回 401，或网页端调用收藏夹/评论等需登录接口发现会话失效时触发
    print(f'登录已失效，需要重新登录')
    client.login("zhangsan", "123")
    album = client.get_album_detail('427413')

except JsonResolveFailException as e:
    print(f'解析json失败')
    # 从e里取出响应对象
    resp = e.resp
    print(f'resp.text: {resp.text}, resp.status_code: {resp.status_code}')

except RequestRetryAllFailException as e:
    print(f'请求失败，重试次数耗尽')

except JmcomicException as e:
    # 捕获所有异常，用作兜底
    print(f'jmcomic遇到异常: {e}')

# 多线程下载时，可能出现非当前线程下载失败，抛出异常，
# 而JmDownloader有对应字段记录了这些线程发生的异常
# 使用check_exception=True参数可以使downloader主动检查是否存在下载异常
# 如果有，则当前线程会主动上抛一个PartialDownloadFailedException异常
# 该参数主要用于主动检查部分下载失败的情况，（仅对单个本子/章节 ID 生效，传入多个 ID 时不生效。多个 ID 的场景见下）
# 因为非当前线程抛出的异常（比如下载章节的线程和下载图片的线程），这些线程如果抛出异常，
# 当前线程是感知不到的，try-catch下载方法download_album不能捕获到其他线程发生的异常。
try:
    result = download_album(123, check_exception=True)
except PartialDownloadFailedException as e:
    downloader: JmDownloader = e.downloader
    print(f'下载出现部分失败, 下载失败的章节: {downloader.download_failed_photo}, 下载失败的图片: {downloader.download_failed_image}')

# 多 ID 下载不会因为某一项失败而中断，请检查 BatchResult.failed。
# 如果需要在批量失败时抛异常、重试或拿到更详细信息，建议自行封装一个批量下载方法。
result = download_album([123, 456, 789])
for album_id, error in result.failed.items():
    print(f'本子 {album_id} 下载失败: {error}')
```


## 搜索本子

```python
from jmcomic import *

client = JmOption.default().new_jm_client()

# 分页查询，search_site就是禁漫网页上的【站内搜索】
page: JmSearchPage = client.search_site(search_query='+MANA +无修正', page=1)
print(f'结果总数: {page.total}, 分页大小: {page.page_size}，页数: {page.page_count}')

# page默认的迭代方式是page.iter_id_title()，每次迭代返回 albun_id, title
for album_id, title in page:
    print(f'[{album_id}]: {title}')

# 直接搜索禁漫车号
page = client.search_site(search_query='427413')
album: JmAlbumDetail = page.single_album
print(album.tags)

# 按年份与月份筛选（双端均支持）；移动端另支持按最旧排序（ORDER_BY_OLD）
page = client.search_site(search_query='东方', year=2025, month=1, order_by=JmMagicConstants.ORDER_BY_OLD)
```

## 搜索并下载本子

```python
from jmcomic import *

option = JmOption.default()
client = option.new_jm_client()

tag = '無修正'
# 搜索标签，可以使用search_tag。
# 搜索第一页。
page: JmSearchPage = client.search_tag(tag, page=1)

aid_list = []

for aid, atitle, tag_list in page.iter_id_title_tag():  # 使用page的iter_id_title_tag迭代器
    if tag in tag_list:
        print(f'[标签/{tag}] 发现目标: [{aid}]: [{atitle}]')
        aid_list.append(aid)

download_album(aid_list, option)
```

## 获取评论

目前支持获取两种评论：

| 评论类型 | 说明 | 获取一页的方法 | 自动翻页的方法 |
| --- | --- | --- | --- |
| 本子评论 | 获取指定本子下的评论和回评 | `album_pagination` | `album_pagination_gen` |
| 全站评论 | 获取全站最新发布的评论，可通过 `comment.album_id` 知道评论来自哪个本子 | `forum_pagination` | `forum_pagination_gen` |

评论页可以直接遍历，评论对象也可以直接打印，格式为 `[评论ID] 用户（剧透）: 内容`。

### 获取本子评论

`album_pagination` 获取指定本子的一页评论。

```python
from jmcomic import JmOption, JmAlbumComment

client = JmOption.default().new_jm_client(impl='api')
page = client.album_pagination('123456')

print(f'第 {page.page_number}/{page.page_count} 页，当前页一共 {len(page)} 条主评论，整本一共 {page.total} 条主评论')
for comment in page:
    comment: JmAlbumComment # 评论是实体类
    print(
        f'评论ID: {comment.comment_id} | 用户ID: {comment.user_id} | 用户: {comment.nickname or comment.username} | '
        f'是否剧透: {comment.is_spoiler} | 点赞数: {comment.likes} | 发布时间: {comment.created_at}\n内容: {comment.content}'
    )
    for reply in comment.replies:
        reply: JmAlbumComment # 回评也是相同的实体类
        print('  └─', reply)

# 需要连续获取分页时，使用生成器：
for page in client.album_pagination_gen('123456'):
    print(f'\n第 {page.page_number} 页')
    for comment in page:
        print(comment)
```

### 获取全站评论

`forum_pagination` 获取一页全站评论。

> [!NOTE]
> html 端不提供 `total`（全部分页的主评论总数）和 `page_count`（总页数），这两个字段都为 `None`，api端则有值。

```python
page = client.forum_pagination(page=1)

print(f'第 {page.page_number}/{page.page_count} 页，当前页一共 {len(page)} 条主评论，全站一共 {page.total} 条主评论')
for comment in page:
    print(f'本子 {comment.album_id} | {comment}')

# 全站评论同样支持生成器
for page in client.forum_pagination_gen(page=1):
    print(f'\n第 {page.page_number} 页')
    for comment in page:
        print(f'本子 {comment.album_id} | {comment}')
```

### 发表评论与回复

登录后可以通过 `album_comment` 发表本子评论或回复指定评论（网页端 `JmHtmlClient` 与移动端 `JmApiClient` 均支持，统一返回 `JmAlbumCommentResp`）：

```python
# 发表主评论（需要先登录）
resp = client.album_comment('438696', '不错')
print(resp.cid, resp.msg)

# 回复指定评论（传入被回复评论的 comment_id）
reply_resp = client.album_comment('438696', '赞同', comment_id=resp.cid)
print(reply_resp.cid, reply_resp.msg)
```

## 登录

登录可以下载某些特定本子，以及访问收藏夹、签到、查看本子的收藏与点赞状态。

你可以使用配置文件或者代码来登录。下面是最常用的两种方式；各入口何时登录、登录态写到哪里、旧写法如何迁移，请看 [登录指南](./17_login.md)。


### 1、配置文件方式

下载本子时推荐使用这种方式，简单直接。

```yaml
# op.yml
auth:
  username: '你的用户名'
  password: '你的密码'
```

配置以后，使用 `option` 下载本子会自动带上登录状态：

```python
from jmcomic import create_option_by_file, download_album

option = create_option_by_file('op.yml')

# 因为配置了auth，download_album 内部会先自动登录，然后执行下载
download_album([123, 456], option)

# auth 配置实际是被这个方法调用的：option.login_with_option_auth()
# 这个方法的效果是：option全局登录，让后续创建的 client 都自动带上登录态。
# 你也可以单独调用该方法：
# 1. option全局登录
option.login_with_option_auth()

# 2. 然后，创建的 client 都自带登录状态
client = option.new_jm_client()
```

### 2、代码方式

如果不使用配置文件，也可以直接在代码中调用 `client.login()` 登录（仅对当前 `client` 生效）：

```python
from jmcomic import JmOption

option = JmOption.default()

# 创建一个新的client，此时是无登录状态的
client = option.new_jm_client()

# 仅当前 client 登录
client.login('你的用户名', '你的密码')

# 后续使用这个 client 时，就是带上登录状态的了
album = client.get_album_detail(123)
print(f'本子 {album.title}，是否收藏: {album.is_favorite}，是否点赞: {album.liked}')
```


## 获取收藏夹

可参考discussions: https://github.com/hect0x7/JMComic-Crawler-Python/discussions/235

### 一键导出全部收藏夹

下面的代码不会下载图片，只会把帐号中的全部收藏夹导出为 CSV，并生成 `favorites.zip`：

```python
from jmcomic import JmOption, FavoriteFolderExportPlugin

USERNAME = '你的禁漫帐号'
PASSWORD = '你的禁漫密码'

option = JmOption.default()
option.build_jm_client().login(USERNAME, PASSWORD)

FavoriteFolderExportPlugin(option).invoke(
    save_dir='./',
    zip_enable=True,
    zip_filepath='./favorites.zip',
)
```

### 获取并遍历收藏夹

```python
from jmcomic import *

option = JmOption.default()
client = option.new_jm_client()
client.login('用户名', '密码')  # 也可以在 option.yml 中配置 auth

# 遍历全部收藏的所有页
for page in client.favorite_folder_gen():  # 如果你只想获取特定收藏夹，需要添加folder_id参数
    # 遍历每页结果
    for aid, atitle in page.iter_id_title():
        # aid: 本子的album_id
        # atitle: 本子的名称
        print(aid)
    # 打印当前帐号的所有收藏夹信息
    for folder_id, folder_name in page.iter_folder_id_name():
        print(f'收藏夹id: {folder_id}, 收藏夹名称: {folder_name}')

# 获取特定收藏夹的单页，使用favorite_folder方法
# order_by 支持:
#   JmMagicConstants.ORDER_FF_FAVORITE_TIME: 按收藏时间倒序（默认）
#   JmMagicConstants.ORDER_FF_UPDATE_TIME:   按漫画更新时间倒序
page = client.favorite_folder(page=1,
                              order_by=JmMagicConstants.ORDER_FF_FAVORITE_TIME,
                              folder_id='0'  # 收藏夹id
                              )
```

### 添加与取消收藏

支持直接通过本子 ID（数字、数字字符串或 `JM` 前缀）添加或取消收藏：

```python
# 把本子加入默认收藏
client.add_favorite_album('438696')

# 把本子直接加入指定收藏夹（传入真实收藏夹 FID）
client.add_favorite_album('438696', folder_id='你的收藏夹FID')

# 从收藏夹移除本子
client.delete_favorite_album('438696')
```

### 收藏夹管理（新建 / 改名 / 移动 / 删除）

网页端与移动端客户端均支持完整的收藏夹管理操作（需先登录；网页端若复用 cookies 未调 `login()`，可额外传入 `username`）：

```python
# 1. 新建收藏夹（创建接口不返回 FID，可随后查 favorite_folder 获取）
client.create_favorite_folder('想看的本子')

# 查询刚刚创建的收藏夹 FID
page = client.favorite_folder(page=1)
fid = next(fid for fid, name in page.iter_folder_id_name() if name == '想看的本子')

# 2. 重命名收藏夹
client.rename_favorite_folder(fid, '待下载')

# 3. 将已收藏的本子移动到指定收藏夹（目标必须是真实 FID，服务端不接受 '0'）
client.move_favorite_album('438696', fid)

# 4. 删除空收藏夹（服务端要求收藏夹内无漫画，需先移出或取消收藏夹内本子）
client.delete_favorite_album('438696')
client.delete_favorite_folder(fid)
```

## 每日签到与打卡日历

```python
from jmcomic import *

client = JmOption.default().build_jm_client()

# 先登录（打卡和获取签到日历都需要登录）
client.login('你的用户名', '你的密码')  # 也支持在 option.yml 中配置 auth

# 获取当月每日签到与打卡日历信息（包含已签到、漏签等个人签到记录）
daily_resp = client.get_daily()
# 不同客户端实现的返回值不一样，不好统一，因此具体json格式请查看 get_daily() 的方法注释。
print(daily_resp)

# 执行今日签到打卡
try:
    checkin_resp: JmDailyCheckinResp = client.daily_checkin()
    # code: [0]-签到成功，[1]-今日重复签到，其余失败情况会直接抛出异常。
    if checkin_resp.code == 0:
        print(f'签到成功: {checkin_resp.msg}')
    elif checkin_resp.code == 1:
        print(f'今日重复签到: {checkin_resp.msg}')
except JmcomicException as e:
    print(f'签到失败: {e}')

# 移动端另支持按日期补签（网页端不支持 date 参数）
# checkin_resp = client.daily_checkin(date='2026-12-01')
```

## 点赞、观看历史、追更与个人资料

登录后，除收藏夹与签到外，还可以通过 `client` 直接使用以下常用账号能力（同步与异步均支持）：

```python
from jmcomic import *

client = JmOption.default().new_jm_client()
client.login('你的用户名', '你的密码')

# --- 只读查询（可直接运行，不会修改账号状态） ---

# 查看观看历史（支持 watch_list_gen 自动翻页）
history_page: JmWatchListPage = client.watch_list(page=1)
for aid, title in history_page:
    print(aid, title)

# 查看追更列表（支持 album_tracking_gen 自动翻页）
tracking_page: JmTrackingPage = client.album_tracking(page=1)

# 查看个人资料（只读，自动剔除密码字段；两端返回字段以各自站点为准）
profile: dict = client.get_user_profile()

# 仅移动端 API 支持的只读查询：查询系列作品追更状态（单本固定返回 False）、查看收藏标签
# tracked: bool = client.is_album_tracked('427413')
# tags: list = client.get_favorite_tags()

# --- 写操作（会修改账号状态，按需取消注释调用） ---
# client.like_album('427413')                                  # 本子点赞
# client.delete_watch_list('427413')                           # 移除观看历史
# client.toggle_album_tracking('427413')                       # 切换追更（仅移动端 API）
# client.update_favorite_tags('純愛', action='add')            # 收藏/移除标签（仅移动端 API）
# client.delete_comment(comment_id='123456', album_id='427413')  # 删除评论（仅移动端 API）
```

## 分类 / 排行榜

禁漫的分类是一个和搜索有些类似的功能。

搜索是按某一条件进行过滤。

分类没有过滤，就是把某一类别（category）下的本子全都调出来。

禁漫的排行榜就是分类的一种形式

`categories_filter` 在网页端和移动端都可以传入 `sub_category` 筛选副分类。

> `JmMagicConstants.SUB_NO_MOSAIC`（`no_mosaic`）对应「禁漫去码」。在官方 APP 2.1.15 中，同人、单本和短篇分类加上此条件后，首页结果仍与主分类相同。需要按「禁漫去码」筛选时，建议使用网页端（`impl='html'`）。

下面演示如何调用分类接口。

```python
from jmcomic import *

# 创建客户端
op = JmOption.default()
cl = op.new_jm_client()

# 调用分类接口
# 根据下面的参数，这个调用的意义就是：
# 在全部分类下，选择所有时间范围，按观看数排序后，获取第一页的本子
# 网页端与移动端均支持传入 sub_category 筛选副分类（如 category=CATEGORY_DOUJIN, sub_category=SUB_DOUJIN_CHINESE）
page: JmCategoryPage = cl.categories_filter(
    page=1,
    time=JmMagicConstants.TIME_ALL,  # 时间选择全部，具体可以写什么请见JmMagicConstants
    category=JmMagicConstants.CATEGORY_ALL,  # 分类选择全部，具体可以写什么请见JmMagicConstants
    order_by=JmMagicConstants.ORDER_BY_VIEW,  # 按照观看数排序，具体可以写什么请见JmMagicConstants
)

# 月排行，底层实现也是调的categories_filter
page: JmCategoryPage = cl.month_ranking(1)
# 周排行
page: JmCategoryPage = cl.week_ranking(1)

# 循环获取分页，使用 cl.categories_filter_gen
# 基础用法：简单的 for 循环
for page in cl.categories_filter_gen(page=1, # 起始页码
                                     # 下面是分类参数
                                     time=JmMagicConstants.TIME_WEEK,
                                     category=JmMagicConstants.CATEGORY_ALL,
                                     order_by=JmMagicConstants.ORDER_BY_VIEW,
                                     ):
    for aid, atitle in page:
        print(aid, atitle)

# 高级用法：使用 generator 的 send() 方法在遍历中途动态修改查询条件
# 注意：必须用 while 循环手动接收 send() 的返回值，避免在 for 循环内调用 send() 跳过分页
generator = cl.categories_filter_gen(page=1, time=JmMagicConstants.TIME_WEEK)
try:
    page = next(generator)  # 预先启动生成器
    while True:
        # 打印第一页
        for aid, atitle in page:
            print(aid, atitle)
        
        # 假设我们只想看前一页，下一页想换一个排序方式
        # 调用 send 传入包含新参数的 dict 即可覆盖原来的查询条件
        page = generator.send({"order_by": JmMagicConstants.ORDER_BY_LATEST})
except StopIteration:
    pass

```

## 每周必看、连载更新与热门发现

除常规分类与排行榜外，`client` 还支持直接拉取禁漫的官方专题与日常发现内容（同步与异步均支持）：

```python
from jmcomic import *

client = JmOption.default().new_jm_client()

# 1. 每周必看（注意与按近7天观看量排行的 week_ranking 周榜区分）
week_info = client.get_week()  # 获取全部期数（categories）与分栏（type: manga / another）
latest_week: JmWeekPage = client.week_filter(week_type=JmMagicConstants.WEEK_TYPE_MANGA)
for aid, title in latest_week:
    print(aid, title)

# 2. 每周连载更新（date='0' 为已完结，'1'~'7' 为周一至周日；ser_type 可选 all / manga / hanman）
ser_page: JmSerializationPage = client.serialization(
    date=JmMagicConstants.SERIALIZATION_DATE_FINISHED,
    ser_type=JmMagicConstants.SERIALIZATION_TYPE_ALL,
    page=1,
)

# 3. 热门搜索标签与最新更新
hot_words: list = client.hot_tags()
latest_page: JmSearchPage = client.latest(page=1)

# 4. 以下仅移动端 API 支持：实时分类目录与随机推荐
categories_meta: dict = client.get_categories()
recommend_page: JmSearchPage = client.random_recommend()
```

## 高级搜索（分类/副分类）

禁漫网页端的搜索除了常规条件，还支持【分类】和【副分类】的搜索。

在任一搜索页面，你会看到本子图的右上方有两个标签。左边的是【分类】，右边的是【副分类】。

下面演示代码如何编写。

* **注意！！禁漫移动端没有提供如下功能，以下代码仅对网页端生效。**

```python
# 在编写代码前，建议先熟悉禁漫网页的搜本功能，下面的代码都是对照网页编写的。
# 网页搜索示例：https://18comic.vip/search/photos/doujin/sub/CG?main_tag=0&search_query=mana&page=1&o=mr&t=a

from jmcomic import *

op = create_option_by_file('op.yml')
# 创建网页端client
html_cl = op.new_jm_client(impl='html')

# 使用站内搜索，指定【分类】和【副分类】
# 分类 = JmMagicConstants.CATEGORY_DOUJIN = 同人本
# 副分类 = JmMagicConstants.SUB_DOUJIN_CG = CG本
# 实际URL：https://18comic.vip/search/photos/doujin/sub/CG?main_tag=0&search_query=mana&page=1&o=mr&t=a
page = html_cl.search_site(search_query='mana',
                           category=JmMagicConstants.CATEGORY_DOUJIN,
                           sub_category=JmMagicConstants.SUB_DOUJIN_CG,
                           page=1,
                           )
# 打印page内容
for aid, atitle in page.iter_id_title():
    print(aid, atitle)

# 循环获取分页
for page in html_cl.search_gen(search_query='mana',
                               category=JmMagicConstants.CATEGORY_DOUJIN,
                               sub_category=JmMagicConstants.SUB_DOUJIN_CG,
                               page=1,  # 起始页码
                               ):
    # 打印page内容
    for aid, atitle in page.iter_id_title():
        print(aid, atitle)

# 高级用法：使用 generator 的 send() 方法进行手动翻页或修改查询条件
generator = html_cl.search_gen('mana')
try:
    page = next(generator)
    while True:
        for aid, atitle in page.iter_id_title():
            print(aid, atitle)
        
        # 可直接动态传参改变搜索条件，例如下一页换成搜索 'nana'
        page = generator.send({"search_query": 'nana'})
except StopIteration:
    pass
```


## 手动创建Client

```python
# 默认的使用方式是先创建option，option封装了所有配置，然后由option.new_jm_client() 创建客户端client，使用client可以访问禁漫接口

# 下面演示直接构造client的方式
from jmcomic import *

"""
创建JM客户端

:param postman: 负责实现HTTP请求的对象，持有cookies、headers、proxies等信息
:param domain_list: 禁漫域名
:param retry_times: 重试次数
"""

# 网页端
cl = JmHtmlClient(
    postman=JmModuleConfig.new_postman(),
    domain_list=['18comic.vip'],
    retry_times=1
)

# API端（APP）
cl = JmApiClient(
    postman=JmModuleConfig.new_postman(),
    domain_list=JmModuleConfig.DOMAIN_API_LIST,
    retry_times=1
)
```


## 取消下载

> 如果你想中途取消下载，最简单粗暴的方式是直接杀死进程，比如 `ctrl+c`，关闭终端窗口 等
> 
> 但是在 GUI、Web服务这类场景里，就不适合这么关闭。 
> 
> 于是，jmcomic 提供了一种优雅停止的写法，可以使用 `DownloadControl` 这个类。
> 
> 这种写法更加可控：
> 
> - **不影响主程序**：只停当前下载，GUI 界面或 Web 服务依然正常运作。
> - **多任务统一取消**：多个本子一起下载时，可以被统一取消。
> - **可携带取消理由**：调用 `cancel()` 传入的原因可以直接捕获，方便做提示和日志。

写法就两步：

1. 创建 DownloadControl 对象，传入任务上下文
2. 调用 DownloadControl 类的 cancel() 方法

```python
from threading import Thread
from time import sleep
from jmcomic import DownloadCancelledException, DownloadControl, download_album, jm_task_context

# 创建取消控制器
my_control = DownloadControl()

def run_download():
    try:
        # 使用 with jm_task_context 创建任务上下文，并传入 control 参数
        with jm_task_context(control=my_control):
            # 支持传入单个本子或多个本子列表；多本子时中途取消会统一停止
            download_album(['123456', '789012', '345678'])
    except DownloadCancelledException as e:
        print(f'下载已取消: {e.reason}')
        # 可直接从异常对象读取已完成成果与未完成的 ID
        print(f'已完成本子: {[res.album.id for res in e.completed_results]}')
        print(f'未完成本子: {e.unfinished_ids}')

# 使用单独的下载线程执行下载
# 主线程负责取消
t = Thread(target=run_download)
t.start()

# 模拟一段时间后，需要取消下载
sleep(2)
# 可以传入取消原因，下载线程可通过上面的 e.reason 获取
my_control.cancel("不想要了，取消掉吧") 
# 等待下载线程结束
t.join()
```

### 进阶：连用取消控制、共享线程池与任务上下文

若需同时**控制取消**、**限制并发（共享线程池）**与**绑定任务ID（日志追踪）**，使用 Python 原生复合 `with` 语法即可：

```python
from threading import Thread
from time import sleep
from jmcomic import (
    download_album,
    DownloadCancelledException,
    DownloadControl,
    JmSyncRuntime,
    jm_task_context,
)

# 1. 创建取消控制器
control = DownloadControl()

def run_download():
    try:
        # 2. 复合使用三项功能：
        #    - JmSyncRuntime: 管理并发线程池，退出 with 作用域自动关闭并回收所有线程
        #    - jm_task_context: 绑定取消控制器 control 与业务追踪字段 task_id 到当前调用栈
        with JmSyncRuntime(image_workers=10) as rt, jm_task_context(control=control, task_id='task_001'):
            download_album(['123456', '789012'])
    except DownloadCancelledException as e:
        print(f'下载已取消: {e.reason}')
        print(f'已完成本子: {[res.album.id for res in e.completed_results]}')
        print(f'未完成本子: {e.unfinished_ids}')

# 在子线程中执行下载任务
t = Thread(target=run_download)
t.start()

# 模拟 2 秒后外部触发取消
sleep(2)
control.cancel("用户主动取消下载")
t.join()
```

## 下载返回值

`download_album` 和 `download_photo` 下载完成后，单个 ID 返回 `DownloadResult`，多个 ID 返回 `BatchResult`。

从 `DownloadResult` 的 `detail` 字段可以取得下载的本子/章节的实体类：

```python
from jmcomic import download_album, download_photo

# 下载本子；result.detail 是本子实体
result = download_album('123')
album = result.detail
print(f'本子实体: {album}')

# 下载章节；result.detail 是章节实体
result = download_photo('456')
photo = result.detail
print(f'章节实体: {photo}')
```

### 获取保存路径和耗时

下载完成后，你通常会关心两件事：文件保存在哪里，以及哪一步比较慢。下表介绍获取方法。

| 对象 | `save_path` | `duration`（单位-秒）                                |
| --- | --- |------------------------------------------------------|
| 下载结果 `result` | 通过 `result.detail.save_path` 查看 | 从调用下载方法到返回，你总共等了多久                 |
| 本子 `album` | 本子根目录 | 下载这个本子花了多久。包含获取详情、下载章节和插件   |
| 章节 `photo` | 章节图片目录 | 下载这个章节花了多久。包含获取详情、下载图片和插件   |
| 图片 `image` | 图片文件路径 | 下载这张图片花了多久。包含检查缓存、下载、保存和插件 |

> [!NOTE]
> 一次本子下载可能同时处理多个章节，一个章节也可能同时处理多张图片。因此，把所有章节或图片的耗时相加，不会得到本子的耗时，这是正常现象。


<details markdown="1">
<summary>完整示例：查看路径、耗时和缓存状态</summary>

```python
from jmcomic import download_album

result = download_album('123')
album = result.detail

# result.duration 是调用下载方法后总共等待的时间
print(f'本子目录: {album.save_path}，总共等待: {result.duration:.2f} 秒')
print(f'下载本子用了: {album.duration:.2f} 秒')

for photo in album:
    # 查看每个章节的保存目录和处理耗时
    print(f'章节 {photo.id} 目录: {photo.save_path}，耗时: {photo.duration:.2f} 秒')

    for image in photo:
        # exists 和 cache 都为 True，表示满足缓存复用条件
        not_download = image.exists and image.cache
        print(
            f'图片 {image.filename} 路径: {image.save_path}，'
            f'耗时: {image.duration:.2f} 秒，是否因存在而跳过下载: {not_download}'
        )
```

`not_download` 为 `True`，表示目标图片原本存在并且允许使用缓存。

</details>

### 使用 `manifest` 获取结果文件

相比于遍历实体类， `manifest` 提供了更直接的写法，适合场景：直接取得全部图片路径，以及取得**额外产物**（由插件/Feature产出的 PDF、ZIP、长图）

| 想要什么                                   | 推荐写法 |
|--------------------------------------------| --- |
| 查看某张图片的路径、耗时和缓存状态         | 遍历实体，读取 `image.save_path` 等字段 |
| 直接获取所有图片路径（包含命中缓存的图片） | 用`manifest`，`result.manifest.image_filepath_list` |
| 额外产物（PDF、ZIP 或长图）                | 用`manifest`，`result.manifest.get_export_filepath_list('文件后缀')` |

<details markdown="1">
<summary>完整示例：获取图片和导出文件</summary>

```python
from jmcomic import Feature, download_album

# 下载本子，并使用内置 Feature 导出 PDF、ZIP 和长图
result = download_album(
    '123',
    extra=Feature.export_pdf + Feature.export_zip + Feature.export_long_img,
)

# 本次成功下载或直接复用的图片路径
print('图片文件:', result.manifest.image_filepath_list)

# 插件导出的文件按后缀查询，后缀前面的点可以省略
pdf_filepath_list = result.manifest.get_export_filepath_list('pdf')
zip_filepath_list = result.manifest.get_export_filepath_list('.zip')
png_filepath_list = result.manifest.get_export_filepath_list('png')

print('PDF 文件:', pdf_filepath_list)
print('ZIP 文件:', zip_filepath_list)
print('长图导出文件:', png_filepath_list)
```

</details>

### 批量下载的返回值

传入多个 ID 时，返回值是 `BatchResult`，通过这个对象可以取得成功和失败的下载结果：

<details markdown="1">
<summary>完整示例：处理批量下载结果</summary>

```python
from jmcomic import download_album, DownloadResult

# 同时下载多个本子
batch_result = download_album(['123', '456', '789'])

# BatchResult 按输入顺序保存成功结果，直接遍历只遍历成功结果；也支持 batch_result['123'] 按车号检索
for result in batch_result:
    result: DownloadResult
    # result 的用法同上    
    album = result.detail
    print(f'JM{album.id} 下载到: {album.save_path}')

# failed 负责存放失败的下载结果，类型是dict
# key是下载失败的 ID，value是记录失败原因的异常对象
for album_id, error in batch_result.failed.items():
    print(f'JM{album_id} 下载失败: {error}')

# total 是实际处理的不同 ID 数量，重复 ID 不会重复下载
print('任务总数:', batch_result.total)
print('是否全部成功:', batch_result.all_succeeded)
```

</details>

---


### 速查表

| 你的需求 | 推荐写法 |
| --- | --- |
| 查看本子或章节信息 | `result.detail` |
| 查看本子或章节目录 | `result.detail.save_path` |
| 查看单张图片路径和状态 | 遍历实体后读取 `image.save_path` 等字段 |
| 查看图片或章节失败原因 | 捕获 `PartialDownloadFailedException` 后，读取 `e.downloader.download_failed_image` / `download_failed_photo`；列表元素为 `(实体, 异常)` |
| 获取本次成功图片路径列表 | `result.manifest.image_filepath_list` |
| 获取已登记的导出文件路径 | `result.manifest.get_export_filepath_list('后缀')` |
| 查看单个 ID 下载的完整时间 | `result.duration` |
| 定位本子、章节或图片的内部处理慢点 | 对应实体的 `duration` |
| 检查批量下载失败项 | `batch_result.failed` |
| 实时监听单图下载失败 | 继承 `JmDownloader` / `JmAsyncDownloader` 并覆写 `on_image_failed(self, image, error)`（异步需 `async def`） |
| 仅计算图片路径不建目录 | `option.decide_image_filepath(image, ensure_exists=False)` |
| 开启图片原子写盘防坏图 | 设置 `JmModuleConfig.FLAG_ATOMIC_SAVE_IMAGE = True`（默认 `False`） |

<details markdown="1">
<summary>兼容旧版本的返回值解包写法</summary>

旧代码可能会把返回值直接解包成两个变量，这种写法仍然可以继续使用：

```python
from jmcomic import download_album

result = download_album('123')

# 旧写法：第一个变量是本子实体，第二个变量是下载器
album, downloader = result

# 新代码更推荐直接通过 result.detail 读取本子实体
assert album is result.detail
```

</details>
