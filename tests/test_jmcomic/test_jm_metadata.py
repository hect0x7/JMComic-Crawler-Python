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
    find_metadata_files,
    jm_task_context,
    normalize_jms_format,
    normalize_metadata_targets,
    parse_metadata_comicinfo,
    parse_metadata_json,
    parse_metadata_opf,
    parse_metadata_yaml,
    read_dir_metadata,
    read_metadata_file,
    resolve_metadata_specs,
    serialize_metadata_comicinfo,
    serialize_metadata_json,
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


def _make_sync_downloader(option: JmOption, client=None) -> JmDownloader:
    """构造离线同步下载器，跳过 create_client() 的真实网络建连。"""
    class _OfflineJmDownloader(JmDownloader):
        def create_client(self):
            return client

    return _OfflineJmDownloader(option)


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
            [('json', 'meta_jm.json'), ('comicinfo', 'ComicInfo.xml'), ('opf', 'metadata.opf')],
        )

    def test_yaml_roundtrip_and_no_private_fields(self):
        album = _make_album(album_id='0422866', multi=True)
        photo = _make_photo(album=album, photo_id='0422866', sort=1, name='第1话 序章')
        data = build_photo_metadata(photo, album=album, downloaded_at='2026-12-21T12:00:00+08:00')

        self.assertNotIn('is_favorite', data)
        self.assertNotIn('liked', data)
        self.assertNotIn('photos', data)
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
        self.assertNotIn('photos', data)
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

            yaml_path = os.path.join(photo_dir, 'meta_jm.yml')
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
            downloader = _make_sync_downloader(option)
            album = _make_album(album_id='888222', multi=False)
            photo = _make_photo(album=album, photo_id='888222', sort=1, name='单章')
            downloader.begin_manifest(album)
            photo_dir = _register_downloaded_images(downloader, option, photo)

            downloader.after_photo(photo)
            self.assertTrue(os.path.isfile(os.path.join(photo_dir, 'meta_jm.yml')))
            self.assertTrue(os.path.isfile(os.path.join(photo_dir, 'ComicInfo.xml')))

            downloader.after_album(album)

            zip_path = os.path.join(zip_dir, '888222.zip')
            self.assertTrue(os.path.isfile(zip_path))
            with zipfile.ZipFile(zip_path, 'r') as zf:
                names = set(zf.namelist())
                self.assertTrue(any(n.endswith('meta_jm.yml') for n in names), names)
                self.assertTrue(any(n.endswith('ComicInfo.xml') for n in names), names)
                self.assertTrue(any(n.endswith('00001.jpg') for n in names), names)

            # 原图目录与元数据文件均应被清理干净
            self.assertFalse(os.path.exists(photo_dir))

    def test_feature_order_and_dedup_with_zip(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            zip_dir = os.path.join(tmpdir, 'zips')
            # 1) 仅通过 Feature 导出，故意把 export_zip 写在 export_metadata 前面，验证框架自动先跑 metadata
            option = JmOption.construct({
                'dir_rule': {'rule': 'Bd / Pname', 'base_dir': tmpdir},
            })
            downloader = _make_sync_downloader(option)
            album = _make_album(album_id='999333', multi=False)
            photo = _make_photo(album=album, photo_id='999333', sort=1, name='顺序测试')
            downloader.begin_manifest(album)
            photo_dir = _register_downloaded_images(downloader, option, photo)

            with jm_task_context(download_type='album'):
                downloader.add_features([
                    Feature.export_zip(zip_dir=zip_dir, filename_rule='Aid', delete_original_file=True),
                    Feature.export_metadata(targets=['jms']),
                ])
                downloader.after_album(album)

            zip_path = os.path.join(zip_dir, '999333.zip')
            with zipfile.ZipFile(zip_path, 'r') as zf:
                meta_entries = [n for n in zf.namelist() if n.endswith('meta_jm.yml')]
                self.assertEqual(len(meta_entries), 1, zf.namelist())
            self.assertFalse(os.path.exists(photo_dir))

            # 2) 同时开启 download.metadata 与 Feature.export_metadata：幂等重写且 ZIP 中仅收录一份 meta_jm.yml
            option_both = JmOption.construct({
                'dir_rule': {'rule': 'Bd / Pname', 'base_dir': tmpdir},
                'download': {'metadata': True},
            })
            dl_both = _make_sync_downloader(option_both)
            album2 = _make_album(album_id='999334', multi=False)
            photo2 = _make_photo(album=album2, photo_id='999334', sort=1, name='幂等重写测试')
            dl_both.begin_manifest(album2)
            photo_dir2 = _register_downloaded_images(dl_both, option_both, photo2)

            dl_both.after_photo(photo2)
            self.assertTrue(os.path.isfile(os.path.join(photo_dir2, 'meta_jm.yml')))
            with jm_task_context(download_type='album'):
                dl_both.add_features([
                    Feature.export_zip(zip_dir=zip_dir, filename_rule='Aid', delete_original_file=True),
                    Feature.export_metadata(targets=['jms']),
                ])
                dl_both.after_album(album2)

            zip_path2 = os.path.join(zip_dir, '999334.zip')
            with zipfile.ZipFile(zip_path2, 'r') as zf:
                meta_entries2 = [n for n in zf.namelist() if n.endswith('meta_jm.yml')]
                self.assertEqual(len(meta_entries2), 1, zf.namelist())
            self.assertFalse(os.path.exists(photo_dir2))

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
            dl_pdf = _make_sync_downloader(option_pdf)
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
            dl_long = _make_sync_downloader(option_long)
            album_long = _make_album(album_id='311002', multi=False)
            photo_long = _make_photo(album=album_long, photo_id='311002', sort=1, name='长图章节')
            dl_long.begin_manifest(album_long)
            long_photo_dir = _register_downloaded_images(dl_long, option_long, photo_long)
            dl_long.after_photo(photo_long)
            dl_long.after_album(album_long)
            self.assertTrue(os.path.isfile(os.path.join(img_dir, '311002.png')))
            self.assertFalse(os.path.exists(long_photo_dir))

    def test_calibre_opf_builtin_fallback_for_metadata_and_legacy_plugin(self):
        from jmcomic.jm_plugin import CalibreMetadataPlugin
        self.assertEqual(MetadataPlugin.required_dependencies_for({'targets': ['jms', 'comicinfo', 'calibre']}), ())
        self.assertEqual(CalibreMetadataPlugin.plugin_dependencies, ())

        album = _make_album(album_id='422866', multi=False)
        photo = _make_photo(album=album, photo_id='422866', sort=1, name='单章')

        # 未安装 jmcomic_calibre 时，metadata[calibre] 与老 calibre_metadata 插件均应走内置实现正常落盘
        with tempfile.TemporaryDirectory() as tmpdir, patch.dict(sys.modules, {'jmcomic_calibre': None}):
            option = JmOption.construct({
                'dir_rule': {'rule': 'Bd / Aid / Ptitle', 'base_dir': tmpdir},
                'download': {'metadata': ['calibre']},
            })
            dl = _make_sync_downloader(option)
            dl.begin_manifest(album)
            photo_dir = _register_downloaded_images(dl, option, photo)
            dl.after_photo(photo)
            opf_path = os.path.join(photo_dir, 'metadata.opf')
            self.assertTrue(os.path.isfile(opf_path))
            parsed = read_metadata_file(opf_path)
            self.assertEqual(parsed['album_id'], '422866')
            self.assertEqual(parsed['name'], album.name)
            self.assertEqual(parsed['authors'], ['作者A', '作者B'])
            self.assertEqual(parsed['tags'], list(album.tags))
            self.assertEqual(parsed['pub_date'], album.pub_date)

            # 老插件 calibre_metadata 也支持内置兜底（含 fields、on_ignored 与 include_cover manifest）
            legacy_plugin = CalibreMetadataPlugin(option)
            ignored_logs: list[str] = []
            legacy_plugin.log = lambda msg, topic='': ignored_logs.append(f'{topic}:{msg}')
            legacy_plugin.invoke(
                dir_rule={'base_dir': tmpdir, 'rule': 'Bd/legacy_{Aid}/metadata.opf'},
                album=album,
                include_cover=False,
                fields={'language': 'zh', 'not_a_dc_field': 'x'},
            )
            legacy_opf = os.path.join(tmpdir, 'legacy_422866', 'metadata.opf')
            self.assertTrue(os.path.isfile(legacy_opf))
            with open(legacy_opf, encoding='utf-8') as f:
                legacy_xml = f.read()
            self.assertIn('<dc:language>zh</dc:language>', legacy_xml)
            self.assertIn('id="uuid_id"', legacy_xml)
            self.assertIn('jmcomic:422866', legacy_xml)
            self.assertTrue(any('not_a_dc_field' in entry for entry in ignored_logs))

    def test_img2pdf_write_metadata_switch(self):
        from jmcomic.jm_plugin import Img2pdfPlugin
        captured: list[dict] = []
        fake_img2pdf = types.SimpleNamespace(
            convert=lambda paths, **kwargs: (captured.append(dict(kwargs)) or b'%PDF-1.4\n')
        )
        album = _make_album(album_id='311009', multi=False)
        photo = _make_photo(album=album, photo_id='311009', sort=1, name='单章')

        with tempfile.TemporaryDirectory() as tmpdir, patch.dict(sys.modules, {'img2pdf': fake_img2pdf}):
            img_base = os.path.join(tmpdir, 'images')
            pdf_dir = os.path.join(tmpdir, 'pdfs')
            option = JmOption.construct({'dir_rule': {'rule': 'Bd / Aid / Ptitle', 'base_dir': img_base}})
            dl = _make_sync_downloader(option)
            dl.begin_manifest(album)
            _register_downloaded_images(dl, option, photo)

            Img2pdfPlugin(option).invoke(album=album, downloader=dl, pdf_dir=pdf_dir, filename_rule='with_meta')
            Img2pdfPlugin(option).invoke(
                album=album, downloader=dl, pdf_dir=pdf_dir, filename_rule='no_meta', write_metadata=False
            )

        self.assertEqual(len(captured), 2)
        self.assertEqual(captured[0]['title'], album.name)
        self.assertEqual(captured[0]['author'], '作者A, 作者B')
        self.assertEqual(captured[0]['keywords'], list(album.tags))
        self.assertEqual(captured[1], {})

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
                        downloader = _make_sync_downloader(option, client=FakeSyncClient())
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

    def test_metadata_parsers_yaml_json_comicinfo_opf(self):
        album_multi = _make_album(album_id='0422866', multi=True)
        photo_multi = _make_photo(album=album_multi, photo_id='0422867', sort=2, name='第2话 展开')
        meta_multi = build_photo_metadata(photo_multi, album=album_multi, downloaded_at='2026-12-21T12:00:00+08:00')

        # 1) YAML & JSON 解析与非映射根节点
        self.assertEqual(parse_metadata_yaml(serialize_metadata_yaml(meta_multi))['album_id'], '0422866')
        self.assertEqual(parse_metadata_yaml('- a\n- b\n'), {})
        self.assertEqual(parse_metadata_json(serialize_metadata_json(meta_multi))['album_id'], '0422866')
        self.assertEqual(parse_metadata_json('[1, 2]'), {})
        with self.assertRaises(json.JSONDecodeError):
            parse_metadata_json('{bad json')

        # 2) ComicInfo.xml 多章回环解析
        ci_multi = parse_metadata_comicinfo(serialize_metadata_comicinfo(meta_multi))
        self.assertEqual(ci_multi['format'], 'comicinfo')
        self.assertEqual(ci_multi['source'], 'jmcomic')
        self.assertEqual(ci_multi['album_id'], '0422866')
        self.assertEqual(ci_multi['name'], '测试漫画: 标题 #1')
        self.assertEqual(ci_multi['authors'], ['作者A', '作者B'])
        self.assertEqual(ci_multi['tags'], ['中文', '全彩', 'yes', 'on'])
        self.assertEqual(ci_multi['actors'], ['角色甲', '角色乙'])
        self.assertEqual(ci_multi['description'], '第一行简介\n第二行简介')
        self.assertEqual(ci_multi['pub_date'], '2024-05-01')
        self.assertEqual(ci_multi['page_count'], 2)
        self.assertEqual(ci_multi['episodes_count'], 2)
        self.assertEqual(ci_multi['count'], 2)
        self.assertEqual(ci_multi['web'], 'https://18comic.vip/album/0422866/')
        self.assertEqual(
            ci_multi['photo'],
            {'photo_id': '0422867', 'index': 2, 'title': '第2话 展开', 'page_count': 2},
        )

        # 3) ComicInfo.xml 单章（Series 映射为 works）与异常/空输入
        album_single = _make_album(album_id='0422866', multi=False)
        photo_single = _make_photo(album=album_single, photo_id='0422866', sort=1, name='单章')
        ci_single = parse_metadata_comicinfo(
            serialize_metadata_comicinfo(build_photo_metadata(photo_single, album=album_single))
        )
        self.assertEqual(ci_single['name'], '测试漫画: 标题 #1')
        self.assertEqual(ci_single['works'], ['原作A'])
        self.assertEqual(parse_metadata_comicinfo('<Other><Title>x</Title></Other>'), {})
        with self.assertRaises(ValueError):
            parse_metadata_comicinfo('<ComicInfo><Title>broken')

        # 4) metadata.opf Dublin Core 解析与异常输入
        opf_xml = (
            '<?xml version="1.0" encoding="utf-8"?>'
            '<package xmlns="http://www.idpf.org/2007/opf" version="2.0">'
            '  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:opf="http://www.idpf.org/2007/opf">'
            '    <dc:identifier opf:scheme="JM">0422866</dc:identifier>'
            '    <dc:title>OPF 测试标题</dc:title>'
            '    <dc:creator opf:role="aut">作者A</dc:creator>'
            '    <dc:creator opf:role="aut">作者B</dc:creator>'
            '    <dc:subject>中文</dc:subject>'
            '    <dc:subject>全彩</dc:subject>'
            '    <dc:description>OPF 简介</dc:description>'
            '    <dc:date>2024-05-01</dc:date>'
            '    <dc:source>https://18comic.vip/album/0422866/</dc:source>'
            '  </metadata>'
            '</package>'
        )
        parsed_opf = parse_metadata_opf(opf_xml)
        self.assertEqual(parsed_opf['format'], 'opf')
        self.assertEqual(parsed_opf['source'], 'jmcomic')
        self.assertEqual(parsed_opf['album_id'], '0422866')
        self.assertEqual(parsed_opf['name'], 'OPF 测试标题')
        self.assertEqual(parsed_opf['authors'], ['作者A', '作者B'])
        self.assertEqual(parsed_opf['tags'], ['中文', '全彩'])
        self.assertEqual(parsed_opf['description'], 'OPF 简介')
        self.assertEqual(parsed_opf['pub_date'], '2024-05-01')
        self.assertEqual(parsed_opf['web'], 'https://18comic.vip/album/0422866/')
        # 带 jmcomic: 前缀的 identifier（无论是否带 opf:scheme）均应剥离前缀还原纯车号
        opf_prefixed = (
            '<package xmlns="http://www.idpf.org/2007/opf">'
            '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:opf="http://www.idpf.org/2007/opf">'
            '<dc:identifier opf:scheme="JMCOMIC">jmcomic:0422866</dc:identifier>'
            '<dc:title>前缀测试</dc:title>'
            '</metadata></package>'
        )
        parsed_prefixed = parse_metadata_opf(opf_prefixed)
        self.assertEqual(parsed_prefixed['album_id'], '0422866')
        self.assertEqual(parsed_prefixed['source'], 'jmcomic')
        opf_plain_prefixed = (
            '<package xmlns="http://www.idpf.org/2007/opf">'
            '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">'
            '<dc:identifier>jmcomic:0422866</dc:identifier>'
            '</metadata></package>'
        )
        parsed_plain_prefixed = parse_metadata_opf(opf_plain_prefixed)
        self.assertEqual(parsed_plain_prefixed['album_id'], '0422866')
        self.assertEqual(parsed_plain_prefixed['source'], 'jmcomic')
        self.assertEqual(parse_metadata_opf('<package/>'), {})
        with self.assertRaises(ValueError):
            parse_metadata_opf('<package><metadata></package>')

    def test_read_toolkit_priority_utf16_and_corrupt_skip(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            self.assertEqual(find_metadata_files(tmpdir), [])
            self.assertIsNone(read_dir_metadata(tmpdir))
            self.assertEqual(read_metadata_file(os.path.join(tmpdir, 'missing.yml')), {})

            # 写入全部 4 种已知元数据文件，核验优先级与损坏跳过
            yml_path = os.path.join(tmpdir, 'meta_jm.yml')
            json_path = os.path.join(tmpdir, 'meta_jm.json')
            xml_path = os.path.join(tmpdir, 'ComicInfo.xml')
            opf_path = os.path.join(tmpdir, 'metadata.opf')

            with open(yml_path, 'w', encoding='utf-8') as f:
                f.write('album_id: "100"\nname: "YAML标题"\nsource: "jmcomic"\n')
            with open(json_path, 'w', encoding='utf-8') as f:
                f.write(json.dumps({'album_id': '100', 'name': 'JSON标题', 'source': 'jmcomic'}, ensure_ascii=False))

            # 用带 BOM 的 UTF-16LE 写入 ComicInfo.xml，验证 UTF-16 XML 兼容
            ci_utf16 = (
                '<?xml version="1.0" encoding="utf-16"?>'
                '<ComicInfo><Title>UTF16 标题</Title><Writer>作者UTF16</Writer>'
                '<Notes>source=jmcomic; album_id=100; photo_id=100</Notes></ComicInfo>'
            )
            with open(xml_path, 'wb') as f:
                f.write(ci_utf16.encode('utf-16'))

            with open(opf_path, 'w', encoding='utf-8') as f:
                f.write(
                    '<package xmlns="http://www.idpf.org/2007/opf">'
                    '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">'
                    '<dc:title>OPF标题</dc:title>'
                    '</metadata></package>'
                )

            found = find_metadata_files(tmpdir)
            self.assertEqual(
                [os.path.basename(p) for p in found],
                ['meta_jm.yml', 'meta_jm.json', 'ComicInfo.xml', 'metadata.opf'],
            )

            # 优先级最高：meta_jm.yml
            top = read_dir_metadata(tmpdir)
            self.assertEqual(top['format'], 'yaml')
            self.assertEqual(top['source'], 'jmcomic')
            self.assertEqual(top['name'], 'YAML标题')
            self.assertEqual(top['filename'], 'meta_jm.yml')
            self.assertEqual(top['filepath'], os.path.abspath(yml_path))

            # 损坏 meta_jm.yml 和 meta_jm.json，应自动跳过并落到 UTF-16 ComicInfo.xml
            with open(yml_path, 'w', encoding='utf-8') as f:
                f.write(':::invalid: [yaml\n')
            with open(json_path, 'w', encoding='utf-8') as f:
                f.write('{broken json')
            self.assertEqual(read_metadata_file(yml_path), {})
            self.assertEqual(read_metadata_file(json_path), {})

            fallback = read_dir_metadata(tmpdir)
            self.assertEqual(fallback['format'], 'comicinfo')
            self.assertEqual(fallback['name'], 'UTF16 标题')
            self.assertEqual(fallback['authors'], ['作者UTF16'])
            self.assertEqual(fallback['filename'], 'ComicInfo.xml')

            # 再损坏 ComicInfo.xml，应继续降级到 metadata.opf
            with open(xml_path, 'w', encoding='utf-8') as f:
                f.write('<ComicInfo><broken')
            fallback_opf = read_dir_metadata(tmpdir)
            self.assertEqual(fallback_opf['format'], 'opf')
            self.assertEqual(fallback_opf['name'], 'OPF标题')
            self.assertEqual(fallback_opf['filename'], 'metadata.opf')

            # 全部损坏时返回 None
            with open(opf_path, 'w', encoding='utf-8') as f:
                f.write('<package><broken')
            self.assertIsNone(read_dir_metadata(tmpdir))

            # 无 <?xml ...?> 声明但正文包含 encoding="..." 的 ComicInfo.xml 仍按 UTF-8 正常解码
            xml_body_enc_path = os.path.join(tmpdir, 'body_encoding.xml')
            with open(xml_body_enc_path, 'wb') as f:
                f.write(
                    '<ComicInfo><Title>中文 encoding="not-a-real-charset"</Title></ComicInfo>'.encode('utf-8')
                )
            parsed_body_enc = read_metadata_file(xml_body_enc_path)
            self.assertEqual(parsed_body_enc['format'], 'comicinfo')
            self.assertEqual(parsed_body_enc['name'], '中文 encoding="not-a-real-charset"')


if __name__ == '__main__':
    unittest.main()
