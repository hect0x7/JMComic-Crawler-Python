import asyncio
import io
import os
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from unittest.mock import patch

from PIL import Image

from jmcomic import (
    AsyncJmcomicClient,
    JmAlbumDetail,
    JmAsyncDownloader,
    JmImageClient,
    JmImageDetail,
    JmImageResp,
    JmImageTool,
    JmOption,
    JmPhotoDetail,
)


def _make_striped_image(width: int = 20, height: int = 37) -> Image.Image:
    """构造每一行颜色唯一的测试图片（高度 37 确保对常见分割数存在余数）。"""
    img = Image.new('RGB', (width, height))
    for y in range(height):
        color = (y * 5 % 256, y * 7 % 256, y * 11 % 256)
        for x in range(width):
            img.putpixel((x, y), color)
    return img


def _image_to_bytes(img: Image.Image, fmt: str = 'PNG') -> bytes:
    buf = io.BytesIO()
    img.save(buf, format=fmt)
    return buf.getvalue()


class _FakeSyncImageClient(JmImageClient):
    def __init__(self, img_bytes: bytes, status_code: int = 200):
        self._img_bytes = img_bytes
        self._status_code = status_code

    def get_jm_image(self, img_url) -> JmImageResp:
        raw = SimpleNamespace(
            status_code=self._status_code,
            content=self._img_bytes,
            text='',
            url=img_url,
        )
        return JmImageResp(raw)


class _FakeAsyncImageClient(AsyncJmcomicClient):
    def __init__(self, img_bytes: bytes, status_code: int = 200):
        self._img_bytes = img_bytes
        self._status_code = status_code

    async def get_jm_image(self, img_url) -> JmImageResp:
        raw = SimpleNamespace(
            status_code=self._status_code,
            content=self._img_bytes,
            text='',
            url=img_url,
        )
        return JmImageResp(raw)


