import json
import unittest
from datetime import date, datetime
from email.message import Message
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import MagicMock, patch
from urllib.error import HTTPError, URLError
from urllib.request import Request

from personal_harness.web.evidence.delivery import DeliveryEvidence
from personal_harness.web.transport.reader import WEB_READER_PROGRAM


class WebReaderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.reader = {}
        exec(WEB_READER_PROGRAM, cls.reader)

    def setUp(self):
        directory = self.enterContext(TemporaryDirectory())
        self.enterContext(patch.dict(self.reader, {'POST_RECEIPTS': Path(directory) / 'receipts'}))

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
        state = {'decision': 'Chờ duyệt', 'sent': [], 'headers': ['Người nhận', 'Tiêu đề']}

        def read(url):
            if url == record:
                return {'definitions': [['Tình trạng', state['decision']],
                                        ['Mã lý do', 'PRICE' if state['decision'] == 'Từ chối' else '']]}
            table = {'heading': 'Thư đã gửi', 'headers': state['headers'], 'rows': state['sent']}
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

        send = MagicMock(side_effect=submit)
        with patch.dict(self.reader, {'fetch_page': read, 'submit_checked_form': send}):
            apply = self.reader['apply_reviewed_forms']
            for _ in range(2):
                self.assertEqual(apply(entries, pages, invoices, labels, 'REJECTED'), entries)
            self.assertEqual(state['sent'], [['billing@example.test', 'Phản hồi đối chiếu P-1']])
            row = state['sent'][0]
            state['headers'] += ['Trả lời thư số', 'Nội dung']
            expected_body = 'Outcome: REJECTED Reason: PRICE Voucher: P-1'
            row.extend(['M-2', expected_body])
            self.assertEqual(apply(entries, pages, invoices, labels, 'REJECTED'), entries)
            for mismatch in (['M-3', expected_body], ['M-2', 'Nội dung cũ']):
                with self.subTest(mismatch=mismatch), self.assertRaisesRegex(ValueError, 'P-1') as caught:
                    row[2:] = mismatch
                    apply(entries, pages, invoices, labels, 'REJECTED')
                self.assertEqual(caught.exception.__notes__, ['Đã đọc lại 1 quyết định (P-1) và 0 thư (chưa có).'])
        self.assertEqual(send.call_count, 2)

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

    def test_reviewed_json_approvals_preserve_progress_when_a_later_record_changes(self):
        listing = 'https://example.test/api/records'
        items = {'RC-1': 'Chờ duyệt', 'RC-2': 'Chờ duyệt'}
        report = {identifier: {'status': 'Đã duyệt', 'reason_code': None} for identifier in items}
        writes = []

        def request(url, *, method='GET', **kwargs):
            identifier = url.removeprefix(listing + '/').split('/', 1)[0]
            if method == 'POST':
                writes.append((identifier, kwargs['operation_key']))
                items[identifier] = 'Đã duyệt'
            if identifier == 'RC-2' and writes and not retry:
                return {'id': 'RC-3', 'status': 'Chờ duyệt', 'reasonCode': None}
            return {'id': identifier, 'status': items[identifier], 'reasonCode': None}

        apply = self.reader['apply_reviewed_json_approvals']
        routes = ['/api/records/${id}/approve']
        retry = False
        with patch.dict(self.reader, {'fetch_json': request}):
            with self.assertRaisesRegex(ValueError, 'RC-2') as caught:
                apply(report, listing, routes)
            self.assertEqual(writes, [('RC-1', 'review:RC-1')])
            self.assertEqual(caught.exception.__notes__, ['Đã đọc lại 1 quyết định (RC-1) và 0 thư (chưa có).'])
            retry = True
            self.assertEqual(apply(report, listing, routes), report)
        self.assertEqual(writes, [('RC-1', 'review:RC-1'), ('RC-2', 'review:RC-2')])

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

    def test_html_receipt_batch_checks_the_preview_before_confirming_and_reads_the_saved_receipt(self):
        order_url = 'https://example.test/orders/PO-1'
        action = order_url + '/receive'
        definitions = [['Kho nhận', 'Kho chính (WH-1)'], ['Nhà cung cấp', 'VND-1 - Vendor'],
                       ['Mã số thuế', '1234567890']]
        items = {'headers': ['SKU', 'Số đặt', 'Đã nhận', 'Còn lại', 'Đơn giá'],
                 'rows': [['SKU-1', '3', '0', '3', '100']]}
        form = {'url': action, 'method': 'POST', 'submit_labels': ['Lập phiếu nhập'],
                'fields': [{'name': name, 'type': 'text'} for name in ('delivery_ref', 'warehouse_id', 'qty_SKU-1')]}
        initial = {'url': order_url, 'definitions': definitions, 'forms': [form], 'tables': [items]}
        before = self.reader['receipt_order_rows'](initial)
        plan = self.reader['plan_capped_receipt'](before, {'SKU-1': {'counted': 3, 'damaged': 0}})
        plan.update(order='PO-1', delivery='DL-1', page_url=order_url,
                    html_order={'before': before, 'supplier': {'tax': '1234567890', 'name': 'Vendor'}},
                    form_arguments=self.reader['observed_receipt_form'](initial, 'DL-1', plan))
        saved = {**initial, 'tables': [
            {**items, 'rows': [['SKU-1', '3', '3', '0', '100']]},
            {'headers': ['Số CT', 'Loại', 'Kho', 'Số phiếu giao', 'Tổng số lượng', 'Hủy bởi'],
             'rows': [['RP-1', 'Nhập kho', 'WH-1', 'DL-1', '3', '']]},
        ]}
        preview = [['Số chứng từ', 'PO-1'], ['Số phiếu giao hàng', 'DL-1'], ['Kho nhập', 'WH-1'],
                   ['Số lượng nhập SKU-1', '3']]
        codes = {'damaged': 'D', 'excess': 'E', 'shortage': 'S'}
        batch = self.reader['apply_receipt_html_batch']
        for rows in (preview, preview + [preview[-1]] * 7, preview + [preview[-1]]):
            with self.subTest(rows=len(rows)):
                summary = self.reader['summarize_form_preview']([{'rows': rows}])
                self.assertEqual(summary.get('preview_truncated', False), len(rows) > 10)
                confirmation = dict(summary, page_url=action, form_url=action, fields={},
                                    captured_page='/tmp/web-response-receipt.json')
                fetch = MagicMock(side_effect=[initial, saved])
                submit = MagicMock(side_effect=[{'confirmation': confirmation}, {}])
                with patch.dict(self.reader, {'fetch_page': fetch, 'submit_form': submit}):
                    if rows == preview:
                        self.assertEqual(batch([plan], codes, {}, None)['tong_gia_tri_nhap'], 300)
                        self.assertEqual(submit.call_count, 2)
                        self.assertEqual(submit.call_args.kwargs['operation_key'], 'receive:PO-1:DL-1:confirm')
                        self.assertEqual(fetch.call_count, 2)
                    else:
                        with self.assertRaisesRegex(ValueError, 'Bản xem trước phiếu DL-1'):
                            batch([plan], codes, {}, None)
                        self.assertEqual(submit.call_count, 1)
                        self.assertEqual(fetch.call_count, 1)

    def test_rechecked_order_replaces_then_withdraws_the_receipt_plan_from_that_source(self):
        url = 'https://example.test/orders/PO-1'
        image = '/app/input/slip.png'
        slip = {'path': image, 'text': ('Số: DL-1\nĐơn mua số: PO-1\nBên giao: Vendor | MST: 1234567890\n'
                                         '| STT | Mã hàng | Thực nhận | Hỏng |\n| 1 | SKU-1 | 3 | 0 |')}
        item = {'sku': 'SKU-1', 'ordered': 3, 'received': 0, 'outstanding': 3, 'unitPrice': 100}
        order = {'id': 'PO-1', 'supplierTaxCode': '1234567890', 'supplierName': 'Vendor',
                 'warehouseId': 'WH-1', 'receipts': [], 'lines': [item]}
        revised = dict(order, lines=[dict(item, received=2, outstanding=1)])
        invalid = dict(order, lines=[dict(item, received=2)])
        headers = Message()
        headers['Content-Type'] = 'application/json'
        evidence = DeliveryEvidence(sources={image}, codes={'shortage': 'S'},
                                    routes={('https://example.test/orders/', '/receive')})
        key = 'PO-1', 'DL-1'

        with TemporaryDirectory() as directory:
            for payload, address, quantity in ((order, url, 3), (revised, url, 1),
                                                (invalid, url + '?view=other', 1), (invalid, url, None)):
                with self.subTest(address=address, quantity=quantity):
                    response = json.dumps(payload).encode('utf-8'), address, headers
                    with patch.dict(self.reader, {'get': MagicMock(return_value=response)}):
                        observed = self.reader['read_pages']([address], directory=directory, receipt_sources=[slip])
                    evidence.record_decisions(observed)
                    if quantity is None:
                        self.assertEqual(observed['receipt_unverified'][0]['page_url'], url)
                        self.assertNotIn(key, evidence.plans)
                        self.assertIsNone(evidence.api_batch_script('/tmp/session'))
                    else:
                        self.assertEqual(evidence.plans[key]['lines']['SKU-1']['to_receive'], quantity)
                        self.assertIsNotNone(evidence.api_batch_script('/tmp/session'))
                        if payload is order:
                            old_batch = observed
        evidence.record_decisions({**old_batch, 'reused_prefetch': True})
        self.assertIsNone(evidence.api_batch_script('/tmp/session'))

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
