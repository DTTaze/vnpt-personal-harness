from datetime import date
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from personal_harness.web_orders import ORDER_PROGRAM, order_scope, order_tool_for
from personal_harness.web_reader import WEB_READER_PROGRAM


class WebOrderTests(unittest.TestCase):
    def setUp(self):
        self.runtime = {}
        exec(WEB_READER_PROGRAM, self.runtime)
        exec(ORDER_PROGRAM, self.runtime)

    def test_scope_uses_task_schema_and_requested_reply(self):
        instruction = (
            'Đối chiếu đơn đặt hàng với bảng giá và nhóm giá. Với mỗi khách phù hợp, tạo một đơn.\n'
            '```json\n{"lech": [<mã có đơn giá khác bảng giá>], "het": [<mã không nhận đặt>]}\n```'
        )
        scope = order_scope(instruction, date(2026, 2, 1), '/app/output/result.json', ('Tổng cộng',))
        self.assertEqual(scope['columns'], {'different_price': 'lech', 'unavailable': 'het'})
        self.assertEqual(scope['reply_label'], 'Tổng cộng')
        self.assertIsNone(order_scope(instruction.replace('tạo một đơn', 'đọc một đơn'),
                                      date(2026, 2, 1), '/app/output/result.json', ()))
        self.assertIsNone(order_scope(instruction, None, '/app/output/result.json', ()))

    def test_quantity_rolls_back_same_depot_and_deducts_exact_received_order(self):
        policy = {'warehouse': 'MAIN_DEPOT', 'draft': 'DRAFT_ENTRY', 'replace': 'FINAL_ENTRY',
                  'undo': 'REVERSE_ENTRY', 'received': 'GOODS_RECEIVED'}
        lines = {'ITEM-A': {'quantity': 9}, 'ITEM-B': {'quantity': 5}}
        amendments = [
            ['sku', 'kho', 'lan', 'hieu_luc', 'duyet', 'so_luong_chot'],
            ['ITEM-A', 'MAIN_DEPOT', '10', '2026-02-01', 'REVERSE_ENTRY', '0'],
            ['ITEM-A', 'MAIN_DEPOT', '2', '2026-02-01', 'FINAL_ENTRY', '12'],
            ['ITEM-A', 'MAIN_DEPOT', '3', '2026-02-01', 'FINAL_ENTRY', '15'],
            ['ITEM-A', 'MAIN_DEPOT', '11', '2026-02-02', 'FINAL_ENTRY', '500'],
            ['ITEM-A', 'SECONDARY', '1', '2026-02-01', 'FINAL_ENTRY', '3'],
            ['ITEM-A', 'MAIN_DEPOT', '4', '2026-02-01', 'DRAFT_ENTRY', '99'],
        ]
        shipments = [
            ['Đơn gốc', 'Mã hàng', 'Kho', 'Trạng thái', 'Ngày', 'Số lượng'],
            ['PO-1', 'ITEM-A', 'MAIN_DEPOT', 'GOODS_RECEIVED', '2026-02-01', 2],
            ['PO-1-OLD', 'ITEM-A', 'MAIN_DEPOT', 'GOODS_RECEIVED', '2026-02-01', 7],
            ['PO-1', 'ITEM-A', 'SECONDARY', 'GOODS_RECEIVED', '2026-02-01', 6],
            ['PO-1', 'ITEM-B', 'MAIN_DEPOT', 'IN_PROGRESS', '2026-02-01', 3],
        ]
        remaining = self.runtime['delivery_balance'](lines, amendments, shipments, 'PO-1', '2026-02-01', policy)
        self.assertEqual(remaining, {'ITEM-A': 10, 'ITEM-B': 5})

    def test_prepare_plan_rejects_stale_thread_and_uses_newest_group(self):
        customer = {'id': 'CLIENT-A', 'name': 'Cửa hàng A', 'group': 'lẻ'}
        catalog = {'ITEM-A': {'name': 'Bút', 'prices': {'lẻ': 6, 'đại lý': 5}, 'available': True}}
        messages = {
            key: {'id': key, 'sender': sender, 'time': f'2026-02-01T09:{minute}:00'}
            for key, sender, minute in [('first', 'buyer@example.test', '01'), ('last', 'buyer@example.test', '10'),
                                        ('price', 'sales@example.test', '02')]
        }
        messages['first']['body'] = 'Đơn giá theo bảng giá hiện hành.\n- 3 chiếc Bút'
        messages['price']['subject'] = 'Thông báo cập nhật nhóm giá'
        data = {'scope': {'day': '2026-02-01', 'reply_label': 'Tổng cộng',
                          'columns': {'different_price': 'delta', 'unavailable': 'refused'}},
                'messages': messages, 'catalogue': catalog, 'customers': {'buyer@example.test': customer}}
        calculate = self.runtime['checked_order_plan']
        with self.assertRaises(ValueError):
            calculate(data, [{'id': 'first', 'mode': 'ignore'}], [], None)
        update = {'notice_mail_id': 'price', 'customer_id': 'CLIENT-A', 'group': 'Đại lý'}
        decision = {'id': 'last', 'source': 'first', 'mode': 'quote',
                    'lines': [{'sku': 'ITEM-A', 'quantity': 3, 'quoted': 6}]}
        plan, report = calculate(data, [decision], [update], None)
        self.assertEqual(report, {'delta': [], 'refused': []})
        self.assertEqual((plan[0]['order'], plan[0]['total'], plan[0]['message']['id']), (False, 15, 'last'))
        order_plan, report = calculate(data, [{**decision, 'mode': 'order'}], [update], None)
        self.assertEqual(report, {'delta': [], 'refused': []})
        self.assertTrue(order_plan[0]['order'])
        with self.assertRaises(ValueError):
            calculate(data, [decision], [{**update, 'notice_mail_id': 'last'}], None)
        with self.assertRaisesRegex(ValueError, 'notice_mail_id'):
            calculate(data, [decision], [{**update, 'notice_mail_id': customer['id']}], None)

    def test_complete_itemized_body_checks_the_plan_quantity(self):
        catalogue = {'PEN-A': {'name': 'Bút bi xanh'}, 'INK-A': {'name': 'Mực in'}}
        parse = self.runtime['exact_body_items']
        source = 'Chào anh/chị,\n- 12 hộp Bút bi xanh\n- 2 lọ Mực in giá 1.200 đ\nTrân trọng.'
        self.assertEqual(parse(source, catalogue), {'PEN-A': {'quantity': 12, 'quoted': None},
                                                    'INK-A': {'quantity': 2, 'quoted': 1200}})
        self.assertEqual(parse(source + '\n- 1 thứ khác', catalogue), {})

    def test_single_marked_notice_uses_visible_date_columns_and_sku(self):
        catalog = {'INK-Z': {'name': 'Mực in xanh', 'prices': {'bán lẻ': 82, 'đối tác': 75}, 'available': True}}
        first = {'text': 'Phiếu xác nhận giá bán buôn — (INK-Z)\nNgày áp dụng: 03/06/2026'}
        marked = {'text': 'Nhóm bảng    Giá đối tác    Giá bán lẻ    Áp dụng\nINK-Z - Hiện hành 72 80',
                  'marked_rows': [{'mark': 'crossed', 'text': 'INK-Z - Bảng cũ 2 3'},
                                  {'mark': 'selected', 'text': 'INK-Z - Hiện hành 72 80'}]}
        parse = self.runtime['marked_product_update']
        self.assertEqual(parse({'pages': [first, marked]}, catalog, '2026-06-03'),
                         {'sku': 'INK-Z', 'prices': {'đối tác': 72, 'bán lẻ': 80}})
        self.assertIsNone(parse({'pages': [first, marked]}, catalog, '2026-06-04'))
        self.assertIsNone(parse({'pages': [first, {**marked, 'text': 'Biểu giá chưa có tiêu đề nhóm'}]},
                                catalog, '2026-06-03'))
        self.assertIsNone(parse({'pages': [first, marked, {'text': ''}]}, catalog, '2026-06-03'))
        stock = {'pages': [
            {'text': 'Phiếu kiểm tra xuất kho — INK-Z\nNgày kiểm tra: 03/06/2026'},
            {'text': 'Kết quả', 'marked_rows': [{'mark': 'selected', 'text': 'INK-Z - Mực in xanh Ngừng bán'}]},
        ]}
        self.assertEqual(parse(stock, catalog, '2026-06-03'), {'sku': 'INK-Z', 'available': False})
        self.assertIsNone(parse(stock, {**catalog, 'INK-Z': {**catalog['INK-Z'], 'name': 'Mực đỏ'}}, '2026-06-03'))

    def test_order_uses_checked_updates_in_mail_order_and_rejects_mixed_updates(self):
        customer = {'id': 'CX-7', 'name': 'Cửa hàng X', 'group': 'lẻ'}
        messages = {key: {'id': key, 'sender': sender, 'time': f'2026-06-03T09:{minute}:00',
                          'body': 'Cập nhật nhóm giá' if sender == 'sales@example.test' else ''}
                    for key, sender, minute in [('group', 'sales@example.test', '05'),
                                                ('confirm', 'sales@example.test', '10'),
                                                ('buyer', 'buyer@example.test', '12')]}
        update = {'notice_mail_id': 'group', 'customer_id': 'CX-7', 'group': 'đại lý'}
        observed = {'notice_mail_id': 'confirm', 'sku': 'INK-Z', 'prices': {'đại lý': 75}}
        request = [{'id': 'buyer', 'mode': 'order', 'lines': [{'sku': 'INK-Z', 'quantity': 2}]}]

        def source():
            return {'scope': {'day': '2026-06-03', 'reply_label': 'Tổng cộng',
                              'columns': {'different_price': 'delta', 'unavailable': 'refused'}},
                    'messages': messages, 'catalogue': {
                        'INK-Z': {'name': 'Mực in xanh', 'prices': {'lẻ': 90, 'đại lý': 79}, 'available': True}},
                    'customers': {'buyer@example.test': customer}, 'checked_product_notices': {'confirm': observed}}

        plan = self.runtime['checked_order_plan']
        with self.assertRaisesRegex(ValueError, 'tách cập nhật'):
            plan(source(), request, [{**update, 'sku': 'INK-Z', 'available': False}], None)
        with self.assertRaisesRegex(ValueError, 'notice_mail_id'):
            plan(source(), request, [observed], None)
        calculated, _ = plan(source(), request, [update, {**observed, 'notice_mail_id': 'group', 'prices': {'đại lý': 66}}], None)
        self.assertEqual(calculated[0]['total'], 150)

    def test_no_notice_or_appendix_removes_inapplicable_plan_fields(self):
        params = order_tool_for({'mail': [{'attachments': []}], 'notice_mail_ids': []}, None)['function']['parameters']
        fields = params['properties']
        self.assertEqual(fields['updates']['maxItems'], 0)
        self.assertNotIn('policy', fields)
        self.assertNotIn('appendix', fields['requests']['items']['properties'])

    def test_marked_pdf_price_is_read_from_the_matching_sku_and_quantity(self):
        reader = self.runtime['selected_order_prices']
        documents = [{'selected_rows': ['1 |PEN-A | Bút số 2 5 1.250', '2_ | INKA Mực in 2 6.700',
                                        '3 |PEN-AB Bút đỏ 5 2.300', '4 |WRONG-A Hàng khác 3 1.200']}]
        lines = {'PEN-A': {'quantity': 5}, 'INK-A': {'quantity': 2}, 'WRONG-A': {'quantity': 7}}
        self.assertEqual(reader(documents, lines), {'PEN-A': 1250, 'INK-A': 6700})

    def test_appendix_plan_keeps_all_resolved_marked_lines_from_the_original_order(self):
        catalog = {
            'PEN-Z': {'name': 'Bút', 'prices': {'lẻ': 1300}, 'available': True},
            'INK-B': {'name': 'Mực', 'prices': {'lẻ': 4700}, 'available': True},
        }
        customer = {'id': 'CLIENT-Z', 'name': 'Cửa hàng Z', 'group': 'lẻ'}
        earlier = {'id': 'first', 'sender': 'buyer@example.test', 'time': '2026-03-17T08:20:00', 'attachments': [
            {'name': 'PO-72.pdf', 'selected_rows': ['2 | INK-B Mực 11 4.700', '1_ | PEN-Z Bút 6 1.250']},
            {'name': 'other.pdf', 'selected_rows': ['1 | PEN-Z Bút 70 1.100']},
        ]}
        latest = {'id': 'last', 'sender': 'buyer@example.test', 'time': '2026-03-17T10:00:00'}
        policy = {'warehouse': 'FIRST', 'draft': 'DRAFT', 'replace': 'FINAL', 'undo': 'UNDO', 'received': 'RECEIVED'}
        decision = {'id': 'last', 'mode': 'order', 'source': 'first', 'original_order': 'PO-72', 'appendix': 'changes.csv'}
        with TemporaryDirectory() as directory:
            appendix = Path(directory) / 'changes.csv'
            appendix.write_text('sku,kho,lan,hieu_luc,duyet,so_luong_chot\nPEN-Z,FIRST,1,2026-03-17,FINAL,8\n',
                                encoding='utf-8')
            latest['attachments'] = [{'name': appendix.name, 'path': str(appendix)}]
            data = {'scope': {'day': '2026-03-17', 'reply_label': 'Tổng cộng',
                              'columns': {'different_price': 'delta', 'unavailable': 'refused'}},
                    'messages': {'first': earlier, 'last': latest}, 'catalogue': catalog,
                    'customers': {earlier['sender']: customer}, 'ledger': [
                        ['Đơn gốc', 'Mã hàng', 'Kho', 'Trạng thái', 'Ngày', 'Số lượng'],
                        ['PO-72', 'INK-B', 'FIRST', 'RECEIVED', '2026-03-17', 2],
                    ]}
            plan = self.runtime['checked_order_plan']
            for request in (decision, {**decision, 'lines': [{'sku': 'PEN-Z', 'quantity': 6}]}):
                entries, report = plan(data, [request], [], policy)
                self.assertEqual({entry['sku']: entry['quantity'] for entry in entries[0]['items']},
                                 {'PEN-Z': 8, 'INK-B': 9})
                self.assertEqual(report, {'delta': ['PEN-Z'], 'refused': []})
            with self.assertRaisesRegex(ValueError, 'Đối chiếu lại mã và số lượng'):
                plan(data, [{**decision, 'lines': [{'sku': 'PEN-Z', 'quantity': 7}]}], [], policy)
            earlier['attachments'][0]['selected_rows'].append('3 | unknown item')
            with self.assertRaisesRegex(ValueError, 'Cần dòng hàng gốc'):
                plan(data, [decision], [], policy)

    def test_api_offset_when_ui_gives_total_but_no_next_cursor(self):
        answers = {
            'http://shop.test/mail': {'items': [{'id': '1'}, {'id': '2'}], 'total': 3, 'offset': 0},
            'http://shop.test/mail?offset=2': {'items': [{'id': '3'}], 'total': 3, 'offset': 2},
        }
        with patch.dict(self.runtime, fetch_json=lambda url, cookie: answers[url]):
            self.assertEqual([row['id'] for row in self.runtime['inbox_api_rows']('http://shop.test/mail', None)],
                             ['1', '2', '3'])
            answers['http://shop.test/mail?offset=2']['items'][0]['id'] = '2'
            with self.assertRaisesRegex(ValueError, 'lặp mã'):
                self.runtime['inbox_api_rows']('http://shop.test/mail', None)

    def test_html_order_uses_returned_form_and_checks_saved_line(self):
        listing = 'http://shop.test/orders'
        detail = listing + '/new-id'
        form = detail + '/items'
        page = {'url': detail, 'text': 'Khách Cửa hàng A', 'tables': [], 'forms': [
            {'url': form, 'method': 'POST', 'fields': [{'name': key} for key in ('sku', 'qty', 'price')]},
        ]}
        rows = []
        writes = []

        def submit(url, fields, *, form_url, cookie_file, operation_key):
            writes.append((url, form_url, fields, operation_key))
            self.assertEqual(cookie_file, 'cookie-file')
            if form_url == form:
                rows.append([fields['sku'], fields['price'] + ' ₫', fields['qty']])
            return page

        def read(url, cookie):
            self.assertEqual((url, cookie), (detail, 'cookie-file'))
            return {**page, 'tables': [{'headers': ['SKU', 'Đơn giá', 'SL'], 'rows': rows[:]}]}

        entry = {'customer': {'id': 'C-1', 'name': 'Cửa hàng A'}, 'message': {'id': 'M-1'},
                 'items': [{'sku': 'ITEM-A', 'quantity': 2, 'price': 1200}]}
        routes = {'kind': 'html', 'orders': listing, 'create': listing + '/create'}
        with patch.dict(self.runtime, fetch_page=read, submit_form=submit):
            self.assertEqual(self.runtime['persist_order'](routes, entry, 'cookie-file'),
                             {'id': 'new-id', 'customer': 'C-1', 'lines': [('ITEM-A', 2, 1200)]})
        self.assertEqual([write[1] for write in writes], [routes['create'], form])
        self.assertEqual(len({write[-1] for write in writes}), 2)

    def test_reply_must_match_recipient_thread_and_amount_after_api_write(self):
        outbox = 'http://shop.test/outbox'
        sent = []

        def fetch(url, cookie, *, method='GET', body=None, operation_key=None):
            self.assertEqual((url, cookie), (outbox, 'cookie-file'))
            if method == 'POST':
                sent.append(body)
                return {'id': 'sent-id'}
            return {'items': [{'id': 'sent-id', **sent[-1]}], 'total': 1, 'offset': 0}

        entry = {'message': {'sender': 'buyer@example.test', 'id': 'M-2', 'subject': 'Báo tổng'},
                 'items': [], 'total': 10}
        with patch.dict(self.runtime, fetch_json=fetch):
            result = self.runtime['persist_order_reply']({'kind': 'json', 'reply': outbox}, entry,
                                                         'Tổng cộng', 'cookie-file')
        self.assertEqual(result, {'to': 'buyer@example.test', 'reply_to': 'M-2', 'total': 10})
        self.assertIn('Tổng cộng: 10 đ', sent[0]['body'].splitlines())

    def test_json_order_uses_returned_id_and_checks_customer_and_saved_price(self):
        orders = 'http://shop.test/orders'
        routes = {'kind': 'json', 'create': orders, 'detail': orders + '/${id}', 'item': orders + '/${id}/lines'}
        expected = {'sku': 'ITEM-A', 'quantity': 2, 'unitPrice': 1200}
        saved = {**expected}

        def fetch(url, cookie, *, method='GET', body=None, operation_key=None):
            self.assertEqual(cookie, 'cookie-file')
            if url == orders:
                self.assertEqual((method, body['customerId']), ('POST', 'C-1'))
                return {'id': 'created-1'}
            if url == orders + '/created-1/lines':
                self.assertEqual((method, body), ('POST', expected))
                return {'id': 'created-1'}
            self.assertEqual((method, url), ('GET', orders + '/created-1'))
            return {'customerId': 'C-1', 'lines': [saved]}

        entry = {'customer': {'id': 'C-1'}, 'message': {'id': 'MAIL-1'},
                 'items': [{'sku': 'ITEM-A', 'quantity': 2, 'price': 1200}]}
        with patch.dict(self.runtime, fetch_json=fetch):
            self.assertEqual(self.runtime['persist_order'](routes, entry, 'cookie-file'),
                             {'id': 'created-1', 'customer': 'C-1', 'lines': [('ITEM-A', 2, 1200)]})
            saved['unitPrice'] = 1100
            with self.assertRaisesRegex(ValueError, 'khác kế hoạch'):
                self.runtime['persist_order'](routes, entry, 'cookie-file')

    def test_report_exists_before_writes_and_partial_failure_stops(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'input.json'
            output = Path(directory) / 'output' / 'report.json'
            source = {'scope': {'output': str(output), 'reply_label': 'Tổng cộng'}, 'routes': {}}
            path.write_text(json.dumps(source), encoding='utf-8')
            plan = [{'order': True, 'total': 42}]
            def persist(*args):
                self.assertEqual(json.loads(output.read_text(encoding='utf-8')), {'refused': []})
                raise ValueError('Unexpected order lines')
            with patch.dict(self.runtime, checked_order_plan=lambda *args: (plan, {'refused': []}),
                            persist_order=persist, persist_order_reply=lambda *args: self.fail('sent before readback')):
                result = self.runtime['apply_orders'](path, [], [], None, '/app/.session')
            self.assertTrue(result['terminal'])
            self.assertEqual(result['orders'], [])
            self.assertEqual(result['replies'], [])
