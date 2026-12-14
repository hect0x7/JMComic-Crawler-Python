import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from io import StringIO
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from jmcomic import JmModuleConfig, JmSyncRuntime, JmcomicText, JTC, download_album, jm_task_context
from jmcomic.cli import JmcomicUI, JmViewUI
from test_jmcomic import JmTestConfigurable, JustDownloadSpecificCountImage


class Test_Cli(JmTestConfigurable):
    """测试 CLI 命令 (jmcomic + jmv)"""

    album_id = '123'

    def test_dry_run_skips_option_and_real_downloads(self):
        ui = JmcomicUI()
        with patch('sys.argv', ['jmcomic', '100001', 'p200001', '--dry-run', '--option', 'unused.yml']), \
                patch('jmcomic.cli.importlib.util.find_spec', return_value=object()), \
                patch('jmcomic.api.create_option', side_effect=AssertionError('不能读取配置')), \
                patch('jmcomic.api.JmOption.default', side_effect=AssertionError('不能创建 Option')), \
                patch.object(ui, 'run', side_effect=AssertionError('不能执行真实下载')), \
                patch('jmcomic.jm_plugin.DownloadProgressPlugin.preview') as preview:
            ui.main()
        preview.assert_called_once_with(['100001'], ['200001'])

    def test_dry_run_rejects_no_progress(self):
        with patch('sys.argv', ['jmcomic', '--dry-run', '--no-progress']), \
                patch('sys.stderr', StringIO()):
            with self.assertRaises(SystemExit) as caught:
                JmcomicUI().parse_arg()
        self.assertEqual(2, caught.exception.code)

    # ========== jmcomic 命令测试 ==========

    def test_jmcomic_progress_flag(self):
        for args, enabled in (([], True), (['--no-progress'], False)):
            with self.subTest(args=args), patch('sys.argv', ['jmcomic', self.album_id, *args]):
                ui = JmcomicUI()
                ui.parse_arg()
                self.assertEqual(ui.progress_enabled, enabled)

    def test_jmcomic_enable_download_progress(self):
        ui = JmcomicUI()
        option = SimpleNamespace(plugins={})
        plugin = MagicMock()

        with patch('jmcomic.cli.importlib.util.find_spec', return_value=object()), \
                patch('jmcomic.jm_plugin.DownloadProgressPlugin.build', return_value=plugin) as build:
            ui.enable_download_progress(option)

        build.assert_called_once_with(option)
        plugin.invoke.assert_called_once_with()

    def test_jmcomic_does_not_enable_progress_twice(self):
        ui = JmcomicUI()
        option = SimpleNamespace(plugins={
            'after_init': [{'plugin': 'download_progress'}]
        })

        with patch('jmcomic.jm_plugin.DownloadProgressPlugin.build') as build:
            ui.enable_download_progress(option)

        build.assert_not_called()

    def test_jmcomic_fallback_base_dir(self):
        ui = JmcomicUI()
        cwd = os.getcwd()
        with TemporaryDirectory() as configured_dir, TemporaryDirectory() as download_dir:
            for base_dir, writable, expected in (
                (cwd, False, download_dir),
                (configured_dir, False, configured_dir),
                (cwd, True, cwd),
            ):
                with self.subTest(base_dir=base_dir, writable=writable), \
                        patch.object(JmcomicUI, 'is_dir_writable', return_value=writable), \
                        patch.object(JmcomicUI, 'find_fallback_download_dir', return_value=download_dir) as find, \
                        patch('jmcomic.jm_config.jm_log') as log:
                    option = SimpleNamespace(dir_rule=SimpleNamespace(base_dir=base_dir))
                    ui.fallback_unwritable_base_dir(option)
                    self.assertEqual(expected, option.dir_rule.base_dir)
                    self.assertTrue(os.path.samefile(os.getcwd(), cwd))
                    self.assertEqual(find.call_count, int(base_dir != expected))
                    self.assertEqual(log.call_count, int(base_dir != expected))

    def test_jmcomic_parse_ids(self):
        photo_id = '456'
        for raw_ids, albums, photos in (
            ([self.album_id], [self.album_id], []),
            ([f'p{photo_id}'], [], [photo_id]),
            ([self.album_id, f'p{photo_id}'], [self.album_id], [photo_id]),
        ):
            with self.subTest(raw_ids=raw_ids):
                ui = JmcomicUI()
                ui.raw_id_list = raw_ids
                ui.parse_raw_id()
                self.assertEqual(ui.album_id_list, albums)
                self.assertEqual(ui.photo_id_list, photos)

    def test_jmcomic_mixed_threads_inherit_runtime(self):
        ui = JmcomicUI()
        ui.album_id_list = ['1']
        ui.photo_id_list = ['2']
        option = SimpleNamespace()
        observed = []

        def record(_ids, _option):
            observed.append(JTC.get_runtime())

        with ThreadPoolExecutor(max_workers=1) as executor:
            runtime = JmSyncRuntime(album_executor=executor)
            with patch('jmcomic.api.download_album', side_effect=record), \
                    patch('jmcomic.api.download_photo', side_effect=record):
                with jm_task_context(task_id='cli-job', runtime=runtime):
                    ui.run(option)

        self.assertEqual(observed, [runtime, runtime])

    def test_jmcomic_exits_nonzero_on_batch_failures(self):
        from jmcomic.jm_downloader import BatchResult

        failed_batch = BatchResult()
        failed_batch.failed['999999'] = RuntimeError('missing')
        ok_batch = BatchResult()

        # 混合模式其中一个批次有失败 -> exit(1)
        ui_mixed = JmcomicUI()
        ui_mixed.album_id_list = ['1']
        ui_mixed.photo_id_list = ['2']
        with patch('jmcomic.api.download_album', return_value=ok_batch), \
                patch('jmcomic.api.download_photo', return_value=failed_batch):
            with self.assertRaises(SystemExit) as ctx:

                ui_mixed.run(SimpleNamespace())
        self.assertEqual(1, ctx.exception.code)

        # 全部成功 -> 不抛 SystemExit
        ui_ok = JmcomicUI()
        ui_ok.album_id_list = ['1']
        with patch('jmcomic.api.download_album', return_value=ok_batch):
            ui_ok.run(SimpleNamespace())

    def test_jmcomic_mixed_mode_propagates_unhandled_thread_exception(self):
        ui = JmcomicUI()
        ui.album_id_list = ['1']
        ui.photo_id_list = ['2']

        with patch('jmcomic.api.download_album', side_effect=ValueError('auth boom')), \
                patch('jmcomic.api.download_photo', return_value=None):
            with self.assertRaises(ValueError) as ctx:
                ui.run(SimpleNamespace())
        self.assertIn('auth boom', str(ctx.exception))

    def test_jmcomic_download_album(self):
        """jmcomic 真实下载 album 123"""
        JustDownloadSpecificCountImage.count = 5
        album, _dler = download_album(self.album_id, self.option, downloader=JustDownloadSpecificCountImage)
        self.assertEqual(album.album_id, self.album_id)
        self.assertTrue(len(album.name) > 0, '标题不应为空')

    # ========== jmv 命令测试 ==========

    def test_entry_points_installed(self):
        """验证已安装的控制台命令可直接执行。"""
        for cmd in ['jmcomic', 'jmv']:
            subprocess.run(
                [cmd, '--help'],
                capture_output=True,
                text=True,
                check=True,
                timeout=10,
            )

    def test_python_m_jmcomic_entry(self):
        """验证 `python -m jmcomic --help` 可直接调用包主入口"""
        res = subprocess.run(
            [sys.executable, '-m', 'jmcomic', '--help'],
            capture_output=True,
            text=True,
            timeout=10,
        )
        self.assertEqual(0, res.returncode, msg=res.stderr)
        self.assertIn('python -m jmcomic', res.stdout)

    # -- extract_album_id --

    def test_jmv_extract_album_id(self):
        for raw_text, expected in (
            ('350234', '350234'),
            ('350谁还没看过234', '350234'),
            ('JM350234', '350234'),
            ('https://18comic.vip/album/350234/', '350234'),
            ('https://18comic.vip/photo/350234', '350234'),
            ('https://18comic.vip/album/?id=350234', '350234'),
            ('JM 350 234', '350234'),
            ('abcdef', None),
        ):
            with self.subTest(raw_text=raw_text):
                ui = JmViewUI()
                ui.raw_text = raw_text
                if expected is None:
                    with self.assertRaises(SystemExit) as ctx:
                        ui.extract_album_id()
                    self.assertEqual(ctx.exception.code, 1)
                else:
                    self.assertEqual(ui.extract_album_id(), expected)

    def test_jmv_truncate_list(self):
        items = [str(i) for i in range(20)]
        for count, expected in (
            (3, ', '.join(items[:3])),
            (10, ', '.join(items[:10])),
            (20, ', '.join(items[:10]) + ' ...等20个'),
        ):
            with self.subTest(count=count):
                self.assertEqual(JmViewUI._truncate_list(items[:count], limit=10), expected)

    def test_jmv_get_and_print_album_detail_real(self):
        """真实请求并打印本子详情。"""
        album = self.client.get_album_detail(self.album_id)

        self.assertEqual(album.album_id, self.album_id)
        self.assertTrue(len(album.name) > 0, '标题不应为空')
        self.assertTrue(len(album.episode_list) > 0, '章节列表不应为空')

        ui = JmViewUI()

        with patch('sys.stdout', new_callable=StringIO) as mock_out:
            ui.print_album_detail(album)
            output = mock_out.getvalue()

        # 校验基本信息
        self.assertIn(f'JM{self.album_id}', output)
        self.assertIn(album.name, output)
        self.assertIn(JmcomicText.format_album_url(album.album_id), output)

        # 校验章节
        self.assertIn(f'章节 ({len(album.episode_list)})', output)

    @patch.dict('os.environ', {'JM_OPTION_PATH': ''})
    def test_jmv_multi_ids_and_json_output(self):
        import json

        fake_album_1 = SimpleNamespace(
            album_id='100',
            name='Album One',
            authors=[f'author_{i}' for i in range(12)],
            pub_date='2026-01-01',
            update_date='2026-01-02',
            page_count=24,
            views='10K',
            likes='1K',
            comment_count=5,
            tags=['全彩', '中文'],
            actors=['角色A'],
            works=['作品A'],
            description='简介1',
            episode_list=[('1001', '1', ' 第1話 ')],
        )
        fake_album_2 = SimpleNamespace(
            album_id='200',
            name='Album Two',
            authors=['author_b'],
            pub_date='2026-02-01',
            update_date='2026-02-02',
            page_count=18,
            views='20K',
            likes='2K',
            comment_count=8,
            tags=['单行本'],
            actors=[],
            works=[],
            description='',
            episode_list=[('2001', '1', '单章')],
        )
        album_map = {'100': fake_album_1, '200': fake_album_2}

        class FakeClient:
            def get_album_detail(self, aid):
                if aid not in album_map:
                    raise RuntimeError(f'missing {aid}')
                return album_map[aid]

        fake_option = SimpleNamespace(new_jm_client=lambda: FakeClient())
        prev_flag = JmModuleConfig.FLAG_ENABLE_JM_LOG

        # 1) 单车号 --json：输出纯 JSON 对象，不截断作者列表，自动跳过 pause，恢复日志开关
        ui_single = JmViewUI()
        with patch('sys.argv', ['jmv', 'JM100', '--json']), \
                patch('atexit.register'), \
                patch('jmcomic.api.JmOption.default', return_value=fake_option), \
                patch('sys.stdout', new_callable=StringIO) as out_single:
            ui_single.main()

        self.assertTrue(ui_single.auto_exit)
        self.assertEqual(prev_flag, JmModuleConfig.FLAG_ENABLE_JM_LOG)
        data_single = json.loads(out_single.getvalue())
        self.assertIsInstance(data_single, dict)
        self.assertEqual('100', data_single['album_id'])
        self.assertEqual(12, len(data_single['authors']))
        self.assertEqual([{'photo_id': '1001', 'index': 1, 'title': '第1話'}], data_single['episodes'])

        # 2) 多车号 --json：输出纯 JSON 数组
        ui_multi = JmViewUI()
        with patch('sys.argv', ['jmv', '100', 'abc200', '--json']), \
                patch('atexit.register'), \
                patch('jmcomic.api.JmOption.default', return_value=fake_option), \
                patch('sys.stdout', new_callable=StringIO) as out_multi:
            ui_multi.main()

        data_multi = json.loads(out_multi.getvalue())
        self.assertIsInstance(data_multi, list)
        self.assertEqual(['100', '200'], [item['album_id'] for item in data_multi])

        # 3) 多车号部分失败：成功的照常输出，失败写 stderr 并以退出码 1 结束
        ui_partial = JmViewUI()
        with patch('sys.argv', ['jmv', '999', '100', '--json']), \
                patch('atexit.register'), \
                patch('jmcomic.api.JmOption.default', return_value=fake_option), \
                patch('sys.stdout', new_callable=StringIO) as out_partial, \
                patch('sys.stderr', new_callable=StringIO) as err_partial:
            with self.assertRaises(SystemExit) as ctx:
                ui_partial.main()

        self.assertEqual(1, ctx.exception.code)
        self.assertIn('missing 999', err_partial.getvalue())
        partial_list = json.loads(out_partial.getvalue())
        self.assertEqual([{'album_id': '100'}], [{'album_id': x['album_id']} for x in partial_list])
