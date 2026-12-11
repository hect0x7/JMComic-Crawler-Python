import asyncio
import json
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

from jmcomic import (
    AsyncJmApiClient,
    JmAlbumCommentResp,
    JmApiClient,
    JmApiResp,
    JmCryptoTool,
    JmHtmlClient,
    ResponseUnexpectedException,
)


def _make_encrypted_api_resp(payload: dict, ts: int = 1700000000, http_code: int = 200, code: int = 200) -> JmApiResp:
    import base64
    from Crypto.Cipher import AES
    from Crypto.Util.Padding import pad
    from jmcomic import JmMagicConstants

    raw = json.dumps(payload, ensure_ascii=False).encode('utf-8')
    key = JmCryptoTool.md5hex(f'{ts}{JmMagicConstants.APP_DATA_SECRET}').encode('utf-8')
    enc = base64.b64encode(AES.new(key, AES.MODE_ECB).encrypt(pad(raw, AES.block_size))).decode('ascii')
    body = json.dumps({'code': code, 'data': enc})
    http_resp = SimpleNamespace(
        status_code=http_code,
        url='https://api.example.com/comment',
        text=body,
        content=body.encode('utf-8'),
        headers={},
        cookies={},
        json=lambda: {'code': code, 'data': enc},
    )
    return JmApiResp(http_resp, str(ts))


