import asyncio
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

from jmcomic import (
    AdvancedDict,
    AsyncJmApiClient,
    JmApiClient,
    JmcomicException,
    JmHtmlClient,
    JmMagicConstants,
    JmModuleConfig,
    JmPageTool,
    JmWeekPage,
    RegularNotMatchException,
)
from test_jmcomic import http_response


SAMPLE_WEEK_HTML = '''
<html>
<body>
<ul class="dropdown-menu week-time-toggle">
    <li class="week-time-item">
        <a href="/week/270?type=manga">
            <p class="week-title"></p>
            <p class="week-time">2026第269
                期 12.11 - 12.04</p>
        </a>
    </li>
    <li class="week-time-item">
        <a href="/week/1?type=manga">
            <p class="week-title">每周必看 &amp; 首发</p>
            <p class="week-time">2021第1期10.21 - 10.14</p>
        </a>
    </li>
</ul>
<ul class="nav nav-pills">
    <li><a class="btn active" href="/week/270?type=manga">日漫</a></li>
    <li><a class="btn " href="/week/270?type=another">其他</a></li>
</ul>
<div class="col-xs-12 weekly-video-item">
    <div class="video-text-block col-xs-8">
        <div>
            <a href="/album/1494475/sample-a">
                <p class="video-title">[Author A] Title &amp; One</p>
            </a>
        </div>
        <p class="title-truncate">
            作者: <a href="/search/photos?search_query=AuthorA">Author A</a>
        </p>
        <div class="title-truncate tags m-l-10">
            <a href="/search/photos?search_query=Tag1" class="label-category">Tag1</a>
            <a href="/search/photos?search_query=Tag2" class="label-category">Tag2</a>
        </div>
    </div>
</div>
<div class="col-xs-12 weekly-video-item">
    <div class="video-text-block col-xs-8">
        <div>
            <a href="/album/1494760/sample-b">
                <p class="video-title">Title Two</p>
            </a>
        </div>
        <p class="title-truncate">
            作者:
        </p>
        <div class="title-truncate tags m-l-10">
        </div>
    </div>
</div>
</body>
</html>
'''


