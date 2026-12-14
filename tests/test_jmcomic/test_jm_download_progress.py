import contextlib
import asyncio
import importlib.util
import json
import logging
import os
import unittest
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from jmcomic import (
    AsyncProgressDownloader,
    DownloadProgressPlugin,
    JmAlbumDetail,
    JmAsyncDownloader,
    JmDownloader,
    JmModuleConfig,
    ProgressDownloader,
    create_option_by_str,
    download_album,
    download_album_async,
    jm_logger,
)
from jmcomic.jm_task_context import jm_task_context


RICH_INSTALLED = importlib.util.find_spec('rich') is not None


def create_album(episode_list=None):
    if episode_list is None:
        episode_list = [('101', '1', 'chapter-1'), ('102', '2', 'chapter-2')]
    return JmAlbumDetail(
        album_id='123456',
        scramble_id='220980',
        name='album',
        episode_list=episode_list,
        page_count=5,
        pub_date='',
        update_date='',
        likes='0',
        views='0',
        comment_count=0,
        works=[],
        actors=[],
        authors=['author'],
        tags=['tag'],
    )


class FakeClient:

    image_counts = {'101': 2, '102': 3}

    def __init__(self, album):
        self.album = album

    def get_album_detail(self, album_id):
        assert str(album_id) == self.album.id
        return self.album

    def check_photo(self, photo):
        photo.page_arr = [
            f'{index:05}.jpg'
            for index in range(1, self.image_counts[photo.id] + 1)
        ]
        photo.data_original_domain = 'cdn.example'
        photo.data_original_query_params = 'v=1'


class FakeAsyncClient(FakeClient):

    async def setup(self):
        pass

    async def close(self):
        pass

    async def get_album_detail(self, album_id):
        return super().get_album_detail(album_id)

    async def check_photo(self, photo):
        super().check_photo(photo)


