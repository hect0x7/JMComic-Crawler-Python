import base64
import hashlib
import inspect
import json
import unittest
from contextlib import asynccontextmanager
from unittest.mock import patch
from urllib.parse import parse_qsl, urlsplit

from Crypto.Cipher import AES
from Crypto.Util.Padding import pad
from curl_cffi.requests import Cookies

from jmcomic import (
    AsyncJmApiClient,
    AsyncJmHtmlClient,
    JmApiClient,
    JmHtmlClient,
    JmMagicConstants,
    JmModuleConfig,
    JmOption,
    JmPageTool,
    JmSearchPage,
    JmSerializationPage,
    JmcomicException,
    JmcomicText,
    RegularNotMatchException,
)
from jmcomic.common import Postman
from test_jmcomic import http_response


SEARCH_RESULT = '''
<div class="search-pagination-total"> 共 1,234 部 </div>
<a href="/album/999">隨便看</a>
<div class="row">
  <div class="col-sm-6 list-col">
    <div class="thumb-overlay-albums">
      <a href="/album/101?series_sort=2"><img title="Fallback"></a>
    </div>
    <span class="video-title"> Jim&#039;s &amp; Book </span>
    <div class="title-truncate hidden-xs"><a href="/search/photos?main_tag=2">Author</a></div>
    <div class='title-truncate tags'>
      <a href="/search/photos?main_tag=3"><span> A &amp; B </span></a>
    </div>
  </div>
  <div class="list-col">
    <div class="thumb-overlay-albums">
      <a href="/album/102/sample"><img title=" Second "></a>
    </div>
    <div class="title-truncate hidden-xs"><a href="/search/photos?main_tag=2">Other Author</a></div>
  </div>
  <div class="list-col">
    <div class="thumb-overlay-albums"><a href="/album/103/"></a></div>
    <span class="video-title">Third</span>
    <div class="title-truncate tags"></div>
  </div>
</div>
'''

HOT_TRENDS = '''
<div class="tag-hot-main"><div class="tag-hot tag-block">
  <a class="btn tag-block" href="/search/videos?search_query=video">Video</a>
</div></div>
<div class="tag-hot-main"><div class="tag-hot tag-block">
  <a class="btn tag-block" href="/search/photos?search_query=tag"> A &amp; B </a>
</div></div>
<div class="tag-hot-main"><div class="tag-hot">
  <a class="tag-block" href="/search/blogs?search_query=blog">Blog</a>
</div></div>
'''

SERIALIZATION_FILTERS = '<ul><li data-ctype="all">全部</li><li data-ctype="hanman">韓漫</li></ul>'
SERIALIZATION_CARD = '''
<div data-ctype="{ctype}" class="col-xs-6 list-item">
  <div class="p-b-15">
    <div class="thumb-overlay-albums">
      <a href="/album/{id}/"><img data-original="/cover.jpg"></a>
      <span class="category-icon"><span class="label-category"> Manga &amp; More </span></span>
      <div class="label-latest"><span class="label-sub">Latest</span></div>
    </div>
    <div class="video-title"> Weekly &quot;Book&quot; </div>
    <p class="comic-ep"> Chapter &amp; 1 </p>
  </div>
</div>
'''

ALBUM_HTML = '''
<span class="number">車號：JM123</span>
<script>var scramble_id = 123456;</script>
<h1 id="book-name">Album</h1><h2>敘述：Example</h2>
<span class="pagecount">頁數:12</span>
<span>上架日期 : 2000-01-01</span><span>更新日期 : 2000-01-02</span>
<span id="albim_likes_123">1</span>
<span>2</span>
  <span>次觀看</span>
<div class="badge" id="total_video_comments">3</div>
<span itemprop="author" data-type="works"></span>
<span itemprop="author" data-type="actor"></span>
<span itemprop="author" data-type="author"></span>
<span itemprop="genre" data-type="tags"></span>
'''