class Test_Favorite(unittest.TestCase):

    def test_html_delete_favorite_album_uses_ajax_form_post(self):
        client = object.__new__(JmHtmlClient)
        response = SimpleNamespace(
            status_code=200,
            url='https://example.com/ajax/delete_favorite_album',
            redirect_count=0,
            text='{"status": 1, "msg": "<div class=\\"alert\\"><button>×</button>漫畫刪除成功</div>"}',
            json=lambda: {'status': 1, 'msg': '<div class="alert"><button>×</button>漫畫刪除成功</div>'},
        )
        client.post = Mock(return_value=response)

        result = JmHtmlClient.delete_favorite_album(client, 21)

        self.assertIs(result, response)
        client.post.assert_called_once_with(
            '/ajax/delete_favorite_album',
            data={
                'album_id': '21',
            },
        )

    def test_api_add_favorite_album_uses_post(self):
        client = object.__new__(JmApiClient)
        response = SimpleNamespace(model_data=SimpleNamespace(status='ok', type='add', msg='ok'))
        client.req_api = Mock(return_value=response)
        client.require_resp_status_ok = Mock()

        result = JmApiClient.add_favorite_album(client, 21)

        self.assertIs(result, response)
        client.req_api.assert_called_once_with(
            client.API_FAVORITE,
            get=False,
            data={'aid': '21'},
            retry_times=0,
        )
        client.require_resp_status_ok.assert_called_once_with(response)

    def test_api_delete_favorite_album_uses_post(self):
        client = object.__new__(JmApiClient)
        response = SimpleNamespace(model_data=SimpleNamespace(status='ok', type='remove', msg='ok'))
        client.req_api = Mock(return_value=response)
        client.require_resp_status_ok = Mock()

        result = JmApiClient.delete_favorite_album(client, 'JM21')

        self.assertIs(result, response)
        client.req_api.assert_called_once_with(
            client.API_FAVORITE,
            get=False,
            data={'aid': '21'},
            retry_times=0,
        )
        client.require_resp_status_ok.assert_called_once_with(response)

    def test_api_favorite_album_raises_on_unexpected_type(self):
        client = object.__new__(JmApiClient)
        response = SimpleNamespace(model_data=SimpleNamespace(status='ok', type='remove', msg='已移除收藏'))
        client.req_api = Mock(return_value=response)
        client.require_resp_status_ok = Mock()

        with self.assertRaises(Exception):
            JmApiClient.add_favorite_album(client, 21)

    def test_async_api_add_favorite_album_uses_post(self):
        client = object.__new__(AsyncJmApiClient)
        response = SimpleNamespace(model_data=SimpleNamespace(status='ok', type='add', msg='ok'))
        client.req_api = AsyncMock(return_value=response)

        result = asyncio.run(AsyncJmApiClient.add_favorite_album(client, 'JM21'))

        self.assertIs(result, response)
        client.req_api.assert_awaited_once_with(
            client.API_FAVORITE,
            get=False,
            data={'aid': '21'},
            retry_times=0,
        )

    def test_async_api_delete_favorite_album_uses_post(self):
        client = object.__new__(AsyncJmApiClient)
        response = SimpleNamespace(model_data=SimpleNamespace(status='ok', type='remove', msg='ok'))
        client.req_api = AsyncMock(return_value=response)

        result = asyncio.run(AsyncJmApiClient.delete_favorite_album(client, 21))

        self.assertIs(result, response)
        client.req_api.assert_awaited_once_with(
            client.API_FAVORITE,
            get=False,
            data={'aid': '21'},
            retry_times=0,
        )


    def test_html_delete_favorite_album_raises_on_failure(self):
        client = object.__new__(JmHtmlClient)
        response = SimpleNamespace(
            status_code=200,
            url='https://example.com/ajax/delete_favorite_album',
            redirect_count=0,
            text='{"status": 0, "msg": "failed"}',
            json=lambda: {'status': 0, 'msg': 'failed'},
        )
        client.post = Mock(return_value=response)
        client.raise_request_error = Mock(side_effect=Exception('failed'))

        with self.assertRaises(Exception):
            JmHtmlClient.delete_favorite_album(client, 21)

    def test_api_favorite_folder_crud_and_two_step_add_sync(self):
        client = object.__new__(JmApiClient)
        ok_resp = _make_encrypted_api_resp({'status': 'ok', 'msg': '成功'})
        client.req_api = Mock(return_value=ok_resp)

        self.assertIs(JmApiClient.create_favorite_folder(client, '新夹'), ok_resp)
        client.req_api.assert_called_with(
            client.API_FAVORITE_FOLDER,
            get=False,
            data={'type': 'add', 'folder_name': '新夹'},
            retry_times=0,
        )

        self.assertIs(JmApiClient.rename_favorite_folder(client, 99, '改名夹'), ok_resp)
        client.req_api.assert_called_with(
            client.API_FAVORITE_FOLDER,
            get=False,
            data={'type': 'edit', 'folder_id': '99', 'folder_name': '改名夹'},
        )

        self.assertIs(JmApiClient.delete_favorite_folder(client, 99), ok_resp)
        client.req_api.assert_called_with(
            client.API_FAVORITE_FOLDER,
            get=False,
            data={'type': 'del', 'folder_id': '99'},
        )

        self.assertIs(JmApiClient.move_favorite_album(client, 'JM12345', 99), ok_resp)
        client.req_api.assert_called_with(
            client.API_FAVORITE_FOLDER,
            get=False,
            data={'type': 'move', 'folder_id': '99', 'aid': '12345'},
        )

        # status != 'ok' 时抛出带服务端提示的异常
        fail_resp = _make_encrypted_api_resp({'status': 'fail', 'msg': '該收藏夾裡還有漫畫，請先刪除漫畫'})
        client.req_api = Mock(return_value=fail_resp)
        with self.assertRaisesRegex(ResponseUnexpectedException, '該收藏夾裡還有漫畫'):
            JmApiClient.delete_favorite_folder(client, 99)

        # add_favorite_album 传入非 '0' folder_id 时执行两步：先 /favorite (retry_times=0)，再 /favorite_folder move (幂等可重试)，并返回 add 响应
        add_resp = _make_encrypted_api_resp({'status': 'ok', 'type': 'add', 'msg': '已加入收藏'})
        move_resp = _make_encrypted_api_resp({'status': 'ok', 'msg': '移動資料夾成功'})
        client.req_api = Mock(side_effect=[add_resp, move_resp])
        result = JmApiClient.add_favorite_album(client, '12345', folder_id='2036724')
        self.assertIs(result, add_resp)
        self.assertEqual(client.req_api.call_count, 2)
        self.assertEqual(client.req_api.call_args_list[0].args, (client.API_FAVORITE,))
        self.assertEqual(client.req_api.call_args_list[0].kwargs.get('retry_times'), 0)
        self.assertEqual(client.req_api.call_args_list[1].args, (client.API_FAVORITE_FOLDER,))
        self.assertEqual(
            client.req_api.call_args_list[1].kwargs,
            {'get': False, 'data': {'type': 'move', 'folder_id': '2036724', 'aid': '12345'}},
        )

    def test_async_api_favorite_folder_crud_and_two_step_add(self):
        client = object.__new__(AsyncJmApiClient)
        ok_resp = _make_encrypted_api_resp({'status': 'ok', 'msg': '成功'})
        client.req_api = AsyncMock(return_value=ok_resp)

        self.assertIs(asyncio.run(AsyncJmApiClient.create_favorite_folder(client, '新夹')), ok_resp)
        client.req_api.assert_awaited_with(
            client.API_FAVORITE_FOLDER,
            get=False,
            data={'type': 'add', 'folder_name': '新夹'},
            retry_times=0,
        )

        self.assertIs(asyncio.run(AsyncJmApiClient.rename_favorite_folder(client, 99, '改名夹')), ok_resp)
        client.req_api.assert_awaited_with(
            client.API_FAVORITE_FOLDER,
            get=False,
            data={'type': 'edit', 'folder_id': '99', 'folder_name': '改名夹'},
        )

        self.assertIs(asyncio.run(AsyncJmApiClient.delete_favorite_folder(client, 99)), ok_resp)
        client.req_api.assert_awaited_with(
            client.API_FAVORITE_FOLDER,
            get=False,
            data={'type': 'del', 'folder_id': '99'},
        )

        self.assertIs(asyncio.run(AsyncJmApiClient.move_favorite_album(client, 'JM12345', 99)), ok_resp)
        client.req_api.assert_awaited_with(
            client.API_FAVORITE_FOLDER,
            get=False,
            data={'type': 'move', 'folder_id': '99', 'aid': '12345'},
        )

        add_resp = _make_encrypted_api_resp({'status': 'ok', 'type': 'add', 'msg': '已加入收藏'})
        move_resp = _make_encrypted_api_resp({'status': 'ok', 'msg': '移動資料夾成功'})
        client.req_api = AsyncMock(side_effect=[add_resp, move_resp])
        result = asyncio.run(AsyncJmApiClient.add_favorite_album(client, '12345', folder_id='2036724'))
        self.assertIs(result, add_resp)
        self.assertEqual(client.req_api.await_count, 2)
        self.assertEqual(client.req_api.await_args_list[0].kwargs.get('retry_times'), 0)
        self.assertEqual(client.req_api.await_args_list[1].args, (client.API_FAVORITE_FOLDER,))
        self.assertEqual(
            client.req_api.await_args_list[1].kwargs,
            {'get': False, 'data': {'type': 'move', 'folder_id': '2036724', 'aid': '12345'}},
        )

    def test_api_album_comment_unified_resp_sync_and_async(self):
        # 1. 同步主评论 + 回复评论统一返回 JmAlbumCommentResp
        sync_client = object.__new__(JmApiClient)
        ok_api_resp = _make_encrypted_api_resp({'status': 'ok', 'msg': '評論成功', 'aid': 422866, 'cid': 8899, 'spoiler': '0'})
        sync_client.req_api = Mock(return_value=ok_api_resp)

        ret = JmApiClient.album_comment(sync_client, 'JM422866', '好作品')
        self.assertIsInstance(ret, JmAlbumCommentResp)
        self.assertIs(ret.resp, ok_api_resp.resp)
        self.assertEqual(ret.cid, 8899)
        self.assertEqual(ret.msg, '評論成功')
        self.assertEqual(ret.raw_data['aid'], 422866)
        self.assertEqual(ret.model().cid, 8899)
        self.assertEqual(ret.json(), ret.raw_data)
        sync_client.req_api.assert_called_once_with(
            sync_client.API_COMMENT,
            get=False,
            data={'comment': '好作品', 'aid': '422866'},
            retry_times=0,
        )

        sync_client.req_api = Mock(return_value=ok_api_resp)
        reply_ret = JmApiClient.album_comment(sync_client, 422866, '赞同', comment_id=7766)
        self.assertIsInstance(reply_ret, JmAlbumCommentResp)
        self.assertEqual(reply_ret.cid, 8899)
        sync_client.req_api.assert_called_once_with(
            sync_client.API_COMMENT,
            get=False,
            data={'comment': '赞同', 'aid': '422866', 'comment_id': '7766'},
            retry_times=0,
        )

        # 2. 异步主评论 + 回复评论同样统一返回 JmAlbumCommentResp
        async_client = object.__new__(AsyncJmApiClient)
        async_client.req_api = AsyncMock(return_value=ok_api_resp)
        aret = asyncio.run(AsyncJmApiClient.album_comment(async_client, 'JM422866', '异步回复', comment_id=5566))
        self.assertIsInstance(aret, JmAlbumCommentResp)
        self.assertIs(aret.resp, ok_api_resp.resp)
        self.assertEqual(aret.cid, 8899)
        self.assertEqual(aret.msg, '評論成功')
        self.assertEqual(aret.model().cid, 8899)
        async_client.req_api.assert_awaited_once_with(
            async_client.API_COMMENT,
            get=False,
            data={'comment': '异步回复', 'aid': '422866', 'comment_id': '5566'},
            retry_times=0,
        )

        # 3. API 业务失败 status='fail' -> require_resp_status_ok 抛出携带服务端 msg 的异常
        fail_api_resp = _make_encrypted_api_resp({'status': 'fail', 'msg': '勿短時間重複留言', 'aid': 0, 'cid': 0})
        sync_client.req_api = Mock(return_value=fail_api_resp)
        with self.assertRaisesRegex(ResponseUnexpectedException, '勿短時間重複留言'):
            JmApiClient.album_comment(sync_client, 422866, '重复')

        # 4. 网页端（同步 & 异步）同样返回统一显式字段的 JmAlbumCommentResp，且非对象/缺 err 统一抛异常
        from jmcomic import AsyncJmHtmlClient

        html_raw = SimpleNamespace(
            status_code=200,
            redirect_count=0,
            url='https://example.com/ajax/album_comment',
            text='{"err": false, "cid": 123, "msg": "ok"}',
            content=b'{"err": false, "cid": 123, "msg": "ok"}',
            json=lambda: {'err': False, 'cid': 123, 'msg': 'ok'},
        )
        html_client = object.__new__(JmHtmlClient)
        html_client.post = Mock(return_value=html_raw)
        html_ret = JmHtmlClient.album_comment(html_client, 'JM422866', '网页评论')
        self.assertIsInstance(html_ret, JmAlbumCommentResp)
        self.assertIs(html_ret.resp, html_raw)
        self.assertEqual(html_ret.cid, 123)
        self.assertEqual(html_ret.msg, 'ok')
        self.assertEqual(html_ret.model().cid, 123)
        html_client.post.assert_called_once_with(
            '/ajax/album_comment',
            data={'video_id': '422866', 'comment': '网页评论', 'originator': '', 'status': 'true'},
            retry_times=0,
        )

        async_html_client = object.__new__(AsyncJmHtmlClient)
        async_html_client.post = AsyncMock(return_value=html_raw)
        async_html_ret = asyncio.run(AsyncJmHtmlClient.album_comment(async_html_client, 'JM422866', '异步网页评论'))
        self.assertIsInstance(async_html_ret, JmAlbumCommentResp)
        self.assertEqual(async_html_ret.cid, 123)
        self.assertEqual(async_html_ret.msg, 'ok')
        async_html_client.post.assert_awaited_once_with(
            '/ajax/album_comment',
            data={'video_id': '422866', 'comment': '异步网页评论', 'originator': '', 'status': 'true'},
            retry_times=0,
        )

        for bad_payload in ([], {}, {'err': True, 'msg': '评论失败'}):
            bad_raw = SimpleNamespace(
                status_code=200,
                redirect_count=0,
                url='https://example.com/ajax/album_comment',
                text=json.dumps(bad_payload),
                content=json.dumps(bad_payload).encode('utf-8'),
                json=lambda p=bad_payload: p,
            )
            html_client.post = Mock(return_value=bad_raw)
            with self.assertRaises(ResponseUnexpectedException):
                JmHtmlClient.album_comment(html_client, '422866', '坏响应')
            async_html_client.post = AsyncMock(return_value=bad_raw)
            with self.assertRaises(ResponseUnexpectedException):
                asyncio.run(AsyncJmHtmlClient.album_comment(async_html_client, '422866', '坏响应'))

    def test_per_request_retry_times_zero_disables_retry_sync_and_async(self):
        # 1. Sync: 客户端配置 retry_times=3，但 /favorite /favorite_folder /comment 失败时只发 1 次不重试
        sync_calls = []

        class FailingPostman:
            def get_meta_data(self, key=None, dv=None):
                return dv

            def post(self, url, **kwargs):
                self.assert_no_retry_leak = 'retry_times' not in kwargs
                sync_calls.append((url, kwargs))
                raise RuntimeError('timeout')

        sync_client = object.__new__(JmApiClient)
        sync_client.postman = FailingPostman()
        sync_client.domain_list = ['d1.example', 'd2.example']
        sync_client.retry_times = 3
        sync_client.domain_retry_strategy = None
        sync_client._domain_fail_lock = threading.Lock()
        sync_client._domain_fail_count = {}
        sync_client._image_domain_fail_count = {}

        with self.assertRaises(Exception):
            sync_client.toggle_favorite_album('422866')
        self.assertEqual(len(sync_calls), 1)
        self.assertNotIn('retry_times', sync_calls[0][1])

        with self.assertRaises(Exception):
            sync_client.create_favorite_folder('tmp')
        self.assertEqual(len(sync_calls), 2)

        with self.assertRaises(Exception):
            sync_client.album_comment('422866', 'hi')
        self.assertEqual(len(sync_calls), 3)

        # 幂等操作（rename / move / delete_folder）保留默认多域名重试：retry_times=3 -> 共尝试 4 次
        with self.assertRaises(Exception):
            sync_client.rename_favorite_folder('99', 'new_name')
        self.assertEqual(len(sync_calls), 3 + 4)

        with self.assertRaises(ValueError):
            sync_client.post('/favorite', retry_times=-1)

        # 1b. 配置自定义 domain_retry_strategy 时，显式 retry_times=0 不进入策略、不泄漏 retry_times；负值先触发校验
        strategy_calls = []

        def custom_retry_strategy(client_self, request, url, is_image, **kwargs):
            strategy_calls.append((url, dict(kwargs)))
            for _ in range(2):
                request(url, **kwargs)

        sync_client.domain_retry_strategy = custom_retry_strategy
        before_count = len(sync_calls)
        with self.assertRaises(Exception):
            sync_client.toggle_favorite_album('422866')
        self.assertEqual(len(sync_calls) - before_count, 1)
        self.assertEqual(len(strategy_calls), 0)
        self.assertNotIn('retry_times', sync_calls[-1][1])

        with self.assertRaises(ValueError):
            sync_client.post('/favorite', retry_times=-1)

        # 2. Async: 客户端配置 retry_times=3，但写接口失败时只发 1 次不重试
        async_calls = []

        class FailingAsyncSession:
            async def post(self, url, **kwargs):
                async_calls.append((url, kwargs))
                raise OSError('timeout')

        async_client = object.__new__(AsyncJmApiClient)
        async_client._session = FailingAsyncSession()
        async_client._domain_list = ['d1.example', 'd2.example']
        async_client._retry_times = 3
        async_client._domain_fail_count = {}
        async_client._image_domain_fail_count = {}
        async_client.meta_data = {}
        async_client._cache = None

        async def noop():
            return None

        async_client.setup = noop
        async_client._ensure_session = noop

        with self.assertRaises(Exception):
            asyncio.run(async_client.toggle_favorite_album('422866'))
        self.assertEqual(len(async_calls), 1)
        self.assertNotIn('retry_times', async_calls[0][1])

        with self.assertRaises(Exception):
            asyncio.run(async_client.create_favorite_folder('tmp'))
        self.assertEqual(len(async_calls), 2)

        with self.assertRaises(Exception):
            asyncio.run(async_client.album_comment('422866', 'hi'))
        self.assertEqual(len(async_calls), 3)

        # 异步幂等操作同样保留默认多域名重试：_retry_times=3 -> 共尝试 4 次
        with self.assertRaises(Exception):
            asyncio.run(async_client.move_favorite_album('422866', '99'))
        self.assertEqual(len(async_calls), 3 + 4)

        with self.assertRaises(ValueError):
            asyncio.run(async_client._request_with_retry('/favorite', get=False, retry_times=-1))

    def test_html_favorite_folder_crud_and_move_sync_and_async(self):
        from jmcomic import AsyncJmHtmlClient, AuthExpiredException, JmcomicException

        def make_html_resp(body: str, status_code: int = 200, url: str = 'https://example.com/user/alice/favorite/albums', redirect_count: int = 0):
            return SimpleNamespace(
                status_code=status_code,
                url=url,
                redirect_count=redirect_count,
                text=body,
                content=body.encode('utf-8'),
                headers={},
            )

        ok_add = make_html_resp('<script>toastr[\'success\']("Welcome alice!<br>")</script><script>toastr[\'success\']("新增資料夾成功")</script>')
        ok_edit = make_html_resp('<script>toastr[\'success\']("編輯資料夾成功")</script>')
        ok_del = make_html_resp('<script>toastr[\'success\']("刪除資料夾成功")</script>')
        ok_move = make_html_resp('<script>toastr[\'success\']("移動資料夾成功")</script>')
        err_nonempty = make_html_resp('<script>toastr[\'error\']("該收藏夾裡還有漫畫，請先刪除漫畫")</script>')
        no_toastr = make_html_resp('<html><body>no toastr</body></html>')
        welcome_only = make_html_resp('<script>toastr[\'success\']("Welcome alice!<br>")</script>')
        auth_redirect = make_html_resp('<html>login</html>', url='https://example.com/login', redirect_count=1)

        # 1. Sync HTML: create_favorite_folder 禁用重试 (retry_times=0)，其余幂等操作保留默认重试
        sync_cli = object.__new__(JmHtmlClient)
        sync_cli._username = 'alice'
        sync_cli.post = Mock(side_effect=[ok_add, ok_edit, ok_del, ok_move, err_nonempty, no_toastr, welcome_only, auth_redirect])

        self.assertIs(JmHtmlClient.create_favorite_folder(sync_cli, '新夹'), ok_add)
        sync_cli.post.assert_called_with('/user/alice/favorite/albums', data={'addfolder-name': '新夹'}, retry_times=0)

        self.assertIs(JmHtmlClient.rename_favorite_folder(sync_cli, 99, '改名夹'), ok_edit)
        sync_cli.post.assert_called_with('/user/alice/favorite/albums', data={'editfolder-fid': '99', 'editfolder-name': '改名夹'})

        self.assertIs(JmHtmlClient.delete_favorite_folder(sync_cli, 99), ok_del)
        sync_cli.post.assert_called_with('/user/alice/favorite/albums', data={'deletefolder-name': '99'})

        self.assertIs(JmHtmlClient.move_favorite_album(sync_cli, 'JM12345', 99), ok_move)
        sync_cli.post.assert_called_with('/user/alice/favorite/albums', data={'movefolder-fid': '99', 'movefolder-aid': '12345'})

        with self.assertRaisesRegex(ResponseUnexpectedException, '該收藏夾裡還有漫畫'):
            JmHtmlClient.delete_favorite_folder(sync_cli, 99)
        with self.assertRaisesRegex(ResponseUnexpectedException, 'folder_id 不能为 0'):
            JmHtmlClient.move_favorite_album(sync_cli, '12345', '0')
        with self.assertRaisesRegex(ResponseUnexpectedException, '收藏夹操作失败'):
            JmHtmlClient.move_favorite_album(sync_cli, '12345', '0')
        with self.assertRaises(AuthExpiredException):
            JmHtmlClient.create_favorite_folder(sync_cli, '新夹')

        # 未登录且未传 username 时报错
        sync_cli._username = None
        with self.assertRaisesRegex(JmcomicException, 'username'):
            JmHtmlClient.create_favorite_folder(sync_cli, '新夹')

        # 2. Async HTML: create_favorite_folder 禁用重试 (retry_times=0)，其余幂等操作保留默认重试
        async_cli = object.__new__(AsyncJmHtmlClient)
        async_cli._username = 'alice'
        async_cli.post = AsyncMock(side_effect=[ok_add, ok_edit, ok_del, ok_move, err_nonempty])

        self.assertIs(asyncio.run(AsyncJmHtmlClient.create_favorite_folder(async_cli, '新夹')), ok_add)
        async_cli.post.assert_awaited_with('/user/alice/favorite/albums', data={'addfolder-name': '新夹'}, retry_times=0)

        self.assertIs(asyncio.run(AsyncJmHtmlClient.rename_favorite_folder(async_cli, 99, '改名夹')), ok_edit)
        async_cli.post.assert_awaited_with('/user/alice/favorite/albums', data={'editfolder-fid': '99', 'editfolder-name': '改名夹'})

        self.assertIs(asyncio.run(AsyncJmHtmlClient.delete_favorite_folder(async_cli, 99)), ok_del)
        async_cli.post.assert_awaited_with('/user/alice/favorite/albums', data={'deletefolder-name': '99'})

        self.assertIs(asyncio.run(AsyncJmHtmlClient.move_favorite_album(async_cli, 'JM12345', 99)), ok_move)
        async_cli.post.assert_awaited_with('/user/alice/favorite/albums', data={'movefolder-fid': '99', 'movefolder-aid': '12345'})

        with self.assertRaisesRegex(ResponseUnexpectedException, '該收藏夾裡還有漫畫'):
            asyncio.run(AsyncJmHtmlClient.delete_favorite_folder(async_cli, 99))


