import json
import logging
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from io import StringIO
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from jmcomic import (
    BaseDownloader,
    BatchResult,
    DownloadResult,
    ExceptionTool,
    JmAlbumDetail,
    JmModuleConfig,
    JmOption,
    JmPhotoDetail,
    JmSyncRuntime,
    JmcomicText,
    JTC,
    PartialDownloadFailedException,
    download_album,
    jm_log,
    jm_logger,
    jm_task_context,
)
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
        option = JmOption.default()
        plugin = MagicMock()

        with patch('jmcomic.cli.importlib.util.find_spec', return_value=object()), \
                patch('jmcomic.jm_plugin.DownloadProgressPlugin.build', return_value=plugin) as build:
            ui.enable_download_progress(option)

        build.assert_called_once_with(option)
        plugin.invoke.assert_called_once_with()

    def test_jmcomic_does_not_enable_progress_twice(self):
        ui = JmcomicUI()
        cases = [
            ('explicit_plugin', {'plugins': {'after_init': [{'plugin': 'download_progress'}]}}),
            ('implicit_download_progress', {'download': {'progress': True}}),
        ]
        for label, cfg in cases:
            with self.subTest(case=label), \
                    patch('jmcomic.jm_plugin.DownloadProgressPlugin.check_plugin_dependency'), \
                    patch('jmcomic.jm_plugin.DownloadProgressPlugin.invoke'):
                option = JmOption.construct(cfg)
                self.assertTrue(JmcomicUI.option_has_download_progress(option))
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

    @staticmethod
    def _build_contract_download_results(base_dir: str):
        album = JmAlbumDetail(
            album_id='100',
            scramble_id='220980',
            name='测试本子',
            episode_list=[('200', '1', '第1话')],
            page_count=2,
            pub_date='2026-01-01',
            update_date='2026-01-02',
            likes='10',
            views='100',
            comment_count=1,
            works=[],
            actors=[],
            authors=['作者A'],
            tags=['全彩'],
        )
        album.save_path = os.path.join(base_dir, 'album_100')

        photo = JmPhotoDetail(
            photo_id='200',
            name='第1话',
            series_id='100',
            sort=1,
            scramble_id='220980',
            page_arr=['00001.jpg', '00002.jpg'],
            data_original_domain='cdn.example',
            from_album=album,
        )
        photo.save_path = os.path.join(base_dir, 'album_100', 'photo_200')

        option = JmOption.default()
        option.dir_rule.base_dir = base_dir

        album_dler = BaseDownloader(option)
        album_manifest = album_dler.begin_manifest(album)
        album_manifest.image_filepath_list = [
            os.path.join(photo.save_path, '00001.jpg'),
            os.path.join(photo.save_path, '00002.jpg'),
        ]
        album_manifest.export_filepath_dict = {
            'pdf': [os.path.join(base_dir, 'album_100.pdf')],
        }
        album_manifest.duration = 1.2546
        album_result = DownloadResult(album, album_dler)

        photo_dler = BaseDownloader(option)
        photo_manifest = photo_dler.begin_manifest(photo)
        photo_manifest.image_filepath_list = [
            os.path.join(photo.save_path, '00001.jpg'),
        ]
        photo_manifest.duration = 0.5
        photo_result = DownloadResult(photo, photo_dler)

        return option, album, photo, album_result, photo_result

    def test_jmcomic_json_flag_and_dry_run_combination(self):
        with patch('sys.argv', ['jmcomic', '100', '--json']):
            ui = JmcomicUI()
            ui.parse_arg()
            self.assertTrue(ui.json_output)
            self.assertFalse(ui.progress_enabled)

        with patch('sys.argv', ['jmcomic', '100', 'p200', '--dry-run', '--json']):
            ui = JmcomicUI()
            ui.parse_arg()
            self.assertTrue(ui.dry_run)
            self.assertTrue(ui.json_output)
            self.assertFalse(ui.progress_enabled)
            self.assertEqual(['100'], ui.album_id_list)
            self.assertEqual(['200'], ui.photo_id_list)

    def test_jmcomic_dry_run_json_outputs_clean_json_without_rich(self):
        ui = JmcomicUI()
        with patch('sys.argv', ['jmcomic', '100001', 'p200001', '--dry-run', '--json', '--option', 'unused.yml']), \
                patch('jmcomic.cli.importlib.util.find_spec', return_value=None), \
                patch('jmcomic.api.create_option', side_effect=AssertionError('不能读取配置')), \
                patch('jmcomic.api.JmOption.default', side_effect=AssertionError('不能创建 Option')), \
                patch.object(ui, 'run', side_effect=AssertionError('不能执行真实下载')), \
                patch('sys.stdout', new_callable=StringIO) as mock_out:
            ui.main()

        payload = json.loads(mock_out.getvalue())
        self.assertEqual({
            'ok': True,
            'dry_run': True,
            'option': None,
            'requested': {
                'albums': ['100001'],
                'photos': ['200001'],
            },
            'summary': {
                'total': 2,
                'succeeded': 0,
                'failed': 0,
            },
            'succeeded': [],
            'failed': [],
        }, payload)

    @patch.dict('os.environ', {'JM_OPTION_PATH': ''})
    def test_jmcomic_json_success_mixed_and_stdout_isolation(self):
        with TemporaryDirectory() as temp_dir:
            option, album, photo, album_result, photo_result = self._build_contract_download_results(temp_dir)
            album_batch = BatchResult()
            album_batch.add(album_result)
            photo_batch = BatchResult()
            photo_batch.add(photo_result)

            prev_flag = JmModuleConfig.FLAG_ENABLE_JM_LOG
            mock_out = StringIO()
            mock_err = StringIO()
            extra_handler = logging.StreamHandler(mock_out)
            jm_logger.addHandler(extra_handler)

            def fake_download_album(_ids, _option):
                jm_log('test.album', 'jm_log album noise')
                jm_logger.info('direct logger album noise', extra={'topic': 'test'})
                print('raw print album noise')
                return album_batch

            def fake_download_photo(_ids, _option):
                jm_log('test.photo', 'jm_log photo noise')
                print('raw print photo noise')
                return photo_batch

            try:
                ui = JmcomicUI()
                with patch('sys.argv', ['jmcomic', '100', 'p200', '--json']), \
                        patch('jmcomic.api.JmOption.default', return_value=option), \
                        patch('jmcomic.jm_plugin.DownloadProgressPlugin.build') as build_progress, \
                        patch('jmcomic.api.download_album', side_effect=fake_download_album), \
                        patch('jmcomic.api.download_photo', side_effect=fake_download_photo), \
                        patch('sys.stdout', mock_out), \
                        patch('sys.stderr', mock_err):
                    ui.main()
            finally:
                jm_logger.removeHandler(extra_handler)

            build_progress.assert_not_called()
            self.assertEqual(prev_flag, JmModuleConfig.FLAG_ENABLE_JM_LOG)
            self.assertIs(extra_handler.stream, mock_out)

            payload = json.loads(mock_out.getvalue())
            self.assertTrue(payload['ok'])
            self.assertFalse(payload['dry_run'])
            self.assertIsNone(payload['option'])
            self.assertEqual({'albums': ['100'], 'photos': ['200']}, payload['requested'])
            self.assertEqual({'total': 2, 'succeeded': 2, 'failed': 0}, payload['summary'])
            self.assertEqual([], payload['failed'])
            self.assertEqual(2, len(payload['succeeded']))

            album_item = payload['succeeded'][0]
            self.assertEqual('album', album_item['type'])
            self.assertEqual('100', album_item['id'])
            self.assertEqual('测试本子', album_item['name'])
            self.assertEqual(album.save_path, album_item['save_path'])
            self.assertEqual(1.255, album_item['duration'])
            self.assertEqual(
                [os.path.join(photo.save_path, '00001.jpg'), os.path.join(photo.save_path, '00002.jpg')],
                album_item['manifest']['image_filepath_list'],
            )
            self.assertEqual(
                {'pdf': [os.path.join(temp_dir, 'album_100.pdf')]},
                album_item['manifest']['export_filepath_dict'],
            )
            self.assertNotIn('duration', album_item['manifest'])

            photo_item = payload['succeeded'][1]
            self.assertEqual('photo', photo_item['type'])
            self.assertEqual('200', photo_item['id'])
            self.assertEqual('100', photo_item['album_id'])
            self.assertEqual('第1话', photo_item['name'])
            self.assertEqual(photo.save_path, photo_item['save_path'])
            self.assertEqual(0.5, photo_item['duration'])
            self.assertEqual(
                [os.path.join(photo.save_path, '00001.jpg')],
                photo_item['manifest']['image_filepath_list'],
            )
            self.assertNotIn('duration', photo_item['manifest'])

            stderr_text = mock_err.getvalue()
            self.assertIn('raw print album noise', stderr_text)
            self.assertIn('raw print photo noise', stderr_text)
            self.assertIn('direct logger album noise', stderr_text)

    @patch.dict('os.environ', {'JM_OPTION_PATH': ''})
    def test_jmcomic_json_partial_failure_exits_nonzero_with_valid_json(self):
        with TemporaryDirectory() as temp_dir:
            option, _album, photo, album_result, _photo_result = self._build_contract_download_results(temp_dir)
            failed_dler = BaseDownloader(option)
            failed_dler.download_failed_photo.append((photo, RuntimeError('photo fail')))
            failed_dler.download_failed_image.append((photo[0], RuntimeError('img 1 fail')))
            failed_dler.download_failed_image.append((photo[1], RuntimeError('img 2 fail')))
            partial_err = PartialDownloadFailedException(
                '部分下载失败',
                {ExceptionTool.CONTEXT_KEY_DOWNLOADER: failed_dler},
            )

            batch = BatchResult()
            batch.add(album_result)
            batch.failed['200'] = partial_err
            batch.failed['300'] = RuntimeError('network timeout')

            prev_flag = JmModuleConfig.FLAG_ENABLE_JM_LOG
            ui = JmcomicUI()
            with patch('sys.argv', ['jmcomic', '100', '200', '300', '--json']), \
                    patch('jmcomic.api.JmOption.default', return_value=option), \
                    patch('jmcomic.api.download_album', return_value=batch), \
                    patch('sys.stdout', new_callable=StringIO) as mock_out, \
                    patch('sys.stderr', new_callable=StringIO):
                with self.assertRaises(SystemExit) as ctx:
                    ui.main()

            self.assertEqual(1, ctx.exception.code)
            self.assertEqual(prev_flag, JmModuleConfig.FLAG_ENABLE_JM_LOG)

            payload = json.loads(mock_out.getvalue())
            self.assertFalse(payload['ok'])
            self.assertEqual({'total': 3, 'succeeded': 1, 'failed': 2}, payload['summary'])
            self.assertEqual(['100'], [item['id'] for item in payload['succeeded']])
            self.assertEqual([
                {
                    'type': 'album',
                    'id': '200',
                    'error_type': 'PartialDownloadFailedException',
                    'message': '部分下载失败',
                    'failed_photo_count': 1,
                    'failed_image_count': 2,
                },
                {
                    'type': 'album',
                    'id': '300',
                    'error_type': 'RuntimeError',
                    'message': 'network timeout',
                },
            ], payload['failed'])

    @patch.dict('os.environ', {'JM_OPTION_PATH': ''})
    def test_jmcomic_json_full_failure_and_fatal_errors_exit_nonzero(self):
        prev_flag = JmModuleConfig.FLAG_ENABLE_JM_LOG

        # 1) 批次全失败 -> exit(1) + 合法 JSON
        all_failed = BatchResult()
        all_failed.failed['999'] = RuntimeError('missing album')
        with TemporaryDirectory() as temp_dir:
            option = JmOption.default()
            option.dir_rule.base_dir = temp_dir
            ui_failed = JmcomicUI()
            with patch('sys.argv', ['jmcomic', '999', '--json']), \
                    patch('jmcomic.api.JmOption.default', return_value=option), \
                    patch('jmcomic.api.download_album', return_value=all_failed), \
                    patch('sys.stdout', new_callable=StringIO) as out_failed, \
                    patch('sys.stderr', new_callable=StringIO):
                with self.assertRaises(SystemExit) as ctx:
                    ui_failed.main()
            self.assertEqual(1, ctx.exception.code)
            self.assertEqual(prev_flag, JmModuleConfig.FLAG_ENABLE_JM_LOG)
            payload_failed = json.loads(out_failed.getvalue())
            self.assertFalse(payload_failed['ok'])
            self.assertEqual({'total': 1, 'succeeded': 0, 'failed': 1}, payload_failed['summary'])

            # 2) 未捕获异常（例如下载阶段抛出 RuntimeError） -> exit(1) + 结构化 error JSON
            ui_err = JmcomicUI()
            with patch('sys.argv', ['jmcomic', '100', '--json']), \
                    patch('jmcomic.api.JmOption.default', return_value=option), \
                    patch('jmcomic.api.download_album', side_effect=RuntimeError('auth boom')), \
                    patch('sys.stdout', new_callable=StringIO) as out_err, \
                    patch('sys.stderr', new_callable=StringIO):
                with self.assertRaises(SystemExit) as ctx:
                    ui_err.main()
            self.assertEqual(1, ctx.exception.code)
            self.assertEqual(prev_flag, JmModuleConfig.FLAG_ENABLE_JM_LOG)
            payload_err = json.loads(out_err.getvalue())
            self.assertFalse(payload_err['ok'])
            self.assertEqual({'type': 'RuntimeError', 'message': 'auth boom'}, payload_err['error'])

        # 3) 无效 ID -> exit(1) + 结构化 error JSON
        ui_invalid = JmcomicUI()
        with patch('sys.argv', ['jmcomic', 'not_a_valid_id', '--json']), \
                patch('sys.stdout', new_callable=StringIO) as out_invalid, \
                patch('sys.stderr', new_callable=StringIO):
            with self.assertRaises(SystemExit) as ctx:
                ui_invalid.main()
        self.assertEqual(1, ctx.exception.code)
        payload_invalid = json.loads(out_invalid.getvalue())
        self.assertFalse(payload_invalid['ok'])
        self.assertIn('error', payload_invalid)
        self.assertIn('message', payload_invalid['error'])

    @patch.dict('os.environ', {'JM_OPTION_PATH': ''})
    def test_jmcomic_json_suppresses_option_progress_banner(self):
        with TemporaryDirectory() as temp_dir:
            option = JmOption.default()
            option.dir_rule.base_dir = temp_dir
            banner_called = []

            def fake_create_option(_path):
                banner_state = JTC.get_context_value('progress_banner_state')
                banner_state['printer'] = lambda extra_lines=None: banner_called.append(extra_lines)
                return option

            ui = JmcomicUI()
            with patch('sys.argv', ['jmcomic', '100', '--option', 'custom.yml', '--json']), \
                    patch('jmcomic.api.create_option', side_effect=fake_create_option), \
                    patch('jmcomic.api.download_album', return_value=BatchResult()), \
                    patch('sys.stdout', new_callable=StringIO) as mock_out, \
                    patch('sys.stderr', new_callable=StringIO):
                ui.main()

            self.assertEqual([], banner_called)
            payload = json.loads(mock_out.getvalue())
            self.assertTrue(payload['ok'])
            self.assertEqual(os.path.abspath('custom.yml'), payload['option'])

    def test_jmcomic_load_option_passes_cli_json_mode(self):
        with TemporaryDirectory() as temp_dir:
            for json_output in (False, True):
                observed: list[bool | None] = []
                option = JmOption.default()
                option.dir_rule.base_dir = temp_dir

                def fake_default(_opt=option, _obs=observed):
                    _obs.append(JTC.get_context_value('cli_json_mode'))
                    return _opt

                ui = JmcomicUI()
                ui.json_output = json_output
                ui.progress_enabled = False
                prev_log_flag = JmModuleConfig.FLAG_ENABLE_JM_LOG
                try:
                    with self.subTest(json_output=json_output), \
                            patch('jmcomic.api.JmOption.default', side_effect=fake_default):
                        loaded = ui._load_option_and_prepare()
                    self.assertIs(loaded, option)
                    self.assertEqual([json_output], observed)
                finally:
                    JmModuleConfig.FLAG_ENABLE_JM_LOG = prev_log_flag

    def test_jmcomic_subprocess_json_and_exit_codes(self):
        env = os.environ.copy()
        src_path = os.path.join(self.project_dir, 'src')
        env['PYTHONPATH'] = src_path + (os.pathsep + env['PYTHONPATH'] if env.get('PYTHONPATH') else '')
        env['JM_OPTION_PATH'] = ''

        # 1) --dry-run --json -> exit 0 + 合法 JSON
        res_dry = subprocess.run(
            [sys.executable, '-m', 'jmcomic', '100001', 'p200001', '--dry-run', '--json'],
            capture_output=True,
            text=True,
            encoding='utf-8',
            env=env,
            timeout=15,
        )
        self.assertEqual(0, res_dry.returncode, msg=res_dry.stderr)
        dry_payload = json.loads(res_dry.stdout)
        self.assertTrue(dry_payload['ok'])
        self.assertTrue(dry_payload['dry_run'])
        self.assertEqual({'albums': ['100001'], 'photos': ['200001']}, dry_payload['requested'])

        # 2) 无效车号 + --json -> exit 1 + 合法 error JSON
        res_bad_id = subprocess.run(
            [sys.executable, '-m', 'jmcomic', 'not_an_id', '--json'],
            capture_output=True,
            text=True,
            encoding='utf-8',
            env=env,
            timeout=15,
        )
        self.assertEqual(1, res_bad_id.returncode)
        bad_id_payload = json.loads(res_bad_id.stdout)
        self.assertFalse(bad_id_payload['ok'])
        self.assertIn('error', bad_id_payload)

        # 3) 不存在的 --option + --json -> exit 1 + 合法 error JSON
        missing_opt = os.path.join(self.project_dir, 'definitely_missing_option_12345.yml')
        res_missing_opt = subprocess.run(
            [sys.executable, '-m', 'jmcomic', '100001', '--option', missing_opt, '--json'],
            capture_output=True,
            text=True,
            encoding='utf-8',
            env=env,
            timeout=15,
        )
        self.assertEqual(1, res_missing_opt.returncode)
        missing_opt_payload = json.loads(res_missing_opt.stdout)
        self.assertFalse(missing_opt_payload['ok'])
        self.assertEqual('FileNotFoundError', missing_opt_payload['error']['type'])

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
