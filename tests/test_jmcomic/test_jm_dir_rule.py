import asyncio
import os
import tempfile
import unittest
import zipfile

from jmcomic import (
    AsyncJmcomicClient,
    DeleteDuplicatedFilesPlugin,
    DirRule,
    JmAlbumDetail,
    JmAsyncDownloader,
    JmDetailClient,
    JmDownloader,
    JmImageDetail,
    JmImageResp,
    JmOption,
    JmPhotoDetail,
    ReplacePathStringPlugin,
    ZipPlugin,
    fix_filepath,
)


def _make_album_and_photo(album_id='123456', album_title='测试本子', author='作者A', photo_id='123456', photo_title='第1话'):
    album = JmAlbumDetail(
        album_id=album_id,
        scramble_id='220980',
        name=album_title,
        episode_list=[(photo_id, 1, photo_title)],
        page_count=1,
        pub_date='2026-01-01',
        update_date='2026-01-01',
        likes='10',
        views='100',
        comment_count=0,
        works=[],
        actors=[],
        tags=[],
        authors=[author],
        related_list=[],
    )
    photo = JmPhotoDetail(
        photo_id=photo_id,
        scramble_id='220980',
        name=photo_title,
        series_id='0',
        sort=1,
        tags='',
        page_arr=['00001.jpg'],
        data_original_domain='cdn.example.com',
        from_album=album,
    )
    return album, photo


