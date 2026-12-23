import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from jmcomic import (
    JmAlbumDetail,
    JmImageDetail,
    JmOption,
    JmPhotoDetail,
)


def _make_album_and_photo(album_id='123456', album_title='禁漫测试本子', photo_title='第1话'):
    album = JmAlbumDetail(
        album_id=album_id,
        scramble_id='220980',
        name=album_title,
        episode_list=[(album_id, '1', photo_title)],
        page_count=2,
        pub_date='2025-01-01',
        update_date='2025-01-01',
        likes='10',
        views='100',
        comment_count=0,
        works=[],
        actors=[],
        authors=['作者A'],
        tags=['中文'],
        description='',
        series_id='0',
    )
    photo = JmPhotoDetail(
        photo_id=album_id,
        scramble_id='220980',
        name=photo_title,
        series_id=album_id,
        sort=1,
        tags='',
        page_arr=['00001.webp', '00002.gif'],
        author='作者A',
        from_album=album,
    )
    return album, photo


class TestJmImplicitPluginsAndInlineRules(unittest.TestCase):
    def test_dir_rule_replace_and_legacy_plugin_absorption(self):
        album, photo = _make_album_and_photo(album_title='kyockcho_测试本子')
        with tempfile.TemporaryDirectory() as tmp:
            opt = JmOption.construct({
                'dir_rule': {'rule': 'Bd / {Aid}-{Atitle} / Ptitle', 'base_dir': tmp},
                'plugins': {
                    'after_init': [{
                        'plugin': 'replace_path_string',
                        'kwargs': {'replace': {'kyockcho': 'きょくちょ'}},
                    }],
                },
            })
            # 旧插件应已反向写入 dir_rule.replace，并从 plugins.after_init 丢弃
            self.assertEqual(opt.dir_rule.replace, {'kyockcho': 'きょくちょ'})
            self.assertNotIn('after_init', opt.plugins.src_dict)

            album_dir = opt.dir_rule.decide_album_root_dir(album)
            photo_dir = opt.decide_image_save_dir(photo, ensure_exists=False)
            self.assertIn('123456-きょくちょ_测试本子', album_dir)
            self.assertIn('123456-きょくちょ_测试本子', photo_dir)

            # copy_option 与 to_file / from_file 均保持生效
            copied = opt.copy_option()
            self.assertEqual(copied.dir_rule.replace, {'kyockcho': 'きょくちょ'})
            self.assertIn('123456-きょくちょ_测试本子', copied.dir_rule.decide_album_root_dir(album))

            yml = os.path.join(tmp, 'opt.yml')
            opt.to_file(yml)
            reloaded = JmOption.from_file(yml)
            self.assertEqual(reloaded.dir_rule.replace, {'kyockcho': 'きょくちょ'})
            self.assertNotIn('after_init', reloaded.plugins.src_dict)

    def test_explicit_dir_rule_replace_wins_over_legacy_plugin(self):
        with tempfile.TemporaryDirectory() as tmp:
            opt = JmOption.construct({
                'dir_rule': {'rule': 'Bd / Pname', 'base_dir': tmp, 'replace': {'a': 'NEW'}},
                'plugins': {
                    'after_init': [{
                        'plugin': 'replace_path_string',
                        'kwargs': {'replace': {'a': 'OLD', 'b': 'B'}},
                    }],
                },
            })
            self.assertEqual(opt.dir_rule.replace, {'a': 'NEW', 'b': 'B'})
            self.assertNotIn('after_init', opt.plugins.src_dict)

    def test_download_image_allowed_suffix_and_legacy_plugin_absorption(self):
        _, photo = _make_album_and_photo()
        with tempfile.TemporaryDirectory() as tmp:
            opt = JmOption.construct({
                'dir_rule': {'rule': 'Bd / Pname', 'base_dir': tmp},
                'plugins': {
                    'after_init': [{
                        'plugin': 'image_suffix_filter',
                        'kwargs': {'allowed_orig_suffix': ['.gif']},
                    }],
                },
            })
            self.assertEqual(opt.download.image.allowed_suffix, ['.gif'])
            self.assertNotIn('after_init', opt.plugins.src_dict)

            img_webp = JmImageDetail(
                aid=photo.photo_id, scramble_id='220980',
                img_url='https://example.com/00001.webp',
                img_file_name='00001', img_file_suffix='.webp', from_photo=photo,
            )
            img_gif = JmImageDetail(
                aid=photo.photo_id, scramble_id='220980',
                img_url='https://example.com/00002.gif',
                img_file_name='00002', img_file_suffix='.gif', from_photo=photo,
            )

            copied = opt.copy_option()
            copied.decide_download_cache(img_webp)
            copied.decide_download_cache(img_gif)
            self.assertTrue(img_webp.skip)
            self.assertFalse(img_gif.skip)

            # allowed_suffix 显式为空列表时全部跳过，不等价于未配置 None
            opt_empty = JmOption.construct({
                'dir_rule': {'rule': 'Bd / Pname', 'base_dir': tmp},
                'download': {'image': {'allowed_suffix': []}},
            })
            opt_empty.decide_download_cache(img_gif)
            self.assertTrue(img_gif.skip)

    def test_download_cover_implicit_plugin_paths(self):
        album, photo = _make_album_and_photo()
        recorded = []

        class FakeClient:
            def download_album_cover(self, aid, save_path, size):
                recorded.append((aid, save_path, size))

        downloader = SimpleNamespace(client=FakeClient())

        with tempfile.TemporaryDirectory() as tmp:
            # 1) 含本子层目录（Bd / Aid / Ptitle）-> 封面落在 decide_album_root_dir(album)/cover.jpg
            opt_nested = JmOption.construct({
                'dir_rule': {'rule': 'Bd / Aid / Ptitle', 'base_dir': tmp},
                'download': {'cover': '_3x4'},
            })
            self.assertNotIn('after_album', opt_nested.plugins.src_dict)
            opt_nested.call_all_plugin('after_album', album=album, downloader=downloader)
            self.assertEqual(len(recorded), 1)
            self.assertEqual(recorded[0][0], '123456')
            self.assertEqual(recorded[0][2], '_3x4')
            self.assertEqual(
                os.path.normcase(recorded[0][1]),
                os.path.normcase(os.path.join(opt_nested.dir_rule.decide_album_root_dir(album), 'cover.jpg')),
            )

            # 2) 无本子层目录（Bd / Ptitle）-> 同样按 decide_album_root_dir(album) 落在 Bd/cover.jpg
            recorded.clear()
            opt_flat = JmOption.construct({
                'dir_rule': {'rule': 'Bd / Ptitle', 'base_dir': tmp},
                'download': {'cover': True},
            })
            opt_flat.call_all_plugin('after_album', album=album, photo=photo, downloader=downloader)
            self.assertEqual(len(recorded), 1)
            self.assertEqual(recorded[0][2], '')
            self.assertEqual(
                os.path.normcase(recorded[0][1]),
                os.path.normcase(os.path.join(opt_flat.dir_rule.decide_album_root_dir(album), 'cover.jpg')),
            )
            self.assertEqual(
                os.path.normcase(recorded[0][1]),
                os.path.normcase(os.path.join(tmp, 'cover.jpg')),
            )

            # 3) 字典写法支持自定义 size 与 dir_rule
            recorded.clear()
            opt_dict = JmOption.construct({
                'dir_rule': {'rule': 'Bd / Ptitle', 'base_dir': tmp},
                'download': {
                    'cover': {
                        'size': '_3x4',
                        'dir_rule': {'base_dir': tmp, 'rule': 'Bd / covers / {Aid}_cover.jpg'},
                    },
                },
            })
            opt_dict.call_all_plugin('after_album', album=album, downloader=downloader)
            self.assertEqual(len(recorded), 1)
            self.assertEqual(recorded[0][2], '_3x4')
            self.assertEqual(
                os.path.normcase(recorded[0][1]),
                os.path.normcase(os.path.join(tmp, 'covers', '123456_cover.jpg')),
            )

    def test_explicit_download_cover_wins_over_implicit_shortcut(self):
        album, photo = _make_album_and_photo()
        recorded = []

        class FakeClient:
            def download_album_cover(self, aid, save_path, size):
                recorded.append((aid, save_path, size))

        downloader = SimpleNamespace(client=FakeClient())

        with tempfile.TemporaryDirectory() as tmp:
            explicit_cfg = {
                'plugin': 'download_cover',
                'kwargs': {
                    'size': '_3x4',
                    'dir_rule': {
                        'base_dir': tmp,
                        'rule': 'Bd / {Aid}_explicit.jpg',
                    },
                },
            }
            for shortcut_val in (True, '_3x4'):
                recorded.clear()
                opt = JmOption.construct({
                    'dir_rule': {'rule': 'Bd / Atitle / Ptitle', 'base_dir': tmp},
                    'download': {'cover': shortcut_val},
                    'plugins': {
                        'after_album': [explicit_cfg],
                    },
                })
                self.assertEqual(opt.get_implicit_plugins('after_album'), [])
                effective = opt.get_effective_plugins('after_album')
                self.assertEqual(len(effective), 1)
                self.assertEqual(effective[0]['plugin'], 'download_cover')
                self.assertEqual(effective[0]['kwargs']['size'], '_3x4')
                self.assertEqual(effective[0]['kwargs']['dir_rule']['rule'], 'Bd / {Aid}_explicit.jpg')

                opt.call_all_plugin('after_album', album=album, photo=photo, downloader=downloader)
                self.assertEqual(len(recorded), 1)
                self.assertEqual(recorded[0][0], '123456')
                self.assertEqual(recorded[0][2], '_3x4')
                self.assertEqual(
                    os.path.normcase(recorded[0][1]),
                    os.path.normcase(os.path.join(tmp, '123456_explicit.jpg')),
                )

            # 跨阶段显式配置（对齐 option_file_syntax.md 的 plugins.before_album 示例）同样让路
            recorded.clear()
            opt_cross_stage = JmOption.construct({
                'dir_rule': {'rule': 'Bd / Atitle / Ptitle', 'base_dir': tmp},
                'download': {'cover': True},
                'plugins': {
                    'before_album': [explicit_cfg],
                },
            })
            self.assertEqual(opt_cross_stage.get_implicit_plugins('after_album'), [])
            self.assertEqual(opt_cross_stage.get_effective_plugins('after_album'), [])
            opt_cross_stage.call_all_plugin('before_album', album=album, photo=photo, downloader=downloader)
            opt_cross_stage.call_all_plugin('after_album', album=album, photo=photo, downloader=downloader)
            self.assertEqual(len(recorded), 1)
            self.assertEqual(
                os.path.normcase(recorded[0][1]),
                os.path.normcase(os.path.join(tmp, '123456_explicit.jpg')),
            )

    def test_download_progress_implicit_plugin_and_no_reapply_on_copy(self):
        invoked = []

        def _fake_invoke(self_plugin, **kwargs):
            invoked.append(kwargs)

        with tempfile.TemporaryDirectory() as tmp, \
             patch('jmcomic.jm_plugin.DownloadProgressPlugin.invoke', _fake_invoke), \
             patch('jmcomic.jm_plugin.DownloadProgressPlugin.check_plugin_dependency') as mock_dep:
            opt = JmOption.construct({
                'dir_rule': {'rule': 'Bd / Pname', 'base_dir': tmp},
                'download': {'progress': True},
            })
            self.assertNotIn('after_init', opt.plugins.src_dict)
            self.assertEqual(len(invoked), 1)
            self.assertTrue(mock_dep.called)

            # copy_option() 不应重复触发 download_progress
            copied = opt.copy_option()
            self.assertEqual(len(invoked), 1)
            self.assertIsNot(copied, opt)

    def test_p0_filtered_out_images_do_not_delete_existing_files_in_pdf_or_long_img(self):
        from PIL import Image
        from jmcomic import Img2pdfPlugin, JmDownloader, LongImgPlugin

        album, photo = _make_album_and_photo()
        with tempfile.TemporaryDirectory() as tmp:
            pdf_dir = os.path.join(tmp, 'pdfs')
            img_dir = os.path.join(tmp, 'long')
            opt = JmOption.construct({
                'dir_rule': {'rule': 'Bd / Pname', 'base_dir': tmp},
                'download': {'image': {'allowed_suffix': ['.gif']}},
            })
            photo_dir = opt.decide_image_save_dir(photo, ensure_exists=True)
            historical_jpg = os.path.join(photo_dir, 'old_history.jpg')
            Image.new('RGB', (16, 16), color=(10, 20, 30)).save(historical_jpg)

            # downloader 存在，但本次全部图片被过滤，download_success_dict 记录为空
            with patch.object(opt, 'build_jm_client', return_value=SimpleNamespace()):
                downloader = JmDownloader(opt)
            downloader.download_success_dict[album] = {photo: []}

            Img2pdfPlugin(opt).invoke(photo=photo, downloader=downloader, pdf_dir=pdf_dir, delete_original_file=True)
            LongImgPlugin(opt).invoke(photo=photo, downloader=downloader, img_dir=img_dir, delete_original_file=True)

            # 历史旧图必须完好保留，不得被误删或错误打包生成 pdf/png
            self.assertTrue(os.path.isfile(historical_jpg))
            self.assertEqual(os.listdir(pdf_dir) if os.path.isdir(pdf_dir) else [], [])
            self.assertEqual(os.listdir(img_dir) if os.path.isdir(img_dir) else [], [])

    def test_p1_async_calibre_cover_is_awaited(self):
        import asyncio
        import sys
        import types
        from jmcomic import Feature, JmAsyncDownloader, jm_task_context

        album, photo = _make_album_and_photo(album_id='700100')
        events = []

        class _AsyncFakeClient:
            async def download_album_cover(self, aid, save_path, size, decode_executor=None):
                events.append(('cover', aid, save_path))
                with open(save_path, 'wb') as f:
                    f.write(b'fake-cover')

        fake_calibre = types.ModuleType('jmcomic_calibre')

        def _fake_export_opf(album, opf_path, fields=None, include_cover=False, on_ignored=None):
            events.append(('opf', include_cover, os.path.isfile(os.path.join(os.path.dirname(opf_path), 'cover.jpg'))))
            with open(opf_path, 'w', encoding='utf-8') as f:
                f.write('<package/>')

        fake_calibre.export_opf = _fake_export_opf

        with tempfile.TemporaryDirectory() as tmp, patch.dict(sys.modules, {'jmcomic_calibre': fake_calibre}):
            opt = JmOption.construct({'dir_rule': {'rule': 'Bd / Pname', 'base_dir': tmp}})
            downloader = JmAsyncDownloader(opt)
            downloader.client = _AsyncFakeClient()
            downloader.download_success_dict[album] = {photo: []}

            async def _run():
                with jm_task_context(download_type='album'):
                    downloader.add_features([
                        Feature.export_metadata(targets=['calibre'], calibre_include_cover=True),
                    ])
                    await downloader.after_album(album)

            asyncio.run(_run())
            self.assertEqual(events[0][0], 'cover')
            self.assertEqual(events[1], ('opf', True, True))

    def test_explicit_metadata_wins_over_implicit_shortcut(self):
        with tempfile.TemporaryDirectory() as tmp:
            opt = JmOption.construct({
                'dir_rule': {'rule': 'Bd / Pname', 'base_dir': tmp},
                'download': {'metadata': ['jms', 'comicinfo']},
                'plugins': {
                    'after_photo': [{
                        'plugin': 'metadata',
                        'kwargs': {
                            'targets': ['jms'],
                            'jms_format': 'json',
                        },
                    }],
                },
            })
            self.assertEqual(opt.get_implicit_plugins('after_photo'), [])
            effective = opt.get_effective_plugins('after_photo')
            self.assertEqual(len(effective), 1)
            self.assertEqual(effective[0]['plugin'], 'metadata')
            self.assertEqual(effective[0]['kwargs'], {'targets': ['jms'], 'jms_format': 'json'})

            # 全阶段显式优先：在 after_album 配置显式 metadata 同样让 after_photo 快捷开关整体让路
            opt_other_stage = JmOption.construct({
                'dir_rule': {'rule': 'Bd / Pname', 'base_dir': tmp},
                'download': {'metadata': True},
                'plugins': {
                    'after_album': [{'plugin': 'metadata', 'kwargs': {'targets': ['jms'], 'jms_format': 'json'}}],
                },
            })
            self.assertEqual(opt_other_stage.get_implicit_plugins('after_photo'), [])

    def test_p2_dir_rule_replace_preserves_order_after_yaml_roundtrip(self):
        album1, _ = _make_album_and_photo(album_id='101', album_title='A', photo_title='作品一')
        with tempfile.TemporaryDirectory() as tmp:
            # replace 顺序在 YAML 导出重载后必须保持不变（B->C, A->B 应把 A 变成 B 而非 C）
            opt = JmOption.construct({
                'dir_rule': {'rule': 'Bd / Atitle', 'base_dir': tmp, 'replace': {'B': 'C', 'A': 'B'}},
            })
            before = opt.dir_rule.decide_album_root_dir(album1)
            yml = os.path.join(tmp, 'order.yml')
            opt.to_file(yml)
            reloaded = JmOption.from_file(yml)
            after = reloaded.dir_rule.decide_album_root_dir(album1)
            self.assertEqual(before, after)
            self.assertTrue(after.endswith(os.sep + 'B') or after.endswith('/B'))

    def test_deconstruct_omits_dir_rule_replace_when_none(self):
        with tempfile.TemporaryDirectory() as tmp:
            opt_default = JmOption.construct({
                'dir_rule': {'rule': 'Bd / Pname', 'base_dir': tmp},
            })
            self.assertIsNone(opt_default.dir_rule.replace)
            self.assertNotIn('replace', opt_default.deconstruct()['dir_rule'])

            opt_with_replace = JmOption.construct({
                'dir_rule': {'rule': 'Bd / Pname', 'base_dir': tmp, 'replace': {'foo': 'bar'}},
            })
            self.assertEqual(opt_with_replace.deconstruct()['dir_rule']['replace'], {'foo': 'bar'})


if __name__ == '__main__':
    unittest.main()
