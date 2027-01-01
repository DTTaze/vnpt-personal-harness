import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from personal_harness.web.transport.reader import WEB_READER_PROGRAM
from personal_harness.web.workflows.programs.promotions import DISCOUNT_PROGRAM
from personal_harness.web.workflows.promotions import (
    DISCOUNT_CHECKS,
    discount_policy,
    discount_scope,
)

ORIGIN = 'http://shop.test'
CODES = ['BAD_CODE', 'TOO_EARLY', 'TOO_LATE', 'NO_USES', 'NO_ITEMS', 'MIN_NOT_MET', 'NO_STACK']
POLICY = {
    'supported': True, 'date_basis': 'order_date',
    'priority': [{'check': check, 'code': code} for check, code in zip(DISCOUNT_CHECKS, CODES, strict=True)],
}
OUTPUT = '/app/output/report.json'


def table(headers, rows):
    heading = ''.join(f'<th>{value}</th>' for value in headers)
    body = ''.join('<tr>' + ''.join(f'<td>{value}</td>' for value in row) + '</tr>' for row in rows)
    return f'<table><tr>{heading}</tr>{body}</table>'


class WebPromotionTests(unittest.TestCase):
    def setUp(self):
        self.runtime = {}
        exec(WEB_READER_PROGRAM, self.runtime)
        exec(DISCOUNT_PROGRAM, self.runtime)

    def test_report_publication_rejects_duplicate_keys_and_nonfinite_results(self):
        with TemporaryDirectory() as directory:
            output = Path(directory) / 'report.json'
            previous = b'{"status":"verified"}\n'
            output.write_bytes(previous)
            for invalid in ({'data': {1: 'numeric', '1': 'text'}}, {'amount': float('nan')}):
                with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                    self.runtime['publish_json_report'](output, invalid)
            self.assertEqual(output.read_bytes(), previous)
            self.assertEqual(list(output.parent.iterdir()), [output])

    def parse(self, html, path='/'):
        page = self.runtime['ShopPage'](ORIGIN + path)
        page.feed(html)
        page.close()
        page.end_paragraph()
        return page

    def test_scope_and_priority_come_from_the_task_and_document(self):
        instruction = ('Xử lý **REQ-81** và **REQ-92**. Áp mã giảm giá cho đơn đủ điều kiện. '
                       '{"status": "", "discount_vnd": 0, "reason_code": null} Hôm nay là ngày 09/02/2026.')
        scope = discount_scope(instruction, OUTPUT, ORIGIN)
        self.assertEqual(scope, {'entry': ORIGIN, 'tickets': ['REQ-81', 'REQ-92'],
                                 'output': OUTPUT, 'today': '09/02/2026'})
        self.assertIsNone(discount_scope(instruction.replace('discount_vnd', 'refund_vnd'), OUTPUT, ORIGIN))
        document = {'lines': ['Ghi theo thứ tự ưu tiên: ' + ', '.join(CODES) + '.']}
        self.assertEqual(discount_policy([document])['codes'], CODES)
        self.assertIsNone(discount_policy([{**document, 'next_args': {'page': 2}}]))

    def test_reads_exact_keys_from_search_and_same_listing_pagination(self):
        listing = self.parse(
            '<form method="get" action="/tickets"><input type="hidden" name="scope" value="open">'
            '<input name="q"></form><a href="/tickets?scope=open&page=2">2</a>'
            '<a href="/tickets?scope=other&page=3">3</a>'
            '<a href="http://outside.test/tickets?scope=open&page=4">4</a>', '/tickets?scope=open',
        )
        filtered = self.parse('<a href="/record/REQ-1">REQ-1</a><a href="/record/REQ-11">REQ-11</a>')
        paginated = self.parse('<a href="/record/REQ-2">REQ-2</a>')
        pages = {ORIGIN + '/tickets?scope=open&q=REQ-1': filtered,
                 ORIGIN + '/tickets?scope=open&q=REQ-2': filtered,
                 ORIGIN + '/tickets?scope=open&page=2': paginated}
        with patch.dict(self.runtime, shop_page=lambda url, cookie: pages[url]):
            self.assertEqual(self.runtime['locate_records'](listing, {'REQ-1', 'REQ-2'}, 'cookie'),
                             {'REQ-1': ORIGIN + '/record/REQ-1', 'REQ-2': ORIGIN + '/record/REQ-2'})

    def test_reads_group_dates_and_applied_amounts_from_html(self):
        order = self.parse(
            '<h1>Đơn bán ORD-1</h1><p>Khách hàng: An · Điện thoại: 0123'
            '<p>Tình trạng: Mới · Ngày đặt: 01/02/2026 · Ngày giao: chưa giao<p>Phí vận chuyển: 25.000 đ'
            + table(('Mã hàng', 'Nhóm hàng', 'Đơn giá', 'SL'), [('PEN', 'Bút', '3.001 đ', '2')])
            + '<h2>Mã giảm giá</h2>' + table(('Mã', 'Số tiền giảm'), [('X10', '1.200 đ')])
            + '<h2>Mã khách đã dùng ở đơn khác</h2><p>Không có dòng nào.'
            '<form method="post" action="/write"><input type="hidden" name="ma" value="ORD-1">'
            '<input name="ma_giam_gia"><input name="so_tien_giam"></form>',
        )
        parsed = self.runtime['read_order'](order, 'ORD-1')
        self.assertEqual(parsed['items'], [['PEN', 'Bút', 3001, 2]])
        self.assertEqual(parsed['applied'], {'X10': 1200})
        self.assertEqual((parsed['day'], parsed['shipping'], parsed['history']), ('2026-02-01', 25000, []))
        campaign = self.parse(
            '<h1>Khuyến mãi PEN20</h1><p>Hình thức: Giảm theo % · Mức giảm: 20,5% · Giảm tối đa: 10.000 đ</p>'
            '<p>Đơn tối thiểu: 4.000 đ · Hiệu lực từ 2026-02-01 đến 2026-02-15</p>'
            '<p>Lượt mỗi khách: 3 · Dùng chung với mã khác: Không · Trạng thái: Kích hoạt</p>'
            '<h2>Phạm vi áp dụng</h2>' + table(('Phạm vi', 'Giá trị'), [('Trừ nhóm', 'Vở')])
        )
        self.assertEqual(self.runtime['read_campaign'](campaign, 'PEN20'),
                         {'method': 'percent', 'value': '20.5', 'cap': 10000, 'start': '2026-02-01',
                          'end': '2026-02-15', 'limit': 3, 'minimum': 4000, 'combine': False, 'excluded': ['vở']})

    def test_shop_amount_requires_consistent_thousands_groups(self):
        currency = self.runtime['currency']
        for value in ('1.234.567 đồng', '1,234,567 VND', '1 234 567 ₫'):
            with self.subTest(value=value):
                self.assertEqual(currency(value), 1_234_567)
        for value in ('1.234,567 đ', '1 234.567 VND', '1,25 đ'):
            with self.subTest(value=value), self.assertRaises(ValueError):
                currency(value)

    def data(self):
        orders = {
            'ORD-1': {'customer': 'An', 'customer_key': 'a', 'phase': 'Mới', 'day': '2026-02-01',
                      'shipping': 30, 'url': ORIGIN + '/1', 'items': [['PEN', 'Bút', 1001, 2], ['BOOK', 'Vở', 8000, 1]],
                      'applied': {}, 'history': [['OLD-1', 'Đã hủy', 'PEN20']],
                      'form': {'url': ORIGIN + '/write', 'code': 'code', 'amount': 'amount'}},
            'ORD-2': {'customer': 'Ba', 'customer_key': 'b', 'phase': 'Mới', 'day': '2026-02-15',
                      'shipping': 30, 'url': ORIGIN + '/2', 'items': [['BOOK', 'Vở', 8000, 1]],
                      'applied': {}, 'history': [['OLD-2', 'Đã giao', 'PEN20']],
                      'form': {'url': ORIGIN + '/write', 'code': 'code', 'amount': 'amount'}},
        }
        return {'scope': {'output': OUTPUT, 'today': '2026-03-01'},
                'requests': [{'ticket': 'REQ-1', 'order': 'ORD-1', 'code': 'PEN20', 'text': 'Tôi là An.'},
                             {'ticket': 'REQ-2', 'order': 'ORD-2', 'code': 'PEN20', 'text': 'Tôi là Ba.'}],
                'orders': orders, 'campaigns': {
                    'PEN20': {'method': 'percent', 'value': '20.5', 'cap': 600, 'start': '2026-02-01',
                              'end': '2026-02-15', 'limit': 1, 'minimum': 2000, 'combine': False, 'excluded': ['vở']},
                }}

    def test_calculation_uses_order_day_priority_exclusions_and_distinct_active_uses(self):
        data = self.data()
        calculate = self.runtime['checked_discount_plan']
        plan, report, expected = calculate(data, POLICY, CODES, DISCOUNT_CHECKS)
        self.assertEqual([(entry['ticket'], entry['amount']) for entry in plan], [('REQ-1', 410)])
        self.assertEqual(report, {'REQ-2': {'status': 'REFUSED', 'discount_vnd': 0, 'reason_code': 'NO_USES'}})
        self.assertEqual(expected, {'ORD-1': {'PEN20': 410}, 'ORD-2': {}})
        data['orders']['ORD-2']['history'][0][1] = 'Đã hủy'
        self.assertEqual(calculate(data, POLICY, CODES, DISCOUNT_CHECKS)[1]['REQ-2']['reason_code'], 'NO_ITEMS')
        data['campaigns']['PEN20']['cap'] = 400
        self.assertEqual(calculate(data, POLICY, CODES, DISCOUNT_CHECKS)[0][0]['amount'], 400)
        with self.assertRaises(ValueError):
            calculate(data, {**POLICY, 'priority': POLICY['priority'][::-1]}, CODES, DISCOUNT_CHECKS)

    def test_discount_floors_the_exact_amount_and_compares_calendar_days(self):
        data = self.data()
        data['requests'] = data['requests'][:1]
        order = data['orders']['ORD-1']
        order['day'] = '01/02/2026'
        expected = 10**30 + 1
        order['items'] = [['PEN', 'Bút', 8 * expected + 7, 1]]
        data['campaigns']['PEN20'].update(value='12.5', cap=None)

        plan, report, saved = self.runtime['checked_discount_plan'](data, POLICY, CODES, DISCOUNT_CHECKS)

        self.assertEqual(report, {})
        self.assertEqual(plan[0]['amount'], expected)
        self.assertEqual(saved['ORD-1'], {'PEN20': expected})

    def test_discount_rejects_missing_calculation_semantics_in_saved_evidence(self):
        for change in ({'method': 'unknown', 'value': 400}, {'cap': True}, {'value': 'NaN'}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                data = self.data()
                data['campaigns']['PEN20'].update(change)
                self.runtime['checked_discount_plan'](data, POLICY, CODES, DISCOUNT_CHECKS)

    def test_free_shipping_can_share_an_order_and_fixed_discount_is_limited_to_eligible_goods(self):
        data = self.data()
        order = data['orders']['ORD-1']
        order['applied'] = {'OLD': 75}
        camp = data['campaigns']['PEN20']
        data['campaigns']['OLD'] = {**camp, 'method': 'fixed', 'value': 75}
        data['campaigns']['SHIP'] = {**camp, 'method': 'shipping', 'value': 100, 'combine': True}
        data['requests'].append({'ticket': 'REQ-3', 'order': 'ORD-1', 'code': 'SHIP', 'text': 'Tôi là An.'})
        calculate = self.runtime['checked_discount_plan']

        plan, report, expected = calculate(data, POLICY, CODES, DISCOUNT_CHECKS)
        self.assertEqual([(entry['ticket'], entry['amount']) for entry in plan], [('REQ-3', 30)])
        self.assertEqual(report['REQ-1']['reason_code'], 'NO_STACK')
        self.assertEqual(expected['ORD-1'], {'OLD': 75, 'SHIP': 30})

        order['applied'] = {}
        camp.update(method='fixed', cap=None, value=2500)
        plan, _, expected = calculate(data, POLICY, CODES, DISCOUNT_CHECKS)
        self.assertEqual([(entry['ticket'], entry['amount']) for entry in plan], [('REQ-1', 2002), ('REQ-3', 30)])
        self.assertEqual(expected['ORD-1'], {'PEN20': 2002, 'SHIP': 30})

    def test_saves_done_after_readback_and_does_not_post_refusals(self):
        data = self.data()
        writes = []
        saved_orders = {order['url']: {**order, 'applied': {}} for order in data['orders'].values()}

        def submit(url, fields, **kwargs):
            self.assertEqual(json.loads(output.read_bytes()).keys(), {'REQ-2'})
            self.assertEqual(kwargs['expected_preview'], {
                'Số chứng từ': 'ORD-1', 'Mã giảm giá': 'PEN20', 'Số tiền giảm': '410',
            })
            writes.append((url, fields))
            if verify:
                saved_orders[url]['applied'] = {fields['code']: int(fields['amount'])}

        with TemporaryDirectory() as directory, patch.dict(
            self.runtime, shop_page=lambda url, cookie: url,
            read_order=lambda url, order: saved_orders[url], submit_checked_form=submit,
        ):
            output = Path(directory) / 'answer.json'
            data['scope']['output'] = str(output)
            source = Path(directory) / 'source.json'
            source.write_text(json.dumps(data), encoding='utf-8')
            for verify in (False, True):
                with self.subTest(verify=verify):
                    result = self.runtime['apply_discounts'](source, POLICY, CODES, DISCOUNT_CHECKS, 'cookie')
                    self.assertEqual(result['ok'], verify)
                    report = json.loads(output.read_bytes())
                    self.assertEqual(set(report), {'REQ-1', 'REQ-2'} if verify else {'REQ-2'})
                    if verify:
                        self.assertEqual((report['REQ-1']['discount_vnd'], result['orders_read_back']), (410, 2))
        self.assertEqual(writes, [(ORIGIN + '/1', {'code': 'PEN20', 'amount': '410'})] * 2)
