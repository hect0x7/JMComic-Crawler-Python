import traceback
from typing import Iterable

from test_jmcomic import *


class Test_Api(JmTestConfigurable):

    def test_download_photo_by_id(self):
        """
        测试jmcomic模块的api的使用
        """
        photo_id = "438516"
        jmcomic.download_photo(photo_id, self.option)

    def test_download_album_by_id(self):
        """
        测试jmcomic模块的api的使用
        """
        album_id = '438516'
        jmcomic.download_album(album_id, self.option)

    def test_batch(self):
        album_ls = str_to_list('''
        326361
        366867
        438516
        ''')

        test_cases: Iterable = [
            {e: None for e in album_ls}.keys(),
            {i: e for i, e in enumerate(album_ls)}.values(),
            set(album_ls),
            tuple(album_ls),
            album_ls,
        ]

        for case in test_cases:
            ret1 = jmcomic.download_album(case, self.option)
            self.assertEqual(len(ret1), len(album_ls), str(case))

            ret2 = jmcomic.download_album(case, self.option)
            self.assertEqual(len(ret2), len(album_ls), str(case))

        # 测试 Generator
        ret2 = jmcomic.download_album((e for e in album_ls), self.option)
        self.assertEqual(len(ret2), len(album_ls), 'Generator')

    def test_get_jmcomic_domain(self):
        func_list = {
            self.client.get_html_domain,
            self.client.get_html_domain_all,
            # JmModuleConfig.get_jmcomic_url,
            # JmModuleConfig.get_jmcomic_domain_all,
        }

        exception_list = []

        def run_func_async(func):
            try:
                print(func())
            except BaseException as e:
                exception_list.append(e)
                traceback.print_exc()

        multi_thread_launcher(
            iter_objs=func_list,
            apply_each_obj_func=run_func_async,
        )

        if len(exception_list) == 0:
            return

        if self.client.is_api():
            return

        for e in exception_list:
            print(e)

        raise AssertionError(exception_list)

    def test_partial_exception(self):
        class TestDownloader(JmDownloader):
            def do_filter(self, detail: DetailEntity):
                if detail.is_photo():
                    return detail[0:2]
                if detail.is_album():
                    return detail[0:2]
                return super().do_filter(detail)

            @catch_exception
            def download_by_image_detail(self, image: JmImageDetail):
                raise Exception('test_partial_exception')

            @catch_exception
            def download_by_photo_detail(self, photo: JmPhotoDetail):
                if photo.index != 2:
                    raise Exception('test_partial_exception')
                return super().download_by_photo_detail(photo)

        self.assertRaises(
            PartialDownloadFailedException,
            lambda: download_album(182150, downloader=TestDownloader, check_exception=True)
        )
        self.assertRaises(
            PartialDownloadFailedException,
            lambda: download_photo(182151, downloader=TestDownloader, check_exception=True)
        )

    def test_multi_chapter_bd_aid_pname_no_empty_dir_issue_611(self):
        """
        source: https://github.com/hect0x7/JMComic-Crawler-Python/issues/611

        多章节本子 1481850 使用 Bd_Aid_Pname 下载前 3 章（每章 1 张图）时，
        不应按 episode_list 短名建出空文件夹，且 photo.save_path 与最终目录一致。
        """
        import tempfile

        class LimitedDownloader(JmDownloader):
            def do_filter(self, detail: DetailEntity):
                if detail.is_album():
                    return detail[0:3]
                if detail.is_photo():
                    return detail[0:1]
                return super().do_filter(detail)

        with tempfile.TemporaryDirectory() as tmp:
            option = self.new_option()
            option.dir_rule = DirRule('Bd_Aid_Pname', tmp)
            album, dler = download_album('1481850', option, downloader=LimitedDownloader)

            album_dir = os.path.join(tmp, '1481850')
            photos = list(dler.download_success_dict[album].keys())
            self.assertEqual(len(photos), 3)

            actual_dirs = sorted(d for d in os.listdir(album_dir) if os.path.isdir(os.path.join(album_dir, d)))
            expected_dirs = sorted(
                os.path.basename(os.path.normpath(option.decide_image_save_dir(p, ensure_exists=False)))
                for p in photos
            )
            self.assertEqual(actual_dirs, expected_dirs)
            for d in actual_dirs:
                self.assertGreater(len(os.listdir(os.path.join(album_dir, d))), 0)
            for p in photos:
                self.assertEqual(fix_filepath(p.save_path), fix_filepath(option.decide_image_save_dir(p, ensure_exists=False)))

