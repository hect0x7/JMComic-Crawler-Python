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

    def test_client_get_decoded_image_sync_and_async(self):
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

        async def _run_async():
            with ThreadPoolExecutor(max_workers=1) as pool:
                return await _FakeAsyncImageClient(raw_bytes).get_decoded_image(
                    url, scramble_id=220980, decode_executor=pool)

        self.assertEqual(asyncio.run(_run_async()).tobytes(), expected.tobytes())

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

    def test_transfer_to_writes_raw_bytes_when_num_zero_and_suffix_matches(self):
        fake_raw = b'RAW-BYTES-NOT-EVEN-A-VALID-IMAGE'

        with tempfile.TemporaryDirectory() as tmp:
            # aid < scramble_id (num == 0) 且后缀一致时直接写原始字节（非法图片字节也不经 PIL）
            no_scramble_resp = JmImageResp(SimpleNamespace(
                status_code=200,
                content=fake_raw,
                text='',
                url='https://cdn.example.com/media/photos/100/00001.webp?v=456',
            ))
            webp_path = os.path.join(tmp, '00001.webp')
            no_scramble_resp.transfer_to(webp_path, scramble_id=220980, decode_image=True)
            with open(webp_path, 'rb') as f:
                self.assertEqual(f.read(), fake_raw)

    def test_path_tools_handle_url_query_and_local_hash_paths(self):
        from jmcomic.common import get_file_name, get_file_suffix, suffix_not_equal

        # CDN URL 带 ?v= 查询串
        self.assertEqual(get_file_name('https://x/1.gif?v=1.2'), '1.gif')
        self.assertEqual(get_file_name('https://x/1.gif?v=1.2', trim_suffix=True), '1')
        self.assertEqual(get_file_suffix('https://x/1.gif?v=1.2'), '.gif')
        self.assertEqual(get_file_suffix('https://x/1.gif?v=1.2', trim_dot=True), 'gif')
        self.assertFalse(suffix_not_equal('https://x/00001.JPG?v=9', 'D:/comics/番外 #3/00001.jpg'))
        self.assertTrue(suffix_not_equal('https://x/00001.webp?v=9', 'D:/comics/番外 #3/00001.png'))
        self.assertTrue(JmImageClient.img_is_not_need_to_decode('https://cdn.example.com/1.GIF?v=1', None))

        # 本地路径含 '#' 不被截断
        self.assertEqual(get_file_name('D:/comics/番外 #3/00001.jpg'), '00001.jpg')
        self.assertEqual(get_file_suffix('D:/comics/番外 #3/00001.jpg'), '.jpg')
        self.assertEqual(get_file_suffix('/d/a #3/noext'), '')

    def test_save_image_bytes_creates_missing_parent_dirs(self):
        png_bytes = _image_to_bytes(_make_striped_image(10, 12), 'PNG')

        with tempfile.TemporaryDirectory() as tmp:
            p1 = os.path.join(tmp, 'nested1', 'sub', 'raw.png')
            JmImageTool.save_image_bytes(png_bytes, p1, need_convert=False)
            with open(p1, 'rb') as f:
                self.assertEqual(f.read(), png_bytes)

    def test_atomic_save_image_flag_and_error_cleanup(self):
        from pathlib import Path
        from jmcomic import JmModuleConfig

        png_bytes = _image_to_bytes(_make_striped_image(12, 16), 'PNG')

        old_flag = JmModuleConfig.FLAG_ATOMIC_SAVE_IMAGE
        try:
            JmModuleConfig.FLAG_ATOMIC_SAVE_IMAGE = True
            with tempfile.TemporaryDirectory() as tmp:
                # 1. 原始字节原子落盘（含 Path 支持）且无残留 .jm_tmp_*
                raw_path = Path(tmp) / 'atomic_raw.png'
                JmImageTool.save_image_bytes(png_bytes, raw_path, need_convert=False)
                self.assertEqual(raw_path.read_bytes(), png_bytes)
                self.assertEqual(os.listdir(tmp), ['atomic_raw.png'])

                # 2. 写入中断/异常时，不损坏既有目标文件且自动清理临时文件
                with patch('jmcomic.jm_toolkit.os.replace', side_effect=OSError('disk full')):
                    with self.assertRaisesRegex(OSError, 'disk full'):
                        JmImageTool.save_image_bytes(b'corrupted', raw_path, need_convert=False)
                self.assertEqual(raw_path.read_bytes(), png_bytes)
                self.assertFalse(any(name.startswith('.jm_tmp_') for name in os.listdir(tmp)))
        finally:
            JmModuleConfig.FLAG_ATOMIC_SAVE_IMAGE = old_flag

    def test_decide_image_filepath_ensure_exists_false_does_not_mkdir(self):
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
