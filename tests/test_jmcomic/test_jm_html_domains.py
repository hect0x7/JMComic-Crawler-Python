"""HTML 域名发现仅作用于当前客户端，全局列表只用于显式配置。"""
import asyncio
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from jmcomic import AsyncJmHtmlClient, JmModuleConfig, JmOption, JmcomicText, ResponseUnexpectedException


class TestHtmlDomains(unittest.TestCase):
    def test_sync_queries_always_fetch_and_preserve_user_config(self):
        configured = ['configured.example']
        response = SimpleNamespace(status_code=200, text='page', url='https://publish.example')
        postman = SimpleNamespace(get=Mock(return_value=response))
        with patch.object(JmModuleConfig, 'DOMAIN_HTML_LIST', configured), \
                patch.object(JmModuleConfig, 'get_html_url', return_value='https://fresh.example') as redirect, \
                patch.object(JmcomicText, 'analyse_jm_pub_html', return_value=['fresh.example']):
            for _ in range(2):
                self.assertEqual('fresh.example', JmModuleConfig.get_html_domain(postman))
                self.assertEqual(['fresh.example'], JmModuleConfig.get_html_domain_all(postman))
            self.assertEqual(2, redirect.call_count)
            self.assertEqual(2, postman.get.call_count)

    def test_sync_client_reuse_and_empty_configuration(self):
        with patch.object(JmModuleConfig, 'DOMAIN_HTML_LIST', None), \
                patch.object(JmModuleConfig, 'get_html_domain', return_value='fresh.example') as discover:
            option = JmOption.construct({'client': {'impl': 'html'}})
            client = option.build_jm_client()
            self.assertIs(client, option.build_jm_client())
            self.assertEqual(['fresh.example'], client.get_domain_list())
            self.assertEqual(1, discover.call_count)
            other = option.new_jm_client()
            self.assertIsNot(client, other)
            self.assertEqual(2, discover.call_count)

    def test_configured_domains_skip_discovery(self):
        configured = ['configured.example']
        with patch.object(JmModuleConfig, 'DOMAIN_HTML_LIST', configured), \
                patch.object(JmModuleConfig, 'get_html_domain', side_effect=AssertionError('unexpected discovery')):
            option = JmOption.construct({'client': {'impl': 'html'}})
            sync = option.build_jm_client()
            async_client = option.new_jm_async_client()
            self.assertEqual(configured, sync.get_domain_list())
            self.assertEqual(configured, async_client.get_domain_list())
            sync.get_domain_list().append('local.example')
            self.assertEqual(['configured.example'], configured)

    def test_async_queries_always_fetch_and_preserve_user_config(self):
        async def run():
            configured = ['configured.example']
            with patch.object(JmModuleConfig, 'DOMAIN_HTML_LIST', configured), \
                    patch.object(JmcomicText, 'analyse_jm_pub_html', return_value=['fresh.example']):
                client = AsyncJmHtmlClient(JmOption.default())
                client.get_html_url = AsyncMock(return_value='https://fresh.example')
                response = SimpleNamespace(status_code=200, text='page', url='https://publish.example')
                client._session = SimpleNamespace(get=AsyncMock(return_value=response))
                for _ in range(2):
                    self.assertEqual('fresh.example', await client.get_html_domain())
                    self.assertEqual(['fresh.example'], await client.get_html_domain_all())
                self.assertEqual(2, client.get_html_url.await_count)
                self.assertEqual(2, client._session.get.await_count)
        asyncio.run(run())

    def test_async_discovery_is_per_client(self):
        async def run():
            with patch.object(JmModuleConfig, 'DOMAIN_HTML_LIST', None):
                option = JmOption.construct({'client': {'impl': 'html'}})
                for _ in range(2):
                    client = option.new_jm_async_client()
                    client._ensure_session = AsyncMock()
                    client.get_html_domain = AsyncMock(return_value='fresh.example')
                    await asyncio.gather(client.setup(), client.setup())
                    self.assertEqual(1, client.get_html_domain.await_count)
                    self.assertEqual(['fresh.example'], client.get_domain_list())
        asyncio.run(run())

    def test_get_html_url_handles_all_301_chain_and_errors(self):
        def make_resp(status_code: int, url: str, location: str | None = None):
            headers = {'Location': location} if location is not None else {}
            return SimpleNamespace(status_code=status_code, headers=headers, url=url, text='')

        chain = [
            make_resp(301, 'https://jm365.work/3YeBdF', 'https://jm-88.cc/3YeBdF'),
            make_resp(301, 'https://jm-88.cc/3YeBdF', 'https://comic18j-momo.com'),
            make_resp(301, 'https://comic18j-momo.com', 'https://18comic.vip/'),
            make_resp(403, 'https://18comic.vip/'),
        ]
        postman = SimpleNamespace(get=Mock(side_effect=chain))
        with patch.object(JmModuleConfig, 'JM_REDIRECT_URL', 'https://jm365.work/3YeBdF'):
            self.assertEqual('https://18comic.vip/', JmModuleConfig.get_html_url(postman))

        async def run_async_chain():
            client = AsyncJmHtmlClient(JmOption.default())
            client._ensure_session = AsyncMock()
            client._session = SimpleNamespace(get=AsyncMock(side_effect=list(chain)))
            with patch.object(JmModuleConfig, 'JM_REDIRECT_URL', 'https://jm365.work/3YeBdF'):
                return await client.get_html_url()

        self.assertEqual('https://18comic.vip/', asyncio.run(run_async_chain()))

        # 未离开短链路径时遇到 403 仍必须报错
        shortlink_403 = SimpleNamespace(get=Mock(side_effect=[
            make_resp(301, 'https://jm365.work/3YeBdF', 'https://jm-88.cc/3YeBdF'),
            make_resp(403, 'https://jm-88.cc/3YeBdF'),
        ]))
        with patch.object(JmModuleConfig, 'JM_REDIRECT_URL', 'https://jm365.work/3YeBdF'):
            with self.assertRaises(ResponseUnexpectedException):
                JmModuleConfig.get_html_url(shortlink_403)

        # 经典 302 指向目标站立即停止；短链间 302 应继续追踪
        classic_302 = SimpleNamespace(get=Mock(side_effect=[
            make_resp(302, 'https://jm365.work/3YeBdF', 'https://jm-88.cc/3YeBdF'),
            make_resp(302, 'https://jm-88.cc/3YeBdF', 'https://jm-comic2.cc'),
        ]))
        with patch.object(JmModuleConfig, 'JM_REDIRECT_URL', 'https://jm365.work/3YeBdF'):
            self.assertEqual('https://jm-comic2.cc', JmModuleConfig.get_html_url(classic_302))

        # 跳回短链同域其他路径不应误判为可用目标站
        same_domain = SimpleNamespace(get=Mock(side_effect=[
            make_resp(301, 'https://jm365.work/3YeBdF', 'https://jm365.work/error'),
            make_resp(200, 'https://jm365.work/error'),
        ]))
        with patch.object(JmModuleConfig, 'JM_REDIRECT_URL', 'https://jm365.work/3YeBdF'):
            with self.assertRaises(ResponseUnexpectedException):
                JmModuleConfig.get_html_url(same_domain)

        # 超过最大重定向次数应报错，防止死循环
        loop_postman = SimpleNamespace(get=Mock(
            return_value=make_resp(301, 'https://jm365.work/3YeBdF', 'https://jm365.work/3YeBdF')
        ))
        with patch.object(JmModuleConfig, 'JM_REDIRECT_URL', 'https://jm365.work/3YeBdF'):
            with self.assertRaises(ResponseUnexpectedException):
                JmModuleConfig.get_html_url(loop_postman)
