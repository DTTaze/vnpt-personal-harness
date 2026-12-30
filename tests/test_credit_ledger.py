import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import AsyncMock, MagicMock, patch

from harbor.models.agent.context import AgentContext

from personal_harness.credit_ledger import (
    apply_observed_limit, check_credit_ledger, confirmed_credit_order, credit_decision_request, credit_ledger_inputs,
    credit_ledger_tool_for, credit_modal_button, credit_queue_return, credit_readback_report_script, credit_report_decision,
    customer_reference_batch, modal_reason_field,
    next_credit_order_link, observed_credit_order, observed_credit_readback, observed_order_customer, pending_credit_orders,
    pending_customer_link, positioned_credit_decision,
    visible_credit_sources, visible_customer_limit,
)
from personal_harness.desktop_progress import document_text_message, remember_document_text
from personal_harness.minimal_harness import MinimalAgent


class CreditLedgerTests(TestCase):
    def test_uses_allocated_receipts_aging_order_time_and_exact_limit(self):
        data = {'customer': 'AC-78', 'as_of': '2025-06-15', 'overdue_after_days': 10, 'limit': 100,
                'invoices': [{'id': 'INV-A', 'due': '2025-06-05', 'amount': 90},
                             {'id': 'INV-B', 'due': '2025-04-30', 'amount': 100}],
                'allocations': [{'receipt': 'A', 'invoice': 'INV-A', 'amount': 40},
                                {'receipt': 'B', 'invoice': 'INV-B', 'amount': 100}],
                'orders': [{'id': 'later', 'ordered_at': '2025-06-15T08:10', 'amount': 1, 'prepaid': False},
                           {'id': 'first', 'ordered_at': '2025-06-15T08:00', 'amount': 50, 'prepaid': False},
                           {'id': 'cash', 'ordered_at': '2025-06-15T08:15', 'amount': 200, 'prepaid': True}]}
        actual = check_credit_ledger(data)
        self.assertEqual(actual['invoice_balances'], {'INV-A': 50, 'INV-B': 0})
        self.assertEqual(actual['overdue_invoice_ids'], [])
        self.assertEqual([(r['id'], r['projected_exposure'], r['above_limit']) for r in actual['orders']],
                         [('first', 100, False), ('later', 101, True), ('cash', 100, False)])
        overdue = check_credit_ledger({**data, 'overdue_after_days': 9})
        self.assertEqual(overdue['overdue_invoice_ids'], ['INV-A'])
        self.assertEqual([r['overdue'] for r in overdue['orders']], [True, True, False])
        foreign = {'receipt': 'C', 'invoice': 'OTHER', 'amount': 1}
        self.assertFalse(check_credit_ledger({**data, 'allocations': [*data['allocations'], foreign]})['ok'])

    def test_related_browser_pages_use_identity_and_observed_links_or_control_bounds(self):
        profile = {'text': 'Khách hàng AC-78', 'center': [290, 160]}
        limit = {'text': 'Hạn mức công nợ', 'center': [260, 230]}
        link = {'text': 'Hóa đơn của khách - Khoản thu của khách - Đơn bán chịu', 'center': [420, 270]}
        frame = {'ok': True, 'labels': [profile, limit, link], 'link_labels': [link]}
        identity, batch = customer_reference_batch(frame)
        self.assertEqual(identity, 'AC-78')
        self.assertEqual(batch['actions'][0]['values'], ['Hóa đơn của khách', 'Khoản thu của khách'])
        self.assertIsNone(customer_reference_batch({**frame, 'labels': [limit, link]}))
        controls = [{'text': 'Hóa đơn', 'center': [530, 160], 'bounds': [490, 140, 570, 180]},
                    {'text': 'Khoản thu', 'center': [627, 160], 'bounds': [577, 140, 677, 180]}]
        _, batch = customer_reference_batch({**frame, 'link_labels': [], 'controls': controls})
        self.assertEqual(batch['actions'][0]['region'], [490, 140, 187, 40])
        order = {'labels': [{'text': 'Đơn bán chịu PO-51', 'center': [225, 170]},
                            {'text': 'Khách: Cửa hàng A (AC-78)', 'center': [415, 220]}]}
        self.assertEqual(observed_credit_order(order, 'AC-78'), 'PO-51')
        self.assertIsNone(observed_credit_order(order, 'AC-79'))
        self.assertEqual(visible_customer_limit({'labels': [limit, {
            'text': '7.000.000 đ', 'center': [480, 233]}]}), 7_000_000)

    def test_credit_order_reuses_the_queue_identity_when_detail_ocr_splits_the_customer_code(self):
        order = {'ok': True, 'labels': [{'text': 'Đơn bán chịu OR-61', 'center': [230, 170]},
                                        {'text': 'Khách hàng: Cửa hàng B', 'center': [420, 210]},
                                        {'text': '-94)', 'center': [530, 213]}]}
        known = {'OR-61': {'customer': 'AC-94'}, 'OR-62': {'customer': 'AC-95'}}
        self.assertIsNone(observed_credit_order(order, 'AC-94'))
        self.assertEqual(observed_credit_order(order, 'AC-94', observed_orders=known), 'OR-61')
        self.assertIsNone(observed_credit_order(order, 'AC-95', observed_orders=known))
        conflicting = {**order, 'labels': [*order['labels'][:2], {'text': 'AC-95)', 'center': [530, 213]}]}
        self.assertIsNone(observed_credit_order(conflicting, 'AC-94', observed_orders=known))
        self.assertIsNone(observed_credit_order({**order, 'ok': False}, 'AC-94', observed_orders=known))

    def test_keeps_distinct_pdf_excerpts_and_codes_after_navigation(self):
        notes = {}
        first = {'document_label': 'example.local/policy.pdf#p=1', 'document_text': 'Đầu trang', 'path': '/tmp/top.png'}
        middle = {**first, 'document_text': 'Mã từ chối AMOUNT _ LIMIT. Khi thiếu hóa đơn, mã\nMISSING SOURCE_ROW.',
                  'path': '/tmp/middle.png'}
        last = {**first, 'document_label': 'example.local/policy.pdf#p=2',
                'document_text': 'Phần cuối', 'path': '/tmp/bottom.png'}
        for frame in (first, first, middle, last):
            remember_document_text(notes, frame)
        message = document_text_message(notes)['content']
        self.assertIn('Đầu trang', message)
        self.assertIn('AMOUNT_LIMIT', message)
        self.assertIn('MISSING_SOURCE_ROW', message)
        self.assertIn('/tmp/middle.png', message)
        self.assertIn('Phần cuối', message)
        self.assertEqual(message.count('/tmp/top.png'), 1)

    def test_ocr_rows_must_cover_the_scoped_table_and_match_receipt_allocation(self):
        def frame(rows):
            return {'labels': [{'text': text, 'center': [x, y]} for text, x, y in rows]}

        invoice_page = frame([
            ('Đang hiện 1 / 1', 980, 170), ('Hóa đơn của khách AC-78', 250, 150),
            ('Số hóa đơn', 200, 220), ('Hạn thanh toán', 710, 223),
            ('IN-15', 200, 255), ('27/09/2025', 700, 255), ('20.000.000 đ', 890, 255),
        ])
        receipt_page = frame([
            ('1 dòng - trang 1/1', 210, 175), ('Khoản thu của khách AC-78', 250, 150),
            ('Số phiếu thu', 200, 230), ('Số tiền', 550, 230),
            ('RE-12', 200, 265), ('06/09/2025  _ 10.000.000 đ', 545, 265),
            ('IN-15', 840, 255), ('(10.000.000 đ)', 860, 276), ('Đã ghi nhận', 1020, 265),
        ])
        self.assertEqual(visible_credit_sources('AC-78', invoice_page, receipt_page), {
            'invoices': [{'id': 'IN-15', 'due': '2025-09-27', 'amount': 20_000_000}],
            'allocations': [{'receipt': 'RE-12', 'invoice': 'IN-15', 'amount': 10_000_000}],
        })
        self.assertIsNone(visible_credit_sources('AC-79', invoice_page, receipt_page))
        missing_invoice = {'labels': invoice_page['labels'][:-3]}
        self.assertIsNone(visible_credit_sources('AC-78', missing_invoice, receipt_page))
        unknown_allocation = {'labels': [*receipt_page['labels'][:-2], receipt_page['labels'][-1]]}
        self.assertIsNone(visible_credit_sources('AC-78', invoice_page, unknown_allocation))

    def test_ledger_defaults_to_observed_limit_and_checks_policy_for_adjustments(self):
        tool = credit_ledger_tool_for({'invoices': [], 'allocations': []}, base_limit=100)
        parameters = tool['function']['parameters']
        self.assertEqual(set(parameters['required']), {'customer', 'as_of', 'overdue_after_days', 'orders'})
        self.assertNotIn('invoices', parameters['properties'])
        self.assertNotIn('allocations', parameters['properties'])
        self.assertIn('100', parameters['properties']['limit']['description'])
        self.assertEqual(apply_observed_limit({}, 100, ()), ({'limit': 100}, None))
        _, error = apply_observed_limit({'limit': 0}, 100, ())
        self.assertEqual(error['observed_base_limit'], 100)
        override = {'limit': 120, 'limit_basis': 'Hạng A được tăng 20 phần trăm.'}
        self.assertEqual(apply_observed_limit(override, 100, ['Điều 4. Hạng A được tăng\n 20 phần trăm.']),
                         (override, None))
        self.assertIsNotNone(apply_observed_limit(override, 100, ['Hạng A được tăng 10 phần trăm.'])[1])

    def test_observed_sources_take_precedence_and_manual_arrays_accept_json_text(self):
        invoice = {'id': 'IN-22', 'due': '2025-07-10', 'amount': 4_000_000}
        order = {'id': 'OR-53', 'ordered_at': '2025-07-03T07:32', 'amount': 6_000_000, 'prepaid': False}
        arguments = {'invoices': '[{"id":"IN-99"}]', 'allocations': '[]', 'orders': json.dumps([order])}
        self.assertEqual(credit_ledger_inputs(arguments, {'invoices': [invoice]}),
                         {'invoices': [invoice], 'allocations': [], 'orders': [order]})
        self.assertEqual(credit_ledger_inputs({'orders': 'invalid'}, {}), {'orders': 'invalid'})

    def test_queue_amount_is_taken_from_scoped_row_after_order_time(self):
        first = {'text': 'OR-53', 'center': [120, 300]}
        second = {'text': 'OR-54', 'center': [120, 340]}
        customer = {'text': 'Hồ sơ Khách A (AC-78)', 'center': [320, 300]}
        rows = [{'text': text, 'center': [x, y]} for text, x, y in [
            ('Số đơn', 125, 268), ('13/09/2025 07:31', 550, 300), ('Trả trước', 790, 300),
            ('3.140.000 đ', 960, 300), ('© Chờ xét hạn mức', 1150, 300),
            ('13/09/2025 07:33', 550, 340), ('Trả trước', 790, 340), ('2.000.000 đ', 960, 340),
            ('Đã duyệt', 1150, 340),
        ]]
        screen = {'ok': True, 'labels': [*rows, customer, first, second], 'link_labels': [first, second, customer]}
        status = 'Chờ xét hạn mức'
        waiting = {'id': 'OR-53', 'customer': 'AC-78', 'ordered_at': '2025-09-13T07:31',
                   'amount': 3_140_000, 'prepaid': True}
        self.assertEqual(pending_credit_orders(screen, status), [waiting])
        known = {'OR-53': waiting, 'OR-54': {'id': 'OR-54', 'ordered_at': '2025-09-13T07:33'}}
        self.assertEqual(next_credit_order_link(screen, status, known, {}),
                         ('OR-53', {'type': 'click', 'x': 120, 'y': 300}))
        self.assertIsNone(next_credit_order_link(screen, status, known, {'OR-53': 'Đã duyệt'}))
        self.assertIsNone(next_credit_order_link(screen, status,
                                                {**known, 'OR-52': {'id': 'OR-52', 'ordered_at': '2025-09-13T07:30'}},
                                                {}))
        duplicate = {**screen, 'link_labels': [*screen['link_labels'], {**first, 'center': [122, 300]}]}
        self.assertIsNone(next_credit_order_link(duplicate, status, known, {}))

    def test_decision_matches_live_order_heading_and_visible_control(self):
        order = {'labels': [{'text': 'Đơn bán OR-53', 'center': [230, 165]}],
                 'controls': [{'text': 'Từ chối', 'bounds': [970, 143, 1030, 186]}]}
        actions = {'actions': [{'type': 'click', 'x': 991, 'y': 161}]}
        self.assertEqual(credit_decision_request(order, actions, {'OR-53': {}}), ('OR-53', False))
        self.assertIsNone(credit_decision_request(order, actions, {'OR-54': {}}))
        navigation = {'actions': [{'type': 'click_link', 'text': 'OR-54'}, *actions['actions']]}
        self.assertIsNone(credit_decision_request(order, navigation, {'OR-53': {}}))

    def test_positioned_decision_uses_current_controls_and_checks_the_neighboring_button(self):
        approve = {'kind': 'button', 'text': 'Duyệt', 'center': [704, 203]}
        deny = {'kind': 'button', 'text': 'Khũng duyệt', 'center': [800, 203]}
        frame = {'ok': True, 'size': [960, 640], 'taskbar_top': 610,
                 'labels': [{'text': 'Từ chối', 'center': [800, 203]}], 'controls': [approve]}
        actions = {'actions': [{'type': 'click_control', 'text': 'Từ chối', 'center': [800, 203]}]}
        expected = {'actions': [{'type': 'click', 'x': 800, 'y': 203}]}
        self.assertEqual(positioned_credit_decision(frame, actions, False), expected)
        self.assertIsNone(positioned_credit_decision({**frame, 'controls': []}, actions, False))
        frame['controls'].append(deny)
        actions['actions'][0] = {'type': 'click_control', 'text': 'Không duyệt', 'x': 801, 'y': 750}
        self.assertEqual(positioned_credit_decision(frame, actions, False), expected)
        actions['actions'][0]['y'] = 243
        self.assertIsNone(positioned_credit_decision(frame, actions, False))

    def test_report_uses_all_verified_decisions_and_a_unique_policy_reason(self):
        frame = {'labels': [{'text': 'Mã lý do', 'center': [137, 360]},
                            {'text': "'OVER_LÍMIT", 'center': [270, 360]}]}
        policy = 'Mã từ chối theo quy chế OVER_LIMIT, PAST_DUE.'
        rejection = credit_report_decision(frame, 'Tir chối', policy)
        self.assertEqual(rejection, ('rejected', 'OVER_LIMIT'))
        self.assertIsNone(credit_report_decision(frame, 'Tir chối', 'Chỉ có PAST_DUE.'))
        frame['labels'][1]['text'] += ' hay PAST_DUE'
        self.assertIsNone(credit_report_decision(frame, 'Từ chối', policy))
        pending = {'OD-17': {'ordered_at': '2026-03-02T09:40'}, 'OD-82': {'ordered_at': '2026-03-02T07:30'}}
        approved = credit_report_decision(frame, 'Đã duyệt', policy)
        self.assertIsNone(credit_readback_report_script('answer.json', pending, {'OD-82': approved}))
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'answer.json'
            script = credit_readback_report_script(str(path), pending, {'OD-17': rejection, 'OD-82': approved})
            path.write_text(json.dumps({'da_duyet': [], 'tu_choi': {}}), encoding='utf-8')
            scope = {}
            exec(script, scope)
            self.assertEqual(scope['result'], {'da_duyet': ['OD-82'], 'tu_choi': {'OD-17': 'OVER_LIMIT'}})
            path.write_text(json.dumps({'da_duyet': ['OD-77'], 'tu_choi': {}}), encoding='utf-8')
            with self.assertRaises(SystemExit):
                exec(script, {})

    def test_customer_missing_from_queue_can_be_read_at_the_order_heading(self):
        frame = {'ok': True, 'labels': [
            {'text': 'Đơn bán chịu OR-53', 'center': [275, 143]},
            {'text': 'Khách hàng: Công ty A', 'center': [268, 200]},
            {'text': 'AC-78)', 'center': [390, 200]},
            {'text': 'AC-90)', 'center': [390, 225]},
        ]}
        self.assertEqual(observed_order_customer(frame), ('OR-53', 'AC-78'))
        self.assertIsNone(observed_order_customer({**frame, 'labels': frame['labels'][1:]}))

    def test_pending_order_customer_link_uses_latest_matching_customer_row(self):
        customer = {'text': 'Mai Anh (CL-740)', 'center': [484, 244]}
        other_customer = {'text': 'Khách khác (CL-721)', 'center': [633, 299]}
        state = {'text': '© Chờ xét hạn mức', 'center': [444, 358]}
        labels = [customer, other_customer, {'text': 'TrạrẰ thái', 'center': [126, 357]}, state,
                  {'text': 'Khách hàng', 'center': [134, 246]}, {'text': 'Đơn bán chịu SO-937', 'center': [230, 215]}]
        frame = {'ok': True, 'labels': labels, 'link_labels': [other_customer, customer]}
        known = {'SO-937': {}}
        self.assertEqual(pending_customer_link(frame, 'Chờ xét hạn mức', known, {}),
                         ('SO-937', 'CL-740', {'type': 'click', 'x': 484, 'y': 244}))
        self.assertIsNone(pending_customer_link(frame, 'Chờ xét hạn mức', {'SO-937': {'customer': 'CL-721'}}, {}))
        self.assertIsNone(pending_customer_link(frame, 'Chờ xét hạn mức', known, {'SO-937': 'Đã duyệt'}))
        self.assertIsNone(pending_customer_link(frame, 'Chờ xét hạn mức', {}, {}))
        closed = {**frame, 'labels': [{**label, 'text': 'Đã duyệt'} if label is state else label for label in labels]}
        self.assertIsNone(pending_customer_link(closed, 'Chờ xét hạn mức', known, {}))
        ambiguous = {**frame, 'link_labels': [customer, {**customer, 'center': [512, 244]}]}
        self.assertIsNone(pending_customer_link(ambiguous, 'Chờ xét hạn mức', known, {}))

    def test_pending_customer_is_recovered_from_a_merged_queue_row_and_distinct_suffix(self):
        def label(text, x, y):
            return {'text': text, 'center': [x, y]}

        state = 'Chờ xét công nợ'
        link = label('AB-38 Công ty Bình Sơn (ZX-8274)', 510, 278)
        queue = {'ok': True, 'link_labels': [link], 'labels': [
            label('Số đơn', 331, 242), label('Khách hàng', 453, 243), link,
            label('04/07/2026 11:09', 732, 278), label('14.700.000 đ', 942, 278), label(state, 1110, 279),
        ]}
        entry, = pending_credit_orders(queue, state)
        self.assertEqual(entry['customer'], 'ZX-8274')
        known = {'AB-38': entry}
        self.assertEqual(next_credit_order_link(queue, state, known, {}),
                         ('AB-38', {'type': 'click_link', 'text': 'AB-38', 'x': 331, 'y': 278}))

        suffix = label('-8274)', 654, 217)
        detail = {'ok': True, 'link_labels': [suffix], 'labels': [
            label('Đơn bán chịu AB-38', 212, 143), label('Khách hàng: Công ty Bình', 326, 219), suffix,
            label('Tình trạng: Chờ xét công nợ', 342, 291),
        ]}
        self.assertEqual(pending_customer_link(detail, state, known, {}),
                         ('AB-38', 'ZX-8274', {'type': 'click', 'x': 654, 'y': 217}))
        self.assertIsNone(pending_customer_link(detail, state, {'AB-38': {}}, {}))
        conflicting = {**detail, 'labels': [*detail['labels'], label('LT-9472)', 622, 219)]}
        self.assertIsNone(pending_customer_link(conflicting, state, known, {}))
        ambiguous = {**detail, 'link_labels': [suffix, label('-8274)', 622, 219)]}
        self.assertIsNone(pending_customer_link(ambiguous, state, known, {}))

    def test_post_confirmation_history_returns_to_queue_only_after_a_scoped_final_status(self):
        checkpoint = {'link_label': 'OR-53', 'read_back_ocr': 'Tình trạng: Đã duyệt'}
        self.assertEqual(confirmed_credit_order(checkpoint, {'OR-53': {}}), 'OR-53')
        self.assertIsNone(confirmed_credit_order(checkpoint, {'OR-54': {}}))
        pending = {**checkpoint, 'read_back_ocr': 'Tình trạng: Chờ duyệt'}
        self.assertIsNone(confirmed_credit_order(pending, {'OR-53': {}}))
        for back in ({'type': 'back'}, {'type': 'key', 'keys': ['alt', 'left']}, {'type': 'click', 'x': 23, 'y': 64}):
            batch = {'actions': [back, {'type': 'click', 'x': 310, 'y': 244}], 'delay_ms': 400}
            self.assertEqual(credit_queue_return(batch), {'actions': [{'type': 'return_to_start'}], 'delay_ms': 400})
        self.assertIsNone(credit_queue_return({'actions': [{'type': 'click', 'x': 23, 'y': 270}]}))

    def test_direct_save_readback_uses_the_split_heading_and_matching_status_row(self):
        labels = [{'text': 'Đơn bán chịu', 'center': [200, 203]}, {'text': 'OR-53', 'center': [324, 201]},
                  {'text': 'Trạng thái', 'center': [130, 358]}, {'text': 'Đã duyệt', 'center': [309, 357]}]
        frame = {'ok': True, 'labels': labels}
        self.assertEqual(observed_credit_readback(frame, {'OR-53': {}}), ('OR-53', 'Đã duyệt'))
        rejected = {**frame, 'labels': [*labels[:-1], {**labels[-1], 'text': 'x Từ chối'}]}
        self.assertEqual(observed_credit_readback(rejected, {'OR-53': {}}), ('OR-53', 'x Từ chối'))
        inline = {**frame, 'labels': [*labels[:2], {**labels[2], 'text': 'Tình trạng: Tir chối'}]}
        self.assertEqual(observed_credit_readback(inline, {'OR-53': {}}), ('OR-53', 'Tir chối'))
        self.assertIsNone(observed_credit_readback(frame, {'OR-54': {}}))
        other_row = {**frame, 'labels': [*labels[:-1], {'text': 'Đã duyệt', 'center': [309, 378]}]}
        self.assertIsNone(observed_credit_readback(other_row, {'OR-53': {}}))

    def test_modal_button_uses_the_controls_below_the_visible_dialog_heading(self):
        background = {'kind': 'button', 'text': 'Duyệt', 'center': [1085, 202]}
        confirm = {'kind': 'button', 'text': 'Duyệt', 'center': [844, 517]}
        frame = {'ok': True, 'size': [1280, 720], 'controls': [background, confirm],
                 'labels': [{'text': 'Duyệt đơn bán chịu', 'center': [478, 251]}]}
        self.assertEqual(credit_modal_button(frame), confirm)
        self.assertIsNone(credit_modal_button({**frame, 'labels': []}))

    def test_reason_field_uses_the_first_wide_field_below_the_reason_label(self):
        submit = {'bounds': [799, 527, 880, 560]}
        code = {'kind': 'field', 'center': [640, 301], 'bounds': [400, 284, 880, 318]}
        note = {'kind': 'field', 'center': [640, 411], 'bounds': [400, 371, 880, 466]}
        frame = {'labels': [{'text': 'Mã lý do', 'center': [431, 273]}, {'text': 'Ghi chú', 'center': [427, 361]}],
                 'controls': [code, note]}
        self.assertEqual(modal_reason_field(frame, submit), [640, 301])
        self.assertIsNone(modal_reason_field({**frame, 'controls': [note]}, submit))


