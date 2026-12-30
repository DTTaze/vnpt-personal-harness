import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

from personal_harness.web_approval import REVIEW_PROGRAM, approval_scope, filing_deadlines, reimbursement_checks, run_approval
from personal_harness.web_reader import WEB_READER_PROGRAM


class WebApprovalTests(unittest.TestCase):
    def setUp(self):
        self.runtime = {}
        exec(WEB_READER_PROGRAM, self.runtime)
        exec(REVIEW_PROGRAM, self.runtime)

    def test_scope_requires_department_pending_state_and_explicit_report(self):
        request = '''Hãy xử lý **tất cả yêu cầu hoàn ứng đang chờ duyệt của Bộ phận Vận hành** trên ứng dụng.
Đối chiếu PDF đính kèm với hồ sơ nhân sự theo quy chế. Duyệt đúng số tiền, từ chối đúng mã lý do.
Chỉ xử lý các mục trên và không thực hiện thao tác nào khác.
Ghi /app/output/result.json:
```json
{"total": <tổng số tiền đã duyệt>, "rejected": {"<số yêu cầu>": "<mã lý do>"}}
```
'''
        path = '/app/output/result.json'
        self.assertEqual(approval_scope(request, path), {
            'department': 'Bộ phận Vận hành', 'pending': 'Chờ duyệt',
            'output': path, 'total_key': 'total', 'rejected_key': 'rejected',
        })
        self.assertIsNone(approval_scope(request.replace('đang chờ duyệt', 'đã duyệt'), path))
        self.assertIsNone(approval_scope(request.replace('đính kèm', 'trong thư mục'), path))
        self.assertIsNone(approval_scope(request.replace('mã lý do', 'ghi chú'), path))

    def test_numbered_pagination_uses_observed_same_origin_links(self):
        page = 'http://tasks.local/reviews?section=expense'
        links = [
            '/reviews?section=expense&page=2',
            '/reviews?section=inventory&page=9',
            '/preview?section=expense&page=2',
            'http://outside.invalid/reviews?section=expense&page=3',
        ]
        document = self.runtime['parse_page'](''.join(f'<a href="{url}">2</a>' for url in links), page)
        self.assertEqual(self.runtime['pagination_links'](document), {page + '&page=2'})

    def test_filing_deadline_excludes_holidays_and_keeps_the_last_day_inclusive(self):
        policy = {'lines': ['Nộp chậm nhất 2 ngày làm việc sau ngày kết thúc.',
                            'Ngày làm việc từ thứ Hai đến thứ Sáu, trừ ngày lễ sau: 06/04/2026.']}
        records = [
            {'id': 'R-1', 'service': {'tripTo': '2026-04-03', 'submittedOn': '2026-04-08'}},
            {'id': 'R-2', 'service': {'Đến': '03/04/2026', 'Ngày nộp': '09.04.2026'}},
        ]
        self.assertEqual(filing_deadlines([policy], records), {
            'R-1': {'due': '2026-04-08', 'submitted': '2026-04-08', 'late': False},
            'R-2': {'due': '2026-04-08', 'submitted': '2026-04-09', 'late': True},
        })
        self.assertEqual(filing_deadlines([{'lines': [policy['lines'][0]]}], records), {})

    def test_policy_uses_region_rate_and_caps_lodging_at_live_employee_title(self):
        policy = {'lines': [
            'Vùng P gồm: Nha Trang, Hà Nội. Các địa phương khác là vùng Q.',
            'Tính cả ngày đi và ngày về: vùng P 275.000 đồng/ngày, vùng Q 160.000 đồng/ngày.',
            'Chức danh    Vùng P    Vùng Q', 'Chuyên gia    800.000    520.000', 'Trợ lý    500.000    300.000',
            'Nộp quá hạn: từ chối toàn bộ đề nghị, mã lý do LATE_FILING.',
            'Nhiều lý do theo thứ tự ưu tiên: LATE_FILING, BAD_RECEIPT.',
        ]}
        item = {'id': 'R-1', 'service': {'destination': 'Nha Trang', 'employeeTitle': 'Trợ lý',
                                         'tripFrom': '2026-04-03', 'tripTo': '2026-04-05'},
                'pdf': {'text': 'Chức danh: Chuyên gia\n2  Tiền thuê  2 đêm × 760.000 đ  1.520.000 Hóa đơn GTGT số 195\n'
                                '3  Vé đi lại  360.000 Vé điện tử số 159'}}
        checks = reimbursement_checks([policy], [item], {})
        self.assertEqual(checks, {'R-1': {'components': [825_000, 1_000_000]}})
        records = {'R-1': {}}
        scope = {'total_key': 'total', 'rejected_key': 'rejected'}
        with self.assertRaises(ValueError):
            self.runtime['review_plan']([{'id': 'R-1', 'components': [825_000, 1_520_000]}], records, scope, checks)
        self.assertEqual(self.runtime['review_plan'](
            [{'id': 'R-1', 'components': [825_000, 1_000_000, 360_000]}], records, scope, checks,
        )[1]['total'], 2_185_000)
        checks = reimbursement_checks([policy], [item], {'R-1': {'late': True}})
        with self.assertRaises(ValueError):
            self.runtime['review_plan']([{'id': 'R-1', 'reason': 'BAD_RECEIPT'}], records, scope, checks)
        self.assertEqual(self.runtime['review_plan'](
            [{'id': 'R-1', 'reason': 'LATE_FILING'}], records, scope, checks,
        )[1]['rejected'], {'R-1': 'LATE_FILING'})

    def test_plan_requires_every_scoped_record_and_uses_integer_components(self):
        summarize = self.runtime['review_plan']
        scope = {'total_key': 'total', 'rejected_key': 'rejected'}
        records = {'C-7': {}, 'C-8': {}}
        approved = {'id': 'C-7', 'components': [150, 200, 0]}
        rejected = {'id': 'C-8', 'reason': 'LATE'}
        decisions, report = summarize([approved, rejected], records, scope)
        self.assertEqual(decisions, {'C-7': 350, 'C-8': 'LATE'})
        self.assertEqual(report, {'total': 350, 'rejected': {'C-8': 'LATE'}})
        for invalid in ([approved], [approved, approved, rejected], [approved, {**rejected, 'id': 'C-9'}],
                        [{**approved, 'components': [True]}, rejected], [{**approved, 'reason': 'LATE'}, rejected]):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                summarize(invalid, records, scope)

    def test_full_claim_checks_each_payable_receipt_before_the_first_post(self):
        policy = {'lines': [
            'Vùng P gồm: Nha Trang, Hà Nội. Các địa phương khác là vùng Q.',
            'Tính cả ngày đi và ngày về: vùng P 275.000 đồng/ngày, vùng Q 160.000 đồng/ngày.',
            'Chức danh    Vùng P    Vùng Q', 'Trợ lý    500.000    300.000',
            'Điều 4. Đi lại. Vé máy bay, tàu, xe khách và taxi thanh toán theo hóa đơn hoặc vé điện tử.',
            'Khoản không có hóa đơn hoặc vé hợp lệ không được thanh toán.',
            'Điều 5. Thời hạn.',
        ]}
        table = (
            'TT  Khoản  Diễn giải  Số tiền  Chứng từ kèm theo\n'
            '1  Taxi  Từ ga đến khách sạn  145.000 Không có hóa đơn\n'
            '2  Tiền thuê  2 đêm × 760.000 đ  1.520.000 Hóa đơn GTGT số 195\n'
            '3  Phụ cấp lưu  3 ngày  825.000 Không cần chứng từ\n'
            '4  Vé tàu  Vé khứ hồi  590.000 Vé điện tử số A01\n'
            '5  Taxi  Từ nơi họp đến ga  180.000 Hóa đơn GTGT số\n'
            '  00271\n'
            'Tổng đề nghị  3.260.000\n'
        )
        item = {'id': 'TA-72', 'service': {'destination': 'Nha Trang', 'employeeTitle': 'Trợ lý',
                                           'tripFrom': '2026-04-06', 'tripTo': '2026-04-08'},
                'pdf': {'text': table}}
        records = {'TA-72': {}}
        scope = {'total_key': 'total', 'rejected_key': 'rejected'}
        checks = reimbursement_checks([policy], [item], {})
        full = [825_000, 1_000_000, 590_000, 180_000]
        self.assertEqual(checks, {'TA-72': {'components': full, 'components_complete': True}})
        read_record = Mock()
        with patch.dict(self.runtime, read_record=read_record):
            for amounts in (full[:2], [*full, 145_000], [*full[:2], 770_000]):
                with self.subTest(amounts=amounts), self.assertRaisesRegex(ValueError, 'khoản đủ điều kiện'):
                    self.runtime['execute_review'](scope, records, {}, [{'id': 'TA-72', 'components': amounts}],
                                                   None, checks)
        read_record.assert_not_called()
        _, report = self.runtime['review_plan']([{'id': 'TA-72', 'components': full}], records, scope, checks)
        self.assertEqual(report['total'], 2_595_000)
        for changed in (table.replace('3.260.000', '3.261.000'),
                        table.replace('Vé tàu', 'Phí khác'),
                        table.replace('số A01', 'số A01 không hợp lệ')):
            with self.subTest(changed=changed):
                partial = reimbursement_checks([policy], [{**item, 'pdf': {'text': changed}}], {})
                self.assertEqual(partial, {'TA-72': {'components': full[:2]}})

    def test_indexed_form_submits_only_the_scoped_record_and_uses_the_status_legend(self):
        endpoint = 'http://tasks.local/receipts?id=R-7'
        page = self.runtime['review_page']('''
<form action="/receipts" method="post">
  <input type="hidden" name="id" value="R-7">
  <select name="tt[R-7]" title="Chờ duyệt"><option value="W">W</option><option value="Y">Y</option>
    <option value="N">N</option></select>
  <input name="soduyet[R-7]"><input name="ld[R-7]"><input name="gc[R-7]">
  <span><b>W</b> Chờ duyệt</span><span><b>Y</b> Đã duyệt</span><span><b>N</b> Từ chối</span>
</form>''', endpoint)
        select = self.runtime['html_submission']
        form, fields = select(page, 'R-7', 350)
        self.assertEqual(form['url'], 'http://tasks.local/receipts')
        self.assertEqual(fields, {'soduyet[R-7]': '350', 'tt[R-7]': 'Y', 'ld[R-7]': '', 'gc[R-7]': ''})
        self.assertEqual(select(page, 'R-7', 'LATE')[1],
                         {'soduyet[R-7]': '', 'tt[R-7]': 'N', 'ld[R-7]': 'LATE', 'gc[R-7]': ''})
        with self.assertRaises(ValueError):
            select(page, 'R-8', 350)

    def test_closed_indexed_record_can_be_verified_from_its_listing(self):
        detail, listing = 'http://tasks.local/receipts?id=R-7', 'http://tasks.local/receipts?page=3'
        responses = {
            detail: '<h1>Hồ sơ R-7</h1><dl><dt>Bộ phận</dt><dd>Vận hành</dd></dl>',
            listing: '''<table><tr><th>Số hồ sơ</th><th>Người đề nghị</th><th>TT</th><th>Số duyệt</th></tr>
<tr><td>R-7</td><td>Nguyễn A</td><td><span title="Đã duyệt">Y</span></td><td>350.000</td></tr></table>''',
        }
        self.runtime['fetch_html'] = lambda url, cookie: (responses[url], url)
        _, state = self.runtime['read_record']('R-7', {'url': detail, 'kind': 'html', 'listing_url': listing}, None)
        self.assertEqual(state, {'department': 'Vận hành', 'status': 'Đã duyệt', 'amount': 350_000})

    def test_confirmation_echo_must_match_amount_and_record_before_second_post(self):
        endpoint = 'http://tasks.local/reviews/approve'
        submitted = {'approved_amount': '350', 'note': ''}
        form = {'url': endpoint, 'hidden': [('ref', 'R-7')]}
        calls = []
        with TemporaryDirectory() as folder:
            captured = Path(folder) / 'confirm.json'
            def response(url, fields, **options):
                calls.append((url, fields, options))
                return {'url': endpoint, 'confirmation': {'captured_page': str(captured), 'fields': {}}}

            self.runtime['submit_form'] = response
            confirmation = '''<form method="post" action="/reviews/approve">
<input type="hidden" name="ref" value="R-7">
<input type="hidden" name="approved_amount" value="{amount}">
<input type="hidden" name="note" value=""><input type="hidden" name="confirm" value="1">
</form>'''
            captured.write_text(json.dumps({'url': endpoint, 'html': confirmation.format(amount=351)}), encoding='utf-8')
            with self.assertRaises(ValueError):
                self.runtime['send_html']({'url': endpoint}, form, submitted, None, 'review-7')
            self.assertEqual(len(calls), 1)
            captured.write_text(json.dumps({'url': endpoint, 'html': confirmation.format(amount=350)}), encoding='utf-8')
            self.runtime['send_html']({'url': endpoint}, form, submitted, None, 'review-7')
            self.assertEqual(len(calls), 3)
            self.assertEqual(calls[-1][2]['operation_key'], 'review-7:confirm')

    def test_records_are_checked_before_writes_and_report_is_saved_from_verified_values(self):
        runtime = self.runtime
        scope = {'department': 'Finance', 'pending': 'Pending', 'total_key': 'total', 'rejected_key': 'rejected'}
        records = {key: {'url': f'http://tasks.local/reviews/{key}', 'kind': 'json'} for key in ('C-7', 'C-8')}
        states = {key: {'id': key, 'department': 'Finance', 'status': 'Pending'} for key in records}
        actions = {'approve': {'route': '/reviews/{id}/approve', 'value': 'approvedAmount'},
                   'reject': {'route': '/reviews/{id}/reject', 'value': 'reasonCode'}}
        posts = []

        def api(url, cookie, *, method='GET', body=None, operation_key=None):
            if method == 'GET':
                return states[url.rsplit('/', 1)[-1]].copy()
            _, key, action = url.rsplit('/', 2)
            posts.append((key, action, body))
            states[key].update(body, status='Đã duyệt' if action == 'approve' else 'Từ chối')
            return {'ok': True}

        runtime['fetch_json'] = api
        plan = [{'id': 'C-7', 'components': [150, 200]}, {'id': 'C-8', 'reason': 'LATE'}]
        with TemporaryDirectory() as folder:
            output = Path(folder) / 'result.json'
            scope['output'] = str(output)
            states['C-8']['department'] = 'Other'
            with self.assertRaises(ValueError):
                runtime['execute_review'](scope, records, actions, plan, None)
            self.assertEqual(posts, [])
            self.assertFalse(output.exists())
            states['C-8']['department'] = 'Finance'
            result = runtime['execute_review'](scope, records, actions, plan, None)
            self.assertTrue(result['ok'])
            self.assertEqual(result['verified'], {'C-7': 350, 'C-8': 'LATE'})
            self.assertEqual(json.loads(output.read_text(encoding='utf-8')), {'total': 350, 'rejected': {'C-8': 'LATE'}})
            runtime['execute_review'](scope, records, actions, plan, None)
            self.assertEqual(len(posts), 2)


class ApprovalRuntimeTests(unittest.IsolatedAsyncioTestCase):
    async def test_post_log_lines_do_not_hide_the_structured_result(self):
        outcome = {'ok': True, 'verified': {'R-7': 350}}
        process = SimpleNamespace(return_code=0, stdout='HARNESS_WEB_WRITE=POST /reviews HTTP 200\n' + json.dumps(outcome))
        with patch('personal_harness.web_approval.exec_in_container', new=AsyncMock(return_value=process)):
            self.assertEqual(await run_approval(None, '/tmp/read-web', 'apply', entries=[]), outcome)