class TestMemoryImageDecode(unittest.TestCase):

    def test_decode_image_num_zero_returns_original(self):
        src = _make_striped_image()
        out = JmImageTool.decode_image(0, src)
        self.assertIs(out, src)

    def test_decode_image_matches_decode_and_save_pixels(self):
        src = _make_striped_image(20, 37)
        num = 6
        mem_img = JmImageTool.decode_image(num, src)
        self.assertNotEqual(mem_img.tobytes(), src.tobytes())

        with tempfile.TemporaryDirectory() as tmp:
            save_path = os.path.join(tmp, 'decoded.png')
            JmImageTool.decode_and_save(num, src, save_path)
            with Image.open(save_path) as disk_img:
                self.assertEqual(mem_img.tobytes(), disk_img.tobytes())

    def test_resp_to_decoded_image_handles_query_gif_and_skip_flags(self):
        src = _make_striped_image(16, 35)
        raw_bytes = _image_to_bytes(src, 'PNG')
        url_with_query = 'https://cdn.example.com/media/photos/450000/00001.webp?v=1700000000'
        resp = JmImageResp(SimpleNamespace(status_code=200, content=raw_bytes, text='', url=url_with_query))

        # 正常解码：与手动剥 query 算分割数再解码完全一致
        expected_num = JmImageTool.get_num_by_url(220980, url_with_query.split('?')[0])
        self.assertGreater(expected_num, 0)
        expected = JmImageTool.decode_image(expected_num, src)
        actual = resp.to_decoded_image(scramble_id=220980)
        self.assertEqual(actual.tobytes(), expected.tobytes())

        # decode_image=False 或 scramble_id=None 返回原图
        self.assertEqual(resp.to_decoded_image(scramble_id=220980, decode_image=False).tobytes(), src.tobytes())
        self.assertEqual(resp.to_decoded_image(scramble_id=None).tobytes(), src.tobytes())

        # .gif 免解密（大小写与 query 均兼容）
        gif_bytes = _image_to_bytes(src, 'GIF')
        gif_url = 'https://cdn.example.com/media/photos/450000/00002.GIF?v=123'
        gif_resp = JmImageResp(SimpleNamespace(status_code=200, content=gif_bytes, text='', url=gif_url))
        gif_out = gif_resp.to_decoded_image(scramble_id=220980)
        with Image.open(io.BytesIO(gif_bytes)) as gif_orig:
            self.assertEqual(gif_out.convert('RGB').tobytes(), gif_orig.convert('RGB').tobytes())

    def test_sync_client_get_decoded_image_and_by_detail(self):
        src = _make_striped_image(16, 35)
        raw_bytes = _image_to_bytes(src, 'PNG')
        client = _FakeSyncImageClient(raw_bytes)
        url = 'https://cdn.example.com/media/photos/450000/00001.webp'

        num = JmImageTool.get_num_by_url(220980, url)
        expected = JmImageTool.decode_image(num, src)

        img1 = client.get_decoded_image(url, scramble_id=220980)
        self.assertEqual(img1.tobytes(), expected.tobytes())

        photo = JmPhotoDetail(
            photo_id='450000',
            scramble_id='220980',
            name='ch1',
            series_id='0',
            sort=1,
            tags='',
            page_arr=['00001.webp'],
            data_original_domain='cdn.example.com',
        )
        detail = JmImageDetail(
            aid='450000',
            scramble_id='220980',
            img_url=url,
            img_file_name='00001',
            img_file_suffix='.webp',
            from_photo=photo,
            query_params='',
            index=1,
        )
        img2 = client.get_decoded_image_by_detail(detail)
        self.assertEqual(img2.tobytes(), expected.tobytes())

    def test_async_client_get_decoded_image_and_by_detail(self):
        src = _make_striped_image(16, 35)
        raw_bytes = _image_to_bytes(src, 'PNG')
        client = _FakeAsyncImageClient(raw_bytes)
        url = 'https://cdn.example.com/media/photos/450000/00001.webp'

        num = JmImageTool.get_num_by_url(220980, url)
        expected = JmImageTool.decode_image(num, src)

        photo = JmPhotoDetail(
            photo_id='450000',
            scramble_id='220980',
            name='ch1',
            series_id='0',
            sort=1,
            tags='',
            page_arr=['00001.webp'],
            data_original_domain='cdn.example.com',
        )
        detail = JmImageDetail(
            aid='450000',
            scramble_id='220980',
            img_url=url,
            img_file_name='00001',
            img_file_suffix='.webp',
            from_photo=photo,
            query_params='',
            index=1,
        )

        async def _run():
            with ThreadPoolExecutor(max_workers=1) as pool:
                img1 = await client.get_decoded_image(url, scramble_id=220980, decode_executor=pool)
                img2 = await client.get_decoded_image_by_detail(detail, decode_executor=pool)
                return img1, img2

        img1, img2 = asyncio.run(_run())
        self.assertEqual(img1.tobytes(), expected.tobytes())
        self.assertEqual(img2.tobytes(), expected.tobytes())

    def test_get_num_by_url_strips_query_and_skips_gif(self):
        url_plain = 'https://cdn.example.com/media/photos/450000/00001.webp'
        url_query = f'{url_plain}?v=1700000000'
        self.assertEqual(
            JmImageTool.get_num_by_url(220980, url_query),
            JmImageTool.get_num_by_url(220980, url_plain),
        )
        self.assertEqual(
            JmImageTool.get_num_by_url(220980, 'https://cdn.example.com/media/photos/450000/00002.GIF?v=123'),
            0,
        )
        self.assertEqual(
            JmImageTool.get_num_by_url(220980, 'https://cdn.example.com/media/photos/100/00001.webp?v=123'),
            0,
        )

    def test_transfer_to_skips_pil_for_gif_and_num_zero_when_suffix_matches(self):
        fake_raw = b'RAW-BYTES-NOT-EVEN-A-VALID-IMAGE'

        with tempfile.TemporaryDirectory() as tmp:
            # 1. .GIF?v=... 保存为 .gif（大小写不敏感匹配）直接写原始字节，不调用 open_image
            gif_resp = JmImageResp(SimpleNamespace(
                status_code=200,
                content=fake_raw,
                text='',
                url='https://cdn.example.com/media/photos/450000/00002.GIF?v=123',
            ))
            gif_path = os.path.join(tmp, '00002.gif')
            with patch.object(JmImageTool, 'open_image', side_effect=AssertionError('should skip PIL')) as mock_open:
                gif_resp.transfer_to(gif_path, scramble_id=220980, decode_image=True)
                mock_open.assert_not_called()
            with open(gif_path, 'rb') as f:
                self.assertEqual(f.read(), fake_raw)

            # 2. aid < scramble_id (num == 0) 且后缀一致时直接写原始字节，不调用 open_image
            no_scramble_resp = JmImageResp(SimpleNamespace(
                status_code=200,
                content=fake_raw,
                text='',
                url='https://cdn.example.com/media/photos/100/00001.webp?v=456',
            ))
            webp_path = os.path.join(tmp, '00001.webp')
            with patch.object(JmImageTool, 'open_image', side_effect=AssertionError('should skip PIL')) as mock_open:
                no_scramble_resp.transfer_to(webp_path, scramble_id=220980, decode_image=True)
                mock_open.assert_not_called()
            with open(webp_path, 'rb') as f:
                self.assertEqual(f.read(), fake_raw)

            # 3. num == 0 但目标后缀不一致时，仍经 PIL 转换格式
            src = _make_striped_image(12, 18)
            png_bytes = _image_to_bytes(src, 'PNG')
            convert_resp = JmImageResp(SimpleNamespace(
                status_code=200,
                content=png_bytes,
                text='',
                url='https://cdn.example.com/media/photos/100/00003.png?v=789',
            ))
            jpg_path = os.path.join(tmp, '00003.jpg')
            convert_resp.transfer_to(jpg_path, scramble_id=220980, decode_image=True)
            with Image.open(jpg_path) as converted:
                self.assertEqual(converted.format, 'JPEG')
                self.assertEqual(converted.size, (12, 18))

    def test_temporary_images_are_closed_after_decode_and_save(self):
        src = _make_striped_image(16, 35)
        raw_bytes = _image_to_bytes(src, 'PNG')
        closed_events = []

        orig_open = JmImageTool.open_image
        orig_decode = JmImageTool.decode_image

        def tracking_open(fp):
            img = orig_open(fp)
            real_close = img.close

            def tracked_close():
                closed_events.append('src')
                real_close()

            img.close = tracked_close
            return img

        def tracking_decode(num, img_src):
            img = orig_decode(num, img_src)
            if img is not img_src:
                real_close = img.close

                def tracked_close():
                    closed_events.append('decoded')
                    real_close()

                img.close = tracked_close
            return img

        with tempfile.TemporaryDirectory() as tmp:
            # transfer_to 解密分支：同时关闭临时 src 与临时 decoded
            url = 'https://cdn.example.com/media/photos/450000/00001.png'
            resp = JmImageResp(SimpleNamespace(status_code=200, content=raw_bytes, text='', url=url))
            out_path = os.path.join(tmp, 'decoded.png')
            with patch.object(JmImageTool, 'open_image', side_effect=tracking_open), \
                    patch.object(JmImageTool, 'decode_image', side_effect=tracking_decode):
                resp.transfer_to(out_path, scramble_id=220980, decode_image=True)
            self.assertEqual(closed_events.count('decoded'), 1)
            self.assertEqual(closed_events.count('src'), 1)

            # save_resp_img(need_convert=True)：关闭临时 opened Image
            closed_events.clear()
            jpg_path = os.path.join(tmp, 'converted.jpg')
            with patch.object(JmImageTool, 'open_image', side_effect=tracking_open):
                JmImageTool.save_resp_img(resp, jpg_path, need_convert=True)
            self.assertEqual(closed_events, ['src'])

            # to_decoded_image(num > 0)：关闭临时 src，保留返回的 decoded 可读
            closed_events.clear()
            with patch.object(JmImageTool, 'open_image', side_effect=tracking_open):
                decoded_img = resp.to_decoded_image(scramble_id=220980, decode_image=True)
            self.assertEqual(closed_events, ['src'])
            self.assertEqual(decoded_img.size, (16, 35))
            decoded_img.close()

            # decode_and_save 不关闭调用方传入的 img_src
            caller_src = _make_striped_image(16, 35)
            JmImageTool.decode_and_save(6, caller_src, os.path.join(tmp, 'caller.png'))
            self.assertEqual(caller_src.tobytes(), src.tobytes())
            caller_src.close()

            # 异步下载器 _download_single_image 复用 JmImageResp.transfer_to：
            # 1) num > 0 解密落盘关闭临时 src 与 decoded
            # 2) decode_image=False 且跨格式转换时关闭临时 src
            # 3) aid < scramble_id (num == 0) 且同后缀时免 PIL 直存
            option = JmOption.default()
            option.download.cache = False
            dler = JmAsyncDownloader(option, decode_worker=1)
            dler.client = _FakeAsyncImageClient(raw_bytes)
            photo = JmPhotoDetail(
                photo_id='450000',
                scramble_id='220980',
                name='ch1',
                series_id='0',
                sort=1,
                tags='',
                page_arr=['00001.png'],
                data_original_domain='cdn.example.com',
            )
            album = JmAlbumDetail(
                album_id='450000',
                scramble_id='220980',
                name='album',
                episode_list=[('450000', '1', 'ch1')],
                page_count=1,
                pub_date='',
                update_date='',
                likes='0',
                views='0',
                comment_count=0,
                works=[],
                actors=[],
                tags=[],
                authors=['author'],
            )
            photo.from_album = album
            dler.download_success_dict = {album: {photo: []}}

            try:
                async_dec_path = os.path.join(tmp, 'async_decoded.png')
                img_dec = JmImageDetail(
                    aid='450000',
                    scramble_id='220980',
                    img_url=url,
                    img_file_name='00001',
                    img_file_suffix='.png',
                    from_photo=photo,
                )
                closed_events.clear()
                with patch.object(option, 'decide_image_filepath', return_value=async_dec_path), \
                        patch.object(JmImageTool, 'open_image', side_effect=tracking_open), \
                        patch.object(JmImageTool, 'decode_image', side_effect=tracking_decode):
                    asyncio.run(dler._download_single_image(img_dec))
                self.assertEqual(closed_events.count('decoded'), 1)
                self.assertEqual(closed_events.count('src'), 1)

                async_conv_path = os.path.join(tmp, 'async_converted.jpg')
                closed_events.clear()
                with patch.object(option, 'decide_image_filepath', return_value=async_conv_path), \
                        patch.object(option, 'decide_download_image_decode', return_value=False), \
                        patch.object(JmImageTool, 'open_image', side_effect=tracking_open):
                    asyncio.run(dler._download_single_image(img_dec))
                self.assertEqual(closed_events, ['src'])

                old_url = 'https://cdn.example.com/media/photos/100000/00001.png'
                img_old = JmImageDetail(
                    aid='100000',
                    scramble_id='220980',
                    img_url=old_url,
                    img_file_name='00001',
                    img_file_suffix='.png',
                    from_photo=photo,
                )
                async_raw_path = os.path.join(tmp, 'async_old_raw.png')
                closed_events.clear()
                with patch.object(option, 'decide_image_filepath', return_value=async_raw_path), \
                        patch.object(option, 'decide_download_image_decode', return_value=True), \
                        patch.object(JmImageTool, 'open_image', side_effect=tracking_open):
                    asyncio.run(dler._download_single_image(img_old))
                self.assertEqual(closed_events, [])
                with open(async_raw_path, 'rb') as f:
                    self.assertEqual(f.read(), raw_bytes)
            finally:
                dler.shutdown()

    def test_image_detail_is_gif_case_insensitive(self):
        detail = JmImageDetail(
            aid='450000',
            scramble_id='220980',
            img_url='https://cdn.example.com/media/photos/450000/00001.GIF',
            img_file_name='00001',
            img_file_suffix='.GIF',
        )
        self.assertTrue(detail.is_gif)

    def test_path_tools_handle_url_query_fragment_and_local_hash_paths(self):
        from jmcomic.common import get_file_name, get_file_suffix, suffix_not_equal

        # URL with query & fragment
        self.assertEqual(get_file_name('https://x/1.gif?v=1.2#a'), '1.gif')
        self.assertEqual(get_file_name('https://x/1.gif?v=1.2#a', trim_suffix=True), '1')
        self.assertEqual(get_file_suffix('https://x/1.gif?v=1.2#a'), '.gif')
        self.assertEqual(get_file_suffix('https://x/1.gif?v=1.2#a', trim_dot=True), 'gif')
        self.assertFalse(suffix_not_equal('https://x/1.gif?v=1.2#a', '/d/a #3/1.gif'))
        self.assertFalse(suffix_not_equal('https://x/00001.JPG?v=9#top', 'D:/comics/番外 #3/00001.jpg'))
        self.assertTrue(suffix_not_equal('https://x/00001.webp?v=9#top', 'D:/comics/番外 #3/00001.png'))

        # Local path containing '#' is NOT truncated, and pathlib.Path is supported
        from pathlib import Path
        self.assertEqual(get_file_name('D:/comics/番外 #3/00001.jpg'), '00001.jpg')
        self.assertEqual(get_file_suffix('D:/comics/番外 #3/00001.jpg'), '.jpg')
        self.assertEqual(get_file_suffix('/d/a #3/noext'), '')
        p_obj = Path('path#regression') / 'sub' / 'cover.jpg'
        self.assertEqual(get_file_name(p_obj), 'cover.jpg')
        self.assertEqual(get_file_suffix(p_obj), '.jpg')
        self.assertFalse(suffix_not_equal('https://cdn.example.com/cover.jpg?v=1', p_obj))
        self.assertTrue(JmImageClient.img_is_not_need_to_decode('https://cdn.example.com/1.GIF?v=1#frag', None))
        self.assertFalse(JmImageClient.img_is_not_need_to_decode('https://cdn.example.com/1.webp?v=1.gif', None))

    def test_save_image_bytes_and_wrappers_create_missing_parent_dirs(self):
        src = _make_striped_image(10, 12)
        png_bytes = _image_to_bytes(src, 'PNG')
        resp = SimpleNamespace(content=png_bytes)

        with tempfile.TemporaryDirectory() as tmp:
            p1 = os.path.join(tmp, 'nested1', 'sub', 'raw.png')
            JmImageTool.save_image_bytes(png_bytes, p1, need_convert=False)
            with open(p1, 'rb') as f:
                self.assertEqual(f.read(), png_bytes)

            p2 = os.path.join(tmp, 'nested2', 'sub', 'conv.jpg')
            JmImageTool.save_resp_img(resp, p2, need_convert=True)
            with Image.open(p2) as img:
                self.assertEqual(img.format, 'JPEG')

            p3 = os.path.join(tmp, 'nested3', 'sub', 'direct.png')
            JmImageTool.save_directly(resp, p3)
            with open(p3, 'rb') as f:
                self.assertEqual(f.read(), png_bytes)

            from pathlib import Path
            p4 = Path(tmp) / 'nested4' / 'sub' / 'saved.png'
            JmImageTool.save_image(src, p4)
            with Image.open(p4) as img:
                self.assertEqual(img.size, src.size)

            p5 = Path(tmp) / 'nested5' / 'sub' / 'decoded.jpg'
            JmImageTool.decode_and_save(4, src, p5)
            with Image.open(p5) as img:
                self.assertEqual(img.format, 'JPEG')
                self.assertEqual(img.size, src.size)

    def test_async_download_album_cover_uses_decode_executor(self):
        from pathlib import Path
        src = _make_striped_image(12, 16)
        jpg_bytes = _image_to_bytes(src, 'JPEG')
        client = _FakeAsyncImageClient(jpg_bytes)

        with tempfile.TemporaryDirectory() as tmp:
            save_path = Path(tmp) / 'cover#dir' / 'sub' / '422866.jpg'

            async def _run():
                with ThreadPoolExecutor(max_workers=1) as pool:
                    await client.download_album_cover('422866', save_path, decode_executor=pool)

            asyncio.run(_run())
            with open(save_path, 'rb') as f:
                self.assertEqual(f.read(), jpg_bytes)

    def test_atomic_save_image_flag_and_error_cleanup(self):
        from pathlib import Path
        from jmcomic import JmModuleConfig

        self.assertFalse(JmModuleConfig.FLAG_ATOMIC_SAVE_IMAGE)
        src = _make_striped_image(12, 16)
        png_bytes = _image_to_bytes(src, 'PNG')

        old_flag = JmModuleConfig.FLAG_ATOMIC_SAVE_IMAGE
        try:
            JmModuleConfig.FLAG_ATOMIC_SAVE_IMAGE = True
            with tempfile.TemporaryDirectory() as tmp:
                # 1. 原始字节原子落盘（含 Path 支持）且无残留 .jm_tmp_*
                raw_path = Path(tmp) / 'atomic_raw.png'
                JmImageTool.save_image_bytes(png_bytes, raw_path, need_convert=False)
                self.assertEqual(raw_path.read_bytes(), png_bytes)
                self.assertEqual(os.listdir(tmp), ['atomic_raw.png'])

                # 2. PIL 格式转换原子落盘（保留后缀推断 JPEG 格式）
                jpg_path = os.path.join(tmp, 'atomic_conv.jpg')
                JmImageTool.save_image_bytes(png_bytes, jpg_path, need_convert=True)
                with Image.open(jpg_path) as img:
                    self.assertEqual(img.format, 'JPEG')
                    self.assertEqual(img.size, (12, 16))
                self.assertEqual(sorted(os.listdir(tmp)), ['atomic_conv.jpg', 'atomic_raw.png'])

                # 3. 写入中断/异常时，不损坏既有目标文件且自动清理临时文件
                with patch('jmcomic.jm_toolkit.os.replace', side_effect=OSError('disk full')):
                    with self.assertRaisesRegex(OSError, 'disk full'):
                        JmImageTool.save_image_bytes(b'corrupted', raw_path, need_convert=False)
                self.assertEqual(raw_path.read_bytes(), png_bytes)
                self.assertFalse(any(name.startswith('.jm_tmp_') for name in os.listdir(tmp)))

                with patch.object(src, 'save', side_effect=RuntimeError('encode fail')):
                    with self.assertRaisesRegex(RuntimeError, 'encode fail'):
                        JmImageTool.save_image(src, jpg_path)
                self.assertFalse(any(name.startswith('.jm_tmp_') for name in os.listdir(tmp)))
        finally:
            JmModuleConfig.FLAG_ATOMIC_SAVE_IMAGE = old_flag

    def test_decide_image_filepath_ensure_exists_false_does_not_mkdir(self):
        from jmcomic import JmAlbumDetail, JmOption

        with tempfile.TemporaryDirectory() as tmp:
            option = JmOption.construct({
                'dir_rule': {
                    'rule': 'Bd_Pid',
                    'base_dir': tmp,
                }
            })
            album = object.__new__(JmAlbumDetail)
            album.album_id = '100'
            album.name = 'demo'
            photo = JmPhotoDetail(
                photo_id='450000',
                scramble_id='220980',
                name='ep1',
                series_id='0',
                sort=1,
                tags='',
                page_arr=['00001.webp'],
                data_original_domain='cdn.example.com',
                from_album=album,
            )
            image = photo[0]

            expected_dir = os.path.join(tmp, '450000')
            filepath = option.decide_image_filepath(image, ensure_exists=False)
            self.assertEqual(os.path.normpath(filepath), os.path.normpath(os.path.join(expected_dir, '00001.webp')))
            self.assertFalse(os.path.exists(expected_dir))

            filepath_default = option.decide_image_filepath(image)
            self.assertEqual(filepath_default, filepath)
            self.assertTrue(os.path.isdir(expected_dir))


if __name__ == '__main__':
    unittest.main()
