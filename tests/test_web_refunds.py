import json
import unittest
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from personal_harness.web.transport.reader import WEB_READER_PROGRAM
from personal_harness.web.workflows.programs.refunds import REFUND_PROGRAM
from personal_harness.web.workflows.refunds import refund_policy, refund_scope

POLICY = (
    'Điều 1. Sản phẩm lỗi. Hoàn 100% giá trị trong vòng 6 ngày; riêng nhóm đồ điện cầm tay '
    '(máy khoan, máy sấy) trong vòng 2 ngày, tính theo ngày làm việc kể từ ngày sau ngày giao hàng; '
    'không tính Chủ nhật và ngày nghỉ lễ 03/02/2026. Lý do ghi trên phiếu: "Lỗi sản xuất". '
    'Điều 2. Giao sai hàng. Hoàn giá trị sản phẩm đã đặt và phí vận chuyển. '
    'Lý do ghi trên phiếu: "Giao nhầm". '
    'Điều 3. Phí vận chuyển. Khi mọi sản phẩm có tính tiền được hoàn, cộng phí vào sản phẩm có giá cao nhất. '
    'Điều 4. Từ chối. Nếu yêu cầu gửi sau thời hạn, mã LATE_REQUEST; sản phẩm không có lỗi kỹ thuật, mã NO_DEFECT; '
    'đơn hàng chưa giao, mã NO_DELIVERY; sản phẩm đã có phiếu hoàn tiền với số tiền lớn hơn 0 đồng, mã PAID_BACK.'
)