RELATED_HTML = '''
<div id="related_comics">
  <div><ul class="owl-comic-block">
    <div>
      <div class="thumb-overlay-albums"><a href="/album/201?order=mr">
        <img src="/blank.jpg" data-original="/fallback.jpg" data-src="/cover.jpg?x=1&amp;y=2">
      </a></div>
      <a href="/album/201"><h3> Related &amp; One </h3></a>
      <div class="title-truncate"><a href="/search/photos?x=1&amp;main_tag=2"> A &amp; B </a>
        <a href="/search/photos?main_tag=2"> C </a></div>
      <div class="title-truncate tags"><a href="/search/photos?main_tag=2">Ignored</a></div>
    </div>
    <div>
      <div class="thumb-overlay-albums"><a href="/album/202/"><img data-original="/two.jpg"></a></div>
      <a href="/album/202"><h3>Two</h3></a>
    </div>
  </ul></div>
</div>
<ul class="owl-comic-block"><div><a href="/album/999"><h3>Outside</h3></a></div></ul>
'''


class DiscoveryPostman(Postman):
    def __init__(self, respond):
        super().__init__({})
        self.respond = respond

    def get(self, url, **kwargs):
        return self.respond(url, **self.before_request(kwargs))


class DiscoverySession:
    def __init__(self, respond):
        self.respond = respond
        self.cookies = Cookies()

    async def get(self, url, **kwargs):
        return self.respond(url, **kwargs)

    async def close(self):
        pass