class CreditLedgerRetryTests(IsolatedAsyncioTestCase):
    @staticmethod
    def response(finish, name=None, arguments=None):
        calls = []
        if name:
            function = {'name': name, 'arguments': json.dumps(arguments)}
            call = MagicMock(id=name, type='function', function=SimpleNamespace(**function))
            call.model_dump.return_value = {'id': name, 'type': 'function', 'function': function}
            calls.append(call)
        return SimpleNamespace(id='response', usage=None, choices=[SimpleNamespace(
            finish_reason=finish, message=SimpleNamespace(content='', tool_calls=calls),
        )])

    async def test_truncated_calculator_call_retries_against_the_same_customer_sources(self):
        frame = {'ok': True, 'path': '/tmp/desktop.png', 'frame_sha256': 'frame', 'size': [1280, 720],
                 'image_base64': 'example', 'media_type': 'image/png'}
        profile = {**frame, 'labels': [{'text': 'Khách hàng AC-78', 'center': [330, 160]},
                                       {'text': 'Hạn mức công nợ: 0 đ', 'center': [400, 220]}],
                   'link_labels': [{'text': 'Hóa đơn của khách · Khoản thu của khách', 'center': [440, 260]}]}
        sources = {**frame, 'labels': [profile['labels'][0],
                                        {'text': 'Hạn mức công nợ', 'center': [295, 220]},
                                        {'text': '10.000.000 đ', 'center': [477, 220]}],
                   'checkpoints': [{**frame, 'target_label': label} for label in ('Hóa đơn của khách', 'Khoản thu của khách')]}
        observed = {'invoices': [{'id': 'IN-22', 'due': '2025-07-10', 'amount': 4_000_000}], 'allocations': []}
        requested = {'customer': 'AC-78', 'as_of': '2025-07-03', 'overdue_after_days': 0,
                     'invoices': '[{"id":"IN-99"}]', 'allocations': '[]',
                     'orders': json.dumps([{'id': 'OR-53', 'ordered_at': '2025-07-03T07:32', 'amount': 6_000_000,
                                           'prepaid': False}])}
        calls = [self.response('tool_calls', 'view_remote_screen', {'actions': [{'type': 'click', 'x': 300, 'y': 200}]}),
                 self.response('length'), self.response('tool_calls', 'check_credit_ledger', requested),
                 *[self.response('stop') for _ in range(4)]]
        client = MagicMock()
        client.__aenter__.return_value = client
        client.chat.completions.create = AsyncMock(side_effect=calls)
        environment = SimpleNamespace(exec=AsyncMock(return_value=SimpleNamespace(
            return_code=0, stdout='[{"path":"/app/output/answer.json","status":"ok"}]',
        )))
        with TemporaryDirectory() as directory:
            agent = SimpleNamespace(max_turns=6, options=MinimalAgent.parse_options(), logs_dir=Path(directory),
                                    name=lambda: 'agent', version=lambda: 'test', session_id='test',
                                    model_connection=SimpleNamespace(model_id='vnptai-hackathon-2026/v-flash',
                                                                     api_key='fixture', resolved_base_url='https://example.invalid'))
            with (patch.dict('os.environ', {'VNPTAI_MODELS': agent.model_connection.model_id}),
                  patch('personal_harness.minimal_harness.AsyncOpenAI', return_value=client),
                  patch('personal_harness.minimal_harness.run_tool', new=AsyncMock(side_effect=[
                      ({}, frame), ({}, profile), ({}, sources),
                  ])),
                  patch('personal_harness.minimal_harness.visible_credit_sources', return_value=observed)):
                await MinimalAgent.run(agent, 'Dùng màn hình desktop ảo (`http://screen.local`, token ở `/app/.screen_token`). '
                                       'Đối chiếu hóa đơn, khoản thu và hạn mức. Ghi `/app/output/answer.json`.',
                                       environment, AgentContext())
            trace = json.loads((agent.logs_dir / 'trajectory.json').read_text(encoding='utf-8'))
        for request in client.chat.completions.create.await_args_list[1:3]:
            self.assertEqual(request.kwargs['tool_choice'], 'required')
            self.assertEqual([tool['function']['name'] for tool in request.kwargs['tools']], ['check_credit_ledger'])
        phases = [step['extra']['credit_ledger_customer'] for step in trace['steps']
                  if 'credit_ledger_customer' in step.get('extra', {})]
        self.assertEqual(phases, ['AC-78', 'AC-78'])
        calculations = [json.loads(result['content']) for step in trace['steps']
                        if any(call['function_name'] == 'check_credit_ledger' for call in step.get('tool_calls', ()))
                        for result in step['observation']['results']]
        self.assertEqual(calculations[0]['invoice_balances'], {'IN-22': 4_000_000})
        self.assertEqual(calculations[0]['orders'][0]['projected_exposure'], 10_000_000)
        self.assertEqual(calculations[0]['limit'], 10_000_000)
        self.assertFalse(calculations[0]['orders'][0]['above_limit'])

    async def test_returns_to_verified_queue_after_readback_when_an_order_remains(self):
        def frame(name, labels=(), **fields):
            return {'ok': True, 'path': f'/tmp/{name}.png', 'frame_sha256': name, 'size': [1280, 720],
                    'image_base64': 'example', 'media_type': 'image/png',
                    'labels': [{'text': label, 'center': [x, y]} for label, x, y in labels], **fields}

        home = frame('home', initial_browser_url='http://app.local:8080/')
        queue_labels = [('Số đơn', 130, 260)]
        order_links = []
        for record, y, clock in [('OR-53', 320, '07:10'), ('OR-61', 360, '08:23')]:
            order_links.append({'text': record, 'center': [130, y]})
            queue_labels.extend([(f'03-07-2025 {clock}', 350, y), ('6.000.000 đ', 600, y),
                                 ('Chờ xét hạn mức', 900, y), ('Khách (AC-78)', 200, y)])
        queue = frame('queue', queue_labels, link_labels=order_links)
        saved = frame('saved', [('Đơn bán chịu OR-53', 250, 180), ('Trạng thái: Đã duyệt', 250, 220)])
        next_order = frame('detail', [('Đơn bán chịu OR-61', 250, 180)])
        click = {'actions': [{'type': 'click', 'x': 280, 'y': 230}]}
        client = MagicMock()
        client.__aenter__.return_value = client
        client.chat.completions.create = AsyncMock(side_effect=[
            self.response('tool_calls', 'view_remote_screen', click),
            self.response('tool_calls', 'view_remote_screen', click),
            self.response('tool_calls', 'view_remote_screen', click),
            *[self.response('stop') for _ in range(4)],
        ])
        tool = AsyncMock(side_effect=[
            ({}, dict(home)), ({}, dict(queue)), (click, dict(home)), ({}, dict(queue)),
            (click, saved), ({}, dict(home)), ({}, dict(queue)), ({}, next_order),
        ])
        environment = SimpleNamespace(exec=AsyncMock(return_value=SimpleNamespace(
            return_code=0, stdout='[{"path":"/app/output/answer.json","status":"ok"}]',
        )))
        with TemporaryDirectory() as directory:
            agent = SimpleNamespace(max_turns=5, options=MinimalAgent.parse_options(), logs_dir=Path(directory),
                                    name=lambda: 'agent', version=lambda: 'test', session_id='test',
                                    model_connection=SimpleNamespace(model_id='vnptai-hackathon-2026/v-flash',
                                                                     api_key='fixture', resolved_base_url='https://example.invalid'))
            with (patch.dict('os.environ', {'VNPTAI_MODELS': agent.model_connection.model_id}),
                  patch('personal_harness.minimal_harness.AsyncOpenAI', return_value=client),
                  patch('personal_harness.minimal_harness.run_tool', new=tool),
                  patch('personal_harness.minimal_harness.pending_queue_action',
                        side_effect=lambda _, screen: click['actions'][0] if screen['frame_sha256'] == 'home' else None)):
                await MinimalAgent.run(agent, 'Dùng desktop ảo (`http://screen.local`, token ở `/app/.screen_token`). '
                                       'Đối chiếu hóa đơn và khoản thu. Xét hạn mức các đơn "Chờ xét hạn mức". '
                                       'Ghi `/app/output/answer.json`.', environment, AgentContext())
        followup = client.chat.completions.create.await_args_list[2].kwargs
        self.assertEqual(followup['tool_choice'], {'type': 'function', 'function': {'name': 'view_remote_screen'}})
        self.assertEqual(json.loads(tool.await_args_list[5].args[1].arguments),
                         {'actions': [{'type': 'return_to_start'}]})
        self.assertEqual(json.loads(tool.await_args_list[6].args[1].arguments), click)
        self.assertEqual(json.loads(tool.await_args_list[7].args[1].arguments),
                         {'actions': [{'type': 'click', 'x': 130, 'y': 360}]})