class RefundTests(unittest.TestCase):
    def setUp(self):
        self.runtime = {}
        exec(WEB_READER_PROGRAM, self.runtime)
        exec(REFUND_PROGRAM, self.runtime)
        self.rules = refund_policy([{'lines': [POLICY]}])
        self.origin = 'http://store.test'
        self.ticket = {'id': 'REQ-1', 'order': 'ORD-1', 'submitted': '2026-02-04', 'status': 'Mới',
                       'request': 'Máy khoan không chạy. Đèn bàn chập chờn. Nhờ shop hoàn tiền máy khoan và đèn bàn.'}
        self.order = {'id': 'ORD-1', 'delivered': '2026-02-01', 'status': 'Đã giao', 'shipping': 25,
                      'items': [{'sku': 'DRILL', 'name': 'Máy khoan cầm tay', 'price': 300, 'quantity': 2},
                                {'sku': 'LAMP', 'name': 'Đèn LED bàn', 'price': 200, 'quantity': 1},
                                {'sku': 'GIFT', 'name': 'Quà kèm', 'price': 0, 'quantity': 1}],
                      'refunds': [{'id': 'a', 'orderId': 'ORD-1', 'sku': 'DRILL', 'amount': 0,
                                   'reason': 'Lỗi sản xuất', 'note': 'REQ-0'}]}
        self.products = [{'sku': sku, 'issue': 'defect'} for sku in ('DRILL', 'LAMP')]
        self.data = {'scope': {'ticket': 'REQ-1'}, 'ticket': self.ticket, 'order': self.order,
                     'routes': {'kind': 'json', 'ticket': self.origin + '/ticket', 'order': self.origin + '/order',
                                'submit': self.origin + '/refunds'}}

    def test_scope_and_rules_use_declared_schema_and_live_document(self):
        output = '/app/output/report.json'
        task = ('Xử lý **REQ-1**, lập phiếu hoàn tiền. '
                '{"status":"DONE","refund_vnd":1,"reason_code":null}')
        self.assertEqual(refund_scope(task, output, self.origin),
                         {'ticket': 'REQ-1', 'output': output, 'entry': self.origin})
        self.assertIsNone(refund_scope(task.replace('refund_vnd', 'discount_vnd'), output, self.origin))
        self.assertEqual((self.rules['days'], self.rules['special_days'], self.rules['holidays']),
                         (6, 2, ['03/02/2026']))
        self.assertIsNone(refund_policy([{'lines': [POLICY], 'next_args': {'page': 2}}]))
        self.assertIsNone(refund_policy([{'lines': [POLICY.replace('100% giá trị', '50% giá trị')]}]))

    def test_calendar_boundaries_and_shipping_for_all_paid_lines(self):
        plan = self.runtime['refund_plan']
        changes, reason, checks = plan(self.data, self.products, self.rules)
        self.assertEqual([(row['sku'], row['amount']) for row in changes], [('DRILL', 625), ('LAMP', 200)])
        self.assertEqual([row['elapsed'] for row in checks], [2, 2])
        self.assertIsNone(reason)
        self.ticket['submitted'] = '2026-02-05'
        changes, reason, _ = plan(self.data, self.products, self.rules)
        self.assertEqual(([(row['sku'], row['amount']) for row in changes], reason), ([('LAMP', 200)], 'LATE_REQUEST'))
        self.ticket['submitted'] = '2026-02-02'
        self.assertEqual(self.runtime['refund_elapsed']('2026-02-01', self.ticket['submitted'],
                         {**self.rules, 'clock': 'calendar_including_delivery'}), 2)
        self.assertEqual(self.runtime['refund_elapsed']('2026-02-06', '2026-02-09', self.rules), 2)

    def test_shipping_goes_to_highest_unit_price_or_the_wrong_delivery(self):
        plan = self.runtime['refund_plan']
        self.order['items'][1]['price'] = 400
        changes, _, _ = plan(self.data, self.products, self.rules)
        self.assertEqual([(row['sku'], row['amount']) for row in changes], [('DRILL', 600), ('LAMP', 425)])

        self.ticket['request'] = 'Cửa hàng giao nhầm đèn bàn. Nhờ shop hoàn tiền đèn bàn.'
        self.ticket['submitted'] = '2026-03-01'
        item = {**self.products[1], 'issue': 'wrong_delivery'}
        changes, reason, _ = plan(self.data, [item], self.rules)
        self.assertIsNone(reason)
        self.assertEqual([(row['sku'], row['amount'], row['reason']) for row in changes],
                         [('LAMP', 425, 'Giao nhầm')])

    def test_existing_positive_refund_blocks_only_that_sku(self):
        calculate = self.runtime['refund_plan']
        self.order['refunds'][0]['amount'] = 50
        changes, reason, _ = calculate(self.data, self.products, self.rules)
        self.assertEqual(([(row['sku'], row['amount']) for row in changes], reason), ([('LAMP', 200)], 'PAID_BACK'))
        self.order['delivered'] = None
        self.assertEqual(calculate(self.data, [], self.rules)[:2], ([], 'NO_DELIVERY'))

    def test_missing_duplicate_or_unrelated_product_evidence_is_rejected(self):
        plan = self.runtime['refund_plan']
        self.assertEqual(self.runtime['refund_candidates'](self.ticket, self.order), {
            'DRILL': {'product': 'máy khoan', 'evidence': ['Máy khoan không chạy']},
            'LAMP': {'product': 'đèn bàn', 'evidence': ['Đèn bàn chập chờn']},
        })
        invalid = [self.products[:1], [self.products[0], self.products[0]],
                   [self.products[0], {**self.products[1], 'issue': 'wrong_delivery'}],
                   [self.products[0], {**self.products[1], 'issue': 'unclear'}],
                   [self.products[0], {**self.products[1], 'sku': 'GIFT'}]]
        for items in invalid:
            with self.subTest(items=items), self.assertRaises((KeyError, ValueError)):
                plan(self.data, items, self.rules)
        self.ticket['request'] = 'Máy khoan không chạy. Nhờ shop hoàn tiền máy khoan và đèn bàn.'
        with self.assertRaisesRegex(ValueError, 'tình trạng'):
            plan(self.data, self.products, self.rules)

    def test_json_only_uses_observed_same_origin_refund_route(self):
        start = self.origin + '/admin'
        routes = [
            {'route': '/v2/tickets/${encodeURIComponent(id)}'},
            {'route': '/v2/orders/${encodeURIComponent(id)}'},
        ]
        action = {'routes': ['/v2/refunds'], 'dialog_fields': ['orderId', 'sku', 'amount', 'reason', 'note']}
        pages = [{'url': start, 'script_files': [{'routes': routes, 'actions': [action]}]}]
        observed = self.runtime['refund_api_routes'](start, pages)
        self.assertEqual(observed['submit'], self.origin + '/v2/refunds')
        self.assertEqual(self.runtime['refund_route'](observed['orders'], 'ORD+1'), self.origin + '/v2/orders/ORD%2B1')
        action['routes'] = ['//outside.test/v2/refunds']
        self.assertIsNone(self.runtime['refund_api_routes'](start, pages))

    def test_html_confirmation_checks_all_visible_and_hidden_values(self):
        fields = ['ma_don', 'ma_hang', 'so_tien', 'ly_do', 'ghi_chu']
        form = self.origin + '/refunds/create'
        routes = {'kind': 'html', 'submit': self.origin + '/refunds', 'form': {'url': form, 'fields': fields}}
        change = dict(zip(('orderId', 'sku', 'amount', 'reason', 'note'),
                          ('ORD-1', 'LAMP', 200, 'Lỗi sản xuất', 'REQ-1'), strict=True))
        rows = [['Số đơn bán', 'ORD-1'], ['Mã hàng', 'LAMP'], ['Số tiền hoàn', '200'],
                ['Lý do', 'Lỗi sản xuất'], ['Ghi chú', 'REQ-1']]
        preview = {'confirmation': {'form_url': form, 'page_url': form, 'fields': {},
                                    'captured_page': '/tmp/web-response-one.json', 'preview': [rows]}}
        submit = Mock(side_effect=[preview, {}, preview])
        with patch.dict(self.runtime, submit_form=submit):
            self.runtime['write_refund'](routes, change, 'cookie')
            self.assertEqual(submit.call_args_list[1].args[1], dict(zip(fields, map(str, change.values()), strict=True)))
            self.assertEqual(submit.call_args_list[1].kwargs['captured_page'], '/tmp/web-response-one.json')
            rows[-1][1] = 'REQ-2'
            with self.assertRaisesRegex(ValueError, 'xác nhận'):
                self.runtime['write_refund'](routes, change, 'cookie')
        self.assertEqual(submit.call_count, 3)

    def test_report_requires_verified_refund_rows_and_unchanged_ticket(self):
        self.ticket['submitted'] = '2026-02-05'
        for persisted in (False, True):
            saved = deepcopy(self.order)
            verified = []

            def write(routes, change, cookie):
                verified.append(change)
                if persisted:
                    saved['refunds'].append({'id': 'b', **change})
                return 'b'

            with self.subTest(persisted=persisted), TemporaryDirectory() as directory, patch.dict(
                self.runtime, refund_ticket_api=lambda url, key, cookie: self.ticket,
                refund_order_api=lambda url, key, cookie: saved, write_refund=write,
            ):
                output = Path(directory) / 'answer.json'
                self.data['scope']['output'] = str(output)
                source = Path(directory) / 'source.json'
                source.write_text(json.dumps(self.data), encoding='utf-8')
                result = self.runtime['apply_refunds'](source, {'items': self.products}, self.rules, 'cookie')
                self.assertEqual([entry['sku'] for entry in verified], ['LAMP'])
                self.assertEqual(result['ok'], persisted)
                if persisted:
                    self.assertEqual(json.loads(output.read_bytes()), {
                        'status': 'PARTIAL', 'refund_vnd': 200, 'reason_code': 'LATE_REQUEST',
                    })
                else:
                    self.assertFalse(output.exists())