class TestJmDiscovery(unittest.IsolatedAsyncioTestCase):
    API_CLIENTS = (JmApiClient, AsyncJmApiClient)
    HTML_CLIENTS = (JmHtmlClient, AsyncJmHtmlClient)

    @asynccontextmanager
    async def client(self, client_type, reply):
        calls = []

        def respond(url, **kwargs):
            parsed = urlsplit(url)
            params = dict(parse_qsl(parsed.query, keep_blank_values=True))
            params.update({key: str(value) for key, value in (kwargs.get('params') or {}).items()})
            calls.append((parsed.path, params))
            data = reply(parsed.path, params)
            if client_type in self.API_CLIENTS:
                ts = kwargs['headers']['tokenparam'].split(',')[0]
                key = hashlib.md5(f'{ts}{JmMagicConstants.APP_DATA_SECRET}'.encode()).hexdigest().encode()
                encrypted = AES.new(key, AES.MODE_ECB).encrypt(pad(json.dumps(data).encode(), AES.block_size))
                body = {'code': 200, 'data': base64.b64encode(encrypted).decode()}
                return http_response(json.dumps(body), url)
            return http_response(data, url)

        if client_type in (AsyncJmApiClient, AsyncJmHtmlClient):
            option = JmOption.default()
            option.client.src_dict['retry_times'] = 0
            client = client_type(option, domain_list=['example.com'])
            client._session = DiscoverySession(respond)
            client._has_setup = True
            try:
                yield client, calls
            finally:
                await client.close()
        else:
            with patch.object(JmModuleConfig, 'FLAG_API_CLIENT_AUTO_UPDATE_DOMAIN', False), \
                    patch.object(JmModuleConfig, 'FLAG_API_CLIENT_REQUIRE_COOKIES', False):
                client = client_type(DiscoveryPostman(respond), ['example.com'])
            yield client, calls

    @staticmethod
    async def call(method, *args, **kwargs):
        result = method(*args, **kwargs)
        return await result if inspect.isawaitable(result) else result

    @staticmethod
    async def pages(generator):
        if inspect.isasyncgen(generator):
            return [page async for page in generator]
        return list(generator)

    async def test_categories_and_mobile_subcategory_parameters(self):
        catalog = {'categories': [{'id': 0, 'slug': '', 'total_albums': 0}], 'blocks': [{'title': 'Example'}]}
        data = {'content': [{'id': 101, 'name': 'One'}], 'total': 1}
        for kind in self.API_CLIENTS:
            with self.subTest(kind=kind.__name__):
                async with self.client(kind, lambda path, _: {'/categories': catalog, '/categories/filter': data}[path]) as (client, calls):
                    actual = await self.call(client.get_categories)
                    self.assertIs(type(actual), dict)
                    self.assertEqual(actual, catalog)
                    self.assertEqual(calls[0], ('/categories', {}))
                    for category, sub_category, expected in (
                        ('meiman', '18scan', 'meiman_18scan'),
                        ('meiman', None, 'meiman'),
                        (JmMagicConstants.CATEGORY_ALL, '18scan', JmMagicConstants.CATEGORY_ALL),
                    ):
                        page = await self.call(client.categories_filter, 2, 'm', category, 'mv', sub_category)
                        self.assertEqual(list(page.iter_id_title_tag()), [('101', 'One', [])])
                        self.assertEqual(calls[-1], ('/categories/filter', {
                            'c': expected, 'o': 'mv_m', 'order': '', 'page': '2',
                        }))

    async def test_search_date_parameters_and_shortcuts(self):
        data = {'content': [{'id': '101', 'name': 'One'}], 'total': 1}
        for kind in self.API_CLIENTS + self.HTML_CLIENTS:
            is_api = kind in self.API_CLIENTS
            path = '/search' if is_api else '/search/photos'
            async with self.client(kind, lambda *_: data if is_api else SEARCH_RESULT) as (client, calls):
                for main_tag, method in enumerate(('search_site', 'search_work', 'search_author', 'search_tag', 'search_actor')):
                    with self.subTest(kind=kind.__name__, method=method):
                        await self.call(getattr(client, method), 'term', 1, 'old', 'w', year=2025, month='01')
                        expected = {'t': 'w', 'y': '2025', 'm': '01'} if is_api else {'t': 'c', 'y': '2025', 'mo': '01'}
                        self.assertEqual(calls[-1], (path, {
                            'search_query': 'term', 'main_tag': str(main_tag), 'o': 'old', 'page': '1', **expected,
                        }))
                await self.call(client.search_site, 'term', year='2025')
                self.assertEqual(calls[-1][1].get('mo'), None if is_api else '0')
                self.assertNotIn('m', calls[-1][1])

                gen = client.search_gen('term', year=2025, month=1)
                if inspect.isasyncgen(gen):
                    await gen.asend(None)
                    await gen.asend({'year': 2024, 'month': 3, 'page': 2})
                    await gen.aclose()
                else:
                    gen.send(None)
                    gen.send({'year': 2024, 'month': 3, 'page': 2})
                    gen.close()
                self.assertEqual(calls[-1][1]['y'], '2024')
                self.assertEqual(calls[-1][1]['m' if is_api else 'mo'], '3')
                self.assertEqual(calls[-1][1]['page'], '2')

    async def test_html_search_and_category_cards(self):
        expected = [
            ('101', "Jim's & Book", ['A & B']),
            ('102', 'Second', []),
            ('103', 'Third', []),
        ]
        for kind in self.HTML_CLIENTS:
            with self.subTest(kind=kind.__name__):
                async with self.client(kind, lambda *_: SEARCH_RESULT) as (client, calls):
                    search = await self.call(client.search_site, 'term')
                    category = await self.call(client.categories_filter, 1, 'a', 'meiman', 'mr', '18scan')
                    for page in (search, category):
                        self.assertEqual(list(page.iter_id_title_tag()), expected)
                        self.assertEqual(page.total, 1234)
                    self.assertEqual(calls[-1][0], '/albums/meiman/sub/18scan')

        unknown = SEARCH_RESULT.replace(' 共 1,234 部 ', '')
        page = JmPageTool.parse_html_to_search_page(unknown)
        self.assertEqual(page.total, 3)
        self.assertEqual(page.page_count, 1)
        self.assertEqual(list(page.iter_id_title_tag()), expected)

        empty_page = JmPageTool.parse_html_to_search_page('<div class="well well-sm"></div>', 1)
        self.assertEqual((empty_page.content, empty_page.total, empty_page.page_count), ([], 0, 0))

    async def test_html_album_related_cards(self):
        for kind in self.HTML_CLIENTS:
            with self.subTest(kind=kind.__name__):
                async with self.client(kind, lambda *_: ALBUM_HTML + RELATED_HTML) as (client, calls):
                    album = await self.call(client.get_album_detail, 123)
                    self.assertEqual(calls, [('/album/123', {})])
                    self.assertEqual(album.related_list, [
                        {'id': '201', 'name': 'Related & One', 'author': 'A & B C', 'image': '/cover.jpg?x=1&y=2'},
                        {'id': '202', 'name': 'Two', 'author': '', 'image': '/two.jpg'},
                    ])
        self.assertEqual(JmcomicText.analyse_jm_album_html(ALBUM_HTML).related_list, [])

    async def test_api_serialization_pagination_and_empty_responses(self):
        def reply(path, params):
            self.assertEqual(path, '/serialization')
            if params['page'] == '3':
                return {'error': '沒有資料'}
            if params['page'] == '4':
                return []
            return {'list': [{'id': params['page'], 'name': 'Serial'}], 'total': 41}

        for kind in self.API_CLIENTS:
            with self.subTest(kind=kind.__name__):
                async with self.client(kind, reply) as (client, calls):
                    pages = await self.pages(client.serialization_gen(1, 'hanman'))
                    self.assertEqual([list(page.iter_id()) for page in pages], [['1'], ['2']])
                    self.assertEqual(calls, [
                        ('/serialization', {'type': 'hanman', 'date': '1', 'page': '1'}),
                        ('/serialization', {'type': 'hanman', 'date': '1', 'page': '2'}),
                    ])
                    self.assertIsInstance(pages[0], JmSerializationPage)
                    self.assertEqual(pages[0].page_size, 40)
                    for number in (3, 4):
                        page = await self.call(client.serialization, page=number)
                        self.assertEqual((page.content, page.total, page.page_number), ([], 0, number))
                    self.assertEqual(calls[-1][1], {'type': 'all', 'date': '0', 'page': '4'})
                    with self.assertRaises(JmcomicException):
                        await self.call(client.serialization, page=0)
                    self.assertEqual(len(calls), 4)

    async def test_html_serialization_filter_and_single_page_guard(self):
        html = SERIALIZATION_FILTERS + ''.join(
            SERIALIZATION_CARD.format(id=i, ctype='hanman' if i == 1 else 'nohanman') for i in range(1, 42)
        )
        for kind in self.HTML_CLIENTS:
            with self.subTest(kind=kind.__name__):
                async with self.client(kind, lambda *_: html) as (client, calls):
                    pages = await self.pages(client.serialization_gen())
                    self.assertEqual(len(pages), 1)
                    self.assertEqual((pages[0].total, pages[0].page_size, pages[0].page_count), (41, 41, 1))
                    self.assertEqual(pages[0].content[0], ('1', {
                        'name': 'Weekly "Book"', 'tags': [], 'ep': 'Chapter & 1',
                        'category': 'Manga & More', 'ctype': 'hanman',
                    }))
                    self.assertEqual(calls, [('/serialization/0', {})])
                    manga = await self.call(client.serialization, 1, 'manga')
                    hanman = await self.call(client.serialization, '1', 'hanman')
                    self.assertEqual(list(manga.iter_id()), [str(i) for i in range(2, 42)])
                    self.assertEqual(list(hanman.iter_id()), ['1'])
                    self.assertEqual(calls[1:], [('/serialization/1', {})] * 2)
                    empty = await self.call(client.serialization, page=2)
                    self.assertEqual((empty.content, empty.total, empty.page_number), ([], 0, 2))
                    with self.assertRaises(JmcomicException):
                        await self.call(client.serialization, page=-1)
                    self.assertEqual(len(calls), 3)
        self.assertEqual(JmPageTool.parse_html_to_serialization_page(SERIALIZATION_FILTERS, 'all').content, [])

    async def test_hot_tags_and_random_recommend(self):
        for kind in self.API_CLIENTS:
            with self.subTest(kind=kind.__name__):
                replies = {'/hot_tags': ['A', 'B'], '/random_recommend': [{'id': 101, 'name': 'Random'}]}
                async with self.client(kind, lambda path, _: replies[path]) as (client, calls):
                    self.assertEqual(await self.call(client.hot_tags), ['A', 'B'])
                    page = await self.call(client.random_recommend)
                    self.assertIsInstance(page, JmSearchPage)
                    self.assertEqual((page.total, page.page_number), (1, 1))
                    self.assertEqual(list(page.iter_id_title_tag()), [('101', 'Random', [])])
                    self.assertEqual(calls, [('/hot_tags', {}), ('/random_recommend', {})])

        for kind in self.HTML_CLIENTS:
            with self.subTest(kind=kind.__name__):
                async with self.client(kind, lambda *_: HOT_TRENDS) as (client, calls):
                    self.assertEqual(await self.call(client.hot_tags), ['A & B'])
                    for method in ('get_categories', 'random_recommend'):
                        with self.assertRaisesRegex(NotImplementedError, f'{method} 仅移动端 API 客户端支持，请改用 impl="api"'):
                            await self.call(getattr(client, method))
                    self.assertEqual(calls, [('/albums', {})])

    async def test_latest_api_stops_at_empty_or_repeated_ids(self):
        for kind in self.API_CLIENTS:
            for last in ([], [{'id': '102', 'name': 'Same ID, different title'}]):
                with self.subTest(kind=kind.__name__, last=last):
                    replies = {
                        '0': [{'id': '101', 'name': 'One'}], '1': [{'id': '102', 'name': 'Two'}], '2': last,
                    }
                    async with self.client(kind, lambda _, params: replies[params['page']]) as (client, calls):
                        pages = await self.pages(client.latest_gen())
                        self.assertEqual([list(page.iter_id()) for page in pages], [['101'], ['102']])
                        self.assertTrue(all(isinstance(page, JmSearchPage) for page in pages))
                        self.assertEqual([(p.total, p.page_number) for p in pages], [(1, 1), (1, 2)])
                        self.assertEqual(calls, [('/latest', {'page': str(i)}) for i in range(3)])
                        with self.assertRaises(JmcomicException):
                            await self.call(client.latest, page=0)
                        self.assertEqual(len(calls), 3)

    async def test_latest_html_uses_category_pagination(self):
        for kind in self.HTML_CLIENTS:
            with self.subTest(kind=kind.__name__):
                html = SEARCH_RESULT.replace('1,234', '81')
                async with self.client(kind, lambda *_: html) as (client, calls):
                    pages = await self.pages(client.latest_gen())
                    self.assertEqual([p.page_number for p in pages], [1, 2])
                    self.assertEqual(calls, [
                        ('/albums', {'o': 'mr', 't': 'a', 'page': '1'}),
                        ('/albums', {'o': 'mr', 't': 'a', 'page': '2'}),
                    ])
                    with self.assertRaises(JmcomicException):
                        await self.call(client.latest, page=0)
                    self.assertEqual(len(calls), 2)

    async def test_wrong_html_raises_instead_of_returning_empty(self):
        for kind in self.HTML_CLIENTS:
            with self.subTest(kind=kind.__name__):
                async with self.client(kind, lambda *_: '<html><body>Just a moment...</body></html>') as (client, _):
                    for method, args in (
                        (client.latest, ()), (client.search_site, ('term',)), (client.serialization, ()),
                        (client.hot_tags, ()), (client.get_album_detail, (123,)),
                    ):
                        with self.assertRaises(RegularNotMatchException):
                            await self.call(method, *args)
                async with self.client(kind, lambda *_: '<div class="tag-hot-main"></div>') as (client, _):
                    with self.assertRaises(RegularNotMatchException):
                        await self.call(client.hot_tags)


if __name__ == '__main__':
    unittest.main()