class TestDirRuleAlbumRootDir(unittest.TestCase):

    def test_shorthand_rules_preserve_existing_behavior(self):
        album, _ = _make_album_and_photo()
        with tempfile.TemporaryDirectory() as tmp:
            base = fix_filepath(tmp)
            self.assertEqual(
                DirRule('Bd_Atitle_Ptitle', tmp).decide_album_root_dir(album),
                fix_filepath(os.path.join(base, '测试本子')),
            )
            self.assertEqual(
                DirRule('Bd/Aauthor/Atitle/Pindex', tmp).decide_album_root_dir(album),
                fix_filepath(os.path.join(base, '作者A', '测试本子')),
            )
            self.assertEqual(
                DirRule('Bd/Aid', tmp).decide_album_root_dir(album),
                fix_filepath(os.path.join(base, '123456')),
            )

    def test_fstring_and_literal_album_segments_preserved(self):
        album, _ = _make_album_and_photo()
        with tempfile.TemporaryDirectory() as tmp:
            base = fix_filepath(tmp)
            self.assertEqual(
                DirRule('Bd/[JM{Aalbum_id}]{Atitle}/Ptitle', tmp).decide_album_root_dir(album),
                fix_filepath(os.path.join(base, '[JM123456]测试本子')),
            )
            self.assertEqual(
                DirRule('Bd/{Aid}-{Atitle}/{Pindex}_{Ptitle}', tmp).decide_album_root_dir(album),
                fix_filepath(os.path.join(base, '123456-测试本子')),
            )
            self.assertEqual(
                DirRule('Bd/comics/[JM{Aid}]{Atitle}/Ptitle/images', tmp).decide_album_root_dir(album),
                fix_filepath(os.path.join(base, 'comics', '[JM123456]测试本子')),
            )
            self.assertEqual(
                DirRule('Bd/{{fixed}}/{Atitle}/Pindex', tmp).decide_album_root_dir(album),
                fix_filepath(os.path.join(base, '{fixed}', '测试本子')),
            )

    def test_photo_first_or_mixed_segment_stops_at_base_dir(self):
        album, _ = _make_album_and_photo()
        with tempfile.TemporaryDirectory() as tmp:
            base = fix_filepath(tmp)
            self.assertEqual(
                DirRule('Bd/{Pid}_{Ptitle}', tmp).decide_album_root_dir(album),
                base,
            )
            self.assertEqual(
                DirRule('Bd/{Aid}_{Ptitle}', tmp).decide_album_root_dir(album),
                base,
            )
            self.assertEqual(
                DirRule('Bd/Atitle/{Atitle:.{Pindex}}', tmp).decide_album_root_dir(album),
                fix_filepath(os.path.join(base, '测试本子')),
            )
            self.assertEqual(
                DirRule('Bd/{Atitle:.2}/Ptitle', tmp).decide_album_root_dir(album),
                fix_filepath(os.path.join(base, '测试')),
            )

    def test_replace_path_string_hooks_album_root_dir_and_zip_album_has_no_parent_segments(self):
        album, photo = _make_album_and_photo(album_title='禁漫测试本子')
        with tempfile.TemporaryDirectory() as tmp:
            opt = JmOption.default()
            opt.dir_rule = DirRule('Bd/{Aid}-{Atitle}/Ptitle', tmp)
            ReplacePathStringPlugin(opt).invoke(replace={'禁漫': 'JM'})

            album_dir = opt.dir_rule.decide_album_root_dir(album)
            photo_dir = opt.decide_image_save_dir(photo, ensure_exists=True)
            self.assertIn('123456-JM测试本子', album_dir)
            self.assertNotIn('禁漫', album_dir)
            self.assertTrue(fix_filepath(photo_dir).startswith(fix_filepath(album_dir)))

            img_path = os.path.join(photo_dir, '00001.jpg')
            with open(img_path, 'wb') as f:
                f.write(b'fake-jpeg')

            image = JmImageDetail(
                aid=photo.photo_id,
                scramble_id=photo.scramble_id,
                img_url='https://cdn.example.com/media/photos/123456/00001.jpg',
                img_file_name='00001',
                img_file_suffix='.jpg',
                from_photo=photo,
                query_params='',
                index=1,
            )
            image.save_path = img_path

            zip_path = os.path.join(tmp, 'replaced.zip')
            plugin = ZipPlugin(opt)
            with zipfile.ZipFile(zip_path, 'w') as zf:
                plugin.zip_album(album, {photo: [(img_path, image)]}, [], zf)

            with zipfile.ZipFile(zip_path, 'r') as zf:
                names = [n.replace('\\', '/') for n in zf.namelist()]
                self.assertEqual(names, ['第1话/00001.jpg'])

    def test_zip_sorts_entries_by_index_and_skips_missing_files_with_log(self):
        album = JmAlbumDetail(
            album_id='200001',
            scramble_id='220980',
            name='排序测试',
            episode_list=[('200001', 1, '第1话'), ('200002', 2, '第2话')],
            page_count=4,
            pub_date='2026-01-01',
            update_date='2026-01-01',
            likes='1',
            views='1',
            comment_count=0,
            works=[],
            actors=[],
            tags=[],
            authors=['作者A'],
            related_list=[],
        )
        p1 = JmPhotoDetail(
            photo_id='200001', scramble_id='220980', name='第1话', series_id='200001',
            sort=1, tags='', page_arr=['00001.jpg', '00002.jpg', '00003.jpg'],
            data_original_domain='cdn.example.com', from_album=album,
        )
        p2 = JmPhotoDetail(
            photo_id='200002', scramble_id='220980', name='第2话', series_id='200001',
            sort=2, tags='', page_arr=['00001.jpg', '00002.jpg'],
            data_original_domain='cdn.example.com', from_album=album,
        )

        with tempfile.TemporaryDirectory() as tmp:
            opt = JmOption.default()
            opt.dir_rule = DirRule('Bd/{Aid}-{Atitle}/Ptitle', tmp)
            d1 = opt.decide_image_save_dir(p1, ensure_exists=True)
            d2 = opt.decide_image_save_dir(p2, ensure_exists=True)

            def _mk_img(photo, idx, fname, create=True):
                fpath = os.path.join(d1 if photo is p1 else d2, fname)
                if create:
                    with open(fpath, 'wb') as f:
                        f.write(f'{photo.photo_id}-{idx}'.encode())
                img = JmImageDetail(
                    aid=photo.photo_id, scramble_id='220980',
                    img_url=f'https://cdn.example.com/media/photos/{photo.photo_id}/{fname}',
                    img_file_name=os.path.splitext(fname)[0], img_file_suffix='.jpg',
                    from_photo=photo, query_params='', index=idx,
                )
                img.save_path = fpath
                return (fpath, img)

            # 故意乱序插入：p2 先于 p1，图片 3/1/2 乱序，且 p1 的第 2 张不存在
            p1_items = [
                _mk_img(p1, 3, '00003.jpg', create=True),
                _mk_img(p1, 2, '00002.jpg', create=False),
                _mk_img(p1, 1, '00001.jpg', create=True),
            ]
            p2_items = [
                _mk_img(p2, 2, '00002.jpg', create=True),
                _mk_img(p2, 1, '00001.jpg', create=True),
            ]
            photo_dict = {p2: p2_items, p1: p1_items}

            plugin = ZipPlugin(opt)
            logs = []
            plugin.log = lambda msg, *a, **kw: logs.append(str(msg))

            album_zip = os.path.join(tmp, 'album.zip')
            with zipfile.ZipFile(album_zip, 'w') as zf:
                plugin.zip_album(album, photo_dict, [], zf)
            with zipfile.ZipFile(album_zip, 'r') as zf:
                names = [n.replace('\\', '/') for n in zf.namelist()]
                self.assertEqual(names, [
                    '第1话/00001.jpg',
                    '第1话/00003.jpg',
                    '第2话/00001.jpg',
                    '第2话/00002.jpg',
                ])
            self.assertTrue(any('00002.jpg' in m for m in logs))

            logs.clear()
            photo_zip = os.path.join(tmp, 'photo.zip')
            with zipfile.ZipFile(photo_zip, 'w') as zf:
                plugin.zip_photo(p1_items, [], zf)
            with zipfile.ZipFile(photo_zip, 'r') as zf:
                self.assertEqual(zf.namelist(), ['00001.jpg', '00003.jpg'])
            self.assertTrue(any('00002.jpg' in m for m in logs))

    def test_delete_duplicated_files_defaults_to_dry_run(self):
        album, photo = _make_album_and_photo()
        with tempfile.TemporaryDirectory() as tmp:
            opt = JmOption.default()
            opt.dir_rule = DirRule('Bd/{Aid}-{Atitle}/Ptitle', tmp)
            photo_dir = opt.decide_image_save_dir(photo, ensure_exists=True)
            f1 = os.path.join(photo_dir, '00001.jpg')
            f2 = os.path.join(photo_dir, '00002.jpg')
            for fp in (f1, f2):
                with open(fp, 'wb') as f:
                    f.write(b'same-bytes')

            plugin = DeleteDuplicatedFilesPlugin(opt)
            plugin.invoke(limit=2, album=album)
            # 默认 delete_original_file=False，仅记录不删除
            self.assertTrue(os.path.exists(f1))
            self.assertTrue(os.path.exists(f2))

            plugin.invoke(limit=2, album=album, delete_original_file=True)
            self.assertFalse(os.path.exists(f1))
            self.assertFalse(os.path.exists(f2))

    def test_download_by_photo_detail_creates_dir_after_check_photo(self):
        """
        source: https://github.com/hect0x7/JMComic-Crawler-Python/issues/611
        覆盖同步/异步下载器：先 check_photo 和 before_photo/skip，再建目录并写回 photo.save_path。
        """
        from test_jmcomic import http_response

        full_names = {'1481850': '汉化(标题)有修正', '1481853': '汉化(标题)无修正', '1481857': '汉化(标题)跳过章'}

        def _make_album():
            return JmAlbumDetail(
                album_id='1481850', scramble_id='220980', name='最棒的她',
                episode_list=[('1481850', '1', '有修正'), ('1481853', '2', '无修正'), ('1481857', '3', '跳过短名')],
                page_count=3, pub_date='2026-01-01', update_date='2026-01-01',
                likes='10', views='100', comment_count=0, works=[], actors=[], tags=[], authors=['作者A'], related_list=[],
            )

        def _make_photo(album, pid, fetch_album):
            return JmPhotoDetail(
                photo_id=str(pid), scramble_id='220980', name=full_names[str(pid)],
                series_id='1481850', sort=1, tags='', page_arr=['00001.jpg'],
                data_original_domain='cdn.example.com', from_album=album if fetch_album else None,
            )

        class StubSyncClient(JmDetailClient):
            def __init__(self, album): self._album = album
            def get_album_detail(self, album_id, allow_redirect=True): return self._album
            def get_photo_detail(self, photo_id, fetch_album=True, fetch_scramble_id=True):
                return _make_photo(self._album, photo_id, fetch_album)
            def download_by_image_detail(self, image, img_save_path, decode_image=True):
                open(img_save_path, 'wb').close()

        class StubAsyncClient(AsyncJmcomicClient):
            def __init__(self, album): self._album = album
            async def setup(self): pass
            async def close(self): pass
            async def get_album_detail(self, album_id, allow_redirect=True): return self._album
            async def get_photo_detail(self, photo_id, fetch_album=True, fetch_scramble_id=True):
                return _make_photo(self._album, photo_id, fetch_album)
            async def get_jm_image(self, img_url: str) -> JmImageResp:
                return JmImageResp(http_response('fake-jpeg', img_url, status_code=200))

        def _mutate_photo(photo):
            if photo.photo_id == '1481853':
                photo.name = f'{photo.name}-重命名'
            elif photo.photo_id == '1481857':
                photo.skip = True

        def _assert_result(tmp, opt, album, dler):
            album_dir = os.path.join(tmp, '1481850')
            expected_dirs = sorted(['汉化(标题)有修正', '汉化(标题)无修正-重命名'])
            self.assertEqual(sorted(os.listdir(album_dir)), expected_dirs)
            for name in expected_dirs:
                self.assertEqual(os.listdir(os.path.join(album_dir, name)), ['00001.jpg'])
            for photo in dler.download_success_dict[album]:
                expected = '' if photo.skip else fix_filepath(opt.decide_image_save_dir(photo, ensure_exists=False))
                self.assertEqual(fix_filepath(photo.save_path), expected)

        sync_album = _make_album()

        class SyncDler(JmDownloader):
            def create_client(self): return StubSyncClient(sync_album)
            def before_photo(self, photo):
                _mutate_photo(photo)
                super().before_photo(photo)

        with tempfile.TemporaryDirectory() as tmp:
            opt = JmOption.default()
            opt.dir_rule = DirRule('Bd_Aid_Pname', tmp)
            with SyncDler(opt) as dler:
                dler.download_album('1481850')
            _assert_result(tmp, opt, sync_album, dler)

        async_album = _make_album()

        class AsyncDler(JmAsyncDownloader):
            async def before_photo(self, photo):
                _mutate_photo(photo)
                await super().before_photo(photo)

        async def _run_async():
            with tempfile.TemporaryDirectory() as tmp:
                opt = JmOption.default()
                opt.dir_rule = DirRule('Bd_Aid_Pname', tmp)
                opt.download.image.decode = False
                opt.new_jm_async_client = lambda **_kw: StubAsyncClient(async_album)
                async with AsyncDler(opt) as dler:
                    await dler.download_album('1481850')
                _assert_result(tmp, opt, async_album, dler)

        asyncio.run(_run_async())

    def test_dynamic_multi_segment_dir_rule_and_filename_guard(self):
        from unittest.mock import patch
        from jmcomic import JmModuleConfig, JmcomicException

        album, photo = _make_album_and_photo(album_title='主本子', photo_title='第1话')

        with tempfile.TemporaryDirectory() as tmp:
            base = fix_filepath(tmp)

            # 1) AFIELD_ADVICE 动态增层（含 replace、路径穿越段过滤与 Unicode 空白/尾部点清洗）+ PFIELD_ADVICE 空列表减层
            with patch.dict(
                JmModuleConfig.AFIELD_ADVICE,
                {'custom_dir': lambda a: ['旧分组', '..', ' .. ', '.', None, '', '子目录/A. . \u3000']},
            ), patch.dict(
                JmModuleConfig.PFIELD_ADVICE,
                {'sub_dir': lambda p: []},
            ):
                dr = DirRule('Bd / Acustom_dir / Psub_dir', tmp, replace={'旧分组': '新分组'})
                expected_album = fix_filepath(os.path.join(base, '新分组', '子目录_A'))
                self.assertEqual(dr.decide_album_root_dir(album), expected_album)
                self.assertEqual(dr.decide_image_save_dir(album, photo), expected_album)

            # 2) PFIELD_ADVICE tuple 动态增层，且 apply_rule_to_filename 拒绝多段序列、兼容 int 标量与尾部空白清洗
            with patch.dict(JmModuleConfig.PFIELD_ADVICE, {'sub_dir': lambda p: ('分卷1', '第1话')}):
                dr = DirRule('Bd / Aid / Psub_dir', tmp)
                self.assertEqual(
                    dr.decide_image_save_dir(album, photo),
                    fix_filepath(os.path.join(base, '123456', '分卷1', '第1话')),
                )
                with self.assertRaises(JmcomicException):
                    DirRule.apply_rule_to_filename(album, photo, 'Psub_dir')
                self.assertEqual(DirRule.apply_rule_to_filename(album, photo, 'Pindex'), '1')
                self.assertEqual(DirRule.apply_rule_to_filename(album, photo, '{Ptitle}. \u3000\xa0'), '第1话')

    def test_duplicate_sort_episode_distinct_and_sequential_pindex(self):
        """
        source: https://github.com/hect0x7/JMComic-Crawler-Python/issues/611

        对齐真实本子 JM1307338（两篇不同章节同为 sort=12）及 HTML 双套 DOM 重复 photo_id 场景：
        1. distinct_episode 按 photo_id 去重并归一化为连续 '1'..'N'，不误删同 sort 章节；
        2. check_photo 后 photo.sort 保留服务端原始值，photo.album_index / photo.index / Pindex 保持连续唯一；
        3. 未关联 from_album 时回退 sort（含单章 sort=2 -> 1）。
        """
        raw_episodes = [
            ('1296215', '11', '第11篇'),
            ('1422712', '12', '无修正A'),
            ('1421722', '12', '无修正B'),
            ('1422712', '12', '无修正A'),  # 模拟 HTML 重复渲染同 photo_id
            ('1415764', '13', '无修正C'),
        ]
        album = JmAlbumDetail(
            album_id='1307338', scramble_id='220980', name='COMIC 失乐天',
            episode_list=raw_episodes, page_count=4, pub_date='2026-03-01', update_date='2026-03-01',
            likes='1', views='1', comment_count=0, works=[], actors=[], tags=[], authors=['作者A'], related_list=[],
        )
        self.assertEqual(
            album.episode_list,
            [
                ('1296215', '1', '第11篇'),
                ('1422712', '2', '无修正A'),
                ('1421722', '3', '无修正B'),
                ('1415764', '4', '无修正C'),
            ],
        )
        # 未触发 check_photo 刷新前，Psort 也应保留服务端原始 sort，Pindex 为连续顺序号
        self.assertEqual([photo.sort for photo in album], [11, 12, 12, 13])
        self.assertEqual([photo.index for photo in album], [1, 2, 3, 4])

        # 模拟 check_photo 用服务端原始 sort=12 覆写两章，验证 Pindex 仍唯一连续且 Psort 保留原值
        class StubClient(JmDetailClient):
            def get_photo_detail(self, photo_id, fetch_album=True, fetch_scramble_id=True):
                sort_map = {'1296215': 11, '1422712': 12, '1421722': 12, '1415764': 13}
                return JmPhotoDetail(
                    photo_id=str(photo_id), scramble_id='220980', name=f'标题-{photo_id}',
                    series_id='1307338', sort=sort_map[str(photo_id)], tags='',
                    page_arr=['00001.jpg'], data_original_domain='cdn.example.com',
                    from_album=album if fetch_album else None,
                )

        client = StubClient()
        with tempfile.TemporaryDirectory() as tmp:
            dr = DirRule('Bd / Aauthor / Atitle / Pindex', tmp)
            dirs = []
            for expected_idx, photo in enumerate(album, 1):
                client.check_photo(photo)
                self.assertEqual(photo.album_index, expected_idx)
                self.assertEqual(photo.index, expected_idx)
                self.assertEqual(photo.get_properties_dict()['Pindex'], expected_idx)
                dirs.append(os.path.basename(os.path.normpath(dr.decide_image_save_dir(album, photo))))

            self.assertEqual(album[1].sort, 12)
            self.assertEqual(album[2].sort, 12)
            self.assertEqual(dirs, ['1', '2', '3', '4'])

        # 无 from_album 时回退 sort（含单章 sort=2 -> 1）
        detached_multi = JmPhotoDetail('1421722', '无修正B', '1307338', sort=12, from_album=None)
        self.assertEqual(detached_multi.album_index, 12)
        self.assertEqual(detached_multi.index, 12)
        detached_single = JmPhotoDetail('438516', '单章', '0', sort=2, from_album=None)
        self.assertEqual(detached_single.album_index, 1)
        self.assertEqual(detached_single.index, 1)


if __name__ == '__main__':
    unittest.main()
