import json
import unittest
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from personal_harness.web.transport.reader import WEB_READER_PROGRAM
from personal_harness.web.workflows.orders import order_scope, order_tool_for
from personal_harness.web.workflows.programs.orders import ORDER_PROGRAM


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

    def test_failed_report_readback_preserves_previous_output_and_stops_before_writes(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            source, output = root / 'input.json', root / 'report.json'
            source.write_text(json.dumps({'scope': {'output': str(output)}, 'routes': {}}), encoding='utf-8')
            previous = b'{"previous": 42}\n'
            output.write_bytes(previous)
            read_bytes = Path.read_bytes

            def read_with_corrupted_stage(path):
                if path.name == output.name and path.parent.parent == root:
                    return b'{"refused": ["incorrect"]}\n'
                return read_bytes(path)

            with (
                patch.dict(
                    self.runtime,
                    checked_order_plan=lambda *args: ([{'order': True}], {'refused': []}),
                    persist_order=lambda *args: self.fail('posted before report verification'),
                ),
                patch.object(Path, 'read_bytes', read_with_corrupted_stage),
                self.assertRaisesRegex(OSError, 'Đọc lại tệp JSON tạm'),
            ):
                self.runtime['apply_orders'](source, [], [], None, None)

            self.assertEqual(output.read_bytes(), previous)
            self.assertEqual(set(root.iterdir()), {source, output})
