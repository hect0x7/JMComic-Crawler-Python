import asyncio
import importlib.machinery
import json
import os
import sys
import tempfile
import types
import unittest
import xml.etree.ElementTree as ET
import zipfile
from unittest.mock import patch

from PIL import Image

from jmcomic import (
    AsyncProgressDownloader,
    DownloadCoverPlugin,
    DownloadProgressPlugin,
    Feature,
    Img2pdfPlugin,
    JmAlbumDetail,
    JmAsyncDownloader,
    JmDownloader,
    JmImageDetail,
    JmModuleConfig,
    JmOption,
    JmPhotoDetail,
    JmcomicText,
    LongImgPlugin,
    MetadataPlugin,
    PackerUtil,
    ProgressDownloader,
    ZipPlugin,
    build_photo_metadata,
    jm_task_context,
    normalize_jms_format,
    normalize_metadata_targets,
    parse_metadata_yaml,
    resolve_metadata_specs,
    serialize_metadata_yaml,
)


def _make_album(album_id='0422866', multi=False):
    episodes = (
        [('0422866', '1', '第1话 序章'), ('0422867', '2', '第2话 展开')]
        if multi
        else []
    )
    return JmAlbumDetail(
        album_id=album_id,
        scramble_id='220980',
        name='测试漫画: 标题 #1',
        episode_list=episodes,
        page_count=20,
        pub_date='2024-05-01',
        update_date='2024-05-03',
        likes='1.2K',
        views='45.6K',
        comment_count=87,
        works=['原作A'],
        actors=['角色甲', '角色乙'],
        authors=['作者A', '作者B'],
        tags=['中文', '全彩', 'yes', 'on'],
        description='第一行简介\n第二行简介',
        is_favorite=True,
        liked=True,
        series_id='0',
    )


def _make_photo(album=None, photo_id='0422866', sort=1, name='第1话 序章'):
    return JmPhotoDetail(
        photo_id=photo_id,
        scramble_id='220980',
        name=name,
        series_id=album.album_id if album is not None else '0',
        sort=sort,
        tags='标签1 标签2',
        page_arr=['00001.jpg', '00002.jpg'],
        author='单章作者',
        from_album=album,
    )


def _create_sample_image(path: str):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    img = Image.new('RGB', (16, 16), color=(120, 180, 220))
    img.save(path, format='JPEG')


def _register_downloaded_images(downloader, option, photo, filenames=('00001.jpg',)):
    album = photo.from_album
    photo_dir = option.decide_image_save_dir(photo, ensure_exists=True)
    downloader.download_success_dict.setdefault(album, {})
    downloader.download_success_dict[album].setdefault(photo, [])
    for idx, fname in enumerate(filenames, start=1):
        img_path = os.path.join(photo_dir, fname)
        _create_sample_image(img_path)
        img = JmImageDetail(
            aid=photo.photo_id,
            scramble_id='220980',
            img_url=f'https://example.com/{fname}',
            img_file_name=os.path.splitext(fname)[0],
            img_file_suffix=os.path.splitext(fname)[1],
            from_photo=photo,
        )
        img.index = idx
        img.save_path = img_path
        downloader.download_success_dict[album][photo].append((img_path, img))
    return photo_dir


