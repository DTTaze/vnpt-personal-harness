import unittest
from urllib.error import URLError
from urllib.request import Request

from personal_harness.web_reader import WEB_READER_PROGRAM


class WebReaderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.reader = {}
        exec(WEB_READER_PROGRAM, cls.reader)

    def test_tables_keep_complete_rows_and_resolved_links(self):
        html = (
            '<nav><a href="items">Danh sách</a></nav><script>ignored()</script>'
            '<table><tr><th>ID</th><th>Nhãn</th></tr>'
            "<tr><td><a href='/item/1'>1</a></td><td>Cà &amp; phê</td></tr>"
            '<tr><td>2</td><td>Trà<br>xanh</td></tr></table>'
            '<table><tr><td>without header</td></tr></table>'
        )
        parse_page = self.reader['parse_page']
        page = parse_page(html, 'http://example.test/admin/')
        self.assertEqual(page['links'], [{'url': 'http://example.test/admin/items', 'text': 'Danh sách'}])
        self.assertNotIn('ignored', page['text'])
        self.assertEqual(page['tables'][0], {
            'headers': ['ID', 'Nhãn'],
            'rows': [['1', 'Cà & phê'], ['2', 'Trà xanh']],
            'row_links': [[{'url': 'http://example.test/item/1', 'text': '1'}], []],
            'row_count': 2,
        })
        self.assertEqual(page['tables'][1]['rows'], [['without header']])

    def test_cross_origin_redirect_stops_before_forwarding_headers(self):
        handler = self.reader['SameOriginRedirect']()
        request = Request('https://example.test/start', headers={'Cookie': 'session=test-value'})
        with self.assertRaises(URLError):
            handler.redirect_request(request, None, 302, '', {}, 'https://different.test/target')
        redirected = handler.redirect_request(request, None, 302, '', {}, 'https://example.test/target')
        self.assertEqual(redirected.get_header('Cookie'), 'session=test-value')