class TestJmWeek(unittest.TestCase):

    def test_parse_api_week_data_filters_hanman(self):
        data = AdvancedDict({
            'categories': [
                {'id': '270', 'title': '', 'time': '2026第269期12.11 - 12.04'},
                {'id': '1', 'title': '每周必看挺立於大地', 'time': '2021第1期10.21 - 10.14'},
            ],
            'type': [
                {'id': 'manga', 'title': '日漫'},
                {'id': 'another', 'title': '其他'},
                {'id': 'hanman', 'title': ''},
            ],
        })
        result = JmPageTool.parse_api_to_week_data(data)
        self.assertEqual(len(result['categories']), 2)
        self.assertEqual(result['categories'][0]['id'], '270')
        self.assertEqual(
            result['type'],
            [{'id': 'manga', 'title': '日漫'}, {'id': 'another', 'title': '其他'}],
        )

    def test_parse_api_week_page(self):
        data = AdvancedDict({
            'total': 20,
            'list': [
                {'id': '1494475', 'name': 'Album 1', 'author': 'Author A'},
                {'id': '1494760', 'name': 'Album 2', 'author': 'Author B'},
            ],
        })
        page = JmPageTool.parse_api_to_week_page(data, page_number=1)
        self.assertIsInstance(page, JmWeekPage)
        self.assertEqual(page.total, 20)
        self.assertEqual(page.page_size, JmModuleConfig.PAGE_SIZE_WEEK)
        self.assertEqual(page.page_count, 1)
        self.assertEqual(list(page.iter_id_title()), [('1494475', 'Album 1'), ('1494760', 'Album 2')])

    def test_parse_html_week_data_and_page(self):
        week_data = JmPageTool.parse_html_to_week_data(SAMPLE_WEEK_HTML)
        self.assertEqual(week_data['categories'], [
            {'id': '270', 'title': '', 'time': '2026第269 期 12.11 - 12.04'},
            {'id': '1', 'title': '每周必看 & 首发', 'time': '2021第1期10.21 - 10.14'},
        ])
        self.assertEqual(week_data['type'], [
            {'id': 'manga', 'title': '日漫'},
            {'id': 'another', 'title': '其他'},
        ])

        page = JmPageTool.parse_html_to_week_page(SAMPLE_WEEK_HTML, page_number=1)
        self.assertIsInstance(page, JmWeekPage)
        self.assertEqual(page.total, 2)
        self.assertEqual(page.page_count, 1)
        self.assertEqual(list(page.iter_id_title_tag()), [
            ('1494475', '[Author A] Title & One', ['Tag1', 'Tag2']),
            ('1494760', 'Title Two', []),
        ])
        self.assertEqual(page[0][1]['author'], 'Author A')
        self.assertEqual(page[1][1]['author'], '')

    def test_parse_html_week_raises_on_invalid_html(self):
        blocked_html = '<html><body>Just a moment...</body></html>'
        with self.assertRaises(RegularNotMatchException):
            JmPageTool.parse_html_to_week_data(blocked_html)
        with self.assertRaises(RegularNotMatchException):
            JmPageTool.parse_html_to_week_page(blocked_html, page_number=1)

    def test_html_client_week_routes_and_page_gt_1_guard(self):
        client = object.__new__(JmHtmlClient)
        client.get_jm_html = Mock(return_value=http_response(SAMPLE_WEEK_HTML, 'https://example.com/week'))

        week_data = client.get_week()
        self.assertEqual(len(week_data['categories']), 2)
        client.get_jm_html.assert_called_with('/week', allow_redirects=True)

        client.get_jm_html.reset_mock()
        page1 = client.week_filter(270, JmMagicConstants.WEEK_TYPE_ANOTHER, page=1)
        self.assertEqual(len(page1), 2)
        client.get_jm_html.assert_called_once_with('/week/270?type=another', allow_redirects=True)

        client.get_jm_html.reset_mock()
        page_latest = client.week_filter(week_type=JmMagicConstants.WEEK_TYPE_MANGA)
        self.assertEqual(len(page_latest), 2)
        client.get_jm_html.assert_called_once_with('/week?type=manga', allow_redirects=True)

        # HTML single-page guard: page > 1 returns empty JmWeekPage without hitting network
        client.get_jm_html.reset_mock()
        page2 = client.week_filter(270, JmMagicConstants.WEEK_TYPE_MANGA, page=2)
        self.assertEqual(len(page2), 0)
        self.assertEqual(page2.total, 0)
        self.assertEqual(page2.page_number, 2)
        client.get_jm_html.assert_not_called()

        # Generator stops cleanly after page 1
        pages = list(client.week_filter_gen(category_id=270))
        self.assertEqual(len(pages), 1)
        self.assertEqual(len(pages[0]), 2)

        with self.assertRaises(JmcomicException):
            client.week_filter(270, page=0)

    def test_api_client_week_routes_and_gen(self):
        client = object.__new__(JmApiClient)
        week_resp = SimpleNamespace(model_data=AdvancedDict({
            'categories': [{'id': '270', 'title': '', 'time': '2026第269期'}],
            'type': [{'id': 'manga', 'title': '日漫'}, {'id': 'hanman', 'title': ''}],
        }))
        filter_resp = SimpleNamespace(model_data=AdvancedDict({
            'total': 20,
            'list': [{'id': '1494475', 'name': 'Album 1'}],
        }))
        client.req_api = Mock(side_effect=[week_resp, filter_resp, filter_resp])

        week_data = client.get_week()
        self.assertEqual(week_data['type'], [{'id': 'manga', 'title': '日漫'}])
        self.assertEqual(client.req_api.call_args_list[0].args[0], '/week')

        page = client.week_filter(None, JmMagicConstants.WEEK_TYPE_ANOTHER, page=1)
        self.assertEqual(page.total, 20)
        self.assertEqual(client.req_api.call_args_list[1].args[0], '/week/filter?id=&type=another&page=1')

        pages = list(client.week_filter_gen(category_id='269', week_type='manga'))
        self.assertEqual(len(pages), 1)
        self.assertEqual(client.req_api.call_args_list[2].args[0], '/week/filter?id=269&type=manga&page=1')

    def test_async_api_week_routes(self):
        async def run():
            api_client = object.__new__(AsyncJmApiClient)
            api_client.req_api = AsyncMock(side_effect=[
                SimpleNamespace(model_data=AdvancedDict({
                    'categories': [{'id': '270', 'title': '', 'time': '2026第269期'}],
                    'type': [{'id': 'manga', 'title': '日漫'}, {'id': 'hanman', 'title': ''}],
                })),
                SimpleNamespace(model_data=AdvancedDict({
                    'total': 19,
                    'list': [{'id': '1494888', 'name': 'Other 1'}],
                })),
            ])
            w_api = await api_client.get_week()
            self.assertEqual(w_api['type'], [{'id': 'manga', 'title': '日漫'}])
            pages = [p async for p in api_client.week_filter_gen(category_id=270, week_type='another')]
            self.assertEqual(len(pages), 1)
            self.assertEqual(pages[0].total, 19)
            api_client.req_api.assert_any_call(
                '/week/filter',
                params={'id': '270', 'type': 'another', 'page': 1},
            )

        asyncio.run(run())


if __name__ == '__main__':
    unittest.main()
