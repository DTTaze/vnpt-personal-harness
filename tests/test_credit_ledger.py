import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import AsyncMock, MagicMock, patch

from harbor.models.agent.context import AgentContext

from personal_harness.desktop.interaction.guards import return_to_queue_after_save
from personal_harness.desktop.workflows.credit.decisions import (
    confirmed_credit_order,
    credit_decision_request,
    credit_modal_button,
    modal_reason_field,
    observed_credit_readback,
)
from personal_harness.desktop.workflows.credit.evidence import (
    customer_reference_batch,
    observed_credit_order,
    observed_order_customer,
    pending_credit_orders,
    visible_credit_sources,
    visible_customer_limit,
)
from personal_harness.desktop.workflows.credit.ledger import (
    apply_observed_limit,
    check_credit_ledger,
    credit_ledger_inputs,
    credit_ledger_tool_for,
)
from personal_harness.desktop.workflows.progress import (
    document_text_message,
    remember_document_text,
)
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
        screen = {'labels': [*rows, customer, first, second], 'link_labels': [first, second, customer]}
        self.assertEqual(pending_credit_orders(screen, 'Chờ xét hạn mức'), [
            {'id': 'OR-53', 'customer': 'AC-78', 'ordered_at': '2025-09-13T07:31', 'amount': 3_140_000, 'prepaid': True},
        ])

    def test_decision_matches_live_order_heading_and_visible_control(self):
        order = {'labels': [{'text': 'Đơn bán OR-53', 'center': [230, 165]}],
                 'controls': [{'text': 'Từ chối', 'bounds': [970, 143, 1030, 186]}]}
        actions = {'actions': [{'type': 'click', 'x': 991, 'y': 161}]}
        self.assertEqual(credit_decision_request(order, actions, {'OR-53': {}}), ('OR-53', False))
        self.assertIsNone(credit_decision_request(order, actions, {'OR-54': {}}))
        navigation = {'actions': [{'type': 'click_link', 'text': 'OR-54'}, *actions['actions']]}
        self.assertIsNone(credit_decision_request(order, navigation, {'OR-53': {}}))

    def test_customer_missing_from_queue_can_be_read_at_the_order_heading(self):
        frame = {'ok': True, 'labels': [
            {'text': 'Đơn bán chịu OR-53', 'center': [275, 143]},
            {'text': 'Khách hàng: Công ty A', 'center': [268, 200]},
            {'text': 'AC-78)', 'center': [390, 200]},
            {'text': 'AC-90)', 'center': [390, 225]},
        ]}
        self.assertEqual(observed_order_customer(frame), ('OR-53', 'AC-78'))
        self.assertIsNone(observed_order_customer({**frame, 'labels': frame['labels'][1:]}))

    def test_post_confirmation_history_returns_to_queue_only_after_a_scoped_final_status(self):
        checkpoint = {'link_label': 'OR-53', 'read_back_ocr': 'Tình trạng: Đã duyệt'}
        self.assertEqual(confirmed_credit_order(checkpoint, {'OR-53': {}}), 'OR-53')
        self.assertIsNone(confirmed_credit_order(checkpoint, {'OR-54': {}}))
        pending = {**checkpoint, 'read_back_ocr': 'Tình trạng: Chờ duyệt'}
        self.assertIsNone(confirmed_credit_order(pending, {'OR-53': {}}))
        for back in ({'type': 'back'}, {'type': 'key', 'keys': ['alt', 'left']}, {'type': 'click', 'x': 23, 'y': 64}):
            batch = {'actions': [back, {'type': 'click', 'x': 310, 'y': 244}], 'delay_ms': 400}
            self.assertEqual(return_to_queue_after_save(batch), {'actions': [{'type': 'return_to_start'}], 'delay_ms': 400})
        self.assertIsNone(return_to_queue_after_save({'actions': [{'type': 'click', 'x': 23, 'y': 270}]}))

    def test_direct_save_readback_uses_the_split_heading_and_matching_status_row(self):
        labels = [{'text': 'Đơn bán chịu', 'center': [200, 203]}, {'text': 'OR-53', 'center': [324, 201]},
                  {'text': 'Trạng thái', 'center': [130, 358]}, {'text': 'Đã duyệt', 'center': [309, 357]}]
        frame = {'ok': True, 'labels': labels}
        self.assertEqual(observed_credit_readback(frame, {'OR-53': {}}), ('OR-53', 'Đã duyệt'))
        rejected = {**frame, 'labels': [*labels[:-1], {**labels[-1], 'text': 'x Từ chối'}]}
        self.assertEqual(observed_credit_readback(rejected, {'OR-53': {}}), ('OR-53', 'x Từ chối'))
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
    async def test_truncated_calculator_call_retries_against_the_same_customer_sources(self):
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

        frame = {'ok': True, 'path': '/tmp/desktop.png', 'frame_sha256': 'frame', 'size': [1280, 720],
                 'image_base64': 'example', 'media_type': 'image/png'}
        profile = {**frame, 'labels': [{'text': 'Khách hàng AC-78', 'center': [330, 160]},
                                       {'text': 'Hạn mức công nợ: 10.000.000 đ', 'center': [400, 220]}],
                   'link_labels': [{'text': 'Hóa đơn của khách · Khoản thu của khách', 'center': [440, 260]}]}
        sources = {**frame, 'checkpoints': [{**frame, 'target_label': label}
                                           for label in ('Hóa đơn của khách', 'Khoản thu của khách')]}
        observed = {'invoices': [{'id': 'IN-22', 'due': '2025-07-10', 'amount': 4_000_000}], 'allocations': []}
        requested = {'customer': 'AC-78', 'as_of': '2025-07-03', 'overdue_after_days': 0,
                     'invoices': '[{"id":"IN-99"}]', 'allocations': '[]',
                     'orders': json.dumps([{'id': 'OR-53', 'ordered_at': '2025-07-03T07:32', 'amount': 6_000_000,
                                           'prepaid': False}])}
        calls = [response('tool_calls', 'view_remote_screen', {'actions': [{'type': 'click', 'x': 300, 'y': 200}]}),
                 response('length'), response('tool_calls', 'check_credit_ledger', requested),
                 *[response('stop') for _ in range(4)]]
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
                  patch('personal_harness.desktop.workflows.credit.observation.visible_credit_sources', return_value=observed)):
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
