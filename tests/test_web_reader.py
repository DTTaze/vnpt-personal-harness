import unittest
from email.message import Message
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.error import HTTPError, URLError
from urllib.request import Request
from unittest.mock import MagicMock, patch

from personal_harness.web_reader import WEB_READER_PROGRAM


class WebReaderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.reader = {}
        exec(WEB_READER_PROGRAM, cls.reader)

    def setUp(self):
        directory = self.enterContext(TemporaryDirectory())
        self.enterContext(patch.dict(self.reader, {'POST_RECEIPTS': Path(directory) / 'receipts'}))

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

    def test_parse_form_exposes_submission_schema_without_logging_field_values(self):
        html = (
            "<form method='post' action='send'><input name='target' required>"
            "<input type='hidden' name='nonce' value='test-token'>"
            "<textarea name='body'></textarea><input disabled name='unused'></form>"
        )
        parsed = self.reader['parse_page'](html, 'https://example.test/mail/')

        self.assertEqual(parsed['forms'], [{
            'url': 'https://example.test/mail/send', 'method': 'POST',
            'fields': [
                {'name': 'target', 'type': 'input', 'required': True},
                {'name': 'nonce', 'type': 'hidden'},
                {'name': 'body', 'type': 'textarea'},
            ],
        }])

    def test_form_submission_encodes_fields_and_reads_the_resulting_page(self):
        url = 'https://example.test/submit'
        headers = Message()
        headers['Content-Type'] = 'text/html; charset=utf-8'
        response = MagicMock(headers=headers, url='https://example.test/saved')
        response.read.return_value = '<p>Đã lưu</p>'.encode('utf-8')
        opener = MagicMock()
        opener.open.return_value.__enter__.return_value = response

        with patch.dict(self.reader, {'build_opener': lambda *args: opener}):
            page = self.reader['fetch_page'](url, method='POST', data=[('amount[A]', '3'), ('label', 'Đã lưu')])

        request = opener.open.call_args.args[0]
        self.assertEqual(request.get_method(), 'POST')
        self.assertEqual(request.data, b'amount%5BA%5D=3&label=%C4%90%C3%A3+l%C6%B0u')
        self.assertEqual(page['url'], 'https://example.test/saved')
        self.assertEqual(page['text'], 'Đã lưu')

    def test_submit_form_preserves_hidden_fields_and_validates_the_actual_form(self):
        url = 'https://example.test/edit'
        html = ("<form method='post' action='/save'><input type='hidden' name='nonce' value='local-proof'>"
                "<input name='price[A]'><input disabled name='deactivated'></form>")
        submit = MagicMock(return_value={'text': 'Đã lưu'})
        with patch.dict(self.reader, {'fetch_html': lambda *args: (html, url), 'fetch_page': submit}):
            result = self.reader['submit_form'](url, {'price[A]': 125}, cookie_file='/app/.session')
            with self.assertRaises(ValueError):
                self.reader['submit_form'](url, {'price[unknown]': 125}, cookie_file='/app/.session')

        self.assertEqual(result, {'text': 'Đã lưu'})
        submit.assert_called_once_with('https://example.test/save', '/app/.session', method='POST',
                                       data=[('nonce', 'local-proof'), ('price[A]', 125)], allow_repeat=False)

    def test_submit_form_surfaces_the_web_apps_validation_error(self):
        url = 'https://example.test/edit'
        html = '<form method="post"><input name="price"></form>'
        headers = Message()
        headers['Content-Type'] = 'application/json'
        denied = HTTPError(url, 400, 'Bad Request', headers, BytesIO(b'{"message":"Invalid price"}'))
        with patch.dict(self.reader, {'fetch_html': lambda *args: (html, url),
                                      'fetch_page': MagicMock(side_effect=denied)}):
            with self.assertRaisesRegex(ValueError, 'HTTP 400: Invalid price'):
                self.reader['submit_form'](url, {'price': 0})

    def test_editable_table_values_and_same_origin_scripts_are_available(self):
        html = (
            "<script src='/assets/client.js'></script><script src='https://other.test/client.js'></script>"
            "<table><tr><th>SKU</th><th>Giá</th></tr><tr><td>A</td>"
            "<td><input name='price[A]' type='number' value='12345'>"
            "<input name='nonce' type='hidden' value='do-not-log'></td></tr></table>"
        )
        parsed = self.reader['parse_page'](html, 'https://example.test/admin')
        self.assertEqual(parsed['tables'][0]['rows'], [['A', '12345']])
        self.assertEqual(parsed['scripts'], ['https://example.test/assets/client.js'])
        self.assertNotIn('do-not-log', str(parsed))

    def test_dynamic_page_can_index_same_origin_script_routes_without_calling_them(self):
        landing = 'https://example.test/start'
        script = 'https://example.test/assets/client.js'
        html_headers = Message()
        html_headers['Content-Type'] = 'text/html'
        script_headers = Message()
        script_headers['Content-Type'] = 'text/javascript'
        source = b"// Client operations\nfetch(`/records/${key}`, {method: 'POST'});\n"
        get = MagicMock(side_effect=[
            (b'<script src="/assets/client.js"></script><script src="https://unrelated.test/ui.js"></script>',
             landing, html_headers),
            (source, script, script_headers),
        ])

        with TemporaryDirectory() as directory, patch.dict(self.reader, {'get': get}):
            report = self.reader['read_pages']([landing], '/app/.session', Path(directory), inspect_scripts=True)
            asset = report['pages'][0]['script_files'][0]
            self.assertEqual(Path(asset['file_path']).read_bytes(), source)

        self.assertEqual([item.args for item in get.call_args_list], [(landing, '/app/.session'), (script, '/app/.session')])
        self.assertEqual(asset['routes'][0]['line'], 2)
        self.assertEqual(asset['routes'][0]['route'], '/records/${key}')
        self.assertIn("method: 'POST'", asset['routes'][0]['source'])

    def test_tables_with_matching_columns_keep_their_section_headings(self):
        html = '<h2>Kho <strong>A</strong></h2><table><tr><td>1</td></tr></table>'
        html += '<h2>Kho B</h2><table><tr><td>2</td></tr></table>'
        parsed = self.reader['parse_page'](html, 'https://example.test/inventory')
        self.assertEqual([(table['heading'], table['rows']) for table in parsed['tables']], [
            ('Kho A', [['1']]), ('Kho B', [['2']]),
        ])

    def test_download_keeps_pdf_suffix_and_rejects_html_login_page(self):
        url = 'https://example.test/attachment'
        headers = Message()
        headers['Content-Type'] = 'application/pdf'
        with TemporaryDirectory() as directory:
            path = Path(directory)
            with patch.dict(self.reader, {'get': lambda *args: (b'%PDF-1.4', url, headers)}):
                result = self.reader['read_pages']([url], None, path, download=True)
            downloaded = Path(result['pages'][0]['file_path'])
            self.assertEqual(downloaded.suffix, '.pdf')
            self.assertEqual(downloaded.read_bytes(), b'%PDF-1.4')

            headers.replace_header('Content-Type', 'text/html')
            with patch.dict(self.reader, {'get': lambda *args: (b'<form>login</form>', url, headers)}):
                result = self.reader['read_pages']([url], None, path, download=True)
            self.assertFalse(result['ok'])
            self.assertNotIn('file_path', result['pages'][0])

    def test_json_response_saves_full_data_and_shows_only_a_sample(self):
        url = 'https://example.test/records'
        headers = Message()
        headers['Content-Type'] = 'application/json'
        payload = b'{"items":[{"id":1},{"id":2},{"id":3}],"nextOffset":3}'
        with TemporaryDirectory() as directory:
            with patch.dict(self.reader, {'get': lambda *args: (payload, url, headers)}):
                result = self.reader['read_pages']([url], None, Path(directory))
            page = result['pages'][0]
            self.assertTrue(result['ok'])
            self.assertIn('"id": 3', Path(page['json_path']).read_text())
            self.assertNotIn('"id": 3', page['sample'])

    def test_json_pagination_preserves_queries_and_reads_the_deferred_record(self):
        fetch = MagicMock(side_effect=[
            {'items': [{'id': 'A'}, {'id': 'B'}], 'nextOffset': 2, 'total': 3},
            {'items': [{'id': 'C'}], 'nextOffset': None, 'total': 3},
        ])
        url = 'https://example.test/records?state=open'
        with patch.dict(self.reader, {'fetch_json': fetch}):
            result = self.reader['fetch_json_pages'](url, '/app/.session')

        self.assertEqual([row['id'] for row in result], ['A', 'B', 'C'])
        self.assertEqual([call.args for call in fetch.call_args_list], [(url, '/app/.session'),
                         (f'{url}&offset=2', '/app/.session')])

    def test_json_pagination_rejects_an_incomplete_list(self):
        with patch.dict(self.reader, {'fetch_json': lambda *args: {'items': [{'id': 'A'}], 'total': 3}}):
            with self.assertRaisesRegex(ValueError, '1 trong 3'):
                self.reader['fetch_json_pages']('https://example.test/records')

    def test_script_index_keeps_routes_after_early_navigation_sections(self):
        script = '\n'.join(f"fetch('/navigation/{number}');" for number in range(40))
        script += "\nfetch(`/records/${key}`, {method: 'POST'});"
        routes = {hint['route']: hint for hint in self.reader['javascript_routes'](script)}
        self.assertEqual(routes['/records/${key}']['line'], 41)

    def test_json_submission_sends_utf8_and_parses_receipt(self):
        opener = MagicMock()
        response = opener.open.return_value.__enter__.return_value
        response.read.return_value = b'{"ok":true}'
        with patch.dict(self.reader, {'build_opener': lambda *args: opener}):
            data = self.reader['fetch_json']('https://example.test/records', method='POST', body={'note': 'Đã lưu'})
        request = opener.open.call_args.args[0]
        self.assertEqual(request.get_header('Content-type'), 'application/json')
        self.assertEqual(request.get_method(), 'POST')
        self.assertIn('Đã lưu'.encode('utf-8'), request.data)
        self.assertEqual(data, {'ok': True})

    def test_post_reuses_a_confirmed_response_after_a_script_restarts(self):
        url = 'https://example.test/records'
        headers = Message()
        headers['Content-Type'] = 'application/json; charset=utf-8'
        response = MagicMock(headers=headers, status=201, url=url)
        response.read.return_value = b'{"saved":true}'
        opener = MagicMock()
        opener.open.return_value.__enter__.return_value = response

        with patch.dict(self.reader, {'build_opener': lambda *args: opener}):
            first = self.reader['fetch_json'](url, method='POST', body={'a': 1, 'b': 2})
            restarted = self.reader['fetch_json'](url, method='POST', body={'b': 2, 'a': 1})
            self.assertEqual(opener.open.call_count, 1)
            repeated = self.reader['fetch_json'](url, method='POST', body={'a': 1, 'b': 2}, allow_repeat=True)
        self.assertEqual((first, restarted, repeated), ({'saved': True},) * 3)
        self.assertEqual(opener.open.call_count, 2)

    def test_post_with_unknown_result_requires_a_check_before_resending(self):
        url = 'https://example.test/save'
        opener = MagicMock()
        opener.open.side_effect = URLError('timed out')
        with patch.dict(self.reader, {'build_opener': lambda *args: opener}):
            with self.assertRaises(URLError):
                self.reader['fetch_json'](url, method='POST', body={'amount': 5})
            with self.assertRaisesRegex(ValueError, 'Đọc lại trạng thái trước khi thử lại'):
                self.reader['fetch_json'](url, method='POST', body={'amount': 5})
        self.assertEqual(opener.open.call_count, 1)