class Test_DownloadProgress(unittest.TestCase):

    @staticmethod
    def _new_progress_option():
        option = create_option_by_str('{}')
        option.build_jm_client = lambda: FakeClient(None)
        option.new_jm_async_client = lambda **kwargs: FakeAsyncClient(None)
        return option

    def setUp(self):
        # 渲染测试固定为支持 ANSI 的终端，不依赖测试宿主的 TERM 设置。
        terminal = patch.dict(os.environ, {'TERM': 'xterm-256color'})
        terminal.start()
        self.addCleanup(terminal.stop)

        # 插件会替换全局 console、logger handler 和默认 Downloader，每个用例结束后统一还原。
        self._original_handlers = jm_logger.handlers[:]
        saved = (
            ProgressDownloader.progress_console,
            JmModuleConfig.CLASS_DOWNLOADER,
            JmModuleConfig.CLASS_ASYNC_DOWNLOADER,
        )

        def restore():
            self._close_owned_handlers()
            jm_logger.handlers[:] = self._original_handlers
            (
                ProgressDownloader.progress_console,
                JmModuleConfig.CLASS_DOWNLOADER,
                JmModuleConfig.CLASS_ASYNC_DOWNLOADER,
            ) = saved
            # 重建 deque 同时清空终端日志并恢复默认行数
            ProgressDownloader.configure_progress_log_lines(6)

        self.addCleanup(restore)

    def _close_owned_handlers(self):
        for handler in jm_logger.handlers[:]:
            if handler not in self._original_handlers:
                jm_logger.removeHandler(handler)
                handler.close()

    def _temp_dir(self, chdir=False):
        temp_dir = TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        if chdir:
            self.addCleanup(os.chdir, os.getcwd())
            os.chdir(temp_dir.name)
        # 先关闭日志文件再删除临时目录，Windows 不允许删除仍被打开的文件
        self.addCleanup(self._close_owned_handlers)
        return Path(temp_dir.name)

    @staticmethod
    def _use_console(interactive, **kwargs):
        from rich.console import Console

        output = StringIO()
        ProgressDownloader.progress_console = Console(
            file=output,
            force_terminal=interactive,
            force_interactive=interactive,
            **kwargs,
        )
        return output

    @unittest.skipUnless(RICH_INSTALLED, '需要安装 rich 才能测试彩色进度插件')
    def test_concurrent_sync_async_progress_keeps_completed_tasks_until_last_exit(self):
        self._use_console(True, width=100)

        async def run():
            sync = ProgressDownloader(self._new_progress_option())
            async_downloader = AsyncProgressDownloader(self._new_progress_option())
            try:
                sync.start_progress(1, '101')
                live = ProgressDownloader.progress_live
                async_downloader.start_progress(1, '202')
                self.assertIs(live, ProgressDownloader.progress_live)
                completed_progress = sync.progress
                ProgressDownloader.register_progress(completed_progress)
                self.assertEqual(2, len(ProgressDownloader.displayed_progresses))
                sync.stop_progress()
                self.assertIs(live, ProgressDownloader.progress_live)
                self.assertIn(completed_progress, ProgressDownloader.displayed_progresses)
                async_downloader.stop_progress()
                self.assertIsNone(ProgressDownloader.progress_live)
                self.assertFalse(ProgressDownloader.active_progresses)
                self.assertFalse(ProgressDownloader.displayed_progresses)
                sync.start_progress(1, '303')
                self.assertIsNot(live, ProgressDownloader.progress_live)
                self.assertEqual(1, len(ProgressDownloader.displayed_progresses))
            finally:
                sync.stop_progress()
                async_downloader.stop_progress()

        asyncio.run(run())

    @unittest.skipUnless(RICH_INSTALLED, '需要安装 rich 才能测试彩色进度插件')
    def test_preview_shares_one_live_and_releases_tasks_without_files(self):
        from random import Random

        output = self._use_console(True, width=100)
        observed = []
        observed_logs = []
        original_refresh = ProgressDownloader.refresh_progress_ui

        def check_frame():
            original_refresh()
            observed_logs.extend(ProgressDownloader.progress_log_lines)
            live = ProgressDownloader.progress_live
            if live is not None:
                observed.append(live)
                rendered = ProgressDownloader.progress_console.render_lines(live.renderable)
                text = '\n'.join(''.join(segment.text for segment in line) for line in rendered)
                self.assertEqual(1, text.count('JMComic Logs'))

        with patch('time.sleep'), \
                patch('random.Random', return_value=Random(1)), \
                patch('logging.FileHandler', side_effect=AssertionError('不能创建日志文件')), \
                patch.object(ProgressDownloader, 'refresh_progress_ui', side_effect=check_frame):
            DownloadProgressPlugin.preview([], [])
        self.assertTrue(observed)
        self.assertTrue(all(live is observed[0] for live in observed))
        self.assertIsNone(ProgressDownloader.progress_live)
        self.assertFalse(ProgressDownloader.active_progresses)
        self.assertFalse(ProgressDownloader.displayed_progresses)
        self.assertIn('✓ 本子-JM100001', output.getvalue())
        self.assertIn('✓ 本子-JM100002', output.getvalue())
        logs = '\n'.join(observed_logs)
        for topic in ('album.before', 'photo.before', 'image.after', 'image.retry', 'photo.after', 'album.after'):
            self.assertIn(f'[{topic}]', logs)
        self.assertIn('[mock-worker-', logs)

    def test_progress_display_id_adds_prefix_only_once(self):
        self.assertEqual('JM123456', ProgressDownloader.display_id('123456'))
        self.assertEqual('JM123456', ProgressDownloader.display_id('JM123456'))

    def test_downloader_use_logs_and_switches_default_class(self):
        for base, config_attr, current_class, topic in (
            (JmDownloader, 'CLASS_DOWNLOADER', JmModuleConfig.downloader_class, 'downloader.use'),
            (JmAsyncDownloader, 'CLASS_ASYNC_DOWNLOADER', JmModuleConfig.async_downloader_class, 'async_downloader.use'),
        ):
            with self.subTest(topic=topic):
                before = type('BeforeDownloader', (base,), {})
                after = type('AfterDownloader', (base,), {})
                setattr(JmModuleConfig, config_attr, before)

                with self.assertLogs('jmcomic', level='INFO') as captured:
                    after.use()

                output = '\n'.join(captured.output)
                self.assertEqual(topic, captured.records[0].topic)
                for cls in (before, after):
                    self.assertIn(f'{cls.__module__}.{cls.__qualname__}', output)
                self.assertIs(after, current_class())

    @unittest.skipUnless(RICH_INSTALLED, '需要安装 rich 才能测试彩色进度插件')
    def test_sync_progress_updates_before_download_finishes(self):
        album = create_album()
        photo = album[0]
        FakeClient(album).check_photo(photo)
        image = photo[0]
        self._use_console(True, color_system='standard', width=100)

        with patch.object(ProgressDownloader, 'create_client', return_value=FakeClient(album)):
            downloader = ProgressDownloader(create_option_by_str('{}'))
        self.addCleanup(downloader.stop_progress)
        downloader.before_album(album)

        downloader.before_photo(photo)
        image.save_path = 'mock.jpg'
        downloader.after_image(image, image.save_path)

        album_task = next(
            task for task in downloader.progress.tasks
            if '本子-JM123456' in task.description
        )
        chapter_task = next(
            task for task in downloader.progress.tasks
            if '章节-JM101' in task.description
        )
        self.assertEqual(0, album_task.completed)
        self.assertEqual(1, chapter_task.completed)
        self.assertEqual(2, chapter_task.total)
        self.assertFalse(album_task.finished)
        self.assertFalse(chapter_task.finished)

    @unittest.skipUnless(RICH_INSTALLED, '需要安装 rich 才能测试彩色进度插件')
    def test_default_progress_console_respects_non_interactive_output(self):
        ProgressDownloader.progress_console = None
        with patch('sys.stdout', StringIO()):
            console = ProgressDownloader.get_progress_console()
        self.assertFalse(console.is_terminal)
        self.assertFalse(console.is_interactive)

    @unittest.skipUnless(RICH_INSTALLED, '需要安装 rich 才能测试彩色进度插件')
    def test_log_panel_keeps_latest_six_lines(self):
        from rich.console import Console

        ui_output = StringIO()
        console = Console(file=ui_output, force_terminal=False, force_interactive=False, width=100)
        ProgressDownloader.reset_progress_logs()
        for index in range(8):
            ProgressDownloader.append_progress_log(f'log-{index}')
        console.print(ProgressDownloader.build_log_panel())

        rendered = ui_output.getvalue()
        self.assertIn('JMComic Logs', rendered)
        self.assertNotIn('log-0', rendered)
        self.assertNotIn('log-1', rendered)
        for index in range(2, 8):
            self.assertIn(f'log-{index}', rendered)

    @unittest.skipUnless(RICH_INSTALLED, '需要安装 rich 才能测试彩色进度插件')
    def test_plugin_log_file_options(self):
        cwd = self._temp_dir(chdir=True)
        log_dir = self._temp_dir()
        default_log = cwd / DownloadProgressPlugin.log_file
        custom_log = cwd / 'logs' / 'progress.log'
        cases = (
            ({'log_file': custom_log.as_posix(), 'terminal_log_lines': 3}, custom_log),
            ({'log_dir': log_dir.as_posix()}, log_dir / DownloadProgressPlugin.log_file),
            ({'enable_log_file': False}, None),
        )

        for kwargs, expected_log in cases:
            with self.subTest(kwargs=kwargs):
                ui_output = self._use_console(False)
                create_option_by_str(
                    'plugins:\n'
                    '  after_init:\n'
                    '    - plugin: download_progress\n'
                    f'      kwargs: {json.dumps(kwargs)}\n'
                )
                self.assertFalse(default_log.exists())
                if expected_log is not None:
                    self.assertTrue(expected_log.exists())
                else:
                    # 非交互终端且关闭日志文件时，日志恢复为默认的终端输出
                    self.assertIn('已关闭', ui_output.getvalue())
                    self.assertEqual(1, len(jm_logger.handlers))
                    handler = jm_logger.handlers[0]
                    self.assertIsInstance(handler, logging.StreamHandler)
                    self.assertNotIsInstance(handler, logging.FileHandler)
                self.assertEqual(kwargs.get('terminal_log_lines', 6), ProgressDownloader.progress_log_lines.maxlen)
                self._close_owned_handlers()
                ProgressDownloader.configure_progress_log_lines(6)

    @unittest.skipUnless(RICH_INSTALLED, '需要安装 rich 才能测试彩色进度插件')
    def test_non_interactive_progress_only_prints_final_summary(self):
        album = create_album([('101', '1', 'chapter-1')])
        photo = album[0]
        FakeClient(album).check_photo(photo)
        image = photo[0]
        ui_output = self._use_console(False, width=100)

        with patch.object(ProgressDownloader, 'create_client', return_value=FakeClient(album)):
            downloader = ProgressDownloader(create_option_by_str('{}'))
        self.addCleanup(downloader.stop_progress)
        downloader.before_album(album)
        downloader.before_photo(photo)
        self.assertEqual('', ui_output.getvalue())

        image.save_path = 'mock.jpg'
        downloader.after_image(image, image.save_path)
        self.assertEqual('', ui_output.getvalue())

        second_image = photo[1]
        second_image.save_path = 'mock-2.jpg'
        downloader.after_image(second_image, second_image.save_path)
        downloader.after_photo(photo)
        self.assertEqual('', ui_output.getvalue())

        downloader.after_album(album)
        self.assertEqual(
            '✓ 下载完成：本子-JM123456，章节 1/1，图片 2/2\n',
            ui_output.getvalue(),
        )

    @unittest.skipUnless(RICH_INSTALLED, '需要安装 rich 才能测试彩色进度插件')
    def test_plugin_does_not_close_external_log_handlers(self):
        external_handler = logging.Handler()
        self.addCleanup(external_handler.close)
        jm_logger.handlers[:] = [external_handler]
        self._temp_dir(chdir=True)

        with patch.object(external_handler, 'close', wraps=external_handler.close) as close_handler:
            DownloadProgressPlugin(object()).redirect_log_to_file()
            self.assertNotIn(external_handler, jm_logger.handlers)
            close_handler.assert_not_called()

    @unittest.skipUnless(RICH_INSTALLED, '需要安装 rich 才能测试彩色进度插件')
    def test_plugin_uses_real_scheduler_without_stdout_or_image_io(self):
        album = create_album()
        stdout_output = StringIO()
        ui_output = self._use_console(True, color_system='standard', width=100)
        self._temp_dir(chdir=True)

        def fake_download_image(downloader, image):
            image.save_path = str(Path.cwd() / image.filename)
            downloader.before_image(image, image.save_path)
            downloader.after_image(image, image.save_path)

        with patch.object(ProgressDownloader, 'create_client', lambda _downloader: FakeClient(album)), \
                patch.object(ProgressDownloader, 'download_by_image_detail', fake_download_image), \
                contextlib.redirect_stdout(stdout_output):
            with jm_task_context(cli_no_progress=True):
                option = create_option_by_str('''
plugins:
  after_init:
    - plugin: download_progress
''')
            download_album('123456', option)

        for handler in jm_logger.handlers:
            handler.flush()

        log_text = Path('jmcomic-download.log').read_text(encoding='utf-8')
        self.assertIn('已将默认 Downloader 替换为 ProgressDownloader', log_text)
        self.assertIn('album.before', log_text)
        self.assertIn('image.after', log_text)
        self.assertIn('album.after', log_text)
        self.assertNotIn(' INFO:', log_text)
        self.assertEqual(1, sum(isinstance(handler, logging.FileHandler) for handler in jm_logger.handlers))
        self.assertEqual(2, len(jm_logger.handlers))

        rendered = ui_output.getvalue()
        self.assertEqual('', stdout_output.getvalue())
        self.assertIn('\x1b[', rendered)
        self.assertIn('彩色下载进度插件已启用', rendered)
        self.assertIn('检测到命令行参数 --no-progress', rendered)
        self.assertIn('当前 Option 已配置 download_progress', rendered)
        self.assertIn('JMComic Logs', rendered)
        self.assertIn('album.after', rendered)
        self.assertIn('章节-JM101', rendered)
        self.assertIn('章节-JM102', rendered)
        self.assertIn('✓ 本子-JM123456', rendered)

    @unittest.skipUnless(RICH_INSTALLED, '需要安装 rich 才能测试彩色进度插件')
    def test_plugin_supports_real_async_scheduler_without_network_or_image_io(self):
        album = create_album()
        stdout_output = StringIO()
        ui_output = self._use_console(False, width=100)
        self._temp_dir(chdir=True)

        async def fake_download_image(downloader, image):
            image.save_path = str(Path.cwd() / image.filename)
            await downloader.before_image(image, image.save_path)
            await downloader.after_image(image, image.save_path)

        with contextlib.redirect_stdout(stdout_output):
            option = create_option_by_str('''
plugins:
  after_init:
    - plugin: download_progress
''')
            with patch.object(option, 'new_jm_async_client', return_value=FakeAsyncClient(album)), \
                    patch.object(AsyncProgressDownloader, '_download_single_image', fake_download_image):
                asyncio.run(download_album_async('123456', option))

        for handler in jm_logger.handlers:
            handler.flush()

        log_text = Path('jmcomic-download.log').read_text(encoding='utf-8')
        self.assertIn('已将默认 Async Downloader 替换为 AsyncProgressDownloader', log_text)
        self.assertIn('album.before', log_text)
        self.assertIn('image.after', log_text)
        self.assertIn('album.after', log_text)

        rendered = ui_output.getvalue()
        self.assertEqual('', stdout_output.getvalue())
        self.assertIn('显示模式：完成后汇总', rendered)
        self.assertIn('动态进度：请在 Terminal / PowerShell 中运行', rendered)
        self.assertIn('详细日志', rendered)
        self.assertIn('✓ 下载完成：本子-JM123456，章节 2/2，图片 5/5', rendered)

    @unittest.skipUnless(RICH_INSTALLED, '需要安装 rich 才能测试彩色进度插件')
    def test_plugin_skips_log_file_on_oserror(self):
        ui_output = self._use_console(True)
        plugin = DownloadProgressPlugin.build(create_option_by_str('{}'))
        # Windows 上非法路径会抛 errno 22
        with patch.object(logging, 'FileHandler', side_effect=OSError(22, 'Invalid argument')):
            plugin.invoke()

        self.assertIsNone(plugin.log_path)
        self.assertIsNotNone(plugin.log_error)
        self.assertIn('未写入', ui_output.getvalue())
        self.assertEqual(1, sum(
            '日志文件创建失败，已跳过写入' in line
            for line in ProgressDownloader.progress_log_lines
        ))

    @unittest.skipUnless(RICH_INSTALLED, '需要安装 rich 才能测试彩色进度插件')
    def test_plugin_reinvoke_closes_owned_log_file(self):
        self._use_console(False)
        log_dir = self._temp_dir()
        plugin = DownloadProgressPlugin.build(create_option_by_str('{}'))
        plugin.invoke(log_dir=str(log_dir))
        first_handler = next(h for h in jm_logger.handlers if isinstance(h, logging.FileHandler))
        plugin.invoke(log_dir=str(log_dir))
        self.assertNotIn(first_handler, jm_logger.handlers)
        self.assertIsNone(first_handler.stream)

    @unittest.skipUnless(RICH_INSTALLED, '需要安装 rich 才能测试彩色进度插件')
    def test_plugin_escapes_log_path_in_panel(self):
        ui_output = self._use_console(True, width=200)
        # 下载目录常带方括号，小写字母开头的方括号会被 rich 当作 markup 标签解析
        log_dir = self._temp_dir() / '[bold]logs'
        plugin = DownloadProgressPlugin.build(create_option_by_str('{}'))
        plugin.invoke(log_dir=str(log_dir))
        # 完整路径需原样显示（Windows 上未转义时 "\[" 中的反斜杠会被 rich 吞掉）
        self.assertIn('[bold]logs', str(plugin.log_path))
        self.assertIn(str(plugin.log_path), ui_output.getvalue())


if __name__ == '__main__':
    unittest.main()