class TestJmMetadata(unittest.TestCase):
    def test_normalize_metadata_targets_and_jms_format(self):
        self.assertEqual(normalize_metadata_targets(None), [])
        self.assertEqual(normalize_metadata_targets(False), [])
        self.assertEqual(normalize_metadata_targets([]), [])
        self.assertEqual(normalize_metadata_targets(True), ['jms'])
        self.assertEqual(normalize_metadata_targets('jms'), ['jms'])
        self.assertEqual(
            normalize_metadata_targets(['jms', 'comicinfo', 'jms', 'calibre']),
            ['jms', 'comicinfo', 'calibre'],
        )
        # download.metadata 不接受底层格式名（yaml/json/opf）或嵌套 dict
        for rejected in ('yaml', 'json', 'opf', 'unknown_target', {'format': 'calibre'}, [{'format': 'yaml'}]):
            with self.assertRaises(ValueError):
                normalize_metadata_targets(rejected)

        self.assertEqual(normalize_jms_format('yaml'), 'yaml')
        self.assertEqual(normalize_jms_format('json'), 'json')
        with self.assertRaises(ValueError):
            normalize_jms_format('xml')

        self.assertEqual(
            resolve_metadata_specs(['jms', 'comicinfo', 'calibre'], jms_format='json'),
            [('json', '.meta_jm.json'), ('comicinfo', 'ComicInfo.xml'), ('opf', 'metadata.opf')],
        )

    def test_yaml_roundtrip_and_no_private_fields(self):
        album = _make_album(album_id='0422866', multi=True)
        photo = _make_photo(album=album, photo_id='0422866', sort=1, name='第1话 序章')
        data = build_photo_metadata(photo, album=album, downloaded_at='2026-12-21T12:00:00+08:00')

        self.assertNotIn('is_favorite', data)
        self.assertNotIn('liked', data)
        self.assertEqual(data['scope'], 'album')
        self.assertEqual(data['stats'], {'likes': '1.2K', 'views': '45.6K', 'comment_count': 87})

        dumped = serialize_metadata_yaml(data)
        parsed = parse_metadata_yaml(dumped)

        self.assertIsInstance(parsed['album_id'], str)
        self.assertEqual(parsed['album_id'], '0422866')
        self.assertIsInstance(parsed['pub_date'], str)
        self.assertEqual(parsed['pub_date'], '2024-05-01')
        self.assertEqual(parsed['tags'], ['中文', '全彩', 'yes', 'on'])
        self.assertEqual(parsed['photo']['photo_id'], '0422866')

    def test_standalone_photo_metadata_scope(self):
        photo = _make_photo(album=None, photo_id='998877', sort=1, name='独立章节')
        data = build_photo_metadata(photo)
        self.assertEqual(data['scope'], 'photo')
        self.assertEqual(data['album_id'], '998877')
        self.assertEqual(data['authors'], ['单章作者'])
        self.assertEqual(data['tags'], ['标签1', '标签2'])
        self.assertEqual(data['page_count'], 2)
        self.assertEqual(data['stats'], {})

    def test_option_metadata_shortcut_does_not_pollute_plugins(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            option = JmOption.construct({
                'dir_rule': {'rule': 'Bd / Pname', 'base_dir': tmpdir},
                'download': {'metadata': ['jms', 'comicinfo']},
            })
            self.assertNotIn('after_photo', option.plugins.src_dict)
            effective = option.get_effective_plugins('after_photo')
            self.assertEqual(len(effective), 1)
            self.assertEqual(effective[0]['plugin'], 'metadata')
            self.assertEqual(effective[0]['kwargs'], {'targets': ['jms', 'comicinfo']})

            copied = option.copy_option()
            self.assertNotIn('after_photo', copied.plugins.src_dict)
            self.assertEqual(len(copied.get_effective_plugins('after_photo')), 1)

            yml_path = os.path.join(tmpdir, 'option.yml')
            option.to_file(yml_path)
            reloaded = JmOption.from_file(yml_path)
            self.assertNotIn('after_photo', reloaded.plugins.src_dict)
            self.assertEqual(reloaded.download.metadata, ['jms', 'comicinfo'])

    def test_flattened_multi_chapter_dir_merges_photos(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            option = JmOption.construct({
                'dir_rule': {'rule': 'Bd / Aid', 'base_dir': tmpdir},
                'plugins': {
                    'after_photo': [
                        {'plugin': 'metadata', 'kwargs': {'targets': ['jms'], 'jms_format': 'yaml'}},
                        {'plugin': 'metadata', 'kwargs': {'targets': ['jms'], 'jms_format': 'json'}},
                    ],
                },
            })
            downloader = JmDownloader(option)
            album = _make_album(album_id='500100', multi=True)
            p1 = _make_photo(album=album, photo_id='500100', sort=1, name='第1话')
            p2 = _make_photo(album=album, photo_id='500101', sort=2, name='第2话')

            _register_downloaded_images(downloader, option, p1, ('00001.jpg',))
            downloader.after_photo(p1)
            _register_downloaded_images(downloader, option, p2, ('00002.jpg',))
            downloader.after_photo(p2)

            meta_yaml = os.path.join(tmpdir, '500100', '.meta_jm.yaml')
            meta_json = os.path.join(tmpdir, '500100', '.meta_jm.json')
            self.assertTrue(os.path.isfile(meta_yaml))
            self.assertTrue(os.path.isfile(meta_json))

            parsed_yaml = parse_metadata_yaml(open(meta_yaml, encoding='utf-8').read())
            self.assertEqual([p['photo_id'] for p in parsed_yaml['photos']], ['500100', '500101'])

            parsed_json = json.loads(open(meta_json, encoding='utf-8').read())
            self.assertEqual([p['photo_id'] for p in parsed_json['photos']], ['500100', '500101'])

    def test_async_downloader_triggers_implicit_metadata(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            option = JmOption.construct({
                'dir_rule': {'rule': 'Bd / Pname', 'base_dir': tmpdir},
                'download': {'metadata': ['jms', 'comicinfo']},
            })
            downloader = JmAsyncDownloader(option)
            album = _make_album(album_id='777111', multi=False)
            photo = _make_photo(album=album, photo_id='777111', sort=1, name='异步测试章节')
            photo_dir = _register_downloaded_images(downloader, option, photo)

            asyncio.run(downloader.after_photo(photo))

            yaml_path = os.path.join(photo_dir, '.meta_jm.yaml')
            xml_path = os.path.join(photo_dir, 'ComicInfo.xml')
            self.assertTrue(os.path.isfile(yaml_path))
            self.assertTrue(os.path.isfile(xml_path))
            root = ET.fromstring(open(xml_path, encoding='utf-8').read())
            self.assertEqual(root.findtext('Title'), '测试漫画: 标题 #1')
            self.assertEqual(root.findtext('Writer'), '作者A, 作者B')

    def test_zip_plugin_includes_and_cleans_metadata(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            zip_dir = os.path.join(tmpdir, 'zips')
            option = JmOption.construct({
                'dir_rule': {'rule': 'Bd / Atitle / Ptitle', 'base_dir': tmpdir},
                'download': {'metadata': ['jms', 'comicinfo']},
                'plugins': {
                    'after_album': [{
                        'plugin': 'zip',
                        'kwargs': {
                            'level': 'album',
                            'zip_dir': zip_dir,
                            'filename_rule': 'Aid',
                            'delete_original_file': True,
                        },
                    }],
                },
            })
            downloader = JmDownloader(option)
            album = _make_album(album_id='888222', multi=False)
            photo = _make_photo(album=album, photo_id='888222', sort=1, name='单章')
            downloader.begin_manifest(album)
            photo_dir = _register_downloaded_images(downloader, option, photo)

            downloader.after_photo(photo)
            self.assertTrue(os.path.isfile(os.path.join(photo_dir, '.meta_jm.yaml')))
            self.assertTrue(os.path.isfile(os.path.join(photo_dir, 'ComicInfo.xml')))

            downloader.after_album(album)

            zip_path = os.path.join(zip_dir, '888222.zip')
            self.assertTrue(os.path.isfile(zip_path))
            with zipfile.ZipFile(zip_path, 'r') as zf:
                names = set(zf.namelist())
                self.assertTrue(any(n.endswith('.meta_jm.yaml') for n in names), names)
                self.assertTrue(any(n.endswith('ComicInfo.xml') for n in names), names)
                self.assertTrue(any(n.endswith('00001.jpg') for n in names), names)

            # 原图目录与元数据文件均应被清理干净
            self.assertFalse(os.path.exists(photo_dir))

    def test_feature_order_and_dedup_with_zip(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            zip_dir = os.path.join(tmpdir, 'zips')
            option = JmOption.construct({
                'dir_rule': {'rule': 'Bd / Pname', 'base_dir': tmpdir},
            })
            downloader = JmDownloader(option)
            album = _make_album(album_id='999333', multi=False)
            photo = _make_photo(album=album, photo_id='999333', sort=1, name='顺序测试')
            downloader.begin_manifest(album)
            photo_dir = _register_downloaded_images(downloader, option, photo)

            # 故意把 export_zip 写在 export_metadata 前面，验证框架自动先跑 metadata
            with jm_task_context(download_type='album'):
                downloader.add_features([
                    Feature.export_zip(zip_dir=zip_dir, filename_rule='Aid', delete_original_file=True),
                    Feature.export_metadata(targets=['jms']),
                ])
                downloader.after_album(album)

            zip_path = os.path.join(zip_dir, '999333.zip')
            with zipfile.ZipFile(zip_path, 'r') as zf:
                self.assertTrue(any(n.endswith('.meta_jm.yaml') for n in zf.namelist()))
            self.assertFalse(os.path.exists(photo_dir))

    def test_img2pdf_and_long_img_clean_metadata_on_delete(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            pdf_dir = os.path.join(tmpdir, 'pdfs')
            img_dir = os.path.join(tmpdir, 'long_imgs')

            # 1) Img2pdfPlugin
            option_pdf = JmOption.construct({
                'dir_rule': {'rule': 'Bd / Pname', 'base_dir': tmpdir},
                'download': {'metadata': True},
                'plugins': {
                    'after_album': [{
                        'plugin': 'img2pdf',
                        'kwargs': {'pdf_dir': pdf_dir, 'filename_rule': 'Aid', 'delete_original_file': True},
                    }],
                },
            })
            dl_pdf = JmDownloader(option_pdf)
            album_pdf = _make_album(album_id='311001', multi=False)
            photo_pdf = _make_photo(album=album_pdf, photo_id='311001', sort=1, name='PDF章节')
            dl_pdf.begin_manifest(album_pdf)
            pdf_photo_dir = _register_downloaded_images(dl_pdf, option_pdf, photo_pdf)
            dl_pdf.after_photo(photo_pdf)
            dl_pdf.after_album(album_pdf)
            self.assertTrue(os.path.isfile(os.path.join(pdf_dir, '311001.pdf')))
            self.assertFalse(os.path.exists(pdf_photo_dir))

            # 2) LongImgPlugin
            option_long = JmOption.construct({
                'dir_rule': {'rule': 'Bd / Pname', 'base_dir': tmpdir},
                'download': {'metadata': True},
                'plugins': {
                    'after_album': [{
                        'plugin': 'long_img',
                        'kwargs': {'img_dir': img_dir, 'filename_rule': 'Aid', 'delete_original_file': True},
                    }],
                },
            })
            dl_long = JmDownloader(option_long)
            album_long = _make_album(album_id='311002', multi=False)
            photo_long = _make_photo(album=album_long, photo_id='311002', sort=1, name='长图章节')
            dl_long.begin_manifest(album_long)
            long_photo_dir = _register_downloaded_images(dl_long, option_long, photo_long)
            dl_long.after_photo(photo_long)
            dl_long.after_album(album_long)
            self.assertTrue(os.path.isfile(os.path.join(img_dir, '311002.png')))
            self.assertFalse(os.path.exists(long_photo_dir))

    def test_metadata_plugin_dependencies_for_calibre(self):
        self.assertEqual(MetadataPlugin.required_dependencies_for({'targets': ['jms', 'comicinfo']}), ())
        self.assertEqual(
            MetadataPlugin.required_dependencies_for({'targets': ['jms', 'calibre']}),
            (('jmcomic_calibre', 'jmcomic-calibre'),),
        )

    def test_packer_util_uses_csafeloader_when_available(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            p = os.path.join(tmpdir, 'sample.yml')
            PackerUtil.pack({'k': '01234', 'title': '测试'}, p)
            data, _ = PackerUtil.unpack(p)
            self.assertEqual(data, {'k': '01234', 'title': '测试'})

    def test_download_progress_plugin_skips_in_cli_json_mode(self):
        orig_sync_cls = JmModuleConfig.CLASS_DOWNLOADER
        orig_async_cls = JmModuleConfig.CLASS_ASYNC_DOWNLOADER
        try:
            JmModuleConfig.CLASS_DOWNLOADER = JmDownloader
            JmModuleConfig.CLASS_ASYNC_DOWNLOADER = JmAsyncDownloader

            # 即使未安装 rich，--json 模式下初始化带 download.progress: true 的 Option 也不应报错或触发 warning
            with (
                patch.dict(sys.modules, {'rich': None}),
                patch.object(DownloadProgressPlugin, 'warning_lib_not_install') as mock_warn,
                patch.object(ProgressDownloader, 'use') as mock_sync_use,
                patch.object(AsyncProgressDownloader, 'use') as mock_async_use,
                jm_task_context(cli_json_mode=True),
            ):
                self.assertEqual(DownloadProgressPlugin.required_dependencies_for({}), ())
                option = JmOption.construct({'download': {'progress': True}})
                self.assertTrue(option.download.progress)

            mock_warn.assert_not_called()
            mock_sync_use.assert_not_called()
            mock_async_use.assert_not_called()
            self.assertIs(JmModuleConfig.CLASS_DOWNLOADER, JmDownloader)
            self.assertIs(JmModuleConfig.CLASS_ASYNC_DOWNLOADER, JmAsyncDownloader)
            self.assertEqual(DownloadProgressPlugin.required_dependencies_for({}), ('rich',))
        finally:
            JmModuleConfig.CLASS_DOWNLOADER = orig_sync_cls
            JmModuleConfig.CLASS_ASYNC_DOWNLOADER = orig_async_cls

    def test_reused_downloader_regenerates_metadata_after_zip_cleanup(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            zip_dir = os.path.join(tmpdir, 'zips')
            option = JmOption.construct({
                'dir_rule': {'rule': 'Bd / Pname', 'base_dir': tmpdir},
                'download': {'metadata': True},
                'plugins': {
                    'after_album': [{
                        'plugin': 'zip',
                        'kwargs': {
                            'level': 'album',
                            'zip_dir': zip_dir,
                            'filename_rule': 'Aid',
                            'delete_original_file': True,
                        },
                    }],
                },
            })
            downloader = JmDownloader(option)
            album = _make_album(album_id='610001', multi=False)
            photo = _make_photo(album=album, photo_id='610001', sort=1, name='复用下载器')

            downloader.begin_manifest(album)
            photo_dir = _register_downloaded_images(downloader, option, photo)
            yaml_path = os.path.join(photo_dir, '.meta_jm.yaml')

            downloader.after_photo(photo)
            self.assertTrue(downloader.has_written_metadata(photo.photo_id, 'yaml', yaml_path))
            downloader.after_album(album)
            self.assertFalse(os.path.exists(yaml_path))
            self.assertFalse(downloader.has_written_metadata(photo.photo_id, 'yaml', yaml_path))

            # 复用同一个 downloader 再次落盘，应重新写出被 ZIP 清理掉的元数据文件
            _register_downloaded_images(downloader, option, photo)
            downloader.after_photo(photo)
            self.assertTrue(os.path.isfile(yaml_path))
            self.assertTrue(downloader.has_written_metadata(photo.photo_id, 'yaml', yaml_path))

    def test_calibre_include_cover_tracks_cover_into_zip_sync_and_async(self):
        fake_calibre = types.ModuleType('jmcomic_calibre')
        fake_calibre.__spec__ = importlib.machinery.ModuleSpec('jmcomic_calibre', loader=None)

        def fake_export_opf(album, opf_path, fields=None, include_cover=False, on_ignored=None):
            cover_tag = '<reference type="cover" href="cover.jpg"/>' if include_cover else ''
            with open(opf_path, 'w', encoding='utf-8') as f:
                f.write(f'<package><metadata>{album.title}</metadata>{cover_tag}</package>')

        fake_calibre.export_opf = fake_export_opf

        class FakeSyncClient:
            def download_album_cover(self, album_id, save_path, size=''):
                _create_sample_image(save_path)

        class FakeAsyncClient:
            async def download_album_cover(self, album_id, save_path, size='', decode_executor=None):
                _create_sample_image(save_path)

        with patch.dict(sys.modules, {'jmcomic_calibre': fake_calibre}):
            for mode in ('sync', 'async'):
                with self.subTest(mode=mode), tempfile.TemporaryDirectory() as tmpdir:
                    zip_dir = os.path.join(tmpdir, 'zips')
                    option = JmOption.construct({
                        'dir_rule': {'rule': 'Bd / Atitle / Ptitle', 'base_dir': tmpdir},
                        'plugins': {
                            'after_photo': [{
                                'plugin': 'metadata',
                                'kwargs': {'targets': ['calibre'], 'calibre_include_cover': True},
                            }],
                            'after_album': [{
                                'plugin': 'zip',
                                'kwargs': {
                                    'level': 'album',
                                    'zip_dir': zip_dir,
                                    'filename_rule': 'Aid',
                                    'delete_original_file': True,
                                },
                            }],
                        },
                    })
                    album = _make_album(album_id='620001', multi=False)
                    photo = _make_photo(album=album, photo_id='620001', sort=1, name='封面测试')

                    if mode == 'sync':
                        downloader = JmDownloader(option)
                        downloader.client = FakeSyncClient()
                    else:
                        downloader = JmAsyncDownloader(option)
                        downloader.client = FakeAsyncClient()

                    downloader.begin_manifest(album)
                    photo_dir = _register_downloaded_images(downloader, option, photo)

                    if mode == 'sync':
                        downloader.after_photo(photo)
                    else:
                        asyncio.run(downloader.after_photo(photo))

                    cover_path = os.path.abspath(os.path.join(photo_dir, 'cover.jpg'))
                    opf_path = os.path.abspath(os.path.join(photo_dir, 'metadata.opf'))
                    self.assertTrue(os.path.isfile(cover_path))
                    self.assertTrue(os.path.isfile(opf_path))

                    tracked = downloader.get_metadata_filepaths(photo=photo)
                    self.assertEqual(set(tracked), {cover_path, opf_path})
                    self.assertEqual(len(tracked), 2)
                    # cover.jpg 不应混入正文图片页列表
                    image_paths = [img.save_path for _, img in downloader.download_success_dict[album][photo]]
                    self.assertNotIn(cover_path, image_paths)

                    if mode == 'sync':
                        downloader.after_album(album)
                    else:
                        asyncio.run(downloader.after_album(album))

                    zip_path = os.path.join(zip_dir, '620001.zip')
                    self.assertTrue(os.path.isfile(zip_path))
                    with zipfile.ZipFile(zip_path, 'r') as zf:
                        names = set(zf.namelist())
                        self.assertTrue(any(n.endswith('metadata.opf') for n in names), names)
                        self.assertTrue(any(n.endswith('cover.jpg') for n in names), names)
                        self.assertTrue(any(n.endswith('00001.jpg') for n in names), names)
                    self.assertFalse(os.path.exists(photo_dir))

    def test_download_cover_plugin_uses_shortened_dir_from_try_mkdir(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            option = JmOption.construct({
                'dir_rule': {'rule': 'Bd / Atitle', 'base_dir': tmpdir},
            })
            plugin = DownloadCoverPlugin.build(option)
            album = _make_album(album_id='630001', multi=False)
            shortened_dir = os.path.join(tmpdir, 'short_dir')

            def fake_try_mkdir(_target_dir: str) -> str:
                os.makedirs(shortened_dir, exist_ok=True)
                return shortened_dir

            with patch.object(JmcomicText, 'try_mkdir', side_effect=fake_try_mkdir) as mock_mkdir:
                save_path = plugin._resolve_cover_save_path(album, None, None)

            mock_mkdir.assert_called_once()
            self.assertEqual(save_path, os.path.join(shortened_dir, 'cover.jpg'))

    def test_metadata_partial_failure_still_records_earlier_targets(self):
        class FailingCoverSyncClient:
            def __init__(self):
                self.cover_calls = 0

            def download_album_cover(self, album_id, save_path, size=''):
                self.cover_calls += 1
                raise RuntimeError('cover download failed')

        class FailingCoverAsyncClient:
            def __init__(self):
                self.cover_calls = 0

            async def download_album_cover(self, album_id, save_path, size='', decode_executor=None):
                self.cover_calls += 1
                raise RuntimeError('cover download failed')

        fake_calibre = types.ModuleType('jmcomic_calibre')
        fake_calibre.__spec__ = importlib.machinery.ModuleSpec('jmcomic_calibre', loader=None)
        fake_calibre.export_opf = lambda *args, **kwargs: None

        scenarios = (
            ('missing_calibre', {'jmcomic_calibre': None}, ModuleNotFoundError, 0),
            ('cover_download_error', {'jmcomic_calibre': fake_calibre}, RuntimeError, 1),
        )
        for scenario, mod_patch, expected_exc, expected_cover_calls in scenarios:
            with patch.dict(sys.modules, mod_patch):
                for mode in ('sync', 'async'):
                    with self.subTest(scenario=scenario, mode=mode), tempfile.TemporaryDirectory() as tmpdir:
                        option = JmOption.construct({
                            'dir_rule': {'rule': 'Bd / Pname', 'base_dir': tmpdir},
                        })
                        album = _make_album(album_id='640001', multi=False)
                        photo = _make_photo(album=album, photo_id='640001', sort=1, name='部分失败测试')
                        if mode == 'sync':
                            downloader = JmDownloader(option)
                            downloader.client = FailingCoverSyncClient()
                        else:
                            downloader = JmAsyncDownloader(option)
                            downloader.client = FailingCoverAsyncClient()
                        photo_dir = _register_downloaded_images(downloader, option, photo)
                        plugin = MetadataPlugin.build(option)

                        with self.assertRaises(expected_exc):
                            if mode == 'sync':
                                plugin.invoke(
                                    targets=['jms', 'calibre'],
                                    calibre_include_cover=True,
                                    album=album,
                                    photo=photo,
                                    downloader=downloader,
                                )
                            else:
                                asyncio.run(
                                    plugin.async_invoke(
                                        targets=['jms', 'calibre'],
                                        calibre_include_cover=True,
                                        album=album,
                                        photo=photo,
                                        downloader=downloader,
                                    )
                                )

                        yaml_path = os.path.abspath(os.path.join(photo_dir, '.meta_jm.yaml'))
                        self.assertTrue(os.path.isfile(yaml_path))
                        self.assertIn(yaml_path, downloader.get_metadata_filepaths(photo=photo))
                        self.assertTrue(downloader.has_written_metadata(photo.photo_id, 'yaml', yaml_path))
                        self.assertEqual(downloader.client.cover_calls, expected_cover_calls)


if __name__ == '__main__':
    unittest.main()
