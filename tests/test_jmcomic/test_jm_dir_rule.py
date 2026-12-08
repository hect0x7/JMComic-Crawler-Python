import os
import tempfile
import unittest
import zipfile

from jmcomic import DirRule, JmAlbumDetail, JmImageDetail, JmOption, JmPhotoDetail, ZipPlugin, fix_filepath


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


if __name__ == '__main__':
    unittest.main()
