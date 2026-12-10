import os
import tempfile
import unittest
import zipfile

from jmcomic import (
    DeleteDuplicatedFilesPlugin,
    DirRule,
    JmAlbumDetail,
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

    def test_zip_album_relative_path_with_prefixed_fstring_dir_rule(self):
        album, photo = _make_album_and_photo()
        with tempfile.TemporaryDirectory() as tmp:
            opt = JmOption.default()
            opt.dir_rule = DirRule('Bd/[JM{Aalbum_id}]{Atitle}/Ptitle', tmp)

            photo_dir = opt.decide_image_save_dir(photo, ensure_exists=True)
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

            zip_path = os.path.join(tmp, 'out.zip')
            plugin = ZipPlugin(opt)
            path_to_delete = []
            with zipfile.ZipFile(zip_path, 'w') as zf:
                plugin.zip_album(album, {photo: [(img_path, image)]}, path_to_delete, zf)

            with zipfile.ZipFile(zip_path, 'r') as zf:
                names = [n.replace('\\', '/') for n in zf.namelist()]
                self.assertEqual(names, ['第1话/00001.jpg'])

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
                self.assertTrue(all('..' not in n for n in names))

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


if __name__ == '__main__':
    unittest.main()
