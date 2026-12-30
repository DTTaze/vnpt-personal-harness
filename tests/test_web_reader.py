from datetime import date, datetime
import unittest
from email.message import Message
from io import BytesIO
import json
import os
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

    def test_scoped_stock_history_keeps_each_linked_document_and_checks_warehouse_and_dates(self):
        root = 'https://inventory.test/stock'
        header = ['Phiếu', 'Kho', 'Ngày']
        keys = ['PX-30', 'PN-27']

        def listing(key, day, warehouse='ZONE-A'):
            return {'url': root, 'tables': [{'headers': header,
                    'rows': [[key, warehouse, day]], 'row_links': [[{'url': f'{root}/{key}', 'text': key}]]}]}

        first = listing(keys[0], '05.03.2029')
        second = listing(keys[1], '2029-03-07')
        filtered = MagicMock(return_value=first)
        numbered = MagicMock(return_value=[first, second])
        read = MagicMock(return_value={'pages': [{'data_path': '/tmp/a.json'}, {'data_path': '/tmp/b.json'}]})
        spec = {'filters': {'warehouse': 'ZONE-A'}, 'form_url': root, 'columns': header, 'page_field': 'p',
                'warehouse': 'ZONE-A', 'cutoff': '2029-03-04', 'as_of': '2029-03-07', 'cookie_file': '/app/.session'}
        with patch.dict(self.reader, {'fetch_filtered_page': filtered, 'fetch_numbered_pages': numbered, 'read_pages': read}):
            result = self.reader['collect_stock_history'](root, **spec)
            self.assertTrue(result['ok'])
            self.assertEqual([entry['Phiếu'] for entry in result['documents']], keys)
            self.assertEqual(list(read.call_args.kwargs['listing_rows']), [f'{root}/{key}' for key in keys])
            self.assertTrue(read.call_args.kwargs['inherit_listing_fields'])
            for invalid in (listing(keys[0], '04.03.2029'), listing(keys[0], '05.03.2029', 'OTHER')):
                numbered.return_value = [invalid]
                with self.assertRaisesRegex(ValueError, 'không trả đúng kho'):
                    self.reader['collect_stock_history'](root, **spec)
            self.assertEqual(read.call_count, 1)

    def test_stock_sources_reuse_saved_warehouse_table_and_filter_unscoped_document_rows(self):
        stock_url = 'https://inventory.test/locations'
        log_url = 'https://inventory.test/log'
        detail_url = f'{log_url}/recent'
        columns = ['Số phiếu', 'Kho', 'Ngày', 'Loại']
        with TemporaryDirectory() as directory:
            folder = Path(directory)
            stock_path = folder / 'page-1.json'
            log_path = folder / 'page-2.json'
            stock_path.write_text(json.dumps({'url': stock_url, 'tables': [
                {'heading': 'LOC-A2 · Another depot', 'headers': ['SKU', 'Tồn'], 'rows': [['A-85', '92']]},
                {'heading': 'LOC-A · Chosen depot', 'headers': ['SKU', 'Tồn', 'Giá vốn'], 'rows': [['A-85', '16', '1800']]},
            ]}), encoding='utf-8')
            log = {'url': log_url, 'tables': [{'headers': columns, 'rows': [
                ['OLD', 'LOC-A', '2029-03-04', 'Nhập kho'], ['OTHER', 'LOC-A2', '2029-03-05', 'Xuất kho'],
                ['RECENT', 'LOC-A · Chosen depot', '2029-03-05', 'Xuất kho'], ['FUTURE', 'LOC-A', '2029-03-07', 'Xuất kho'],
            ], 'row_links': [[], [], [{'text': 'RECENT', 'url': detail_url}], []]}]}
            log_path.write_text(json.dumps(log), encoding='utf-8')
            read = MagicMock(return_value={'pages': [{'url': detail_url, 'data_path': '/tmp/detail.json'}]})
            filtered = MagicMock(side_effect=AssertionError('The saved page should be reused'))
            with patch.dict(self.reader, {'read_pages': read, 'fetch_filtered_page': filtered}):
                snapshot = self.reader['collect_stock_snapshot'](
                    stock_url, warehouse='LOC-A', columns=['Kho', 'SKU', 'Tồn'], page_field=None,
                    cookie_file='/app/.session', directory=folder, saved_page=stock_path, table_heading='LOC-A · Chosen depot',
                )
                stock = json.loads(Path(snapshot['records']['path']).read_text(encoding='utf-8'))
                self.assertEqual(stock, {'A-85': {'Kho': 'LOC-A', 'SKU': 'A-85', 'Tồn': '16', 'Giá vốn': '1800'}})
                collect = self.reader['collect_stock_history']
                options = {'columns': columns[:3], 'warehouse': 'LOC-A', 'cutoff': '2029-03-04', 'as_of': '2029-03-06',
                           'cookie_file': '/app/.session', 'page_field': None, 'saved_page': log_path}
                history = collect(log_url, **options)
                self.assertEqual(history['documents'], [{'url': detail_url, 'Số phiếu': 'RECENT', 'Kho': 'LOC-A',
                                                        'Ngày': '2029-03-05', 'Loại': 'Xuất kho'}])
                self.assertEqual(read.call_args.args[0], [detail_url])
                log['links'] = [{'text': 'Trang sau', 'url': log_url + '?skip=4'}]
                log_path.write_text(json.dumps(log), encoding='utf-8')
                with self.assertRaisesRegex(ValueError, 'đọc đủ các trang'):
                    collect(log_url, **options)
                read.assert_called_once()

    def test_documented_stock_query_preserves_existing_scope_and_rejects_lost_filters(self):
        source = 'https://stock.test/documents?view=posted&depot=ALL'
        query = {'depot': 'R-36', 'from_date': '2028-01-02', 'to_date': '2028-01-04'}
        scoped = 'https://stock.test/documents?view=posted&depot=R-36&from_date=2028-01-02&to_date=2028-01-04'
        first = {'url': scoped, 'tables': []}
        fetch = MagicMock(return_value=first)
        pages = self.reader['stock_source_pages']
        with patch.dict(self.reader, {'fetch_page': fetch}):
            self.assertEqual(pages(source, None, None, None, None, '/app/.session', query), [first])
            fetch.assert_called_once_with(scoped, '/app/.session')
            fetch.return_value = {**first, 'url': source}
            with self.assertRaisesRegex(ValueError, 'không giữ'):
                pages(source, None, None, None, None, '/app/.session', query)

    def test_stock_adjustment_scope_applies_to_form_confirmation_batch_and_json(self):
        scope = {'warehouse': 'DEPOT-X', 'reference': 'COUNT-71'}
        report = {'dieu_chinh': [{'ma_hang': 'SKU-X1', 'so_luong': -4}, {'ma_hang': 'SKU-X2', 'so_luong': 7}]}
        single_form = [('ma_hang', 'SKU-X1'), ('so_luong', '-4'), ('so_bien_ban', 'COUNT-71'), ('ma_kho', 'DEPOT-X')]
        confirmation = [*single_form, ('xac_nhan', '1')]
        batch = [('DC[DEPOT-X/SKU-X2]', '7'), ('MOI[SO_BB]', 'COUNT-71'), ('DC[DEPOT-X/SKU-X9]', '')]
        json_body = {'warehouseId': 'DEPOT-X', 'sku': 'SKU-X2', 'quantity': 7, 'countRef': 'COUNT-71'}
        parse = self.reader['stock_adjustments_in_request']
        validate = self.reader['validate_stock_adjustments']
        for payload in (single_form, confirmation, batch, json_body):
            writes = parse(payload)
            self.assertEqual(len(writes), 1)
            validate(writes, scope, report)
        with self.assertRaisesRegex(ValueError, 'không thuộc danh sách'):
            validate(parse({**dict(confirmation), 'ma_hang': 'SKU-X9'}), scope, report)
        with self.assertRaisesRegex(ValueError, 'khớp kho hoặc số biên bản'):
            validate(parse({**json_body, 'countRef': 'COUNT-77'}), scope, None)
        with self.assertRaisesRegex(ValueError, 'có chênh lệch 7'):
            validate(parse({**json_body, 'quantity': 2}), scope, report)
        validate(parse({**json_body, 'quantity': 2}), scope, report, allow_correction=True)
        with self.assertRaisesRegex(ValueError, 'mã hàng bị lặp'):
            validate(parse([*batch, batch[0]]), scope, report)
        self.assertEqual(parse({'ma_hang': 'SKU-X9', 'so_luong': '-4'}), [])

    def test_stock_request_checks_latest_report_before_network_write(self):
        scope = {'warehouse': 'DEPOT-X', 'reference': 'COUNT-71', 'report_path': '/app/output/answer.json'}
        report = MagicMock()
        report.resolve.return_value = report
        report.is_relative_to.return_value = True
        report.is_file.return_value = True
        report.read_text.return_value = json.dumps({'dieu_chinh': [{'ma_hang': 'SKU-X1', 'so_luong': -4}]})
        opener = MagicMock()
        payload = {'warehouseId': 'DEPOT-X', 'sku': 'SKU-X9', 'quantity': 7, 'countRef': 'COUNT-71'}

        def result_path(name):
            return report if name == scope['report_path'] else Path(name)

        with patch.dict(os.environ, {'VNPT_HARNESS_STOCK_SCOPE': json.dumps(scope)}), patch.dict(
            self.reader, {'Path': result_path, 'build_opener': opener},
        ):
            with self.assertRaisesRegex(ValueError, 'không thuộc danh sách'):
                self.reader['request']('https://stock.test/adjustments', method='POST', json_body=payload)
        opener.assert_not_called()

    def test_imported_web_helper_uses_the_default_cookie_only_for_its_origin(self):
        home = 'https://example.test/receipt'
        other = 'https://example.test:8443/receipt'
        requests = []
        opener = MagicMock()

        def open_request(request, timeout):
            requests.append((request.full_url, request.get_header('Cookie')))
            response = MagicMock()
            response.__enter__.return_value = response
            response.read.return_value = b'{}'
            response.geturl.return_value = request.full_url
            return response

        opener.open.side_effect = open_request
        with TemporaryDirectory(dir='/tmp') as directory, patch.dict(self.reader, {'build_opener': lambda *_: opener}):
            cookie = Path(directory) / 'session'
            cookie.write_text('session=test', encoding='utf-8')
            with patch.dict(self.reader['DEFAULT_COOKIE_FILES'], {self.reader['origin'](home): str(cookie)}):
                self.reader['fetch_json'](home)
                self.reader['fetch_json'](other)
        self.assertEqual(requests, [(home, 'session=test'), (other, None)])

    def test_electronic_invoice_keeps_seller_and_exact_string_identifiers(self):
        data = b'''<HDon xmlns="urn:invoice"><DLHDon><TTChung>
          <KHHDon>SAMPLE</KHHDon><SHDon>000001</SHDon>
        </TTChung><NDHDon><NMua><MST>222222</MST></NMua><NBan><MST>011111</MST></NBan>
        <DSHHDVu><HHDVu><SLuong>2</SLuong><DGia>5</DGia></HHDVu></DSHHDVu>
        <TToan><TgTTTBSo>10</TgTTTBSo></TToan></NDHDon></DLHDon></HDon>'''
        parsed = self.reader['electronic_invoice'](data)
        self.assertEqual(parsed, {
            'header': {'khhdon': 'SAMPLE', 'shdon': '000001'}, 'seller': {'mst': '011111'},
            'payment': {'tgtttbso': '10'}, 'lines': [{'sluong': '2', 'dgia': '5'}],
        })
        self.assertIsNone(self.reader['electronic_invoice'](b'<unrelated/>'))
        self.assertIsNone(self.reader['electronic_invoice'](b'<invalid>'))

    def test_load_invoice_attachments_keeps_each_message_and_deduplicates_observed_downloads(self):
        asset = {'url': 'https://example.test/file/invoice.xml', 'file_path': '/tmp/invoice.xml',
                 'invoice': {'header': {'shdon': '000001'}, 'seller': {'mst': '011111'}}}
        mail = 'https://example.test/mail/4'
        entries = [{'url': mail, 'definitions': [['From', 'billing@example.test']],
                    'attachments': [asset, {'url': 'https://example.test/file/other.xml'}]},
                   {'url': 'https://example.test/mail/5', 'attachments': [asset]}]
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'pages-index.json'
            path.write_text(json.dumps(entries), encoding='utf-8')
            records = self.reader['load_invoice_attachments']([path, path])
        self.assertEqual(records, [
            {**asset['invoice'], 'file_path': '/tmp/invoice.xml', 'message_url': mail,
             'message_fields': {'From': 'billing@example.test'}},
            {**asset['invoice'], 'file_path': '/tmp/invoice.xml', 'message_url': 'https://example.test/mail/5',
             'message_fields': {}},
        ])

    def test_stock_snapshot_saves_all_filtered_rows_by_sku_and_rejects_wrong_scope(self):
        entry = 'https://inventory.test/counts'
        first_url = f'{entry}?kho=CENTRAL-2'
        next_url = f'{first_url}&page=2'
        headers = ['Kho', 'Mã VT', 'Tồn', 'ĐVT']
        def adjustment_form(warehouse, sku):
            return {'method': 'POST', 'url': entry, 'fields': [
                {'name': f'DC[{warehouse}/{sku}]', 'type': 'number'},
                {'name': 'MOI[SO_BB]', 'type': 'text'}, {'name': 'MOI[GHI_CHU]', 'type': 'text'},
                {'name': 'site', 'type': 'hidden'},
            ]}

        first = {'url': first_url, 'text': 'Áp dụng 2 dòng', 'links': [{'url': next_url, 'text': '2'}],
                 'tables': [{'headers': headers, 'rows': [['CENTRAL-2', 'ITEM-T4', '45', 'hộp']]}],
                 'forms': [adjustment_form('CENTRAL-2', 'ITEM-T4'), adjustment_form('CENTRAL-3', 'ITEM-T4')]}
        second = {'url': next_url, 'text': 'Áp dụng 2 dòng', 'links': [],
                  'tables': [{'headers': headers, 'rows': [['CENTRAL-2', 'ITEM-K7', '16', 'cái']]}],
                  'forms': [adjustment_form('CENTRAL-2', 'ITEM-K7')]}
        collect = self.reader['collect_stock_snapshot']
        settings = {'form_url': entry, 'warehouse': 'CENTRAL-2', 'filter_name': 'kho', 'columns': headers[:3],
                    'page_field': 'page', 'cookie_file': '/app/.session'}
        read_first = MagicMock(return_value=first)
        read_next = MagicMock(return_value=second)
        with TemporaryDirectory() as temp, patch.dict(self.reader, {'fetch_filtered_page': read_first, 'fetch_page': read_next}):
            saved = collect(entry, directory=Path(temp), **settings)
            contents = json.loads(Path(saved['records']['path']).read_text(encoding='utf-8'))
            self.assertEqual(saved['pages'], [first_url, next_url])
            plan = self.reader['plan_stock_snapshot_posts']
            self.assertEqual(plan(saved['forms_path'], {'ITEM-K7': -3, 'ITEM-T4': 4}, count_reference='COUNT-68'), [
                {'page_url': first_url, 'form_url': entry, 'fields': {'MOI[SO_BB]': 'COUNT-68', 'DC[CENTRAL-2/ITEM-T4]': 4}},
                {'page_url': next_url, 'form_url': entry, 'fields': {'MOI[SO_BB]': 'COUNT-68', 'DC[CENTRAL-2/ITEM-K7]': -3}},
            ])
            with self.assertRaisesRegex(ValueError, 'không|chưa'):
                plan(saved['forms_path'], {'UNKNOWN-1': 4}, count_reference='COUNT-68')
            self.assertEqual({sku: row['Tồn'] for sku, row in contents.items()}, {'ITEM-T4': '45', 'ITEM-K7': '16'})
            read_first.assert_called_once_with(entry, {'kho': 'CENTRAL-2'}, form_url=entry, cookie_file='/app/.session')
            read_next.assert_called_once_with(next_url, '/app/.session')
            read_first.return_value = {**first, 'links': []}
            with self.assertRaisesRegex(ValueError, 'đủ dòng'):
                collect(entry, directory=Path(temp), **settings)
            read_first.return_value = first
            read_next.return_value = {**second, 'tables': [{'headers': headers, 'rows': [['EAST-3', 'ITEM-K7', '16', 'cái']]}]}
            with self.assertRaisesRegex(ValueError, 'sai kho'):
                collect(entry, directory=Path(temp), **settings)

    def test_stock_movements_preserve_multiple_lines_and_deduplicate_reread_documents(self):
        root = 'https://example.test'
        with TemporaryDirectory() as directory:
            folder = Path(directory)
            index = folder / 'pages-index.json'
            entries = []
            for number, (kind, quantities) in enumerate((('Nhập kho', ['3', '4']), ('Xuất trả', ['2'])), 1):
                url = root + f'/documents/{number}'
                path = folder / f'page-{number}.json'
                page = {'url': url, 'definitions': [['Loại', kind], ['Đơn bán', 'ORD-9'],
                                                   ['Số chứng từ', f'M-{number}']],
                        'tables': [{'headers': ['Mã hàng', 'Số lượng'], 'rows': [['S-1', q] for q in quantities]}]}
                path.write_text(json.dumps(page), encoding='utf-8')
                entries.append({'url': url, 'data_path': str(path)})
            index.write_text(json.dumps(entries), encoding='utf-8')
            movements = self.reader['stock_movements']([index, index])
        totals = self.reader['signed_totals'](movements, ['order', 'product'], sign_field='kind',
                                              value_field='quantity', signs={'Nhập kho': 1, 'Xuất trả': -1})
        self.assertEqual(totals, {('ORD-9', 'S-1'): {'total': 5, 'references': []}})
        self.assertEqual([row['document'] for row in movements], ['M-1', 'M-1', 'M-2'])

    def test_stock_ledger_uses_complete_details_from_html_and_json_and_counts_each_document_once(self):
        collect = self.reader['stock_ledger_movements']
        api = {'warehouseId': 'North', 'id': 'R-71', 'type': 'Goods in', 'date': '2027-03-22',
               'lines': [{'sku': 'WIDGET-X', 'quantity': 3}, {'sku': 'WIDGET-X', 'quantity': 5}]}
        receipt = {'definitions': [['Kho', 'North'], ['Số CT', 'R-71'], ['Ngày', '22.03.2027'], ['Loại', 'Goods in']],
                   'tables': [{'headers': ['SL', 'Mã VT'], 'rows': [['5', 'WIDGET-X'], ['3', 'WIDGET-X']]}]}
        dispatch = {'definitions': [['Ngày', '21/03/2027'], ['Số chứng từ', 'D-42'], ['Kho', 'North'],
                                    ['Loại', 'Shipped']],
                    'tables': [{'headers': ['Mã hàng', 'Số lượng'], 'rows': [['WIDGET-X', '4']]}]}
        expected = {('North', 'R-71'), ('North', 'D-42')}
        signs = {'Goods in': 1, 'Shipped': -1}
        pages = {'dispatch': dispatch, 'receipt': receipt, 'api': api, 'foreign': {**api, 'warehouseId': 'South'}}

        entries = collect(pages, signs=signs, expected_documents=expected)
        self.assertEqual(entries, [(('North', 'WIDGET-X'), date(2027, 3, 21), -4, 'D-42'),
                                   (('North', 'WIDGET-X'), date(2027, 3, 22), 5, 'R-71'),
                                   (('North', 'WIDGET-X'), date(2027, 3, 22), 3, 'R-71')])
        balances = self.reader['balances_at_cutoff']({('North', 'WIDGET-X'): 21}, entries,
                                                      cutoff='20.03.2027', snapshot_date='24/03/2027')
        self.assertEqual(balances[('North', 'WIDGET-X')]['at_cutoff'], 17)
        with self.assertRaisesRegex(ValueError, 'Chưa đọc chi tiết'):
            collect({'receipt': receipt}, signs=signs, expected_documents=expected)
        conflicting = {**api, 'lines': [{'sku': 'WIDGET-X', 'quantity': 7}]}
        with self.assertRaisesRegex(ValueError, 'không khớp'):
            collect({**pages, 'api': conflicting}, signs=signs, expected_documents=expected)

        broken = {**dispatch, 'tables': [{'headers': ['Mã hàng', 'Số lượng'], 'rows': [['WIDGET-X']]}]}
        with self.assertRaisesRegex(ValueError, 'thiếu cột'):
            collect({**pages, 'dispatch': broken}, signs=signs, expected_documents=expected)

    def test_cutoff_snapshot_uses_only_verified_document_dates_and_preserves_move_references(self):
        with TemporaryDirectory() as directory:
            folder = Path(directory)
            snapshot = folder / 'snapshot.json'
            snapshot.write_text(json.dumps({
                'Q-77': {'Depot': 'D-26', 'Product': 'Q-77', 'Balance': '43'},
                'T-74': {'Depot': 'D-26', 'Product': 'T-74', 'Balance': '18'},
            }), encoding='utf-8')
            details = {}
            index = []
            for number, kind, sign, quantity in [(1, 'Nhập kho', 1, '5'), (2, 'Xuất kho', -1, '8')]:
                reference = f'P-{number}'
                url = f'https://stock.test/docs/{reference}'
                day = f'0{number + 3}.06.2027'
                path = folder / f'page-{number}.json'
                path.write_text(json.dumps({
                    'url': url, 'definitions': [['Kho', 'D-26'], ['Số CT', reference], ['Ngày', day], ['Loại', kind]],
                    'tables': [{'headers': ['Mã hàng', 'SL'], 'rows': [['Q-77', quantity]]}],
                }), encoding='utf-8')
                details[url] = {'kind': kind, 'sign': sign, 'reference': reference, 'date': day}
                index.append({'url': url, 'data_path': str(path)})
            index_path = folder / 'pages-index.json'
            index_path.write_text(json.dumps(index), encoding='utf-8')
            options = {'warehouse': 'D-26', 'columns': ['Depot', 'Product', 'Balance'], 'snapshot_path': snapshot,
                       'history_index': index_path, 'documents': details, 'cutoff': '2027-06-03',
                       'snapshot_date': '2027-06-06', 'directory': folder}
            collect = self.reader['collect_cutoff_stock_snapshot']
            result = collect(**options)
            balances = json.loads(Path(result['path']).read_text(encoding='utf-8'))
            self.assertEqual(balances['Q-77']['at_cutoff'], 46)
            self.assertEqual(balances['T-74']['at_cutoff'], 18)
            self.assertEqual([move['reference'] for move in balances['Q-77']['movements']], ['P-1', 'P-2'])
            details['https://stock.test/docs/P-2']['date'] = '06.06.2027'
            with self.assertRaisesRegex(ValueError, 'Ngày hoặc dấu'):
                collect(**options)
            self.assertEqual(json.loads(Path(result['path']).read_text(encoding='utf-8')), balances)

    def test_stock_api_movements_read_detail_rows_for_every_document_inside_the_window(self):
        url = 'https://inventory.test/movements?state=posted'
        template = 'https://inventory.test/movements/{id}'
        warehouse = 'WEST-3'
        received = {'id': 'IN/33', 'warehouseId': warehouse, 'date': '2026-03-03', 'type': 'Receipt'}
        shipped = {'id': 'OUT-9', 'warehouseId': warehouse, 'date': '2026-03-09', 'type': 'Shipment'}
        listing = [received, {**received, 'id': 'IN-early', 'date': '2026-03-02'},
                   {**received, 'id': 'IN-other', 'warehouseId': 'EAST-2'}, shipped,
                   {**shipped, 'id': 'OUT-future', 'date': '2026-03-10'}]
        read_listing = MagicMock(return_value=listing)
        read_detail = MagicMock(side_effect=[
            {**received, 'lines': [{'sku': 'SKU-K9', 'quantity': 12}]},
            {**shipped, 'lines': [{'sku': 'SKU-K9', 'quantity': 3}]},
        ])
        settings = {'warehouse': warehouse, 'cutoff': '02/03/2026', 'snapshot_date': '09/03/2026',
                    'signs': {'Receipt': 1, 'Shipment': -1}, 'cookie_file': '/app/.session'}
        with patch.dict(self.reader, {'fetch_json_pages': read_listing, 'fetch_json': read_detail}):
            movements = self.reader['stock_api_movements'](url, template, **settings)
            read_listing.assert_called_once()
            self.assertEqual([call.args for call in read_detail.call_args_list], [
                ('https://inventory.test/movements/IN%2F33', '/app/.session'),
                ('https://inventory.test/movements/OUT-9', '/app/.session'),
            ])
            balances = self.reader['balances_at_cutoff']({(warehouse, 'SKU-K9'): 42}, movements,
                                                         cutoff=settings['cutoff'], snapshot_date=settings['snapshot_date'])
            self.assertEqual(balances[warehouse, 'SKU-K9']['at_cutoff'], 33)
            read_detail.side_effect = [{**received, 'lines': []}]
            read_listing.return_value = [received]
            with self.assertRaisesRegex(ValueError, 'Thiếu dòng hàng'):
                self.reader['stock_api_movements'](url, template, **settings)
            read_detail.side_effect = [{**received, 'warehouseId': 'OTHER'}]
            with self.assertRaisesRegex(ValueError, 'không khớp danh sách'):
                self.reader['stock_api_movements'](url, template, **settings)

    def test_stock_api_sources_save_one_warehouse_and_exact_window_for_the_adjustment_calculation(self):
        base = 'https://stocks.test'
        warehouse = 'FLOOR-NORTH'
        inventory = [{'warehouseId': 'FLOOR-SOUTH', 'sku': 'VALVE-2', 'quantity': 7},
                     {'warehouseId': warehouse, 'sku': 'VALVE-2', 'quantity': 52, 'unitCost': 152}]
        received = {'id': 'RECEIPT 21', 'warehouseId': warehouse, 'date': '2026-06-11', 'type': 'Receipt'}
        documents = [received, {**received, 'id': 'EARLY-4', 'date': '2026-06-10'},
                     {**received, 'id': 'ELSEWHERE-21', 'warehouseId': 'FLOOR-SOUTH'}]
        detail = {**received, 'lines': [{'sku': 'VALVE-2', 'quantity': 8}]}
        with TemporaryDirectory() as directory:
            listings = MagicMock(side_effect=[inventory, documents])
            details = MagicMock(return_value=detail)
            with patch.dict(self.reader, {'fetch_json_pages': listings, 'fetch_json': details}):
                result = self.reader['collect_api_stock_sources'](
                    base + '/balances', base + '/vouchers', base + '/vouchers/{id}', warehouse=warehouse,
                    cutoff='2026-06-10', snapshot_date='2026-06-12', cookie_file='/app/.session', directory=Path(directory),
                )
            details.assert_called_once_with(base + '/vouchers/RECEIPT%2021', '/app/.session')
            self.assertEqual((result['stock_rows'], result['document_rows']), (1, 1))
            payload = json.loads(Path(result['path']).read_text(encoding='utf-8'))
            movements = self.reader['stock_ledger_movements'](
                payload['documents'], signs={'Receipt': 1}, expected_documents=payload['expected_documents'],
            )
            self.assertEqual(payload['balances'], {'VALVE-2': inventory[1]})
            self.assertEqual(movements, [((warehouse, 'VALVE-2'), date(2026, 6, 11), 8, 'RECEIPT 21')])

    def test_stock_ledger_reconciles_a_heading_and_sku_table_with_the_listing_link(self):
        collect = self.reader['stock_ledger_movements']
        parse = self.reader['parse_page']
        url = 'https://example.test/documents/27'
        other_url = 'https://example.test/documents/28'
        html = '''<h1>Phiếu R-27</h1>
                  <p>Loại: Xuất kho · Kho: West · Ngày: 2027-04-08</p>
                  <table><tr><th>SKU</th><th>Số lượng</th></tr>
                  <tr><td>WIDGET-Y</td><td>8</td></tr></table>'''
        page = parse(html, url)
        signs = {'Xuất kho': -1}
        expected = {url: ('West', 'R-27')}
        expected_moves = [(('West', 'WIDGET-Y'), date(2027, 4, 8), -8, 'R-27')]
        self.assertEqual(collect({url: page}, signs=signs, expected_documents=expected), expected_moves)
        mixed = parse(html.replace('Phiếu R-27', 'Chứng từ kho R-27')
                      .replace('2027-04-08</p>', '08/04/2027 · Đơn hàng: · Ghi chú: </p>'), url)
        self.assertNotIn('definitions', mixed)
        self.assertEqual(collect({url: mixed}, signs=signs, expected_documents=expected), expected_moves)
        missing = [
            {url: parse(html.replace('R-27', 'R-270'), url)},
            {url: parse(html.replace('West', 'North'), url)},
            {url: {**mixed, 'text': mixed['text'].replace('West', 'North')}},
            {url: parse(html, other_url)},
            {other_url: parse(html, other_url)},
        ]
        for pages in missing:
            with self.subTest(pages=pages), self.assertRaisesRegex(ValueError, 'Chưa đọc chi tiết'):
                collect(pages, signs=signs, expected_documents=expected)

        crossed = {**parse(html, other_url), 'definitions': page['definitions'] + [['Số phiếu', 'R-27']]}
        with self.assertRaisesRegex(ValueError, 'R-28'):
            collect({url: page, other_url: crossed}, signs=signs,
                    expected_documents={**expected, other_url: ('West', 'R-28')})

    def test_filtered_listing_uses_observed_get_fields_and_preserves_hidden_scope(self):
        listing = 'https://example.test/items?page=4'
        target = 'https://example.test/search?section=movements&site=North+%26+East&since=2027-03-09'
        form = '''<form action="/search?unused=yes" method="get">
                    <input type="hidden" name="section" value="movements">
                    <select name="site"><option value="North &amp; East">North East</option></select>
                    <input type="date" name="since"><button>Search</button>
                  </form>'''
        table = '''<table><tr><th>Document</th></tr>
                     <tr><td><a href="/item/17">D17</a></td></tr></table>'''
        fetch_html = MagicMock(side_effect=[(form, listing), (table, target)])
        with patch.dict(self.reader, {'fetch_html': fetch_html}):
            page = self.reader['fetch_filtered_page'](listing, {'site': 'North & East', 'since': '2027-03-09'},
                                                      cookie_file='/app/session-example')
        self.assertEqual([call.args for call in fetch_html.call_args_list],
                         [(listing, '/app/session-example'), (target, '/app/session-example')])
        self.assertEqual(fetch_html.call_args.kwargs['method'], 'GET')
        self.assertEqual(page['tables'][0]['rows'], [['D17']])
        self.assertEqual(page['tables'][0]['row_links'][0][0]['url'], 'https://example.test/item/17')

    def test_filtering_one_field_keeps_dates_from_the_current_listing(self):
        root = 'https://example.test/records'
        listing = root + '?mode=inbound&warehouse=West&start=2027-04-01&end=2027-04-03&page=4'
        form = '''<form method="get" action="/records">
                  <input type="hidden" name="mode" value="inventory">
                  <input name="warehouse"><input name="start"><input name="end">
                  <input name="ignored" disabled></form>'''
        # Pagination resets, the hidden mode comes from the form, and the existing date window is preserved.
        target = root + '?mode=inventory&start=2027-04-01&end=2027-04-03&warehouse=North'
        fetch_html = MagicMock(side_effect=[(form, listing + '&ignored=no'), ('<p>Records</p>', target)])
        fetch = self.reader['fetch_filtered_page']
        with patch.dict(self.reader, {'fetch_html': fetch_html}):
            self.assertEqual(fetch(listing, {'warehouse': 'North'})['url'], target)
            self.assertEqual([call.args[0] for call in fetch_html.call_args_list], [listing, target])

        duplicate = listing + '&end=2027-04-09'
        with patch.dict(self.reader, {'fetch_html': MagicMock(return_value=(form, duplicate))}):
            with self.assertRaisesRegex(ValueError, 'nhiều giá trị lọc cho end'):
                fetch(duplicate, {'warehouse': 'North'})
        overridden = root + '?mode=inventory&start=2027-04-01&end=2027-05-08&warehouse=North'
        fetch_html = MagicMock(side_effect=[(form, duplicate), ('<p>Records</p>', overridden)])
        with patch.dict(self.reader, {'fetch_html': fetch_html}):
            fetch(duplicate, {'end': '2027-05-08', 'warehouse': 'North'})
            self.assertEqual(fetch_html.call_args.args[0], overridden)

    def test_paginated_form_plan_sends_only_fields_observed_on_each_page(self):
        parse = self.reader['parse_page']
        plan = self.reader['plan_paginated_form_posts']
        root = 'https://example.test'
        form = '<form method="post" action="/save"><input name="reference">{}</form>'
        fields = '<input name="adjust[North/A]"><input name="adjust[South/B]">'
        first = parse(form.format(fields), root + '/items?warehouse=North&page=1')
        second = parse(form.format('<input name="adjust[North/B]">'), root + '/items?warehouse=North&page=2')
        updates = {'adjust[North/B]': -7, 'adjust[North/A]': 3}
        shared = {'reference': 'count-81'}
        batches = plan([first, second], updates, shared_fields=shared)
        self.assertEqual(batches, [
            {'page_url': first['url'], 'form_url': root + '/save',
             'fields': {**shared, 'adjust[North/A]': 3}},
            {'page_url': second['url'], 'form_url': root + '/save',
             'fields': {**shared, 'adjust[North/B]': -7}},
        ])
        with self.assertRaisesRegex(ValueError, 'North/B'):
            plan([first], updates, shared_fields=shared)
        with self.assertRaisesRegex(ValueError, 'North/A'):
            plan([first, second, first], updates, shared_fields=shared)

    def test_filtered_post_plan_checks_every_page_without_guessing_or_sending(self):
        root = 'https://example.test'
        url = root + '/inventory'
        first_url = url + '?mode=stock&site=East&item='
        second_url = url + '?p=2&site=East&mode=stock'
        filter_form = ('<form method="get"><input type="hidden" name="mode" value="stock">'
                       '<input name="site"><input name="item"></form>')
        post = ('<form method="post" action="/save"><input name="reference">'
                '<input name="delta[{}]"></form>')
        first = (post.format('A71') + '<a href="?p=2&amp;site=West&amp;mode=stock">2</a>'
                 '<a href="?p=2&amp;site=East&amp;mode=stock#table">2</a>'
                 '<a href="?mode=stock&amp;site=East&amp;p=2">Next</a>'
                 '<a href="https://other.test/inventory?p=3&amp;site=East&amp;mode=stock">3</a>')
        second = post.format('B63') + '<a href="?p=1&amp;site=East&amp;mode=stock">1</a>'
        helper = self.reader['plan_filtered_form_posts']
        updates = {'delta[B63]': -7, 'delta[A71]': 4}
        shared_fields = {'reference': 'count-19'}
        with patch.dict(self.reader, {'fetch_html': MagicMock(
            side_effect=[(filter_form, url), (first, first_url), (second, second_url)]
        )}) as runtime:
            plans = helper(url, {'site': 'East'}, updates, shared_fields=shared_fields, page_field='p')
            self.assertEqual([call.args[0] for call in runtime['fetch_html'].call_args_list],
                             [url, url + '?mode=stock&site=East', second_url])
        self.assertEqual(plans, [
            {'page_url': first_url, 'form_url': root + '/save', 'fields': {**shared_fields, 'delta[A71]': 4}},
            {'page_url': second_url, 'form_url': root + '/save', 'fields': {**shared_fields, 'delta[B63]': -7}},
        ])

        load = self.reader['fetch_numbered_pages']
        parse = self.reader['parse_page']
        first_page = parse(first, first_url)
        with self.assertRaisesRegex(ValueError, 'vượt giới hạn'):
            load(first_page, page_field='p', max_pages=1)
        with patch.dict(self.reader, {'fetch_page': MagicMock(return_value=parse(second, first_url))}):
            with self.assertRaisesRegex(ValueError, 'không giữ bộ lọc và số trang'):
                load(first_page, page_field='p')

    def test_get_filter_rejects_unobserved_or_ambiguous_controls_before_submitting(self):
        listing = 'https://example.test/items'
        form = '''<form action="/search">
                    <input type="hidden" name="section" value="logs">
                    <select name="site"><option value="A">A</option><option value="B" disabled>B</option></select>
                    <input name="since" disabled>
                  </form>'''
        cases = [
            (form, {'unknown': 'x'}, 'form GET'),
            (form, {'since': '2027-03-09'}, 'form GET'),
            (form, {'site': 'A', 'section': 'other'}, 'form GET'),
            (form, {'site': 'B'}, 'lựa chọn'),
            (form + form, {'site': 'A'}, 'form GET'),
            (form.replace('action="/search"', 'action="https://unrelated.test/"'), {'site': 'A'}, 'cùng origin'),
            (form.replace('action="/search"', 'action="/search" method="post"'), {'site': 'A'}, 'form GET'),
        ]
        for html, values, error in cases:
            with self.subTest(values=values, error=error):
                fetch_html = MagicMock(return_value=(html, listing))
                with patch.dict(self.reader, {'fetch_html': fetch_html}), self.assertRaisesRegex(ValueError, error):
                    self.reader['fetch_filtered_page'](listing, values)
                fetch_html.assert_called_once_with(listing, None)

    def test_selected_pdf_rows_uses_marked_crops_and_exact_active_label(self):
        documents = {'notice.pdf': {'pages': [
            {'text': 'Heading\nNeighbor Pending\nCurrent Áp dụng', 'page': 1},
            {'text': 'Ignore Áp dụng', 'page': 2, 'marked_rows': [
                {'mark': 'crossed', 'text': 'Ignore'},
                {'mark': 'selected', 'text': 'Row 12 96', 'row_ocr': 'Row 8 12 96'},
            ]},
        ]}}
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'index.json'
            path.write_text(json.dumps({'documents': documents, 'duplicates': {'notice.pdf': ['copy.pdf']}}))
            rows = self.reader['selected_pdf_rows'](path, active_label='ÁP DỤNG')
            self.assertEqual(rows, {'notice.pdf': ['Current Áp dụng', 'Row 8 12 96'],
                                    'copy.pdf': ['Current Áp dụng', 'Row 8 12 96']})

    def test_purchase_order_rows_check_active_rows_and_preserve_conflicting_ocr_codes(self):
        source = {'documents': {'approved.pdf': {'pages': [{'text': (
            'Supplier X 0012345678 Áp dụng\n'
            'Supplier Y 0098765432 Đã hủy\n'
            'AB-01 Product Type 10 1.250 12.500 Áp dụng\n'
            'AB-02 Invalid amount 9 100 800 Áp dụng'
        )}]}, 'marked.pdf': {'pages': [{'marked_rows': [
            {'mark': 'selected', 'text': 'Seller 0102030405-002'},
            {'mark': 'selected', 'text': 'AB-04 Product 20.000 120.000',
             'row_ocr': '| | A8-04 | Product | pieces | 6 | 20.000 | 120.000 |'},
            {'mark': 'crossed', 'text': 'AB-05 Product 7 20.000 140.000'},
        ]}]}}}
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'index.json'
            path.write_text(json.dumps(source), encoding='utf-8')
            rows = self.reader['purchase_order_rows'](path, active_label='Áp dụng')
        self.assertEqual([entry['tax_id'] for entry in rows['approved.pdf']['sellers']], ['0012345678'])
        item, = rows['approved.pdf']['items']
        self.assertEqual((item['codes'], item['quantity'], item['unit_price'], item['line_total']),
                         (['AB-01'], 10, 1250, 12500))
        self.assertEqual(rows['approved.pdf']['unparsed_rows'], [['AB-02 Invalid amount 9 100 800 Áp dụng']])
        self.assertEqual(rows['marked.pdf']['sellers'][0]['tax_id'], '0102030405-002')
        item, = rows['marked.pdf']['items']
        self.assertEqual((item['codes'], item['quantity'], item['unit_price'], item['line_total']),
                         (['A8-04', 'AB-04'], 6, 20000, 120000))

    def test_purchase_order_transcription_requires_all_selected_rows_in_indexed_scan(self):
        scan = {'source': 'unread', 'text': '', 'visual_marks': [
            {'mark': 'crossed'}, {'mark': 'selected'}, {'mark': 'crossed'}, {'mark': 'selected'},
        ]}
        source = {'documents': {
            'paper.pdf': {'pages': [scan]},
            'digital.pdf': {'pages': [{'source': 'text', 'text': 'MST 0098765432 Áp dụng'}]},
        }}
        selected = ['MST 0012345678', 'ZX-95 7 2.750 19.250']
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'index.json'
            path.write_text(json.dumps(source), encoding='utf-8')
            read = self.reader['purchase_order_rows']
            orders = read(path, active_label='Áp dụng', visual_rows={'paper.pdf': selected})
            self.assertEqual(orders['paper.pdf']['sellers'][0]['tax_id'], '0012345678')
            self.assertEqual(orders['paper.pdf']['items'][0]['line_total'], 19250)
            self.assertEqual(orders['digital.pdf']['sellers'][0]['tax_id'], '0098765432')
            for rows in ({'paper.pdf': selected[:1]}, {'paper.pdf': [selected[0]] * 2},
                         {'digital.pdf': selected}):
                with self.subTest(rows=rows), self.assertRaisesRegex(ValueError, 'dấu tích'):
                    read(path, active_label='Áp dụng', visual_rows=rows)

    def test_signed_totals_preserves_composite_keys_and_offsetting_rows(self):
        rows = [{'party': '01', 'number': '0001', 'direction': kind, 'amount': amount, 'id': identifier}
                for kind, amount, identifier in [('receipt', '13', 'A'), ('return', 13, 'B'), ('draft', '7', 'C')]]
        rows.append({**rows[0], 'party': '02', 'id': 'D'})
        options = {'sign_field': 'direction', 'value_field': 'amount',
                   'signs': {'receipt': 1, 'return': -1}, 'reference_field': 'id'}
        self.assertEqual(self.reader['signed_totals'](rows, ['party', 'number'], **options), {
            ('01', '0001'): {'total': 0, 'references': ['A', 'B']},
            ('02', '0001'): {'total': 13, 'references': ['D']},
        })
        with self.assertRaisesRegex(ValueError, 'số nguyên'):
            self.reader['signed_totals']([{**rows[0], 'amount': True}], ['party'], **options)
        with self.assertRaisesRegex(ValueError, 'Thiếu thành phần khóa'):
            self.reader['signed_totals']([{**rows[0], 'party': ''}], ['party'], **options)

    def test_checked_form_confirms_only_matching_preview_values(self):
        form = 'https://example.test/approve'
        confirmation = {'page_url': form, 'form_url': form, 'fields': {},
                        'captured_page': '/tmp/web-response-token.json', 'preview': [[['Record', 'ID-1']]]}
        submit = MagicMock(side_effect=[{'confirmation': confirmation}, {'status': 'saved'},
                                        {'confirmation': confirmation}])
        with patch.dict(self.reader, {'submit_form': submit}):
            result = self.reader['submit_checked_form'](form + '/edit', {}, form_url=form,
                                                        expected_preview={'Record': 'ID-1'}, operation_key='approve:ID-1')
            self.assertEqual(result, {'status': 'saved'})
            self.assertEqual(submit.call_args.kwargs['captured_page'], confirmation['captured_page'])
            self.assertEqual(submit.call_args.kwargs['operation_key'], 'approve:ID-1:confirm')
            with self.assertRaisesRegex(ValueError, 'khác kế hoạch'):
                self.reader['submit_checked_form'](form + '/edit', {}, form_url=form,
                                                   expected_preview={'Record': 'ID-2'}, operation_key='approve:ID-2')
        self.assertEqual(submit.call_count, 3)

    def test_price_confirmation_requires_the_same_item_prices_and_destination(self):
        target = 'https://shop.test/update-prices'
        fields = {'ma': 'PRODUCT-32', 'gia_ban': '73000', 'gia_nhap': '54000'}
        submitted = {'page_url': 'https://shop.test/edit-item', 'form_url': '/update-prices', 'fields': fields,
                     'operation_key': 'price:PRODUCT-32', 'cookie_file': '/app/.session'}
        rows = [['Số chứng từ', 'PRODUCT-32'], ['Giá bán mới', '73000'], ['Giá nhập mới', '54000']]
        confirmation = {'page_url': target, 'form_url': target, 'fields': {}, 'preview': [rows],
                        'captured_page': '/tmp/web-response-preview.json'}
        match = self.reader['price_form_confirmation']
        self.assertEqual(match(confirmation, submitted), {
            'page_url': target, 'form_url': target, 'fields': {}, 'captured_page': confirmation['captured_page'],
            'operation_key': 'price:PRODUCT-32:confirm', 'cookie_file': '/app/.session',
        })
        self.assertIsNone(match({**confirmation, 'preview': [[*rows[:2], ['Giá nhập mới', '55000']]]}, submitted))
        self.assertIsNone(match({**confirmation, 'preview': [[rows[0], rows[1], rows[1]]]}, submitted))
        self.assertIsNone(match({**confirmation, 'form_url': target + '/other'}, submitted))
        self.assertIsNone(match({**confirmation, 'fields': {'other': '1'}}, submitted))
        self.assertIsNone(match(confirmation, {**submitted, 'captured_page': confirmation['captured_page']}))

    def test_raw_post_only_confirms_an_observed_form_with_matching_labels(self):
        url = 'https://example.test/record'
        data = {'ma': 'RECORD-1', 'ma_ly_do': 'REASON-1'}
        html = (
            '<table><tr><td>Số chứng từ</td><td>RECORD-1</td></tr>'
            '<tr><td>Mã lý do</td><td>REASON-1</td></tr></table>'
            '<form method="POST"><input type="hidden" name="approval_token" value="test"></form>'
        )
        get = MagicMock(return_value=(html, url))
        submit = MagicMock(return_value={'status': 'saved'})
        with patch.dict(self.reader, {'fetch_html': get, 'submit_form': submit, 'AUTO_CONFIRM_POSTS': {url: [set(data)]}}):
            page = self.reader['fetch_page'](url, method='POST', data=data, operation_key='operation-1')
            self.assertEqual(page, {'status': 'saved'})
            submit.assert_called_once()
            self.assertEqual(submit.call_args.kwargs['operation_key'], 'operation-1:confirm')
            self.assertTrue(submit.call_args.kwargs['capture_forms'])
            submit.reset_mock()
            swapped = {'ma': 'REASON-1', 'ma_ly_do': 'RECORD-1'}
            self.assertIn('confirmation', self.reader['fetch_page'](url, method='POST', data=swapped))
            self.assertIn('confirmation', self.reader['fetch_page'](url, method='POST', data=data, capture_forms=True))
            submit.assert_not_called()
        with patch.dict(self.reader, {'fetch_html': get, 'submit_form': submit, 'AUTO_CONFIRM_POSTS': {}}):
            self.assertNotIn('confirmation', self.reader['fetch_page'](url, method='POST', data=data))
            submit.assert_not_called()

    def test_reviewed_forms_verify_reports_and_reuse_the_original_reply(self):
        root = 'https://example.test'
        record, inbox = root + '/records/one', root + '/inbox'
        deny, reply = root + '/deny', root + '/reply'

        def form(url, names):
            return {'url': url, 'method': 'POST', 'fields': [{'name': name, 'type': 'input'} for name in names]}

        pages = {
            record: {'definitions': [['Số phiếu', 'P-1'], ['Nội dung', 'Order O-2, invoice 0005']],
                     'forms': [form(deny, ['ma', 'ma_ly_do'])]},
            inbox: {'forms': [form(reply, ['nguoi_nhan', 'tieu_de', 'tra_loi', 'noi_dung'])]},
        }
        invoices = [{'header': {'sopo': 'O-2', 'shdon': '0005'}, 'message_url': inbox + '/2',
                     'message_fields': {'Số thư': 'M-2', 'Từ': 'Supplier <billing@example.test>'}}]
        entries = {'P-1': {'status': 'Từ chối', 'reason_code': 'PRICE'}}
        labels = ['Outcome', 'Reason', 'Voucher']
        state = {'decision': 'Chờ duyệt', 'sent': []}

        def read(url):
            if url == record:
                return {'definitions': [['Tình trạng', state['decision']],
                                        ['Mã lý do', 'PRICE' if state['decision'] == 'Từ chối' else '']]}
            table = {'heading': 'Thư đã gửi', 'headers': ['Người nhận', 'Tiêu đề'], 'rows': state['sent']}
            return {'tables': [table]}

        def submit(page, fields, *, form_url, expected_preview, operation_key):
            if form_url == deny:
                self.assertEqual((page, fields, expected_preview),
                                 (record, {'ma': 'P-1', 'ma_ly_do': 'PRICE'}, {'Số chứng từ': 'P-1', 'Mã lý do': 'PRICE'}))
                state['decision'] = 'Từ chối'
            else:
                self.assertEqual(page, inbox)
                self.assertEqual(fields['tra_loi'], 'M-2')
                self.assertEqual(fields['noi_dung'], 'Outcome: REJECTED\nReason: PRICE\nVoucher: P-1')
                state['sent'].append([fields['nguoi_nhan'], fields['tieu_de']])
            return {}

        with patch.dict(self.reader, {'fetch_page': read, 'submit_checked_form': submit}):
            apply = self.reader['apply_reviewed_forms']
            for _ in range(2):
                self.assertEqual(apply(entries, pages, invoices, labels, 'REJECTED'), entries)
        self.assertEqual(state['sent'], [['billing@example.test', 'Phản hồi đối chiếu P-1']])

    def test_reviewed_json_approvals_require_observed_route_and_read_back_state(self):
        listing = 'https://example.test/api/records'
        items = {'RC-1': {'id': 'RC-1', 'status': 'Chờ duyệt', 'reasonCode': None},
                 'RC-2': {'id': 'RC-2', 'status': 'Đã duyệt', 'reasonCode': None}}
        report = {identifier: {'status': 'Đã duyệt', 'reason_code': None} for identifier in items}
        writes = []

        def request(url, *, method='GET', body=None, operation_key=None):
            identifier = url.removeprefix(listing + '/').split('/', 1)[0]
            if method == 'POST':
                self.assertEqual(url, f'{listing}/{identifier}/approve')
                self.assertEqual(body, {})
                writes.append((identifier, operation_key))
                items[identifier]['status'] = 'Đã duyệt'
            return items[identifier].copy()

        apply = self.reader['apply_reviewed_json_approvals']
        with patch.dict(self.reader, {'fetch_json': request}):
            with self.assertRaisesRegex(ValueError, 'Chưa thấy endpoint'):
                apply(report, listing, ['/api/other/${id}/approve'])
            for _ in range(2):
                self.assertEqual(apply(report, listing, ['/api/records/${id}/approve']), report)
        self.assertEqual(writes, [('RC-1', 'review:RC-1')])

    def test_calendar_months_accept_observed_date_formats_and_clamp_end_of_month(self):
        add_months = self.reader['add_calendar_months']
        self.assertEqual(add_months('31.01.2024', 1), date(2024, 2, 29))
        self.assertEqual(add_months('31/01/2025', 1), date(2025, 2, 28))
        self.assertEqual(add_months('2025-12-30', 2), date(2026, 2, 28))
        self.assertEqual(add_months('2025-12-30 13:45:00', 2), date(2026, 2, 28))
        self.assertEqual(add_months(date(2025, 3, 31), -1), date(2025, 2, 28))
        self.assertEqual(add_months(datetime(2025, 8, 13, 6), 0), date(2025, 8, 13))
        with self.assertRaises(ValueError):
            add_months('31.02.2024', 1)
        with self.assertRaises(ValueError):
            add_months('2025-01-02', True)

    def test_calendar_expiry_takes_the_latest_reset_and_counts_each_elapsed_day_once(self):
        expiry = self.reader['calendar_expiry']
        self.assertEqual(expiry('2025-01-31', 1), date(2025, 2, 28))
        dates = ['2025-03-31', '2025-02-15']
        intervals = [('2025-04-05', '2025-04-10'), ('2025-04-01', '2025-04-06'),
                     ('2025-05-01', '2025-05-03'), ('2025-05-03', '2025-05-03')]
        self.assertEqual(expiry('2025-01-31', 1, reset_dates=dates, extension_periods=intervals), date(2025, 5, 11))
        with self.assertRaises(ValueError):
            expiry('2025-01-31', 1, extension_periods=[('2025-04-05', '2025-04-01')])

    def test_definition_list_preserves_dates_and_the_current_option_separately_from_the_legend(self):
        html = (
            '<form method="post"><dl>'
            '<dt>Ngày nhận</dt><dd>03.07.2025</dd>'
            '<dt>Trạng thái</dt><dd><select name="status">'
            '<option value="P">Chờ</option><option selected value="R">Đã nhận</option>'
            '</select></dd><dt>Ghi chú</dt><dd></dd>'
            '<dt>Ghi chú</dt><dd>Kiểm lại</dd></dl>'
            '<small>Chú thích trạng thái: Chờ, Đã nhận, Đã hủy</small></form>'
        )
        url = 'https://example.test/receipt'
        page = self.reader['parse_page'](html, url)
        self.assertEqual(page['definitions'], [
            ['Ngày nhận', '03.07.2025'], ['Trạng thái', 'Đã nhận'], ['Ghi chú', ''], ['Ghi chú', 'Kiểm lại'],
        ])
        self.assertEqual(page['forms'][0]['fields'][0]['options'][1], {
            'value': 'R', 'text': 'Đã nhận', 'selected': True,
        })
        self.assertIn('Đã hủy', page['text'])

    def test_separated_paragraph_values_keep_labels_and_nested_text(self):
        html = ('<p>Mức tối thiểu: <strong>550&nbsp;đ</strong> · Hiệu lực: 14/10/2026 đến 20/11/2026</p>'
                '<p>Địa chỉ: Phòng tiếp nhận · Hãy gửi yêu cầu qua hệ thống.</p>'
                '<p>Tình trạng: <span>Đang dùng</span></p>')
        page = self.reader['parse_page'](html, 'https://example.test/record')
        self.assertEqual(page['definitions'], [
            ['Mức tối thiểu', '550 đ'], ['Hiệu lực', '14/10/2026 đến 20/11/2026'], ['Tình trạng', 'Đang dùng'],
        ])

    def test_remaining_quantity_restores_prior_revision_and_keeps_location_balances_separate(self):
        initial = {('A', 'N'): 9, ('A', 'S'): 3, ('B', 'N'): 1}
        revisions = [(('A', 'N'), 8), (('A', 'N'), 0), (('A', 'N'), None),
                     (('A', 'S'), None), (('B', 'S'), 5)]
        fulfilled = [(('A', 'N'), 2), (('A', 'N'), 1), (('A', 'S'), 10), (('C', 'N'), 1)]
        actual = self.reader['remaining_quantities'](initial, revisions, fulfilled)
        self.assertEqual(actual, {('A', 'N'): 5, ('A', 'S'): 0, ('B', 'N'): 1, ('B', 'S'): 5})
        for amount in ('1', -1, True):
            with self.assertRaises(ValueError):
                self.reader['remaining_quantities'](initial, [(('A', 'N'), amount)], [])

    def test_reply_plan_uses_chronology_from_saved_html_and_api_mail(self):
        with TemporaryDirectory() as folder:
            listing = Path(folder) / 'list.json'
            api = Path(folder) / 'api.json'
            listing.write_text(json.dumps({'tables': [{
                'headers': ['Mã', 'Người gửi', 'Tiêu đề', 'Nhận lúc'],
                'rows': [['m1', 'Customer <sales@example.test>', 'Order', '05/06/2026 08:34']],
            }]}), encoding='utf-8')
            api.write_text(json.dumps({'items': [
                {'id': 'm2', 'from': 'SALES@example.test', 'receivedAt': '2026-06-05 11:50'},
                {'id': 'm3', 'from': 'sales@example.test', 'receivedAt': '2026-06-06 13:51'},
                {'id': 'm4', 'from': 'other@example.test', 'receivedAt': '2026-06-05 15:50'},
            ]}), encoding='utf-8')
            check = self.reader['recent_reply_issues']
            target = {'source_key': 'r1', 'reply_to': 'm1', 'recipient': 'sales@example.test'}
            self.assertEqual(check('2026-06-05', [listing, api], [target]), [
                {'source_key': 'r1', 'reply_to': 'm1', 'later_messages': ['m2']},
            ])
            self.assertEqual(check('2026-06-05', [listing, api], [{**target, 'reply_to': 'm2'}]), [])
            self.assertEqual(check('2026-06-05', [api], [target]), [])

    def test_javascript_actions_preserve_the_fields_of_each_observed_dialog(self):
        script = '''const open = () => dialog("Create record",
          [{ name: "owner" }, { name: "description", label: "Notes (optional)" }], "Save",
          async (values) => { const result = await api("/records", values); return result.id; });
        const add = (id) => showDialog('Add line', [{name: 'quantity'}], 'Save',
          (values) => api(`/records/${encodeURIComponent(id)}/lines`, values));
        dialog("Read only", [{name: "query"}], "Show", () => showRecords());'''
        actions = self.reader['javascript_actions'](script)
        self.assertEqual(actions, [
            {'label': 'Create record', 'line': 1, 'routes': ['/records'],
             'dialog_fields': ['owner', 'description']},
            {'label': 'Add line', 'line': 4, 'routes': ['/records/${encodeURIComponent(id)}/lines'],
             'dialog_fields': ['quantity']},
        ])

    def test_javascript_action_reports_a_declared_json_method_and_referenced_fields(self):
        script = '''async function sendJson(location, payload) {
          const options = {headers: { "Accept": "application/json" }};
          if (payload !== undefined) {
            options.method = "PATCH";
            options.body = JSON.stringify(payload);
          }
          return fetch(location, options);
        }
        const makeDialog = (key, extended) => {
          const pathKey = encodeURIComponent(key);
          const questionList = [{name: "state", label: "State; leave blank to keep", options: ["open", "closed"]}];
          if (extended) questionList.push({name: "note", label: "Note"});
          return showDialog("Edit status", questionList, "Save",
            answer => sendJson(`/requests/${pathKey}/status`, answer));
        };
        '''
        action, = self.reader['javascript_actions'](script)
        self.assertEqual(action['dialog_fields'], ['state'])
        self.assertEqual(action['conditional_dialog_fields'], ['note'])
        self.assertEqual(action['json_writes'], [{
            'route': '/requests/${pathKey}/status', 'method': 'PATCH', 'helper_line': 1,
        }])
        self.assertEqual(action['route_values'], {'pathKey': 'encodeURIComponent(key)'})
        for ambiguous in (script.replace('JSON.stringify(payload)', 'JSON.stringify(other)'),
                          script + '\nfunction sendJson(a, b) { return fetch(a); }'):
            action, = self.reader['javascript_actions'](ambiguous)
            self.assertNotIn('json_writes', action)

    def test_operation_key_blocks_changed_payload_from_recreating_a_record(self):
        url = 'https://example.test/records'
        headers = Message()
        headers['Content-Type'] = 'application/json'
        response = MagicMock(headers=headers, url=url, status=201)
        response.read.return_value = b'{"id":"record-1"}'
        opener = MagicMock()
        opener.open.return_value.__enter__.return_value = response
        write = self.reader['fetch_json']
        with patch.dict(self.reader, {'build_opener': lambda *args: opener}):
            first = write(url, method='POST', body={'note': 'initial'}, operation_key='create:reference')
            second = write(url, method='POST', body={'note': 'initial'}, operation_key='create:reference')
            with self.assertRaisesRegex(ValueError, 'payload khác'):
                write(url, method='POST', body={'note': 'edited'}, operation_key='create:reference')
        self.assertEqual(first, {'id': 'record-1'})
        self.assertEqual(first, second)
        opener.open.assert_called_once()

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

    def test_post_form_describes_visible_submit_controls_without_alternate_actions(self):
        html = (
            "<h2>Ngày giao hàng</h2><form method='post' action='/record'>"
            "<input type='hidden' name='csrf' value='opaque-token'>"
            "<input name='amount'><button type='button'>Đóng hộp thoại</button>"
            "<button disabled>Lưu bản nháp</button><button formaction='/remove'>Xóa</button>"
            "<button><span>Xác nhận</span> giao</button><input type='submit' value='Lưu giao hàng'>"
            "</form><form method='get'><button>Tìm</button></form>"
        )
        page = self.reader['parse_page'](html, 'https://example.test/receipts/31')
        form = page['forms'][0]
        self.assertEqual(form['heading'], 'Ngày giao hàng')
        self.assertEqual(form['submit_labels'], ['Xác nhận giao', 'Lưu giao hàng'])
        self.assertNotIn('opaque-token', json.dumps(form))
        self.assertNotIn('submit_labels', page['forms'][1])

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

    def test_stock_count_form_keeps_observed_hidden_scope_when_given_empty_fields(self):
        url = 'https://inventory.test/stock?view=count&warehouse=WEST-5'
        html = (
            '<form method="post" action="/stock">'
            '<input type="hidden" name="view" value="count"><input type="hidden" name="warehouse" value="WEST-5">'
            '<input name="DC[WEST-5/B-81]"><input name="MOI[SO_BB]"><input name="note"></form>'
        )
        submit = MagicMock(return_value={'text': 'Đã lưu'})
        with patch.dict(self.reader, {'fetch_html': lambda *args: (html, url), 'fetch_page': submit}):
            self.reader['submit_form'](url, {'view': '', 'warehouse': '', 'DC[WEST-5/B-81]': -4,
                                             'MOI[SO_BB]': 'BB-71', 'note': ''}, operation_key='count:BB-71')
            self.assertEqual(submit.call_args.kwargs['data'], [('view', 'count'), ('warehouse', 'WEST-5'),
                                                               ('DC[WEST-5/B-81]', -4), ('MOI[SO_BB]', 'BB-71'),
                                                               ('note', '')])
            self.assertEqual(submit.call_args.kwargs['operation_key'], 'count:BB-71')
            with self.assertRaisesRegex(ValueError, 'phạm vi'):
                self.reader['submit_form'](url, {'warehouse': 'EAST-4', 'DC[WEST-5/B-81]': -4})
            self.assertEqual(submit.call_count, 1)

    def test_submit_form_omits_only_empty_optional_receipt_quantity_cells(self):
        url = 'https://inventory.test/orders/record'
        html = (
            '<h2>Nhập kho theo đơn hàng</h2><form method="post" action="/receive">'
            '<input name="reference"><input type="hidden" name="status" value="0">'
            '<table><tr><th>Mã vật tư</th><th>Số lượng nhập</th><th>Số kiện</th></tr>'
            '<tr><td>Z9</td><td><input name="count-Z9"></td><td><input name="packs-Z9"></td></tr>'
            '<tr><td>T1</td><td><input name="count-T1"></td><td></td></tr>'
            '<tr><td>H5</td><td><input name="count-H5" required></td><td></td></tr></table>'
            '<button>Lập phiếu nhập</button></form>'
            '<h2>Cập nhật số đếm</h2><form method="post" action="/stock">'
            '<input name="count-Z9"><button>Lưu</button></form>'
        )
        submit = MagicMock(return_value={'text': 'Đã lưu'})
        with patch.dict(self.reader, {'fetch_html': lambda *args: (html, url), 'fetch_page': submit}):
            self.reader['submit_form'](url, {'count-Z9': '0', 'count-T1': '', 'reference': 'B8',
                                             'count-H5': 7, 'packs-Z9': 0}, form_url='/receive',
                                       operation_key='receive:B8')
            self.assertEqual(submit.call_args.kwargs['data'], [('status', '0'), ('reference', 'B8'),
                                                               ('count-H5', 7), ('packs-Z9', 0)])
            self.assertEqual(submit.call_args.kwargs['operation_key'], 'receive:B8')
            with self.assertRaisesRegex(ValueError, 'số lượng thực nhập'):
                self.reader['submit_form'](url, {'count-Z9': 0, 'count-T1': ''}, form_url='/receive')
            self.assertEqual(submit.call_count, 1)
            self.reader['submit_form'](url, {'count-Z9': 0}, form_url='/stock')
            self.assertEqual(submit.call_args.kwargs['data'], [('count-Z9', 0)])

    def test_receipt_form_blocks_an_existing_slip_and_a_cancelled_order_before_posting(self):
        url = 'https://inventory.test/order?ref=PO-72'
        editor = ('<form method="post"><input name="MOI[SO_PG]">'
                  '<input name="NHAP[G-59]"><input name="MOI[GHI_CHU]"></form>')
        history = ('<h3>Chứng từ nhập của đơn</h3><table><tr><th>Số CT</th><th>Loại</th>'
                   '<th>Số phiếu giao</th><th>Hủy bởi</th></tr><tr><td>IN-241</td><td>Nhập kho</td>'
                   '<td>SLIP-28</td><td>{reversed_by}</td></tr></table>')
        cancelled = ('<dl><dt>Diễn giải</dt><dd>Hủy do đơn hàng bị thay thế</dd></dl>'
                     '<h3>Trạng thái đơn</h3><table><tr><th>TT</th></tr><tr><td>HU</td></tr></table>')
        fields = {'MOI[SO_PG]': 'SLIP-28', 'NHAP[G-59]': '7', 'MOI[GHI_CHU]': 'New note'}
        submit = self.reader['submit_form']
        read = MagicMock()
        send = MagicMock(return_value={'url': url, 'text': 'Saved'})
        with patch.dict(self.reader, {'fetch_html': read, 'fetch_page': send}):
            read.return_value = (editor + history.format(reversed_by=''), url)
            with self.assertRaisesRegex(ValueError, 'IN-241'):
                submit(url, fields, operation_key='updated-note')
            read.return_value = (editor + cancelled, url)
            with self.assertRaisesRegex(ValueError, 'trạng thái hủy'):
                submit(url, fields)
            send.assert_not_called()
            read.return_value = (editor + history.format(reversed_by='CANCEL-5'), url)
            self.assertEqual(submit(url, fields)['text'], 'Saved')
            self.assertEqual(send.call_args.kwargs['method'], 'POST')

        live_page = self.reader['parse_page'](editor + history.format(reversed_by=''), url)
        refreshed = MagicMock(return_value=live_page)
        with self.reader['tempfile'].NamedTemporaryFile(mode='w', encoding='utf-8', prefix='web-response-',
                                                        suffix='.json', dir='/tmp') as capture:
            json.dump({'html': editor, 'url': url}, capture)
            capture.flush()
            with patch.dict(self.reader, {'fetch_page': refreshed}):
                with self.assertRaisesRegex(ValueError, 'IN-241'):
                    submit(url, fields, captured_page=capture.name, operation_key='retry-new-key')
        refreshed.assert_called_once_with(url, None)

    def test_receipt_form_checks_a_cancelled_order_even_with_no_quantities_submitted(self):
        url = 'https://inventory.test/order?ref=ORDER-62'
        html = ('<dl><dt>Trạng thái</dt><dd>Đã hủy</dd></dl>'
                '<h3>Nhập kho theo đơn mua</h3><form method="post" action="/receive">'
                '<input name="delivery_ref"><input name="qty_B-37"><button>Lập phiếu nhập</button></form>')
        send = MagicMock()
        with patch.dict(self.reader, {'fetch_html': MagicMock(return_value=(html, url)), 'fetch_page': send}):
            with self.assertRaisesRegex(ValueError, 'trạng thái hủy'):
                self.reader['submit_form'](url, {'delivery_ref': 'NOTE-35'}, form_url='/receive')
        send.assert_not_called()

    def test_receipt_save_omits_an_empty_actual_quantity_without_dropping_other_fields(self):
        url = 'https://inventory.test/order?ref=PO-81'
        html = ('<h2>Đơn mua PO-81</h2><form method="post" action="/order">'
                '<input type="hidden" name="id" value="PO-81"><input name="MOI[SO_PG]">'
                '<h3>Nhập kho theo đơn</h3><table><tr><th>Mã VT</th><th>Thực nhập</th></tr>'
                '<tr><td>A-7</td><td><input name="NHAP[A-7]"></td></tr>'
                '<tr><td>B-2</td><td><input name="NHAP[B-2]"></td></tr></table>'
                '<input name="MOI[GHI_CHU]"><button>Lưu</button></form>')
        post = MagicMock(return_value={'url': url, 'text': 'Saved'})
        fields = {'MOI[SO_PG]': 'SL-5', 'NHAP[A-7]': '0', 'NHAP[B-2]': '4', 'MOI[GHI_CHU]': ''}
        with patch.dict(self.reader, {'fetch_html': lambda *args: (html, url), 'fetch_page': post}):
            self.reader['submit_form'](url, fields, form_url='/order')
            self.assertEqual(post.call_args.kwargs['data'], [('id', 'PO-81'), ('MOI[SO_PG]', 'SL-5'),
                                                            ('NHAP[B-2]', '4'), ('MOI[GHI_CHU]', '')])
            with self.assertRaisesRegex(ValueError, 'số lượng thực nhập'):
                self.reader['submit_form'](url, {**fields, 'NHAP[B-2]': '0'}, form_url='/order')
            post.assert_called_once()

    def test_submit_form_checks_the_current_static_select_options_before_posting(self):
        url = 'https://example.test/edit'
        options = ''.join(f'<option value="{index}">Group {index}</option>' for index in range(32))
        html = (
            '<form method="post"><select name="state"><option selected value="open">Open</option>'
            '<option disabled value="later">Later</option><option value="closed">Closed</option></select>'
            f'<select multiple name="groups">{options}</select><select name="dynamic"></select></form>'
        )
        submit = MagicMock(return_value={'text': 'Đã lưu'})
        with patch.dict(self.reader, {'fetch_html': lambda *args: (html, url), 'fetch_page': submit}):
            for state in ('unknown', 'later'):
                with self.assertRaisesRegex(ValueError, "state.*'open'.*'closed'"):
                    self.reader['submit_form'](url, {'state': state})
            submit.assert_not_called()
            self.reader['submit_form'](url, {'state': 'closed', 'groups': ['0', '31'], 'dynamic': 'loaded'})

        submit.assert_called_once_with(url, None, method='POST', allow_repeat=False,
                                       data=[('state', 'closed'), ('groups', ['0', '31']), ('dynamic', 'loaded')])

    def test_follows_confirmation_form_from_post_response_without_getting_post_url(self):
        url = 'https://example.test/inbox'
        confirmation = 'https://example.test/send'
        requests = []

        def fetch(address, cookie_file, **options):
            requests.append((address, options.get('method', 'GET'), options.get('data')))
            if address == url:
                return '<form method="post" action="/send"><input name="body"></form>', url
            if address == confirmation:
                html = ('<h1>Xác nhận gửi</h1><form method="post" action="/commit">'
                        '<input type="hidden" name="token" value="task-nonce">'
                        '<button name="decision" value="yes">Xác nhận</button></form>')
                return html, confirmation
            return '<h1>Đã gửi</h1>', 'https://example.test/sent'

        with patch.dict(self.reader, {'fetch_html': fetch}):
            first = self.reader['submit_form'](url, {'body': 'Nội dung'}, capture_forms=True)
            self.addCleanup(Path(first['captured_page']).unlink)
            self.assertIn('Xác nhận gửi', first['text'])
            self.assertNotIn('task-nonce', str(first))
            second = self.reader['submit_form'](confirmation, {'decision': 'yes'}, form_url='/commit',
                                                captured_page=first['captured_page'])
        self.assertIn('Đã gửi', second['text'])
        self.assertEqual(requests, [(url, 'GET', None), (confirmation, 'POST', [('body', 'Nội dung')]),
                                    ('https://example.test/commit', 'POST', [('token', 'task-nonce'), ('decision', 'yes')])])

    def test_confirmation_preserves_server_values_and_shows_readable_preview(self):
        editor = 'https://example.test/edit'
        action = 'https://example.test/apply'
        requests = []

        def fetch(address, cookie_file, **options):
            data = options.get('data')
            requests.append((address, data))
            if address == editor:
                return '<form method="post" action="/apply"><input name="amount"></form>', editor
            if data == [('amount', '25')]:
                return (
                    '<h1>Review</h1><table><tr><td>Amount</td><td>25</td></tr></table>'
                    '<form method="post" action="/apply"><input type="hidden" name="proof" value="server-token">'
                    '<input type="hidden" name="amount" value="25"><button>Confirm</button></form>',
                    action,
                )
            return '<h1>Saved</h1>', 'https://example.test/saved'

        with patch.dict(self.reader, {'fetch_html': fetch}):
            first = self.reader['submit_form'](editor, {'amount': '25'}, capture_forms=True, operation_key='edit')
            self.addCleanup(Path(first['captured_page']).unlink)
            confirmation = dict(first['confirmation'])
            self.assertEqual(confirmation.pop('preview'), [[['Amount', '25']]])
            self.assertEqual(confirmation['fields'], {})
            self.assertNotIn('server-token', str(first))
            with self.assertRaisesRegex(ValueError, 'Bỏ các trường ẩn'):
                self.reader['submit_form'](**{**confirmation, 'fields': {'proof': 'on'}})
            second = self.reader['submit_form'](**confirmation, operation_key='edit:confirm')
        self.assertEqual(second['text'], 'Saved')
        self.assertEqual(requests, [(editor, None), (action, [('amount', '25')]),
                                    (action, [('proof', 'server-token'), ('amount', '25')])])

    def test_downloads_only_same_origin_attachment_links_and_keeps_the_original_name(self):
        home = 'https://example.test/message/1'
        download = 'https://example.test/download?id=3'
        html = ('<a href="/download?id=3">appendix.csv</a><a href="/inbox">Hộp thư</a>'
                '<a href="https://example.invalid/file.csv">external.csv</a>')
        calls = []

        def get(url, cookie_file):
            calls.append(url)
            headers = Message()
            headers['Content-Type'] = 'text/html' if url == home else 'application/octet-stream'
            return (html.encode('utf-8') if url == home else b'id,value\n1,2\n'), url, headers

        with TemporaryDirectory() as directory, patch.dict(self.reader, {'get': get}):
            result = self.reader['read_pages']([home], None, Path(directory), download_attachments=True)
            attachment, = result['pages'][0]['attachments']
            self.assertEqual(attachment['filename'], 'appendix.csv')
            self.assertEqual(Path(attachment['file_path']).suffix, '.csv')
            self.assertEqual(Path(attachment['file_path']).read_bytes(), b'id,value\n1,2\n')
        self.assertEqual(calls, [home, download])

    def test_downloads_xml_from_a_message_link_without_an_explicit_download_attribute(self):
        inbox = 'https://example.test/inbox/7'
        attachment = 'https://example.test/attached?id=42'
        payload = b'<invoice><number>000071</number></invoice>'

        def get(url, cookie_file):
            headers = Message()
            if url == inbox:
                headers['Content-Type'] = 'text/html'
                return b'<a href="/attached?id=42">bill.xml</a>', url, headers
            self.assertEqual(url, attachment)
            headers['Content-Type'] = 'application/xml'
            return payload, url, headers

        with TemporaryDirectory() as directory, patch.dict(self.reader, {'get': get}):
            result = self.reader['read_pages']([inbox], None, Path(directory), download_attachments=True)
            pages = self.reader['load_web_batch'](result['batch_index']['path'])
            self.assertEqual(set(pages), {inbox})
            downloaded, = pages[inbox]['attachments']
            self.assertEqual(Path(downloaded['file_path']).name, 'bill.xml')
            self.assertEqual(Path(downloaded['file_path']).read_bytes(), payload)

    def test_large_attachment_batch_keeps_all_message_and_file_links_in_one_directory(self):
        root = 'https://example.test'
        messages = [f'{root}/inbox/{number}' for number in range(9)]

        def get(url, cookie_file):
            identifier = url.rsplit('/', 1)[1]
            headers = Message()
            if '/inbox/' in url:
                headers['Content-Type'] = 'text/html'
                return f'<a href="/download/{identifier}">file-{identifier}.csv</a>'.encode(), url, headers
            headers['Content-Type'] = 'application/octet-stream'
            return f'id\n{identifier}\n'.encode(), url, headers

        with TemporaryDirectory() as directory, patch.dict(self.reader, {'get': get}):
            result = self.reader['read_pages'](messages, None, Path(directory), download_attachments=True)
            self.assertEqual(len(result['pages']), 9)
            index_text = Path(result['batch_index']['path']).read_text(encoding='utf-8')
            index = json.loads(index_text)
            self.assertEqual(result['batch_index']['count'], 9)
            self.assertEqual(json.loads(index_text.splitlines()[4].removesuffix(',')), index[3])
            for number, page in enumerate(result['pages']):
                self.assertEqual(page['url'], messages[number])
                self.assertNotIn('sample_rows', page)
                file = Path(page['attachments'][0]['file_path'])
                self.assertEqual(file.parent, Path(directory))
                self.assertEqual(file.name, f'file-{number}.csv')
                self.assertEqual(file.read_text(encoding='utf-8'), f'id\n{number}\n')
                self.assertEqual(index[number]['url'], messages[number])
                self.assertEqual(index[number]['attachments'][0]['file_path'], str(file))
                self.assertIn(f'file-{number}.csv', index[number]['text'])

    def test_named_linked_files_never_overwrite_another_download(self):
        origin = 'https://example.test'
        first_url, second_url = (origin + '/download/1', origin + '/download/2')
        headers = Message()
        headers['Content-Type'] = 'application/pdf'
        headers['Content-Disposition'] = 'attachment; filename="../Quarterly.pdf"'
        get = MagicMock(side_effect=[
            (b'%PDF-first', first_url, headers),
            (b'%PDF-second', second_url, headers),
        ])
        with TemporaryDirectory() as folder, patch.dict(self.reader, {'get': get}):
            directory = Path(folder)
            download = self.reader['download_file']
            first = download(first_url, None, directory, 'linked-1', preserve_filename=True)
            second = download(second_url, None, directory, 'linked-2', preserve_filename=True)
            self.assertEqual(first['filename'], 'Quarterly.pdf')
            self.assertEqual(second['filename'], 'Quarterly.pdf')
            self.assertEqual(Path(first['file_path']), directory / 'Quarterly.pdf')
            self.assertEqual(Path(second['file_path']), directory / 'attachment-linked-2.pdf')
            self.assertEqual(Path(first['file_path']).read_bytes(), b'%PDF-first')
            self.assertEqual(Path(second['file_path']).read_bytes(), b'%PDF-second')

    def test_index_maps_small_page_batches_by_url_when_a_read_fails(self):
        urls = [f'https://example.test/record/{number}' for number in range(3)]
        headers = Message()
        headers['Content-Type'] = 'text/html'
        get = MagicMock(side_effect=[
            (b'<h1>First</h1>', urls[0], headers),
            OSError('Unavailable'),
            (b'<h1>Third</h1>', urls[2], headers),
        ])
        with TemporaryDirectory() as directory, patch.dict(self.reader, {'get': get}):
            batch = Path(directory) / 'batches' / 'selected'
            report = self.reader['read_pages'](urls, None, batch)
            index = json.loads(Path(report['batch_index']['path']).read_bytes())
            self.assertEqual([row['url'] for row in index], [urls[0], urls[2]])
            self.assertEqual(report['pages'][1]['error'], 'OSError')
            third = json.loads(Path(index[1]['data_path']).read_bytes())
            self.assertEqual(Path(index[1]['data_path']).parent, batch)
            self.assertEqual(third['text'], 'Third')
            self.assertEqual(list(self.reader['load_web_batch'](report['batch_index']['path'])), [urls[0], urls[2]])
            self.assertEqual(get.call_count, 3)

    def test_page_batch_without_directory_saves_pages_in_a_fresh_location(self):
        urls = ['https://example.test/record/Q-91', 'https://example.test/record/M-32']
        headers = Message()
        headers['Content-Type'] = 'text/html'
        get = MagicMock(side_effect=[
            (b'<h1>Warehouse north</h1>', urls[0], headers),
            (b'<h1>Warehouse west</h1>', urls[1], headers),
        ])
        with TemporaryDirectory() as directory, patch.dict(self.reader, {'get': get}), \
                patch.object(self.reader['tempfile'], 'tempdir', directory):
            report = self.reader['read_pages'](urls, cookie_file='/app/example-session')
            saved = Path(report['helper_dir'])
            self.assertEqual(saved.parent, Path(directory))
            pages = self.reader['load_web_batch'](report['batch_index']['path'])
            self.assertEqual([page['text'] for page in pages.values()], ['Warehouse north', 'Warehouse west'])
            self.assertEqual([call.args for call in get.call_args_list],
                             [(url, '/app/example-session') for url in urls])

    def test_compact_batch_keeps_complete_tables_in_saved_pages_without_attachments(self):
        urls = [f'https://example.test/record/{number}' for number in range(12)]
        headers = Message()
        headers['Content-Type'] = 'text/html'

        def get(url, cookie_file):
            number = url.rsplit('/', 1)[1]
            body = (f'<h1>Record {number}</h1><dl><dt>Record ID</dt><dd>{number}</dd></dl>'
                    f'<table><tr><th>Amount</th></tr><tr><td>{number}</td></tr></table>')
            return body.encode(), url, headers

        with TemporaryDirectory() as directory, patch.dict(self.reader, {'get': get}):
            report = self.reader['read_pages'](urls, None, Path(directory), compact_batch=True)
            index = json.loads(Path(report['batch_index']['path']).read_bytes())
            self.assertEqual([row['url'] for row in index], urls)
            self.assertIn('tables', report['pages'][0])
            self.assertNotIn('tables', report['pages'][-1])
            pages = self.reader['load_web_batch'](report['batch_index']['path'])
            self.assertEqual(list(pages), urls)
            self.assertEqual(pages[urls[-1]]['tables'][0]['rows'], [['11']])
            records = self.reader['load_web_records'](report['batch_index']['path'])
            self.assertEqual(records[urls[-1]]['fields'], {'Record ID': '11'})
            self.assertEqual(records[urls[-1]]['tables'], pages[urls[-1]]['tables'])
            single = self.reader['load_web_records'](index[-1]['data_path'])
            self.assertEqual(single, {urls[-1]: records[urls[-1]]})

    def test_saved_attachment_index_matches_each_original_link_to_its_indexed_pdf(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            batch = root / 'pages-index.json'
            index = root / 'pdf-index.json'
            table = root / 'lines.csv'
            table.write_bytes('Mã,Số lượng\r\n"A,1",2\r\n'.encode('utf-8-sig'))
            batch.write_text(json.dumps([
                {'url': 'https://example.test/a', 'attachments': [{'filename': 'original.pdf', 'file_path': str(root / 'first.pdf')}]},
                {'url': 'https://example.test/b', 'attachments': [
                    {'filename': 'original.pdf', 'file_path': str(root / 'copy.pdf')},
                    {'filename': 'unknown.pdf', 'error': 'download failed'},
                    {'filename': 'notice.png', 'file_path': str(root / 'notice.png')},
                    {'filename': 'lines.csv', 'file_path': str(table)},
                ]},
            ]), encoding='utf-8')
            pdf_page = {'page': 2, 'source': 'ocr', 'text': 'Device A',
                        'marked_rows': [{'mark': 'selected', 'text': 'Device A'}]}
            index.write_text(json.dumps({
                'directory': directory, 'documents': {'first.pdf': {'pages': [pdf_page], 'page_count': 2}},
                'duplicates': {'first.pdf': ['copy.pdf']},
            }), encoding='utf-8')

            image_record = {'source': 'ocr', 'text': 'Recognized notice',
                            'marked_rows': [{'mark': 'selected', 'text': 'Effective'}]}
            output = self.reader['save_web_attachment_index'](batch, index, {str(root / 'notice.png'): image_record})
            records = json.loads(Path(output['path']).read_bytes())

            self.assertEqual((output['pages'], output['indexed_attachments']), (2, 2))
            for record in records:
                self.assertEqual(record['attachments'][0]['filename'], 'original.pdf')
                self.assertEqual(record['attachments'][0]['pdf_record'],
                                 {'file': 'first.pdf', 'page_count': 2, 'pages': [pdf_page]})
            self.assertNotIn('pdf_record', records[1]['attachments'][1])
            self.assertEqual(output['recognized_images'], 1)
            self.assertEqual(records[1]['attachments'][2]['image_record'], image_record)
            self.assertNotIn('image_record', records[0]['attachments'][0])
            self.assertEqual(output['indexed_tables'], 1)
            self.assertEqual(records[1]['attachments'][3]['table_record']['rows'], [['Mã', 'Số lượng'], ['A,1', '2']])

    def test_mail_timeline_uses_the_observed_links_and_sorts_the_downloaded_scope(self):
        root = 'https://example.test/inbox/'
        html = '<table><tr><th>Mã thư</th><th>Người gửi</th><th>Tiêu đề</th><th>Nhận lúc</th></tr>'
        for identifier, hour in [('m-3', 12), ('m-2', 10), ('m-1', 8)]:
            html += (f'<tr><td><a href="{identifier}">{identifier}</a></td><td>Buyer@example.test</td>'
                     f'<td>Subject {identifier}</td><td>2026-12-01 {hour:02}:30</td></tr>')
        page = self.reader['parse_page'](html + '</table>', root)

        with TemporaryDirectory() as directory:
            listing = Path(directory) / 'inbox.json'
            listing.write_text(json.dumps(page), encoding='utf-8')
            detail = Path(directory) / 'three.json'
            message = self.reader['parse_page'](
                '<dl><dt>Số thư</dt><dd>m-3</dd><dt>Từ</dt><dd>Buyer@example.test</dd>'
                '<dt>Nhận lúc</dt><dd>2026-12-01 12:30</dd></dl>'
                '<pre>Line one<br>Line <b>two</b></pre><form><pre>Ignore</pre></form>',
                root + 'm-3',
            )
            detail.write_text(json.dumps(message), encoding='utf-8')
            observed = [
                {'url': root + 'm-3', 'data_path': str(detail), 'attachments': [
                    {'filename': 'three.pdf', 'pdf_record': {'page_count': 2, 'pages': [
                        {'page': 2, 'marked_rows': [{'mark': 'selected', 'text': 'Source value'},
                                                    {'mark': 'crossed', 'text': 'Old value'}]},
                    ]}},
                    {'filename': 'lines.csv', 'table_record': {'rows': [['Item', 'Count'], ['A', '4']]}},
                ]},
                {'url': root + 'm-1', 'data_path': '/tmp/one.json', 'attachments': []},
            ]
            result = self.reader['save_mail_timeline'](listing, observed, Path(directory) / 'pages-with-pdfs.json')
            timeline = json.loads(Path(result['path']).read_bytes())
            evidence = [json.loads(line) for line in Path(result['evidence_path']).read_text(encoding='utf-8').splitlines()]
            selected = self.reader['read_mail_evidence'](result['evidence_path'], [str(detail), '/tmp/one.json', '/none'])
            self.assertEqual([entry['id'] for entry in selected], ['m-3', 'm-1'])
            detail_result = self.reader['save_mail_timeline'](None, observed, Path(directory) / 'pages-with-pdfs.json')
            detail_timeline = json.loads(Path(detail_result['path']).read_bytes())

        self.assertEqual((result['senders'], result['messages']), (1, 2))
        thread = timeline['buyer@example.test']
        self.assertEqual([entry['id'] for entry in thread], ['m-1', 'm-3'])
        self.assertEqual(thread[-1]['subject'], 'Subject m-3')
        self.assertEqual(thread[-1]['attachments'], observed[0]['attachments'])
        self.assertEqual(thread[-1]['body'], 'Line one\nLine two')
        self.assertEqual([entry['id'] for entry in evidence], ['m-1', 'm-3'])
        self.assertEqual(evidence[-1]['sender'], 'buyer@example.test')
        self.assertEqual(evidence[-1]['body'], 'Line one\nLine two')
        pdf, table = evidence[-1]['attachments']
        self.assertEqual(pdf['marked_rows'], [{'page': 2, 'mark': 'selected', 'text': 'Source value'},
                                              {'page': 2, 'mark': 'crossed', 'text': 'Old value'}])
        self.assertEqual(table['table_rows'], [['Item', 'Count'], ['A', '4']])
        self.assertEqual(result['selected_preview'], ['m-3 | three.pdf | Source value'])
        self.assertEqual(result['latest_by_sender'], {'buyer@example.test': {'id': 'm-3', 'subject': 'Subject m-3'}})
        self.assertEqual(detail_result['messages'], 1)
        self.assertEqual(detail_timeline['buyer@example.test'][0]['id'], 'm-3')
        self.assertEqual(detail_timeline['buyer@example.test'][0]['body'], 'Line one\nLine two')

    def test_mail_timeline_preserves_attachment_rows_downloaded_from_one_listing(self):
        home = 'https://example.test/inbox/'
        html = ('<table><tr><th>Số thư</th><th>Người gửi</th><th>Tiêu đề</th><th>Nhận lúc</th><th>Tệp</th></tr>'
                '<tr><td><a href="m-1">m-1</a></td><td>a@example.test</td><td>One</td><td>2026-12-01 08:30</td>'
                '<td><a href="source.pdf">source.pdf</a></td></tr>'
                '<tr><td><a href="m-2">m-2</a></td><td>b@example.test</td><td>Two</td><td>2026-12-01 08:40</td>'
                '<td><a href="source.pdf">source.pdf</a></td></tr>'
                '<tr><td><a href="m-3">m-3</a></td><td>b@example.test</td><td>Three</td><td>2026-12-01 08:50</td><td></td></tr></table>')

        def get(url, cookie_file):
            headers = Message()
            headers['Content-Type'] = 'text/html' if url == home else 'application/pdf'
            return (html.encode() if url == home else b'%PDF-test'), url, headers

        with TemporaryDirectory() as directory, patch.dict(self.reader, {'get': get}):
            root = Path(directory)
            loaded = self.reader['read_pages']([home], None, root, download_attachments=True)
            listing, = loaded['pages']
            data = json.loads(Path(loaded['batch_index']['path']).read_bytes())
            linked, = data[0]['attachments']
            self.assertEqual(linked['source_rows'], [[0, 0], [0, 1]])
            self.assertEqual(Path(linked['file_path']).name, 'source.pdf')
            output = self.reader['save_mail_timeline'](listing['data_path'], data, root / 'pages-with-pdfs.json')
            timeline = json.loads(Path(output['path']).read_bytes())

        self.assertEqual(output['messages'], 2)
        self.assertEqual([entry['id'] for entry in timeline['b@example.test']], ['m-2'])
        self.assertEqual(timeline['a@example.test'][0]['attachments'][0]['file_path'], linked['file_path'])

    def test_json_attachment_download_uses_observed_template_and_rejects_foreign_origin(self):
        root = 'https://example.test'
        message = root + '/messages/4'
        url = root + '/download/sample%20one.csv'
        headers = Message()
        headers['Content-Type'] = 'application/json'
        file_headers = Message()
        file_headers['Content-Type'] = 'text/csv'
        get = MagicMock(side_effect=[
            (b'{"attachment":"sample one.csv"}', message, headers),
            (b'x,y\n1,2\n', url, file_headers),
        ])
        template = '/download/{filename}'
        with TemporaryDirectory() as folder, patch.dict(self.reader, {'get': get}):
            directory = Path(folder)
            report = self.reader['read_pages']([message], None, directory, download_attachments=True,
                                                attachment_template=template)
            page, = report['pages']
            self.assertEqual(json.loads(Path(page['json_path']).read_bytes()), {'attachment': 'sample one.csv'})
            self.assertEqual(Path(page['attachments'][0]['file_path']).read_bytes(), b'x,y\n1,2\n')
            with self.assertRaisesRegex(ValueError, 'cùng origin'):
                self.reader['read_pages']([message], None, directory, download_attachments=True,
                                          attachment_template='https://other.test' + template)
            links = self.reader['json_attachment_links']({'attachments': [
                {'name': 'valid.csv', 'url': '/observed/valid.csv'},
                {'name': 'external.csv', 'url': 'https://other.test/download/external.csv'},
                '../invalid.csv',
            ]}, message, template)
            self.assertEqual(links, [{'text': 'valid.csv', 'url': root + '/observed/valid.csv'}])
        self.assertEqual([call.args for call in get.call_args_list], [(message, None), (url, None)])

    def test_list_and_detail_pages_share_one_download_of_the_same_attachment(self):
        root = 'https://example.test'
        listing, detail, attachment = f'{root}/list', f'{root}/detail', f'{root}/files/report.pdf'
        html_headers = Message()
        html_headers['Content-Type'] = 'text/html'
        file_headers = Message()
        file_headers['Content-Type'] = 'application/pdf'
        get = MagicMock(side_effect=[
            (b'<a href="/files/report.pdf#page=2">report.pdf</a>', listing, html_headers),
            (b'%PDF-fixture', attachment, file_headers),
            (b'<a href="/files/report.pdf">report.pdf</a>', detail, html_headers),
        ])
        with TemporaryDirectory() as folder, patch.dict(self.reader, {'get': get}):
            report = self.reader['read_pages']([listing, detail], None, Path(folder), download_attachments=True)
            paths = [page['attachments'][0]['file_path'] for page in report['pages']]
            self.assertEqual(paths[0], paths[1])
            self.assertEqual(report['pdf_batch']['count'], 1)
        self.assertEqual([call.args for call in get.call_args_list], [(listing, None), (attachment, None), (detail, None)])

    def test_table_links_uses_the_selected_rows_and_rejects_unobserved_origin(self):
        root = 'https://example.test'
        page = {'url': root, 'tables': [{'row_links': [
            [{'url': root + '/A'}, {'url': root + '/A/edit'}],
            [{'url': 'https://other.test/B'}],
            [{'url': root + '/C'}, {'url': root + '/C/edit'}],
        ]}]}
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'page.json'
            path.write_text(json.dumps(page), encoding='utf-8')
            self.assertEqual(self.reader['table_links'](path, 0, [2, 0, 0], 1), [root + '/C/edit', root + '/A/edit'])
            with self.assertRaisesRegex(ValueError, 'ngoài origin'):
                self.reader['table_links'](path, 0)
            with self.assertRaisesRegex(ValueError, 'không có liên kết'):
                self.reader['table_links'](path, 0, [3])

    def test_table_links_can_match_a_date_with_a_time_in_the_same_column(self):
        root = 'https://example.test'
        html = ('<table><tr><th>Mã</th><th>Nhận lúc</th></tr>'
                '<tr><td><a href="/one">A</a></td><td>2026-05-03 10:15</td></tr>'
                '<tr><td><a href="/two">B</a></td><td>2026-05-02 10:15</td></tr>'
                '<tr><td><a href="/three">C</a></td><td>2026-05-03 12:00</td></tr></table>')
        with TemporaryDirectory() as directory:
            page = Path(directory) / 'page.json'
            page.write_text(json.dumps(self.reader['parse_page'](html, root)), encoding='utf-8')
            selector = {'column': 1, 'value': '2026-05-03'}
            self.assertEqual(self.reader['table_links'](page, 0, cell_prefix=selector), [root + '/one', root + '/three'])
            with self.assertRaisesRegex(ValueError, 'Chỉ số cột'):
                self.reader['table_links'](page, 0, cell_prefix={**selector, 'column': 2})

    def test_table_links_prefetch_only_rows_matching_multiple_observed_columns(self):
        root = 'https://example.test'
        html = ('<table><tr><th>Document</th><th>Department</th><th>Status</th></tr>'
                '<tr><td><a href="/one">A1</a></td><td>Sales</td><td>Pending</td></tr>'
                '<tr><td><a href="/two">A2</a></td><td>Purchasing</td><td>Pending</td></tr>'
                '<tr><td><a href="/three">A3</a></td><td>Purchasing</td><td>Closed</td></tr></table>')
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'listing.json'
            path.write_text(json.dumps(self.reader['parse_page'](html, root)), encoding='utf-8')
            select = self.reader['table_links']
            filters = [('department', 'equals', 'purchasing'), ('status', 'equals', 'pending')]
            urls, rows = select(path, 0, cell_filters=filters, with_rows=True)
            self.assertEqual(urls, [root + '/two'])
            self.assertEqual(rows[root + '/two'][0]['row_index'], 1)
            self.assertEqual(select(path, 0, cell_filters=[('department', 'equals', 'none')], with_rows=True), ([], {}))

    def test_saved_detail_retains_its_listing_row_when_detail_omits_the_parent_key(self):
        root = 'https://example.test'
        html = ('<table><tr><th>Document</th><th>Order</th></tr>'
                '<tr><td><a href="/one">R-1</a></td><td>ORDER-3</td></tr>'
                '<tr><td><a href="/two">R-2</a></td><td>ORDER-3</td></tr></table>')
        headers = Message()
        headers['Content-Type'] = 'text/html'
        detail = b'<table><tr><th>Quantity</th></tr><tr><td>7</td></tr></table>'
        with TemporaryDirectory() as directory, patch.dict(self.reader, {'get': lambda url, _: (detail, url, headers)}):
            folder = Path(directory)
            source = folder / 'listing.json'
            source.write_text(json.dumps(self.reader['parse_page'](html, root)), encoding='utf-8')
            urls, listing_rows = self.reader['table_links'](source, 0, [1, 0], with_rows=True)
            result = self.reader['read_pages'](urls, None, folder, listing_rows=listing_rows)
            index = result['batch_index']
            pages = self.reader['load_web_records'](index['path'])
            self.assertEqual(index['listing_fields'], ['Document', 'Order'])
            self.assertEqual(pages[root + '/one']['listing_rows'][0]['fields'], {'Document': 'R-1', 'Order': 'ORDER-3'})
            self.assertEqual(pages[root + '/two']['listing_rows'][0]['fields'], {'Document': 'R-2', 'Order': 'ORDER-3'})
            self.assertEqual(pages[root + '/two']['tables'][0]['rows'], [['7']])
            self.assertNotIn('definitions', pages[root + '/two'])

    def test_detail_can_inherit_missing_fields_from_a_unique_listing_row(self):
        base = 'https://example.test'
        unique, shared, redirect = (base + suffix for suffix in ('/unique', '/shared', '/redirect'))
        listing = {
            unique: [{'fields': {'Document': 'R-1', 'Order': 'ORDER-3', 'Type': 'Receipt', 'Blank': ''}}],
            shared: [{'fields': {'Order': 'ORDER-3'}}, {'fields': {'Order': 'ORDER-4'}}],
            redirect: [{'fields': {'Order': 'ORDER-3'}}],
        }
        headers = Message()
        headers['Content-Type'] = 'text/html'
        html = b'<dl><dt>Document</dt><dd>Detail reference</dd></dl>'

        def get(url, cookie):
            return html, base + '/account' if url == redirect else url, headers

        with TemporaryDirectory() as directory, patch.dict(self.reader, {'get': get}):
            result = self.reader['read_pages']([unique, shared, redirect], None, Path(directory),
                                               listing_rows=listing, inherit_listing_fields=True)
            pages = self.reader['load_web_records'](result['batch_index']['path'])
            self.assertEqual(pages[unique]['fields'],
                             {'Document': 'Detail reference', 'Order': 'ORDER-3', 'Type': 'Receipt'})
            self.assertEqual(pages[unique]['listing_rows'], listing[unique])
            self.assertEqual(pages[shared]['fields'], {'Document': 'Detail reference'})
            self.assertEqual(pages[base + '/account']['fields'], {'Document': 'Detail reference'})

    def test_direct_detail_reads_can_reuse_observed_rows_without_guessing_links(self):
        root = 'https://example.test'
        external = 'https://other.test/row'
        listing = (
            '<table><tr><th>Reference</th><th>Parent</th></tr>'
            '<tr><td><a href="/one">R-1</a></td><td>ORDER-3</td></tr>'
            f'<tr><td><a href="{external}">R-2</a></td><td>PRIVATE</td></tr></table>'
        )
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'page-1.json'
            path.write_text(json.dumps(self.reader['parse_page'](listing, root)), encoding='utf-8')
            rows, tables = self.reader['observed_listing_rows'](
                [str(path)], [root + '/one', root + '/two', external],
            )
        self.assertEqual(rows, {root + '/one': [
            {'page_url': root, 'row_index': 0, 'fields': {'Reference': 'R-1', 'Parent': 'ORDER-3'}},
        ]})
        self.assertEqual(tables, [{'data_path': str(path), 'table_index': 0, 'row_count': 2, 'matched_urls': 1}])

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

    def test_select_rows_show_saved_choice_while_forms_expose_available_values(self):
        html = ('<form method="post"><table><tr><th>Trạng thái</th></tr><tr><td>'
                '<select name="status" title="Trạng thái">'
                '<option value="OPEN">Mở</option><option selected value="DONE">Đã đóng</option>'
                '</select></td></tr></table></form>')
        page = self.reader['parse_page'](html, 'https://example.test/list')
        self.assertEqual(page['tables'][0]['rows'], [['Đã đóng']])
        self.assertEqual(page['forms'][0]['fields'], [{'name': 'status', 'type': 'select', 'label': 'Trạng thái',
                         'options': [{'value': 'OPEN', 'text': 'Mở'},
                                     {'value': 'DONE', 'text': 'Đã đóng', 'selected': True}]}])

    def test_dynamic_page_can_index_same_origin_script_routes_without_calling_them(self):
        landing = 'https://example.test/start'
        script = 'https://example.test/assets/client.js'
        html_headers = Message()
        html_headers['Content-Type'] = 'text/html'
        script_headers = Message()
        script_headers['Content-Type'] = 'text/javascript'
        source = b"// Client operations\nfetch(`/records/${key}`, {method: 'POST'});\n"
        get = MagicMock(side_effect=[
            (b'<script src="/assets/client.js"></script><script src="https://unrelated.test/ui.js"></script>'
             b'<table><tr><td>A</td></tr></table>',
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
            self.assertEqual(result['pdf_batch'], {'directory': str(path), 'count': 1})
            self.assertEqual(downloaded.suffix, '.pdf')
            self.assertEqual(downloaded.read_bytes(), b'%PDF-1.4')

            headers.replace_header('Content-Type', 'text/html')
            with patch.dict(self.reader, {'get': lambda *args: (b'<form>login</form>', url, headers)}):
                result = self.reader['read_pages']([url], None, path, download=True)
            self.assertFalse(result['ok'])
            self.assertNotIn('file_path', result['pages'][0])
            self.assertNotIn('pdf_batch', result)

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

    def test_catalog_reader_saves_all_cursor_pages_with_array_support_enabled(self):
        url = 'https://catalog.test/products?state=active'
        headers = Message()
        headers['Content-Type'] = 'application/json'
        items = [{'sku': f'P-{number}', 'price': 750 + number} for number in range(1993)]
        page_size = 23

        def page(offset):
            stop = min(offset + page_size, len(items))
            return {'items': items[offset:stop], 'total': len(items),
                    'nextOffset': stop if stop < len(items) else None}

        get = MagicMock(return_value=(json.dumps(page(0)).encode('utf-8'), url, headers))
        offsets = range(page_size, len(items), page_size)
        fetch = MagicMock(side_effect=[page(offset) for offset in offsets])
        pagination = {'rows_key': 'items', 'next_key': 'nextOffset', 'cursor_key': 'offset', 'allow_array': True}
        with TemporaryDirectory() as directory, patch.dict(self.reader, {'get': get, 'fetch_json': fetch}):
            result = self.reader['read_pages']([url], None, Path(directory), pagination=pagination)
            self.assertTrue(result['ok'])
            records = result['pages'][0]['records']
            self.assertEqual(records['count'], len(items))
            self.assertEqual(json.loads(Path(records['path']).read_text(encoding='utf-8')), items)
        get.assert_called_once_with(url, None)
        self.assertEqual([call.args[0] for call in fetch.call_args_list],
                         [f'{url}&offset={offset}' for offset in offsets])

    def test_json_listing_accepts_an_opt_in_direct_array_without_paging_evidence(self):
        url = 'https://catalog.test/catalog?status=active'
        headers = Message()
        headers['Content-Type'] = 'application/json'
        full_list = [{'product': 'P-84', 'price': 230}, {'product': 'M-3', 'price': 95}]
        payload = json.dumps(full_list).encode('utf-8')
        get = MagicMock(return_value=(payload, url, headers))
        fetch = MagicMock()
        with TemporaryDirectory() as directory, patch.dict(self.reader, {'get': get, 'fetch_json': fetch}):
            read = self.reader['read_pages']
            result = read([url], None, Path(directory), pagination={'allow_array': True})
            self.assertTrue(result['ok'])
            page, = result['pages']
            self.assertEqual(page['records'], {'path': page['json_path'], 'format': 'json_array',
                                               'count': 2, 'fields': ['product', 'price']})
            self.assertEqual(json.loads(Path(page['records']['path']).read_text(encoding='utf-8')), full_list)
            get.assert_called_once_with(url, None)
            fetch.assert_not_called()

            self.assertFalse(read([url], None, Path(directory), pagination={'max_pages': 2})['ok'])
            headers['Link'] = '</catalog?cursor=next>; rel="next"'
            self.assertFalse(read([url], None, Path(directory), pagination={'allow_array': True})['ok'])
            del headers['Link']
            headers['X-Total-Count'] = '3'
            self.assertFalse(read([url], None, Path(directory), pagination={'allow_array': True})['ok'])

    def test_balances_at_cutoff_reverses_only_posted_movements_in_scope_and_window(self):
        first, second = ('west', 'P-913'), ('east', 'P-913')
        balances = {second: 89, first: 41}
        movements = [
            (first, '04/08/2026', -9, 'ship-503'),
            (first, '05.08.2026', 1, 'future-4'),
            (second, '2026-08-01', 300, 'cutoff-12'),
            (('north', 'P-913'), '03.08.2026', -140, 'out-of-scope'),
            (first, '02.08.2026', 15, 'receipt-711'),
        ]
        reverse = self.reader['balances_at_cutoff']
        result = reverse(balances, reversed(movements), cutoff='01/08/2026', snapshot_date='2026-08-04')
        self.assertEqual(result[first], {'snapshot': 41, 'at_cutoff': 35, 'movements': [
            {'date': '2026-08-02', 'delta': 15, 'reference': 'receipt-711'},
            {'date': '2026-08-04', 'delta': -9, 'reference': 'ship-503'},
        ]})
        self.assertEqual(result[second], {'snapshot': 89, 'at_cutoff': 89, 'movements': []})
        with self.assertRaisesRegex(ValueError, 'invalid-date-8'):
            reverse(balances, [(first, 'bad date', 6, 'invalid-date-8')],
                    cutoff='01/08/2026', snapshot_date='2026-08-04')

    def test_count_report_reuses_cutoff_balances_and_preserves_exclusions_and_signed_value(self):
        with TemporaryDirectory() as directory:
            stock = Path(directory) / 'stock.json'
            cutoff = Path(directory) / 'cutoff.json'
            stock.write_text(json.dumps({
                'BOX-19': {'Unit': 'kg', 'Group': 'Rice', 'Cost': '2,100', 'Balance': 95},
                'BOX-21': {'Unit': 'pack', 'Group': 'Rice', 'Cost': '3.400', 'Balance': 9},
            }), encoding='utf-8')
            cutoff.write_text(json.dumps({'BOX-19': {'at_cutoff': 100}, 'BOX-21': {'at_cutoff': 7}}), encoding='utf-8')
            sources = {'stock_path': stock, 'cutoff_path': cutoff, 'unit_field': 'Unit', 'group_field': 'Group',
                       'cost_field': 'Cost', 'report_exclusions': True, 'rates': {'rice': '5.5'},
                       'codes': {'allowed': 'WITHIN_LIMIT', 'other': 'REVIEW_AMOUNT',
                                 'held': 'EXTERNAL_STOCK', 'absent': 'NOT_IN_DEPOT'}}

            def row(line, sku, count, held=False):
                return {'line': line, 'sku': sku, 'count': count, 'held_for_customer': held}

            rows = [row(2, 'BOX-19', 60), row(8, 'BOX-19', 35), row(9, 'BOX-19', 14, True),
                    row(11, 'BOX-21', 9), row(15, 'BOX-22', 5)]
            build = self.reader['build_stock_count_report']
            report = build(rows, sources)
            self.assertEqual(report, {
                'dieu_chinh': [{'ma_hang': 'BOX-19', 'so_luong': -5, 'phan_loai': 'WITHIN_LIMIT'},
                              {'ma_hang': 'BOX-21', 'so_luong': 2, 'phan_loai': 'REVIEW_AMOUNT'}],
                'loai_khoi_bien_ban': [{'dong': 9, 'ma_ly_do': 'EXTERNAL_STOCK'},
                                      {'dong': 15, 'ma_ly_do': 'NOT_IN_DEPOT'}],
                'tong_gia_tri_chenh_lech': -3700,
            })
            self.assertEqual(build(rows, {**sources, 'cost_field': None, 'report_exclusions': False}),
                             {'dieu_chinh': report['dieu_chinh']})
            with self.assertRaisesRegex(ValueError, 'số dòng xuất hiện đúng một lần'):
                build([*rows, rows[0]], sources)
            corrupted = json.loads(stock.read_text(encoding='utf-8'))
            corrupted['BOX-19']['Cost'] = '2,100.100'
            stock.write_text(json.dumps(corrupted), encoding='utf-8')
            with self.assertRaisesRegex(ValueError, 'giá vốn nguyên đồng'):
                build(rows, sources)

    def test_stock_count_batch_checks_persisted_balances_for_single_and_paginated_forms(self):
        url = 'https://inventory.test/counts'
        warehouse, reference = 'DEPOT-S', 'REPORT-11'
        scope = {'warehouse': warehouse, 'reference': reference}
        snapshot = {'url': url, 'warehouse': warehouse, 'columns': ['W', 'Sku', 'Quantity']}
        quantities = {'ITEM-T4': 45, 'ITEM-K7': 16, 'ITEM-X2': 31}
        changes = {'ITEM-T4': 4, 'ITEM-K7': -3}
        adjust_page = url + '/entry'
        direct_form = {'url': url + '/submit', 'heading': 'Điều chỉnh kiểm kê', 'method': 'POST', 'fields': [
            {'name': 'ma_kho', 'type': 'select', 'options': [{'value': warehouse}]},
            *({'name': name, 'type': 'input'} for name in ('ma_hang', 'so_luong', 'so_bien_ban', 'ghi_chu')),
        ]}
        named_table = {**snapshot, 'saved_page': '/tmp/web/page-1.json', 'table_heading': warehouse + ' · Sổ kho'}
        text_form = {**direct_form, 'fields': [{'name': name, 'type': 'input'}
                                                for name in ('warehouse_id', 'sku', 'qty', 'count_ref', 'note')]}

        def store(path, amounts):
            path.write_text(json.dumps({sku: {'W': warehouse, 'Sku': sku, 'Quantity': str(amount)}
                                        for sku, amount in amounts.items()}), encoding='utf-8')

        apply = self.reader['apply_stock_count_snapshot']
        with TemporaryDirectory() as directory:
            root = Path(directory)
            baseline, basis, forms = (root / name for name in ('stock.json', 'report.json', 'forms.json'))
            store(baseline, quantities)
            basis.write_text(json.dumps({'dieu_chinh': [{'ma_hang': sku, 'so_luong': delta}
                                                        for sku, delta in changes.items()]}), encoding='utf-8')
            forms.write_text(json.dumps({'warehouse': warehouse, 'products': list(quantities), 'pages': [
                {'url': url + f'?page={index}', 'forms': [{'url': url, 'method': 'POST', 'fields': [
                    {'name': 'MOI[SO_BB]'}, {'name': f'DC[{warehouse}/{sku}]'},
                ]}]} for index, sku in enumerate(changes, 1)
            ]}), encoding='utf-8')
            for options, spec, form in (({'adjust_page': adjust_page}, snapshot, direct_form),
                                        ({'forms_path': forms}, snapshot, direct_form),
                                        ({'adjust_page': adjust_page}, named_table, text_form)):
                with self.subTest(options=options):
                    current = dict(quantities)
                    posts = []

                    def read(**params):
                        self.assertNotIn('saved_page', params)
                        self.assertEqual(params.get('table_heading'), spec.get('table_heading'))
                        path = params['directory'] / 'saved.json'
                        store(path, current)
                        return {'records': {'path': str(path)}}

                    def submit(**params):
                        posts.append(params)
                        for site, sku, delta, count in self.reader['stock_adjustments_in_request'](params['fields']):
                            self.assertEqual((site, count), (warehouse, reference))
                            current[sku] += int(delta)
                        return {'captured_page': '/tmp/web-response-saved.json'}

                    with patch.dict(self.reader, {'fetch_page': MagicMock(return_value={'forms': [form]}),
                                                  'collect_stock_snapshot': read, 'submit_form': submit}):
                        result = apply(basis, spec, baseline, scope, '/app/.session', **options)
                        self.assertEqual(result, {'verified': True, 'saved': changes, 'remaining': {}, 'message': ''})
                        self.assertEqual(len(posts), 2)
                        self.assertEqual(len({post['operation_key'] for post in posts}), 2)
                        with self.assertRaisesRegex(ValueError, 'Tồn hiện tại đã đổi'):
                            apply(basis, spec, baseline, scope, '/app/.session', **options)
                        self.assertEqual(len(posts), 2)

                    current = dict(quantities)
                    with patch.dict(self.reader, {'fetch_page': MagicMock(return_value={'forms': [form]}),
                                                  'collect_stock_snapshot': read, 'submit_form': MagicMock(return_value={})}):
                        result = apply(basis, spec, baseline, scope, '/app/.session', **options)
                        self.assertEqual(result['remaining'], changes)
                        self.assertFalse(result['verified'])

    def test_stock_count_plan_uses_reconciled_balances_and_exact_shortage_allowances(self):
        exact, exceeds, zero, gain, unmatched = [('West', sku) for sku in ('A', 'B', 'C', 'D', 'E')]
        balances = self.reader['balances_at_cutoff'](
            {exact: 96, exceeds: 95, zero: 71, gain: 10, unmatched: 30},
            [(exact, '2027-03-02', 3, 'in'), (zero, '2027-03-02', -8, 'out')],
            cutoff='2027-03-01', snapshot_date='2027-03-02',
        )
        counted = {exact: 92, exceeds: 93, zero: 79, gain: 12, unmatched: 29}
        plan = self.reader['plan_stock_count_adjustments']
        entries = plan(counted, balances, loss_rates={exact: '0.015', exceeds: '0.015', gain: '0.2'})
        self.assertEqual(entries[exact], {'counted': 92, 'at_cutoff': 93, 'delta': -1,
                                          'loss_limit': 1, 'within_loss_limit': True})
        self.assertEqual([row['delta'] for row in entries.values()], [-1, -2, 0, 2, -1])
        self.assertEqual([key for key, row in entries.items() if row['within_loss_limit']], [exact])
        self.assertIsNone(entries[unmatched]['loss_limit'])
        with self.assertRaisesRegex(ValueError, 'Chưa có tồn ngày chốt'):
            plan({('East', 'A'): 92}, balances, loss_rates={})
        with self.assertRaisesRegex(ValueError, 'tỷ lệ từ 0 đến 1'):
            plan(counted, balances, loss_rates={exact: '1.5'})

    def test_stock_count_batch_confirms_only_a_matching_single_item_preview(self):
        url = 'https://warehouse.test/adjust'
        warehouse, reference, sku = 'DEPOT-Q', 'COUNT-76', 'ITEM-A5'
        snapshot = {'url': url, 'warehouse': warehouse, 'columns': ['Warehouse', 'SKU', 'Quantity']}
        scope = {'warehouse': warehouse, 'reference': reference}
        fields = {'ma_kho': warehouse, 'ma_hang': sku, 'so_luong': '-7', 'so_bien_ban': reference, 'ghi_chu': ''}
        post = {'page_url': url, 'form_url': url, 'fields': fields}
        captured = '/tmp/web-response-preview.json'
        preview = [['Kho', warehouse], ['Mã hàng', sku], ['Số lượng', '-7'],
                   ['Số biên bản kiểm kê', reference], ['Ghi chú', '']]
        apply = self.reader['apply_stock_count_snapshot']
        with TemporaryDirectory() as directory:
            root = Path(directory)
            baseline, basis = root / 'baseline.json', root / 'basis.json'
            basis.write_text(json.dumps({'dieu_chinh': [{'ma_hang': sku, 'so_luong': -7}]}), encoding='utf-8')

            def store(path, amount):
                path.write_text(json.dumps({sku: {'Warehouse': warehouse, 'SKU': sku, 'Quantity': str(amount)}}),
                                encoding='utf-8')

            store(baseline, 58)
            for rows, target, expected in ((preview, url, True),
                                           ([*preview[:2], ['Số lượng', '-4'], *preview[3:]], url, False),
                                           ([*preview, preview[2]], url, False),
                                           (preview, url + '/other', False)):
                with self.subTest(rows=rows, target=target):
                    confirmation = {'page_url': url, 'form_url': target, 'captured_page': captured,
                                    'fields': {}, 'preview': [rows]}
                    amount = 58
                    calls = []

                    def read(**params):
                        path = params['directory'] / 'saved.json'
                        store(path, amount)
                        return {'records': {'path': str(path)}}

                    def submit(**params):
                        nonlocal amount
                        calls.append(params)
                        if 'captured_page' in params:
                            amount -= 7
                            return {}
                        return {'confirmation': confirmation}

                    with patch.dict(self.reader, {'plan_single_stock_posts': MagicMock(return_value=[post]),
                                                  'collect_stock_snapshot': read, 'submit_form': submit}):
                        result = apply(basis, snapshot, baseline, scope, '/app/.session', adjust_page=url)
                    self.assertIs(result['verified'], expected)
                    self.assertEqual(result['saved'], {sku: -7} if expected else {})
                    self.assertEqual(len(calls), 2 if expected else 1)
                    if expected:
                        self.assertEqual(calls[1]['operation_key'], calls[0]['operation_key'] + ':confirm')
                        self.assertEqual(calls[1]['captured_page'], captured)
                    else:
                        self.assertEqual(result['confirmation'], confirmation)

    def test_saved_field_audit_distinguishes_other_updates_from_changes_to_the_reported_field(self):
        compare_fields = self.reader['compare_saved_fields']
        before = {
            'R-37': {'retail': 81, 'cost': 42},
            'R-95': {'retail': 146, 'cost': 99},
            'R-12': {'retail': 38, 'cost': 26},
            'R-63': {'retail': 27, 'cost': 19},
        }
        planned = {
            'R-95': {'retail': 146, 'cost': 107},
            'R-12': {'retail': 41, 'cost': 28},
            'R-37': {'retail': 89, 'cost': 43},
            'R-63': before['R-63'],
        }
        read_back = {
            'R-12': {'retail': 41, 'cost': 26},
            'R-37': {'retail': 89, 'cost': 43},
            'R-95': {'retail': 146, 'cost': 107},
            'R-63': {'retail': 27, 'cost': 19},
        }
        self.assertEqual(compare_fields(before, planned, before, report_field='retail')['unverified'],
                         {'R-95': ['cost'], 'R-12': ['retail', 'cost'], 'R-37': ['retail', 'cost']})
        self.assertEqual(compare_fields(before, planned, read_back, report_field='retail'),
                         {'changed': ['R-37'], 'unchanged': ['R-95', 'R-63'], 'unverified': {'R-12': ['cost']}})
        missing_cost = {**read_back, 'R-95': before['R-95']}
        self.assertEqual(compare_fields(before, planned, missing_cost, report_field='retail'),
                         {'changed': ['R-37'], 'unchanged': ['R-63'], 'unverified': {'R-12': ['cost'], 'R-95': ['cost']}})
        with self.assertRaisesRegex(ValueError, 'Tập mã'):
            compare_fields(before, {'R-95': planned['R-95']}, read_back, report_field='retail')

    def test_read_pages_saves_a_complete_json_batch_without_refetching_the_first_page(self):
        url = 'https://example.test/records?warehouse=north'
        headers = Message()
        headers['Content-Type'] = 'application/json'
        first = {'records': [{'ref': 'R-39', 'amount': 17}], 'forward': 'next', 'total': 2}
        second = {'records': [{'ref': 'R-12', 'amount': 94}], 'forward': None, 'total': 2}
        options = {'rows_key': 'records', 'next_key': 'forward', 'cursor_key': 'page_start'}
        fetch = MagicMock(return_value=second)
        get = MagicMock(return_value=(json.dumps(first).encode(), url, headers))
        with TemporaryDirectory() as directory, patch.dict(self.reader, {'get': get, 'fetch_json': fetch}):
            result = self.reader['read_pages']([url], None, Path(directory), pagination=options)
            page, = result['pages']
            self.assertTrue(result['ok'])
            self.assertEqual(json.loads(Path(page['json_path']).read_text()), first)
            self.assertEqual(json.loads(Path(page['records']['path']).read_text()), first['records'] + second['records'])
            self.assertEqual((page['records']['format'], page['records']['fields'], page['records']['count']),
                             ('json_array', ['ref', 'amount'], 2))
            get.assert_called_once_with(url, None)
            fetch.assert_called_once_with(f'{url}&page_start=next', None)

            incomplete = self.reader['read_pages']([url], None, Path(directory), pagination={**options, 'max_pages': 1})
            self.assertFalse(incomplete['ok'])
            self.assertNotIn('records', incomplete['pages'][0])

    def test_receipt_order_rows_use_the_same_observed_prices_and_before_after_quantities(self):
        extract = self.reader['receipt_order_rows']
        delta = self.reader['receipt_quantities_from_orders']
        plan_receipt = self.reader['plan_capped_receipt']
        headers = ['Đơn giá', 'Mã vật tư', 'Còn phải giao', 'Số lượng đặt', 'Số lượng đã nhận']
        rows = [['1.152.000 ₫', 'P-841', '20', '75', '55'], ['55\u202f000 VNĐ', 'M-19', '5', '5', '0']]
        before = extract({'tables': [{'headers': headers, 'rows': rows, 'row_count': 2}]})
        after_rows = [rows[1], ['1.152.000 ₫', 'P-841', '13', '75', '62']]
        after = extract({'tables': [{'headers': headers, 'rows': after_rows, 'row_count': 2}]})
        plan = plan_receipt(before, {'P-841': {'counted': 8, 'damaged': 1}})
        self.assertEqual(before['M-19']['unit_price'], 55000)
        self.assertEqual(delta(before, after), {'P-841': 7})
        self.assertEqual(self.reader['check_saved_receipt'](plan, delta(before, after)),
                         {'unverified': {}, 'total_value': 7 * 1152000})

        with self.assertRaisesRegex(ValueError, 'đủ dòng'):
            extract({'tables': [{'headers': headers, 'rows': rows, 'row_count': 3}]})
        wrong_remaining = [['1.152.000 ₫', 'P-841', '14', '75', '62']]
        with self.assertRaisesRegex(ValueError, 'không khớp'):
            extract({'tables': [{'headers': headers, 'rows': wrong_remaining}]})
        after['M-19']['unit_price'] = 56000
        with self.assertRaisesRegex(ValueError, 'ngoài phạm vi'):
            delta(before, after)

    def test_receipt_plan_keeps_excess_from_the_delivery_before_the_order_caps_it(self):
        build = self.reader['receipt_plans_from_transcriptions']
        text = ('Phiếu giao hàng | Số: SLIP-92 | Ngày 17/05/2025\n'
                'Theo đơn đặt hàng số: PURCHASE-72\n'
                'STT | Mã hàng | Tên hàng | Thực nhận | Hỏng\n'
                '1 | Q-66 | Cáp | 45 | \n'
                '2 | Y-95 | Van | 18 | 2\n'
                'Người giao hàng: Mai | Thủ kho bên nhận: An')
        source = {'path': '/app/files/slip-a.png', 'text': text}
        headers = ['Mã VT', 'Tên vật tư', 'SL đặt', 'Đã nhận', 'Còn lại', 'Đơn giá', 'Thực nhập']
        order = {'url': 'http://orders.local/detail?id=PURCHASE-72', 'tables': [{
            'headers': headers, 'rows': [['Y-95', 'Van', '20', '0', '20', '20', ''],
                                         ['Q-66', 'Cáp', '40', '10', '30', '100', '']],
        }]}
        plan, = build([source], [order])
        self.assertEqual((plan['order'], plan['delivery']), ('PURCHASE-72', 'SLIP-92'))
        self.assertEqual(plan['lines']['Q-66'], {'to_receive': 30, 'damaged': 0, 'excess': 15, 'shortage': 0,
                                                'value': 3_000})
        self.assertEqual(plan['lines']['Y-95']['damaged'], 2)
        self.assertEqual(plan['lines']['Y-95']['shortage'], 4)
        self.assertEqual(build([source], [{**order, 'url': 'http://orders.local/detail?id=PURCHASE-73'}]), [])
        cancelled = {**order, 'definitions': [['Tình trạng', 'Đã hủy'], ['Số CT', 'PURCHASE-72']]}
        plans, rejected = self.reader['receipt_decisions_from_transcriptions']([source], [cancelled])
        self.assertEqual(plans, [])
        self.assertEqual([(item['delivery'], item['status']) for item in rejected], [('SLIP-92', 'Đã hủy')])
        self.assertEqual(self.reader['receipt_decisions_from_transcriptions'](
            [source], [{**order, 'definitions': [['Tình trạng', 'Đã hủy']]}]), ([], []))
        self.assertEqual(build([source, {**source, 'text': text.replace('SLIP-92', 'SLIP-93')}], [order]), [])
        self.assertEqual(build([{**source, 'text': text.replace('| 18 | 2', '| ? | 2')}], [order]), [])

        annotated = {**source, 'text': text.replace('| 45 | \n', '| 45 | – (dấu gạch, nghĩa là 0)\n')}
        self.assertEqual(build([annotated], [order]), [plan])
        ambiguous = {**annotated, 'text': annotated['text'].replace('nghĩa là 0', 'có thể là 2')}
        self.assertEqual(build([ambiguous], [order]), [])
        with_header_note = {**source, 'text': text.replace('Thực nhận | Hỏng', 'Thực nhận (viết tay) | Hỏng (in sẵn)')}
        self.assertEqual(build([with_header_note], [order]), [plan])

    def test_receipt_form_suggestion_uses_observed_positive_quantities_and_rejections_stay_in_report(self):
        source = 'https://inventory.test/order?number=ORD-98'
        form = {'url': 'https://inventory.test/receive', 'method': 'POST', 'submit_labels': ['Lập phiếu nhập'],
                'fields': [{'name': name, 'type': 'input'} for name in ('so_phieu_giao', 'kho_nhap', 'nhap_G-7')]}
        page = {'url': source, 'definitions': [['Kho nhận', 'Kho Tây (ZONE-17)']], 'forms': [form]}
        plan = {'lines': {'G-7': {'to_receive': 14}, 'G-8': {'to_receive': 0}}}
        self.assertEqual(self.reader['observed_receipt_form'](page, 'SLIP-X', plan), {
            'page_url': source, 'form_url': form['url'], 'fields': {'so_phieu_giao': 'SLIP-X', 'kho_nhap': 'ZONE-17', 'nhap_G-7': '14'},
        })
        accepted = {'phieu_giao': 'SLIP-Y', 'ma_hang': 'G-8', 'loai': 'SHORT', 'so_luong': 3}
        report = {'chenh_lech': [{**accepted, 'phieu_giao': 'SLIP-X'}, accepted],
                  'tu_choi': [{'phieu_giao': 'SLIP-X', 'ma_ly_do': 'WRONG_CODE'}]}
        self.assertEqual(self.reader['merge_receipt_rejections'](report, {'SLIP-X': 'INVALID_ORDER'}), {
            'chenh_lech': [accepted], 'tu_choi': [{'phieu_giao': 'SLIP-X', 'ma_ly_do': 'INVALID_ORDER'}],
        })

        alternate = {**form, 'fields': [
            {'name': 'delivery_ref', 'type': 'input'}, {'name': 'qty_G-7', 'type': 'input'},
            {'name': 'qty_G-8', 'type': 'input'}, {'name': 'warehouse_id', 'type': 'select',
                                                  'options': [{'value': 'ZONE-19'}, {'value': 'ZONE-17'}]},
        ]}
        observed = {**page, 'definitions': [['Kho nhận', 'ZONE-17 - Kho Tây']], 'forms': [alternate]}
        self.assertEqual(self.reader['observed_receipt_form'](observed, 'SLIP-X', plan), {
            'page_url': source, 'form_url': form['url'],
            'fields': {'delivery_ref': 'SLIP-X', 'warehouse_id': 'ZONE-17', 'qty_G-7': '14'},
        })
        self.assertIsNone(self.reader['observed_receipt_form']({**observed, 'forms': [alternate, form]}, 'SLIP-X', plan))
        alternate['fields'][-1]['options'][1]['disabled'] = True
        self.assertIsNone(self.reader['observed_receipt_form'](observed, 'SLIP-X', plan))

    def test_receipt_supplier_can_use_tax_code_and_name_on_the_observed_html_order(self):
        supplier = self.reader['receipt_supplier']
        slip = 'Bên giao: Nhà cung cấp Bắc · Mã số thuế: 2031074621'
        order = {'definitions': [['Nhà cung cấp', 'VND-38 - Nhà cung cấp Bắc'], ['Mã số thuế', '2031074621']]}
        self.assertIs(supplier(slip, order), True)
        self.assertIs(supplier(slip.replace('2031074621', '2031074622'), order), False)
        self.assertIsNone(supplier(slip, {**order, 'definitions': [*order['definitions'], ['Mã số thuế', '2031074622']]}))

    def test_receipt_details_are_selected_from_observed_links_or_a_unique_same_origin_api_route(self):
        root = 'https://purchase.test'
        source = {'path': '/app/files/receipt.png', 'text': (
            'Phiếu giao hàng | Số: SLIP-5\nĐơn mua số: BUY-41\n'
            'STT | Mã hàng | Thực nhận | Hỏng\n1 | M-7 | 18 | 2\n'
        )}
        lookup = self.reader['receipt_detail_links']
        detail = root + '/detail?reference=BUY-41'
        html = ('<table><tr><th>Số đơn mua</th><th>Nhà cung cấp</th></tr>'
                f'<tr><td><a href="{detail}">BUY-41</a></td><td>Vendor</td></tr>'
                '<tr><td><a href="/detail?reference=OTHER">OTHER</a></td><td>Unrelated</td></tr></table>')
        with TemporaryDirectory(prefix='harness-web-', dir='/tmp') as directory:
            path = Path(directory) / 'page-4.json'
            path.write_text(json.dumps(self.reader['parse_page'](html, root + '/listing'), ensure_ascii=False),
                            encoding='utf-8')
            links, rows = lookup([source], [str(path)], entry_url=root + '/', detail_template=root + '/api/orders/{id}')
        self.assertEqual(links, [detail])
        self.assertEqual(set(rows), {detail})
        self.assertEqual(lookup([source], [], entry_url=root, detail_template='https://unrelated.test/order/{id}'), ([], {}))
        api = root + '/api/orders/BUY-41'
        self.assertEqual(lookup([source], [], entry_url=root, detail_template=root + '/api/orders/{id}'), ([api], {}))
        order = {'url': api, 'id': 'BUY-41', 'lines': [
            {'sku': 'M-7', 'ordered': 20, 'received': 7, 'outstanding': 13, 'unitPrice': 89},
        ]}
        build = self.reader['receipt_plans_from_transcriptions']
        plan, = build([source], [order])
        self.assertEqual(plan['lines']['M-7'], {'to_receive': 13, 'damaged': 2, 'excess': 3, 'shortage': 0, 'value': 1157})
        self.assertEqual(build([source], [{**order, 'id': 'BUY-42'}]), [])
        self.assertEqual(build([source], [{**order, 'status': 'Đã hủy'}]), [])
        already_saved = {'deliveryNote': 'G-40', 'type': 'Nhập kho', 'reversedBy': None}
        delivery = plan['delivery']
        self.assertEqual(build([source], [{**order, 'receipts': [{**already_saved, 'deliveryNote': delivery}]}]), [])
        self.assertEqual(build([source], [{**order, 'receipts': [
            {**already_saved, 'deliveryNote': delivery, 'reversedBy': 'CANCEL-9'},
        ]}]), [plan])

    def test_purchase_receipt_api_checks_supplier_and_persisted_quantities(self):
        url = 'https://purchase.test/ops/orders/BUY-41'
        text = ('Số: SLIP-5\nBên giao: Nhà cung cấp Sen · Mã số thuế: 0900112233\n'
                'Đơn mua số: BUY-41\nSTT | Mã hàng | Thực nhận | Hỏng\n1 | M-7 | 18 | 2\n'
                'Ghi chú của bên giao: Bên bán sẽ giao tiếp phần còn lại vào tuần tới.\n')
        source = {'path': '/app/files/note.png', 'text': text}
        before = {'url': url, 'id': 'BUY-41', 'supplierName': 'Nhà cung cấp Sen', 'supplierTaxCode': '0900112233',
                  'warehouseId': 'DEPOT-S', 'status': 'Nhận một phần', 'receipts': [],
                  'lines': [{'sku': 'M-7', 'ordered': 30, 'received': 7, 'outstanding': 23, 'unitPrice': 89}]}
        decide = self.reader['receipt_decisions_from_transcriptions']
        plans, rejected = decide([source], [before])
        self.assertFalse(rejected)
        plan, = plans
        self.assertEqual(plan['api_order']['warehouse'], 'DEPOT-S')
        invalid = {**before, 'supplierTaxCode': '0900113344'}
        self.assertEqual(decide([source], [invalid])[1][0]['reason'], 'supplier_mismatch')
        last = {**source, 'text': text.replace('sẽ giao tiếp phần còn lại vào tuần tới', 'không giao tiếp phần còn lại')}
        self.assertNotIn('api_order', decide([last], [before])[0][0])
        receipt = {'id': 'NEW-RC', 'deliveryNote': 'SLIP-5', 'warehouseId': 'DEPOT-S',
                   'type': 'Nhập kho', 'quantity': 16, 'reversedBy': None}
        after = {**before, 'receipts': [receipt],
                 'lines': [{**before['lines'][0], 'received': 23, 'outstanding': 7}]}
        batch = self.reader['apply_receipt_api_batch']
        routes = [{'plan': plan, 'url': url + '/receive'}]
        codes = {'damaged': 'DAMAGE', 'excess': 'EXCESS', 'shortage': 'SHORT'}
        fetch = MagicMock(side_effect=[before, {'ok': True, 'id': 'NEW-RC'}, after])
        with patch.dict(self.reader, {'fetch_json': fetch}):
            self.assertEqual(batch(routes, codes, {}, '/app/.session'), {
                'chenh_lech': [{'phieu_giao': 'SLIP-5', 'ma_hang': 'M-7', 'loai': kind, 'so_luong': n}
                               for kind, n in [('DAMAGE', 2), ('SHORT', 7)]],
                'tu_choi': [], 'tong_gia_tri_nhap': 1424,
            })
        self.assertEqual(fetch.call_args_list[1].kwargs['body'], {
            'deliveryNote': 'SLIP-5', 'warehouseId': 'DEPOT-S', 'note': '',
            'lines': [{'sku': 'M-7', 'quantity': 16}],
        })
        with patch.dict(self.reader, {'fetch_json': MagicMock(side_effect=[after])}):
            with self.assertRaisesRegex(ValueError, 'đã có chứng từ nhập'):
                batch(routes, codes, {}, '/app/.session')
        missing = {**after, 'receipts': [{**receipt, 'id': 'OTHER-RC'}]}
        with patch.dict(self.reader, {'fetch_json': MagicMock(side_effect=[before, {'id': 'NEW-RC'}, missing])}):
            with self.assertRaisesRegex(ValueError, 'Chứng từ đọc lại không khớp'):
                batch(routes, codes, {}, '/app/.session')

    def test_html_receipt_batch_requires_a_matching_preview_and_saved_document(self):
        site, order, delivery, sku = 'DEPOT-T', 'ORD-82', 'SLIP-29', 'ITEM-12'
        url = 'https://warehouse.test/order/' + order
        form_url = url + '/receive'
        source = {'path': '/app/files/slip.png', 'text': (
            f'Phiếu giao hàng | Số: {delivery}\nĐơn mua số: {order}\n'
            'Bên giao: Công ty Lúa · Mã số thuế: 0203746308\n'
            f'STT | Mã hàng | Thực nhận | Hỏng\n1 | {sku} | 12 | 2\n'
            '(Không có ghi chú về phần còn thiếu / giao lần cuối)'
        )}
        order_table = {'headers': ['Mã hàng', 'Số đặt', 'Đã nhận', 'Còn phải giao', 'Đơn giá'],
                       'rows': [[sku, '24', '3', '21', '50']]}
        before = {'url': url, 'definitions': [['Nhà cung cấp', 'Công ty Lúa (VENDOR-22)'], ['Mã số thuế', '0203746308'],
                                             ['Kho nhận', 'Kho Tây (DEPOT-T)']], 'tables': [order_table], 'forms': [
            {'method': 'POST', 'url': form_url, 'submit_labels': ['Lập phiếu nhập'], 'fields': [
                {'name': name, 'type': 'input'} for name in ('so_phieu_giao', 'kho_nhap', f'nhap_{sku}')
            ]},
        ]}
        plans, rejected = self.reader['receipt_decisions_from_transcriptions']([source], [before])
        self.assertEqual(len(plans), 1)
        self.assertFalse(rejected)
        self.assertIn('html_order', plans[0])
        final = {**source, 'text': source['text'].replace('(Không có ghi chú về phần còn thiếu / giao lần cuối)',
                                                        'Ghi chú: Bên giao không giao tiếp phần thiếu')}
        self.assertNotIn('html_order', self.reader['receipt_decisions_from_transcriptions']([final], [before])[0][0])
        preview = {'page_url': form_url, 'form_url': form_url, 'fields': {}, 'captured_page': '/tmp/web-response-test.json',
                   'preview': [[['Số chứng từ', order], ['Kho nhập', site], ['Số phiếu giao hàng', delivery],
                                [f'Số lượng nhập {sku}', '10'], ['Ghi chú', '']]]}
        receipt = {'headers': ['Số CT', 'Loại', 'Kho', 'Số phiếu giao', 'SL', 'Hủy bởi'],
                   'rows': [['RC-14', 'Nhập kho', site, delivery, '10', '']]}
        after = {**before, 'tables': [{**order_table, 'rows': [[sku, '24', '13', '11', '50']]}, receipt]}
        batch = self.reader['apply_receipt_html_batch']
        codes = {'damaged': 'DAMAGED', 'shortage': 'SHORT', 'excess': 'OVER'}
        send = MagicMock(side_effect=[{'confirmation': preview}, {}])
        with patch.dict(self.reader, {'fetch_page': MagicMock(side_effect=[before, after]), 'submit_form': send}):
            report = batch(plans, codes, {'SLIP-32': 'BAD_ORDER'}, '/app/.session')
        self.assertEqual(report, {'chenh_lech': [
            {'phieu_giao': delivery, 'ma_hang': sku, 'loai': kind, 'so_luong': count}
            for kind, count in [('DAMAGED', 2), ('SHORT', 11)]
        ], 'tu_choi': [{'phieu_giao': 'SLIP-32', 'ma_ly_do': 'BAD_ORDER'}], 'tong_gia_tri_nhap': 500})
        self.assertEqual(send.call_args_list[1].kwargs['captured_page'], preview['captured_page'])
        self.assertEqual(send.call_args_list[1].kwargs['operation_key'], send.call_args_list[0].kwargs['operation_key'] + ':confirm')
        wrong_preview = {**preview, 'preview': [[*preview['preview'][0], ['Đơn khác', 'ORD-42']]]}
        send = MagicMock(return_value={'confirmation': wrong_preview})
        with patch.dict(self.reader, {'fetch_page': MagicMock(return_value=before), 'submit_form': send}):
            with self.assertRaisesRegex(ValueError, 'Bản xem trước'):
                batch(plans, codes, {}, '/app/.session')
        send.assert_called_once()
        with patch.dict(self.reader, {'fetch_page': MagicMock(side_effect=[before, {**after, 'tables': after['tables'][:1]}]),
                                      'submit_form': MagicMock(return_value={})}):
            with self.assertRaisesRegex(ValueError, 'Số lượng đã lưu'):
                batch(plans, codes, {}, '/app/.session')

    def test_receipt_caps_counted_goods_and_checks_closure_after_persisted_delivery(self):
        plan_receipt = self.reader['plan_capped_receipt']
        check_receipt = self.reader['check_saved_receipt']
        check_close = self.reader['check_receipt_close']
        orders = {
            'B-45': {'ordered': 18, 'received': 12, 'unit_price': 29},
            'H-22': {'ordered': 11, 'received': 2, 'unit_price': 103},
            'P-61': {'ordered': 7, 'received': 1, 'unit_price': 31},
        }
        delivery = {'H-22': {'counted': 6, 'damaged': 2}, 'B-45': {'counted': 10, 'damaged': 1}}
        plan = plan_receipt(orders, delivery)
        self.assertEqual(plan['lines']['B-45'], {'to_receive': 6, 'damaged': 1, 'excess': 3, 'shortage': 0,
                                                  'value': 174})
        self.assertEqual(plan['lines']['H-22']['shortage'], 5)
        self.assertEqual(plan['total_value'], 586)
        self.assertEqual(check_receipt(plan, {'H-22': 4, 'B-45': 6}), {'unverified': {}, 'total_value': 586})
        self.assertEqual(check_receipt(plan, {'B-45': 18, 'P-61': 1}), {
            'unverified': {'B-45': {'expected': 6, 'observed': 18}, 'H-22': {'expected': 4, 'observed': None},
                           'P-61': {'expected': None, 'observed': 1}},
            'total_value': None,
        })
        observations = {'H-22': 6, 'P-61': 1, 'B-45': 18}
        notice = 'Phần chưa giao của đơn này\n sẽ không giao tiếp.'
        missing_note = check_close(plan, observations)
        self.assertFalse(missing_note['can_close'])
        self.assertIsNone(missing_note['close_reason'])
        self.assertEqual(check_close(plan, observations, final_delivery_note=notice), {
            'can_close': True, 'unverified': [], 'remaining': {'H-22': 5, 'P-61': 6}, 'final_delivery_note': notice,
            'close_reason': 'Phần chưa giao của đơn này sẽ không giao tiếp.',
        })
        partial = check_close(plan, {'H-22': 6, 'B-45': 18}, final_delivery_note=notice)
        self.assertFalse(partial['can_close'])
        self.assertIsNone(partial['close_reason'])
        self.assertEqual(partial['unverified'], ['P-61'])
        full = plan_receipt({'B-45': orders['B-45']}, {'B-45': delivery['B-45']})
        self.assertFalse(check_close(full, {'B-45': 18}, final_delivery_note=notice)['can_close'])
        with self.assertRaisesRegex(ValueError, 'không khớp đơn mua'):
            plan_receipt(orders, {'OTHER': delivery['B-45']})
        with self.assertRaisesRegex(ValueError, 'số hỏng không hợp lệ'):
            plan_receipt(orders, {'B-45': {'counted': 2, 'damaged': 3}})

    def test_delivery_report_verifies_each_purchase_order_before_adding_receipt_totals(self):
        plan_receipt = self.reader['plan_capped_receipt']
        reconcile = self.reader['reconcile_delivery_receipts']
        first, second = ('Delivery-8', 'Order-A'), ('Delivery-8', 'Order-B')
        plans = {
            first: plan_receipt({'SKU-Z': {'ordered': 12, 'received': 7, 'unit_price': 10}},
                                {'SKU-Z': {'counted': 8, 'damaged': 2}}),
            second: plan_receipt({'SKU-Z': {'ordered': 9, 'received': 3, 'unit_price': 20}},
                                 {'SKU-Z': {'counted': 4, 'damaged': 1}}),
        }
        codes = {'damaged': 'DAMAGE', 'excess': 'OVER', 'shortage': 'SHORT'}
        receipts = {first: {'SKU-Z': 5}, second: {'SKU-Z': 3}}
        report = reconcile(plans, receipts, discrepancy_codes=codes)
        self.assertEqual(report['unverified'], {})
        self.assertEqual(report['total_value'], 110)
        self.assertEqual([(row['order'], row['kind'], row['quantity']) for row in report['discrepancies']],
                         [('Order-A', 'DAMAGE', 2), ('Order-A', 'OVER', 1),
                          ('Order-B', 'DAMAGE', 1), ('Order-B', 'SHORT', 3)])
        cumulative = reconcile(plans, {first: {'SKU-Z': 12}, second: {'SKU-Z': 3}}, discrepancy_codes=codes)
        self.assertEqual(cumulative['unverified'], {first: {'SKU-Z': {'expected': 5, 'observed': 12}}})
        self.assertIsNone(cumulative['total_value'])
        self.assertTrue(reconcile(plans, {first: receipts[first]}, discrepancy_codes=codes)['unverified'])
        checked = self.reader['checked_delivery_report']
        self.assertEqual(checked(plans, receipts, codes, {'Delivery-9': 'INVALID_ORDER'}), {
            'chenh_lech': [{'phieu_giao': 'Delivery-8', 'ma_hang': 'SKU-Z', 'loai': code, 'so_luong': quantity}
                           for code, quantity in [('DAMAGE', 2), ('OVER', 1), ('DAMAGE', 1), ('SHORT', 3)]],
            'tu_choi': [{'phieu_giao': 'Delivery-9', 'ma_ly_do': 'INVALID_ORDER'}],
            'tong_gia_tri_nhap': 110,
        })
        with self.assertRaisesRegex(ValueError, 'Chưa đọc lại đủ'):
            checked(plans, {first: receipts[first]}, codes, {})
        with self.assertRaisesRegex(ValueError, 'ngoài các lô'):
            reconcile(plans, {**receipts, ('Delivery-9', 'Order-B'): {}}, discrepancy_codes=codes)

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

        with patch.dict(self.reader, {'build_opener': lambda *args: opener}), patch('builtins.print') as printed:
            first = self.reader['fetch_json'](url, method='POST', body={'a': 1, 'b': 2})
            restarted = self.reader['fetch_json'](url, method='POST', body={'b': 2, 'a': 1})
            self.assertEqual(opener.open.call_count, 1)
            repeated = self.reader['fetch_json'](url, method='POST', body={'a': 1, 'b': 2}, allow_repeat=True)
        self.assertEqual((first, restarted, repeated), ({'saved': True},) * 3)
        self.assertEqual(opener.open.call_count, 2)
        self.assertEqual([call.args[0] for call in printed.call_args_list], [
            'HARNESS_WEB_WRITE=POST /records HTTP 201',
            'HARNESS_WEB_REPLAY=POST /records',
            'HARNESS_WEB_WRITE=POST /records HTTP 201',
        ])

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
