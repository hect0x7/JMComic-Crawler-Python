# 异步使用指南

> [!TIP]
> 关于`async`和`sync`版本的性能对比可以查看 → [actions-benchmark](https://github.com/hect0x7/JMComic-Crawler-Python/actions/workflows/benchmark.yml)
>
> 简单来说，下载场景`async`**快10%↑**，纯查询无下载场景`async`**快30%↑**

本章节介绍项目中提供的异步接口。章节结构与 `0_common_usage.md` 基本对应，可作为从同步迁移到异步代码的对照参考。

---

## 1. 异步下载本子/章节

你可以直接使用以下方法来进行异步下载：

```python
import asyncio
import jmcomic

async def main():
    # 异步下载单个本子
    result = await jmcomic.download_album_async('438696')
    print(result.detail.save_path)
    # 返回的 downloader 已释放网络连接和线程池，只用于读取下载结果
    print(result.downloader.download_failed_image)
    
    # 异步下载单章节
    await jmcomic.download_photo_async('438696')
    
    # 批量异步下载（直接传递包含 ID 的列表或迭代器即可，内部会自动同时下载）
    await jmcomic.download_album_async(['123', '456'])

if __name__ == '__main__':
    asyncio.run(main())
```

## 2. 使用 Option 定制化异步下载

和同步版本一样，你可以配合 `option` 对象来定制网络请求、代理、下载路径、登录账号（`auth`）等：

```python
import asyncio
from jmcomic import create_option_by_file, download_album_async

async def main():
    # 通过配置文件来创建option对象
    option = create_option_by_file('op.yml')
    
    # 调用异步下载 api，把 option 作为参数传递 
    await download_album_async(123, option)

asyncio.run(main())
```

## 3. 异步获取实体类，并发请求

### 💡 关于 async with 和自动初始化

当你使用异步client时，推荐直接搭配 `async with` 上下文管理器来使用：

```python
# 推荐用法，离开代码块时会自动清理并断开连接
async with JmOption.default().new_jm_async_client() as cl:
    album = await cl.get_album_detail(123)

# 另外一种用法，单独使用client
cl = JmOption.default().new_jm_async_client()
try:
    album = await cl.get_album_detail(123)
finally:
    await cl.close()
```

`async with` 和单独使用client都会自动初始化，区别主要在初始化时机和生命周期管理：

| 对比项 | 使用 `async with` | 单独使用client                            |
| --- | --- |-------------------------------------------|
| 初始化时机 | 进入 `async with` 作用域时自动初始化 | 第一次发起真实请求前自动初始化            |
| 初始化内容 | 自动完成域名解析、联通性检查等必要工作 | 同左                                      |
| 初始化次数 | 只初始化一次 | 同左                                      |
| 连接清理 | 离开作用域时自动安全释放连接 | 使用完成后必须显式调用 `await cl.close()` |
| 推荐场景 | 推荐用于一般请求和下载任务 | 需要自行控制客户端生命周期时使用          |

两种写法都不需要手动调用初始化方法；如果单独使用客户端，请通过 `try/finally` 确保连接一定会被关闭。


---

### 并发请求示例

使用 `asyncio.gather` 可以并发执行网络请求：

```python
import asyncio
from jmcomic import JmOption, AsyncJmApiClient

async def main():
    op = JmOption.default()
    
    # 同步获取客户端对象，并通过上下文管理器自动管理生命周期
    async with op.new_jm_async_client() as cl:
        # 示例：使用 async 并发获取本子详情
        album_id_list = [123, 456]
        album_list = await asyncio.gather(
            *(cl.get_album_detail(aid) for aid in album_id_list)
        )
        
        # 打印结果
        for aid, album in zip(album_id_list, album_list):
            print(f'[JM{aid}] 本子详情: {album}')

asyncio.run(main())
```

### 异步纯内存解码图片

如果希望直接拿到解密后的 `PIL.Image` 对象而不写入磁盘（例如在线阅读或图片代理服务），可以调用 `get_decoded_image_by_detail` 或 `get_decoded_image`：

```python
import asyncio
from jmcomic import JmOption

async def main():
    async with JmOption.default().new_jm_async_client() as cl:
        photo = await cl.get_photo_detail('422866', False)
        image = photo[0]
        # 返回解密后的 PIL.Image（自动跳过 .gif 与免解密图）
        img = await cl.get_decoded_image_by_detail(image)
        print(img.size, img.mode)
        img.close()

asyncio.run(main())
```

## 4. 异步异常处理示例

异步调用的异常机制与同步完全一致，同样可以通过捕获 `JmcomicException` 及各类派生异常进行处理：

```python
import asyncio
from jmcomic import JmOption, MissingAlbumPhotoException, AuthExpiredException, JsonResolveFailException, RequestRetryAllFailException, JmcomicException

async def main():
    option = JmOption.default()
    async with option.new_jm_async_client() as cl:
        try:
            album = await cl.get_album_detail('99999999')
        except MissingAlbumPhotoException as e:
            print(f'id={e.error_jmid}的本子不存在')
        except AuthExpiredException:
            # 移动端 API 返回 401，或网页端调用收藏夹/评论等需登录接口发现会话失效时触发
            print('登录已失效，需要重新登录')
            # 配置了 option.auth 账号密码时，可直接原地刷新当前长驻客户端
            # await option.login_with_option_auth_async(force=True, client=cl)
        except JsonResolveFailException as e:
            print(f'解析json失败: {e.resp.status_code}')
        except RequestRetryAllFailException:
            print(f'请求失败，重试次数耗尽')
        except JmcomicException as e:
            print(f'遇到异常: {e}')

asyncio.run(main())
```

## 5. 异步搜索本子

由于搜索结果通常有多页，推荐使用 `search_gen` 异步生成器。配合 `async for`，客户端会自动处理翻页逻辑并逐页获取数据：

```python
import asyncio
from jmcomic import JmOption

async def main():
    async with JmOption.default().new_jm_async_client() as cl:
        # async for 会帮你自动加载下一页，一页一页往下搜
        async for page in cl.search_gen('+MANA +无修正'):
            print(f'当前获取到了第 {page.page_number} 页，本页数据量: {len(page)}，总数量: {page.total}')
            
            for album_id, title in page.iter_id_title():
                print(f'[{album_id}]: {title}')

asyncio.run(main())
```

如果只需要第一页的数据，依然可以直接调用基础的 `await cl.search(...)` 方法。

## 6. 异步获取收藏夹

获取收藏夹的用法和搜索非常像，同样支持使用异步生成器 `favorite_folder_gen` 自动翻页获取整个收藏夹的内容：

```python
import asyncio
from jmcomic import JmOption

async def main():
    async with JmOption.default().new_jm_async_client() as cl:
        # 局部登录：仅当前 cl 生效
        await cl.login('你的用户名', '你的密码')

        # 使用 async for 遍历整个收藏夹的所有页
        async for page in cl.favorite_folder_gen(folder_id='0'):
            # 遍历本页的所有本子
            for aid, atitle in page.iter_id_title():
                print(aid, atitle)
                
            # 同时支持获取当前账号下的所有收藏夹目录信息
            for folder_id, folder_name in page.iter_folder_id_name():
                print(f'收藏夹id: {folder_id}, 名称: {folder_name}')

        # 异步添加、移动或取消收藏，以及管理收藏夹（网页端与移动端均支持）
        await cl.create_favorite_folder('想看的本子')
        page = await cl.favorite_folder(page=1)
        fid = next(fid for fid, name in page.iter_folder_id_name() if name == '想看的本子')
        await cl.rename_favorite_folder(fid, '待下载')
        await cl.add_favorite_album('438696', folder_id=fid)
        await cl.move_favorite_album('438696', fid)
        await cl.delete_favorite_album('438696')
        await cl.delete_favorite_folder(fid)

        # 异步发表评论与回复（网页端与移动端统一返回 JmAlbumCommentResp）
        cmt = await cl.album_comment('438696', '不错')
        print(cmt.cid, cmt.msg)

asyncio.run(main())
```

## 7. 异步每日签到与打卡日历

登录后可以查询打卡日历，并执行今日签到：

```python
import asyncio
from jmcomic import JmOption, JmcomicException

async def main():
    async with JmOption.default().new_jm_async_client() as cl:
        await cl.login('你的用户名', '你的密码')
        daily = await cl.get_daily()
        print(daily.res_data)  # 移动端返回的打卡日历数据

        try:
            result = await cl.daily_checkin()
            if result.code == 0:
                print(f'签到成功: {result.msg}')
            elif result.code == 1:
                print(f'今日已签到: {result.msg}')
        except JmcomicException as e:
            print(f'签到失败: {e}')

        # 移动端另支持按日期补签：await cl.daily_checkin(date='2026-12-01')
        # 其余账号与互动能力（like_album / watch_list / delete_watch_list / album_tracking /
        # get_user_profile，以及仅移动端支持的 is_album_tracked / toggle_album_tracking /
        # delete_comment / get_favorite_tags / update_favorite_tags）均提供同名异步方法；
        # 其中 is_album_tracked 仅针对系列作品生效，单本加入追更列表后该接口仍返回 False。

asyncio.run(main())
```

## 8. 异步分类 / 排行榜

分类和排行榜本质上都是过滤请求，可以使用 `categories_filter` 获取单页，或使用
`categories_filter_gen` 异步生成器自动翻页。

```python
import asyncio
from jmcomic import JmMagicConstants, JmOption

async def main():
    async with JmOption.default().new_jm_async_client() as cl:
        # 获取全部时间、全部分类下，按观看数排序的第一页本子
        page = await cl.categories_filter(
            page=1,
            time=JmMagicConstants.TIME_ALL,
            category=JmMagicConstants.CATEGORY_ALL,
            order_by=JmMagicConstants.ORDER_BY_VIEW,
        )
        
        for aid, atitle in page:
            print(aid, atitle)

        async for page in cl.categories_filter_gen(
            time=JmMagicConstants.TIME_ALL,
            category=JmMagicConstants.CATEGORY_ALL,
            order_by=JmMagicConstants.ORDER_BY_VIEW,
        ):
            print(f'当前获取到了第 {page.page_number} 页，本页数据量: {len(page)}')

asyncio.run(main())
```

### 异步每周必看、连载更新与热门发现

每周必看、每周连载更新、热门标签、最新更新与移动端随机推荐/实时分类目录同样提供独立异步接口，无需遍历全部分类即可直接调用：

```python
import asyncio
from jmcomic import JmMagicConstants, JmOption

async def main():
    async with JmOption.default().new_jm_async_client() as cl:
        week_info = await cl.get_week()
        week_page = await cl.week_filter(week_type=JmMagicConstants.WEEK_TYPE_MANGA)
        ser_page = await cl.serialization(date=JmMagicConstants.SERIALIZATION_DATE_FINISHED)
        hot_tags = await cl.hot_tags()
        latest_page = await cl.latest(page=1)

asyncio.run(main())
```

## 9. 关于 `async_impl` 配置

> [!IMPORTANT]
> 仅仅在 `option.yml` 中增加配置**并不能**让代码自动变成异步，你必须要在代码中改为调用 `_async` 相关方法（如上文所示）。

`async_impl` 配置和 `impl`类似，同样决定 async 底层走 `网页端` 还是 `APP端`。

```yaml
client:
  impl: html
  # 异步客户端实现，默认 null，无需配置（会自动映射上面的 impl）
  # 也可显式指定 async_api 或 async_html
  async_impl: null
```


如果你配置过 `impl`字段，可以不配置 `async_impl`，因为`async_impl`会映射`impl`配置项。

比如你配置了 `impl: html`，然后你代码使用 async api，async底层使用的就是 `async_html` 的client。`impl=api`同理。

如果你需要`async_impl`和`impl`使用不同值，可以通过代码来控制，不走配置

```python
import asyncio
from jmcomic import JmOption, download_album_async


async def main():
    # 下载场景
    option = JmOption.default()
    option.client.async_impl = 'async_html'  # 写 'html' 也可以
    await download_album_async(123, option)

    # 使用底层 client 场景
    async with JmOption.default().new_jm_async_client(impl='async_html') as cl:  # 写 'html' 也可以
        album = await cl.get_album_detail(123)
        print(album.title)


asyncio.run(main())
```

## 10. 下载返回值

用法与同步版本完全一致，返回的 `DownloadResult` 包含了本子实体、保存路径、耗时以及下载清单（`manifest`）等专属字段：

```python
import asyncio
import jmcomic


async def main():
    result = await jmcomic.download_album_async('438696')
    album = result.detail

    # 1. 实体与保存路径
    print(f'本子: JM{album.id} - {album.title}')
    print(f'保存目录: {album.save_path}')

    # 2. 耗时统计（单位：秒）
    print(f'总耗时: {result.duration:.3f} 秒, 本子处理耗时: {album.duration:.3f} 秒')

    # 3. 下载清单 manifest
    manifest = result.manifest
    print(f'全部本子图片的磁盘路径: {manifest.image_filepath_list}')


asyncio.run(main())
```

## 11. 取消下载

下面示例代码模拟了一个 GUI 场景中，有两个按钮，一个开始下载，一个取消下载，基于 `DownloadControl` 实现。

```python
import asyncio
from jmcomic import DownloadCancelledException, DownloadControl, download_album_async, jm_task_context

# 界面持有的当前下载控制器与任务
current_control = None
current_task = None


# 按钮 1：点击【开始下载】
def on_btn_download_click(album_id: str) -> asyncio.Task:
    global current_control, current_task
    control = DownloadControl()
    current_control = control

    async def _run():
        try:
            with jm_task_context(control=control):
                await download_album_async(album_id)
        except DownloadCancelledException as e:
            print(f'[UI 提示] 下载已取消: {e.reason}')

    current_task = asyncio.create_task(_run())
    return current_task


# 按钮 2：点击【取消下载】
def on_btn_cancel_click():
    if current_control:
        current_control.cancel("用户点击了界面的取消按钮")


async def main():
    # 模拟用户点击【开始下载】
    task = on_btn_download_click('123456')

    # 模拟用户在界面等待一段时间后，点击了【取消下载】
    await asyncio.sleep(2)
    on_btn_cancel_click()

    # 等待下载任务响应取消并安全收尾
    await task


asyncio.run(main())
```
