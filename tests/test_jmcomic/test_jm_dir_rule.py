import os
import tempfile
import unittest
import zipfile

from jmcomic import (
    DeleteDuplicatedFilesPlugin,
    DirRule,
    JmAlbumDetail,
    JmDownloader,
    JmImageDetail,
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


class _StubClient:
    def __init__(self, fail_check=False):
        self.fail_check = fail_check

    def check_photo(self, _photo):
        if self.fail_check:
            raise RuntimeError('check failed')


class _StubDownloader(JmDownloader):
    def __init__(self, option, client):
        self._stub_client = client
        super().__init__(option)

    def create_client(self):
        return self._stub_client


class _SkipPhotoDownloader(_StubDownloader):
    def before_photo(self, photo):
        photo.skip = True


class TestMultiChapterEmptyAndMissingDirs(unittest.TestCase):
    """Issue #611: Bd_Aid_Pname 下载多章节时出现空文件夹、重复标题文件夹和缺失章节。"""

    def _make_multi_album(self, episode_list):
        return JmAlbumDetail(
            album_id='999001',
            scramble_id='220980',
            name='连载测试',
            episode_list=episode_list,
            page_count=10,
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

    def _make_photo(self, album, photo_id='1001', name='第1话', sort=1):
        return JmPhotoDetail(
            photo_id=photo_id,
            scramble_id='220980',
            name=name,
            series_id=album.album_id,
            sort=sort,
            tags='',
            page_arr=['00001.jpg'],
            data_original_domain='cdn.example.com',
            from_album=album,
        )

    def test_same_sort_different_photo_id_are_not_dropped(self):
        # 同一话数的“有修正”/“无修正”是两个真实章节，只按 photo_id 去重，
        # 完全重复的同一 photo_id 仍只保留一份。
        album = self._make_multi_album([
            ('1002', '1', 'XXX汉化组(标题名)无修正'),
            ('1001', '1', 'XXX汉化组(标题名)有修正'),
            ('1003', '2', '第2话'),
            ('1003', '2', '第2话'),
        ])
        self.assertEqual(len(album), 3)
        self.assertEqual(
            [ep[0] for ep in album.episode_list],
            ['1002', '1001', '1003'],
        )

    def test_slash_in_photo_name_does_not_create_nested_suffix_dir(self):
        album, _ = _make_album_and_photo(album_id='999001')
        with tempfile.TemporaryDirectory() as tmp:
            photo = self._make_photo(album, name='第1话 / 无修正')
            rule = DirRule('Bd_Aid_Pname', tmp)
            save_dir = rule.decide_image_save_dir(album, photo)
            expected = fix_filepath(os.path.join(tmp, album.album_id, '第1话 _ 无修正'))
            self.assertEqual(fix_filepath(save_dir), expected)
            os.makedirs(save_dir, exist_ok=True)
            self.assertFalse(os.path.exists(os.path.join(tmp, album.album_id, '无修正')))

    def test_long_photo_name_shortened_per_segment_distinct_and_consistent(self):
        # 两个长标题只在结尾不同（有修正/无修正），旧的整路径截断会把它们
        # 压成同一个文件夹；按组件缩短并加哈希后缀后必须仍然区分开，
        # 且 ensure_exists=True/False 算出的路径必须一致。
        album = self._make_multi_album([('1001', '1', 'x')])
        with tempfile.TemporaryDirectory() as tmp:
            opt = JmOption.construct({'dir_rule': {'rule': 'Bd_Aid_Pname', 'base_dir': tmp}})
            dirs = {}
            for label, suffix in (('a', '有修正'), ('b', '无修正')):
                photo = self._make_photo(album, name='汉' * 90 + suffix)
                uncreated = opt.decide_image_save_dir(photo, ensure_exists=False)
                created = opt.decide_image_save_dir(photo, ensure_exists=True)
                self.assertEqual(uncreated, created, label)
                self.assertTrue(os.path.isdir(created), label)
                component = created.rstrip('/').split('/')[-1]
                self.assertLessEqual(len(component), 100, label)
                self.assertLessEqual(len(component.encode('utf-8')), 255, label)
                dirs[label] = created
            self.assertNotEqual(dirs['a'], dirs['b'])

    def test_try_mkdir_shortens_only_long_component(self):
        from jmcomic.jm_toolkit import JmcomicText

        with tempfile.TemporaryDirectory() as tmp:
            long_name = '汉' * 90 + '有修正'
            target = os.path.join(tmp, '999001', long_name)
            result = JmcomicText.try_mkdir(target)
            self.assertTrue(result.startswith(fix_filepath(tmp).rstrip('/')))
            self.assertTrue(os.path.isdir(result))
            component = result.rstrip('/').split('/')[-1]
            self.assertLessEqual(len(component), 100)
            self.assertLessEqual(len(component.encode('utf-8')), 255)
            # 组件缩短结果应当与 DirRule 按同一规则算出的路径一致
            album = self._make_multi_album([('1001', '1', long_name)])
            photo = self._make_photo(album, name=long_name)
            self.assertEqual(
                fix_filepath(result),
                fix_filepath(DirRule('Bd_Aid_Pname', tmp).decide_image_save_dir(album, photo)),
            )

    def test_skipped_photo_creates_no_empty_dir(self):
        album, _ = _make_album_and_photo(album_id='999001')
        with tempfile.TemporaryDirectory() as tmp:
            opt = JmOption.construct({'dir_rule': {'rule': 'Bd_Aid_Pname', 'base_dir': tmp}})
            photo = self._make_photo(album)
            downloader = _SkipPhotoDownloader(opt, _StubClient())
            downloader.download_by_photo_detail(photo)
            self.assertFalse(os.path.exists(photo.save_path))
            self.assertFalse(os.path.exists(os.path.join(tmp, album.album_id)))

    def test_failed_check_photo_creates_no_empty_dir(self):
        album, _ = _make_album_and_photo(album_id='999001')
        with tempfile.TemporaryDirectory() as tmp:
            opt = JmOption.construct({'dir_rule': {'rule': 'Bd_Aid_Pname', 'base_dir': tmp}})
            photo = self._make_photo(album)
            downloader = _StubDownloader(opt, _StubClient(fail_check=True))
            with self.assertRaises(RuntimeError):
                downloader.download_by_photo_detail(photo)
            self.assertFalse(os.path.exists(os.path.join(tmp, album.album_id)))

    def test_remove_empty_photo_dir_prunes_parents_but_keeps_base_and_files(self):
        album, _ = _make_album_and_photo(album_id='999001')
        with tempfile.TemporaryDirectory() as tmp:
            opt = JmOption.construct({'dir_rule': {'rule': 'Bd_Aid_Pname', 'base_dir': tmp}})
            photo = self._make_photo(album)
            downloader = _StubDownloader(opt, _StubClient())

            photo.save_path = opt.decide_image_save_dir(photo, ensure_exists=True)
            downloader._remove_empty_photo_dir(photo)
            self.assertFalse(os.path.exists(photo.save_path))
            self.assertFalse(os.path.exists(os.path.join(tmp, album.album_id)))
            self.assertTrue(os.path.isdir(tmp))

            # 文件夹里有文件时不得删除
            photo.save_path = opt.decide_image_save_dir(photo, ensure_exists=True)
            with open(os.path.join(photo.save_path, '00001.jpg'), 'wb') as f:
                f.write(b'fake-jpeg')
            downloader._remove_empty_photo_dir(photo)
            self.assertTrue(os.path.isfile(os.path.join(photo.save_path, '00001.jpg')))


if __name__ == '__main__':
    unittest.main()
