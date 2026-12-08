import asyncio
import io
import os
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

from PIL import Image

from jmcomic import (
    AsyncJmcomicClient,
    JmImageClient,
    JmImageDetail,
    JmImageResp,
    JmImageTool,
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


if __name__ == '__main__':
    unittest.main()
