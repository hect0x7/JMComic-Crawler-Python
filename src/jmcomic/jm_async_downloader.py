"""
异步下载器 —— 对齐 sync JmDownloader

设计原则：
- 继承 BaseDownloader，复用回调体系（before_album/after_album 等）和 plugin 调用
- 下载 IO（asyncio）与 CPU 解密（ThreadPoolExecutor）流水线化
- 通过 asyncio.Semaphore 控制并发
"""
from __future__ import annotations

import asyncio
import os
from concurrent.futures import ThreadPoolExecutor
from functools import partial

from .jm_config import JmModuleConfig, jm_log
from .jm_downloader import BaseDownloader, DownloadCallback, record_download_duration
from .jm_entity import JmAlbumDetail, JmPhotoDetail, JmImageDetail
from .jm_exception import DownloadCancelledException
from .jm_option import JmOption
from .jm_runtime import JmAsyncRuntime, JmRuntime
from .jm_task_context import (
    bind_jm_task_context,
    JTC,
)
from .jm_toolkit import JmImageTool


class JmAsyncDownloader(BaseDownloader):
    """
    全异步流水线下载器。

    核心设计：
    - 下载 IO 与 CPU 解密（ThreadPoolExecutor）完全流水线化
    - 通过 asyncio.Semaphore 实现并发控制
    - 继承 BaseDownloader 的回调体系和 Plugin 调用
    """

    def __init__(self,
                 option: JmOption,
                 image_concurrency: int | None = None,
                 photo_concurrency: int | None = None,
                 decode_worker: int | None = None,
                 ) -> None:
        super().__init__(option)
        # 提取图片并发配置（使用 is None 判断，避免 0 被 or 静默替换为默认值）
        image_concurrency = int(image_concurrency if image_concurrency is not None else option.download.threading.image)
        if image_concurrency <= 0:
            raise ValueError(f"image_concurrency must be > 0, got {image_concurrency}")

        photo_concurrency = int(photo_concurrency if photo_concurrency is not None else option.download.threading.photo)
        if photo_concurrency <= 0:
            raise ValueError(f"photo_concurrency must be > 0, got {photo_concurrency}")

        self._image_concurrency = image_concurrency
        self._image_semaphore = asyncio.Semaphore(image_concurrency)
        self._photo_semaphore = asyncio.Semaphore(photo_concurrency)

        if decode_worker is None:
            # 对齐 ThreadPoolExecutor 的默认容量，并由调用点明确交给 Runtime。
            decode_worker = min(32, (os.cpu_count() or 1) + 4)
        elif (
                isinstance(decode_worker, bool)
                or not isinstance(decode_worker, int)
                or decode_worker <= 0
        ):
            raise ValueError(
                f'decode_worker must be a positive integer, got {decode_worker!r}'
            )
        self._decode_worker = decode_worker
        self._decode_pool: ThreadPoolExecutor | None = None

    @classmethod
    def use(cls, *args, **kwargs):
        before_class = JmModuleConfig.async_downloader_class()
        JmModuleConfig.CLASS_ASYNC_DOWNLOADER = cls
        after_class = JmModuleConfig.async_downloader_class()
        jm_log(
            'async_downloader.use',
            f'替换 Async Downloader class: '
            f'[{before_class.__module__}.{before_class.__qualname__}] -> '
            f'[{after_class.__module__}.{after_class.__qualname__}]'
        )

    # ======================================================================
    # 核心下载流程 — 对齐 sync JmDownloader
    # ======================================================================

    def get_decode_executor(self):
        runtime = JTC.get_runtime()
        if isinstance(runtime, JmAsyncRuntime):
            return runtime.executor(JmRuntime.LEVEL_DECODE)
        if self._decode_pool is None:
            self._decode_pool = ThreadPoolExecutor(
                max_workers=self._decode_worker,
                thread_name_prefix='jm-async-decode',
            )
        return self._decode_pool

    async def _run_in_decode_pool(self, func, *args, **kwargs):
        executor = self.get_decode_executor()
        target = partial(func, *args, **kwargs) if kwargs else partial(func, *args)
        worker = bind_jm_task_context(target)
        future = executor.submit(worker)
        waiter = asyncio.wrap_future(future)
        try:
            return await asyncio.shield(waiter)
        except asyncio.CancelledError:
            # 线程任务无法可靠中断，协程取消后仍需等待写盘等操作收尾。
            try:
                await waiter
            except (asyncio.CancelledError, DownloadCancelledException):
                pass
            except BaseException as drain_error:
                jm_log('dler.cancel.drain.exception', drain_error)
            raise

    @record_download_duration('album_started_at')
    async def download_album(self, album_id) -> JmAlbumDetail:
        """对齐 sync JmDownloader.download_album"""
        self.raise_if_cancelled()
        album = await self.client.get_album_detail(album_id)
        self.raise_if_cancelled()
        self.begin_manifest(album)
        try:
            await self.download_by_album_detail(album)
        finally:
            self.finish_manifest(album)
        return album

    @record_download_duration('album_started_at')
    async def download_by_album_detail(self, album: JmAlbumDetail):
        """
        异步下载整个本子。
        对齐 sync JmDownloader.download_by_album_detail 的回调链路。
        """
        album.save_path = self.option.dir_rule.decide_album_root_dir(album)
        await self.before_album(album)
        if album.skip:
            return

        photos = list(self.do_filter(album))

        # 即使过滤后 photos 为空，也要执行 after_album（对齐 sync：execute_on_condition
        # 在 count_real==0 时提前返回，但调用方仍会走到 after_album，触发其插件与 Feature）。
        if photos:
            # photo 级并发由 _photo_semaphore 控制（默认 3），包裹整段 photo 下载（见 download_by_photo_detail）。
            photo_tasks = [self._safe_download_photo(photo) for photo in photos]
            # 对齐 sync 最大容错：普通异常由子任务记录，取消异常等待全部结束后再检查
            await asyncio.gather(*photo_tasks, return_exceptions=True)
            self.raise_if_cancelled()

        await self.after_album(album)

    async def _safe_download_photo(self, photo: JmPhotoDetail):
        """包装 download_by_photo_detail，对齐 sync @catch_exception 的异常记录"""
        try:
            await self.download_by_photo_detail(photo)
        except DownloadCancelledException:
            raise
        except Exception as e:
            jm_log('photo.failed', f'章节下载失败: [{photo.id}], 异常: [{e}]', e)
            self.download_failed_photo.append((photo, e))
            self.raise_if_cancelled()

    @record_download_duration('photo_started_at')
    async def download_photo(self, photo_id) -> JmPhotoDetail:
        """对齐 sync JmDownloader.download_photo"""
        self.raise_if_cancelled()
        photo = await self.client.get_photo_detail(photo_id)
        self.raise_if_cancelled()
        self.begin_manifest(photo)
        try:
            await self.download_by_photo_detail(photo)
        finally:
            self.finish_manifest(photo)
        return photo

    @record_download_duration('photo_started_at')
    async def download_by_photo_detail(self, photo: JmPhotoDetail):
        """
        异步下载一个章节的所有图片。
        对齐 sync JmDownloader.download_by_photo_detail 的回调链路。
        """
        self.raise_if_cancelled()
        photo.save_path = self.option.decide_image_save_dir(photo)
        # _photo_semaphore 包裹整段 photo 下载（check_photo + 全部图片），
        # 真正限制「同时下载的章节数」（对齐 sync：每个 photo 占用 photo 线程池一个槽位）。
        # 章节内图片再由共享的 _image_semaphore 二级限流。
        async with self._photo_semaphore:
            # 排队期间可能被取消；执行 I/O 前必须再次检查。
            self.raise_if_cancelled()
            await self.client.check_photo(photo)

            await self.before_photo(photo)
            if photo.skip:
                return

            images = self.do_filter(photo)
            image_list = list(images) if images is not None else []

            # 即使过滤后图片为空，也要执行 after_photo（对齐 sync，触发 after_photo 插件与 Feature）。
            if image_list:
                # 直接创建所有下载协程，由 _image_semaphore 实现滑动窗口流控
                download_tasks = [
                    self._safe_download_image(image)
                    for image in image_list
                ]
                # 对齐 sync 最大容错：普通异常由子任务记录，取消异常等待全部结束后再检查
                await asyncio.gather(*download_tasks, return_exceptions=True)
                self.raise_if_cancelled()

            await self.after_photo(photo)

    async def _safe_download_image(self, image: JmImageDetail):
        """
        包装 _download_single_image，对齐 sync @catch_exception 的异常记录。
        异常由此统一捕获和记录，不再在内部重复 try/except。
        """
        try:
            await self._download_single_image(image)
        except DownloadCancelledException:
            raise
        except Exception as e:
            jm_log('image.failed', f'图片下载失败: [{image.download_url}], 异常: [{e}]', e)
            self.download_failed_image.append((image, e))
            await self.on_image_failed(image, e)
            self.raise_if_cancelled()

    @record_download_duration('image_started_at')
    async def _download_single_image(self, image: JmImageDetail):
        """
        下载并解密单张图片的完整流程。
        对齐 sync JmDownloader.download_by_image_detail 的逻辑。
        """
        img_save_path = self.option.decide_image_filepath(image)
        image.save_path = img_save_path
        image.exists = os.path.exists(img_save_path)
        image.cache = self.option.decide_download_cache(image)

        await self.before_image(image, img_save_path)
        if image.skip:
            return

        if image.cache and image.exists:
            await self.after_image(image, img_save_path)
            return

        decode_image = self.option.decide_download_image_decode(image)

        # 异步下载图片（受 image semaphore 限流，并将解密写盘过程也锁入信号量范围内，防大字节积压）
        async with self._image_semaphore:
            # 排队期间可能被取消；执行 I/O 前必须再次检查。
            self.raise_if_cancelled()
            img_resp = await self.client.get_jm_image(image.download_url)
            img_bytes = img_resp.content

            # 提交到线程池解密并保存
            if decode_image and image.scramble_id:
                await self._run_in_decode_pool(
                    self._decode_and_save,
                    img_bytes,
                    int(image.scramble_id),
                    int(image.aid),
                    image.img_file_name,
                    img_save_path,
                )
            else:
                # 不解密保存。对齐 sync transfer_to(decode_image=False)：
                # 当目标后缀与原图后缀不一致时，需经 PIL 做格式转换。
                from .common import suffix_not_equal
                need_convert = suffix_not_equal(image.download_url, img_save_path)
                await self._run_in_decode_pool(
                    self._save_raw,
                    img_bytes,
                    img_save_path,
                    need_convert,
                )

        await self.after_image(image, img_save_path)

    # ======================================================================
    # 磁盘写入（在线程池中执行）
    # ======================================================================

    @staticmethod
    def _decode_and_save(image_bytes, scramble_id, aid, img_file_name, save_path):
        """
        解密图片并保存到磁盘（在线程池中执行）。
        与 Sync 版对齐的直接写文件方式。
        保存目录已由 decide_image_filepath(ensure_exists=True) 创建，此处不重复 makedirs。
        """
        num = JmImageTool.get_num(scramble_id, aid, img_file_name)
        img_src = JmImageTool.open_image(image_bytes)
        try:
            JmImageTool.decode_and_save(num, img_src, save_path)
        finally:
            img_src.close()

    @staticmethod
    def _save_raw(image_bytes, save_path, need_convert=False):
        """
        不解密保存。
        - need_convert=False：直接写原始字节（如 .gif，或后缀与原图一致时）。
        - need_convert=True：经 PIL 按 save_path 后缀做格式转换（对齐 sync save_resp_img）。
        """
        JmImageTool.save_image_bytes(
            image_bytes,
            save_path,
            need_convert=need_convert,
        )

    # ======================================================================
    # 生命周期
    # ======================================================================

    async def _dispatch_plugin(self, group: str, **kwargs):
        if not self.option.plugins.get(group):
            return
        await self.option.call_all_plugin_async(group, **kwargs)

    async def _dispatch_feature(self, when: str, **kwargs):
        if len(self._feature_list) == 0:
            return
        await asyncio.to_thread(self._invoke_features_for, when, **kwargs)

    async def before_album(self, album: JmAlbumDetail):
        self.raise_if_cancelled()
        DownloadCallback.before_album(self, album)
        self.download_success_dict.setdefault(album, {})
        await self._dispatch_plugin('before_album', album=album, downloader=self)
        self.raise_if_cancelled()

    async def after_album(self, album: JmAlbumDetail):
        self.raise_if_cancelled()
        DownloadCallback.after_album(self, album)
        await self._dispatch_plugin('after_album', album=album, downloader=self)
        self.raise_if_cancelled()
        await self._dispatch_feature('after_album', album=album, downloader=self)

    async def before_photo(self, photo: JmPhotoDetail):
        self.raise_if_cancelled()
        DownloadCallback.before_photo(self, photo)
        self.download_success_dict.setdefault(photo.from_album, {})
        self.download_success_dict[photo.from_album].setdefault(photo, [])
        await self._dispatch_plugin('before_photo', photo=photo, downloader=self)
        self.raise_if_cancelled()

    async def after_photo(self, photo: JmPhotoDetail):
        self.raise_if_cancelled()
        DownloadCallback.after_photo(self, photo)
        await self._dispatch_plugin('after_photo', photo=photo, downloader=self)
        self.raise_if_cancelled()
        await self._dispatch_feature('after_photo', photo=photo, downloader=self)

    async def before_image(self, image: JmImageDetail, img_save_path: str):
        self.raise_if_cancelled()
        DownloadCallback.before_image(self, image, img_save_path)
        await self._dispatch_plugin('before_image', image=image, downloader=self)
        self.raise_if_cancelled()

    async def after_image(self, image: JmImageDetail, img_save_path: str):
        # 1. 记录下载成功图片
        photo = image.from_photo
        album = photo.from_album
        self.download_success_dict[album][photo].append((image.save_path, image))

        # 2. 日志回调
        DownloadCallback.after_image(self, image, img_save_path)

        # 3. 检查取消
        self.raise_if_cancelled()

        # 4. 插件回调
        await self._dispatch_plugin('after_image', image=image, downloader=self)

    async def on_image_failed(self, image: JmImageDetail, error: BaseException):
        """
        异步单张图片下载失败时的回调钩子（默认空实现，覆写时请保持 async def）。

        调用时机：在失败日志输出、且 (image, error) 已写入 self.download_failed_image 之后、
        raise_if_cancelled() 之前触发；可在回调中调用控制器的 cancel() 及时中止后续任务。
        """
        pass

    def shutdown(self):
        """关闭解密线程池"""
        if self._decode_pool is not None:
            self._decode_pool.shutdown(wait=False)
            self._decode_pool = None

    async def __aenter__(self):
        self.client = self.option.new_jm_async_client(
            max_clients=self._image_concurrency
        )
        try:
            await self.client.setup()
        except BaseException:
            try:
                if self.client is not None:
                    await self.client.close()
            except BaseException as cleanup_error:
                jm_log('dler.cleanup.exception',
                       f'初始化失败后的资源清理也发生异常: {cleanup_error}', cleanup_error)
            finally:
                self.client = None
                self.shutdown()
            raise
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        try:
            if self.client is not None:
                await self.client.close()
        finally:
            self.shutdown()

        if exc_type is not None:
            jm_log('dler.exception',
                   f'{self.__class__.__name__} Exit with exception: {exc_type, str(exc_val)}')
