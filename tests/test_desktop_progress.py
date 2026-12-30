import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from personal_harness.desktop_progress import (
    approval_checkpoint_report, approval_checkpoint_script, approval_report_cleanup_script,
    approval_report_department, approval_report_readback, attempted_approval_records,
    confirmation_preview_summary, desktop_checkpoint_message, desktop_progress_message, document_text_message,
    fill_visible_reason_first, final_approval_confirmation, observed_x11_table_maximum, remember_approval_detail,
    remember_confirmation_readback,
    remember_desktop_checkpoints, remember_document_text, repeated_desktop_confirmation, scoped_review_rows, stop_before_visible_undo,
    update_desktop_progress,
    visible_balance_rows,
)
from personal_harness.remote_desktop import return_to_queue_after_save


class DesktopProgressTests(TestCase):
    def test_x11_maximum_keeps_visible_rows_and_requests_the_exact_row_for_readback(self):
        def label(text, x, y):
            return {'text': text, 'center': [x, y]}

        instruction = 'Điền đơn vị có sản lượng năm 2027 cao nhất trong bảng.'
        headers = [label('Đơn vị', 118, 60), label('Sản lượng năm 2027', 500, 60)]
        frame = {'size': [960, 720], 'labels': [
            *headers, label('Bình Minh', 120, 84), label('108.420', 486, 84),
            label('Sông Lam', 117, 108), label('113.580', 487, 109),
            label('An', 100, 132), label('119.900 4', 483, 133),
        ]}
        evidence = observed_x11_table_maximum(frame, instruction)
        self.assertEqual(evidence['candidate_y'], 133)
        self.assertEqual(evidence['rows'][-1], {'label': 'An', 'amount_ocr': '119.900 4', 'y': 133})
        self.assertEqual(evidence['candidate_region'], [0, 120, 665, 27])
        self.assertIsNone(observed_x11_table_maximum(frame, instruction.replace('2027', '2028')))
        frame['labels'][-1]['text'] = '113.580'
        self.assertIsNone(observed_x11_table_maximum(frame, instruction))

    def test_payment_report_uses_scoped_details_and_a_saved_screen(self):
        def label(text, x, y):
            return {'text': text, 'center': [x, y]}

        department = approval_report_department('Xử lý phiếu chi của **Phòng Vận hành** đang chờ duyệt.')
        other = 'Phòng Tài chính'
        details, saved = {}, {}
        detail = {'ok': True, 'labels': [
            label('Phiếu chi VX-903', 130, 150), label('Phòng Vận hành - Người đề nghị', 340, 218),
            label('Số tiền', 260, 244), label('2,731,500 đ - Nội dung: Vật tư', 475, 242),
            label('Số tiền: 3.600.000 đồng', 320, 450),
        ]}
        self.assertIsNone(remember_approval_detail(details, detail, other))
        self.assertEqual(remember_approval_detail(details, detail, department), 'VX-903')
        approval_report_readback(details, saved, None, detail, [], {})
        self.assertFalse(saved)
        approval_report_readback(details, saved, None, {**detail, 'confirmed_desktop_record': 'VX-903'}, [], {
            'VX-903': (('rejected', ()), 'Tình trạng: Từ chối'),
        })
        self.assertFalse(saved)
        before = {'labels': [label('http://sample.local/detail?ma=VX-903', 270, 62),
                             label('Chú thích TT: CD Chờ duyệt DD Đã duyệt TC Từ chối', 410, 650)]}
        action = [{'type': 'choose_option', 'text': 'DD'}]
        after = {**detail, 'resolved_clicks': [{'text': 'DD'}, {'text': 'Lưu (1)'}]}
        approval_report_readback(details, saved, before, after, action, {})
        self.assertFalse(saved)
        after['labels'] = [*detail['labels'], label('Đã lưu 1 thay đổi.', 100, 195)]
        approval_report_readback(details, saved, before, after, action, {})
        self.assertEqual(approval_checkpoint_report(saved), {
            'da_duyet': ['VX-903'], 'tu_choi': {}, 'tong_tien_duyet': 2731500,
        })

    def test_table_approval_reads_back_rejection_after_returning_to_the_list(self):
        def label(text, y):
            return {'text': text, 'center': [210, y]}

        details, saved = {'VX-17': 425000, 'VX-24': 990000}, {}
        before = {'labels': [label('sample.local/review?ref=vx-17', 64),
                             label('CD Chờ duyệt DD Đã duyệt TC Từ chối', 637)]}
        after = {'ok': True, 'labels': [label('Phiếu chi VX-17', 188), label('Đã lưu 1 thay đổi.', 228)],
                 'resolved_clicks': [{'text': 'TC'}, {'text': 'Lưu (2)'}]}
        actions = [{'type': 'choose_option', 'text': 'TC'}, {'type': 'fill', 'values': ['MISSING_REVIEW']},
                   {'type': 'click_control', 'text': 'Lưu'}]
        approval_report_readback(details, saved, before, after, actions, {})
        self.assertFalse(saved)

        queue = {'ok': True, 'task_label_matches': [
            {'same_row': [label('VX-24', 404), label('TC', 404), label('MISSING_REVIEW', 404)]},
            {'same_row': [label('VX-17', 438), label('TC', 438), label('PREVIOUS_REASON', 438)]},
        ]}
        open_queue = [{'type': 'click_link', 'text': 'Danh sách'}]
        approval_report_readback(details, saved, after, queue, open_queue, {})
        self.assertFalse(saved)
        queue['task_label_matches'][1]['same_row'][-1] = label('MISSING_REVIEW.', 438)
        approval_report_readback(details, saved, after, queue, open_queue, {})
        self.assertEqual(saved, {'VX-17': ('rejected', 'MISSING_REVIEW')})

        next_detail = {'ok': True, 'labels': [label('sample.local/review?ref=vx-24', 64)]}
        approval_report_readback(details, saved, queue, next_detail, [{'type': 'click_link', 'text': 'VX-24'}], {})
        approved_screen = {'ok': True, 'labels': [label('Phiếu chi VX-24', 188), label('Đã lưu 1 thay đổi.', 228)],
                           'resolved_clicks': [{'text': 'DD'}, {'text': 'Lưu (1)'}]}
        approval_report_readback(details, saved, next_detail, approved_screen, [{'type': 'choose_option', 'text': 'DD'}], {})
        self.assertEqual(approval_checkpoint_report(saved), {
            'da_duyet': ['VX-24'], 'tu_choi': {'VX-17': 'MISSING_REVIEW'}, 'tong_tien_duyet': 990000,
        })

    def test_payment_report_preserves_an_independent_report(self):
        report = approval_checkpoint_report({'VX-903': ('approved', 2731500)})
        earlier = approval_checkpoint_report({'VX-921': ('rejected', 'MISSING_SIGN')})
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'answer.json'
            scope = {}
            exec(approval_checkpoint_script(str(path), report, None), scope)
            self.assertEqual(scope['result'], report)
            path.write_text(json.dumps(earlier), encoding='utf-8')
            with self.assertRaises(SystemExit):
                exec(approval_checkpoint_script(str(path), report, None), {})
            self.assertEqual(json.loads(path.read_text(encoding='utf-8')), earlier)
            scope = {}
            exec(approval_checkpoint_script(str(path), report, earlier), scope)
            self.assertEqual(scope['result'], report)

    def test_approval_report_cleanup_only_removes_additions_to_the_readbacks(self):
        record = 'VX-47'
        details = {record: 450000, 'VX-58': 840000}
        before = {'labels': [{'text': 'sample.local/review/vx-47', 'center': [210, 62]}]}
        press = {'type': 'click', 'x': 330, 'y': 420}
        self.assertEqual(attempted_approval_records(details, before, before, [press]), {record})
        self.assertEqual(attempted_approval_records(details, before, {}, [{'type': 'scroll'}]), set())
        self.assertIsNone(attempted_approval_records(details, before, {}, [press]))
        self.assertIsNone(attempted_approval_records(details, before, before, [press, press]))
        checkpoint = approval_checkpoint_report({record: ('approved', 450000), 'VX-58': ('rejected', 'NEED_REVIEW')})
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'answer.json'
            script = approval_report_cleanup_script(str(path), checkpoint)
            extra = {**checkpoint, 'da_duyet': [record, 'VX-16'], 'tong_tien_duyet': 640000}
            path.write_text(json.dumps(extra), encoding='utf-8')
            scope = {}
            exec(script, scope)
            self.assertEqual(scope['result'], checkpoint)
            for draft in (checkpoint, {**extra, 'da_duyet': ['VX-16']},
                          {**extra, 'tu_choi': {'VX-58': 'ANOTHER_REASON'}}):
                path.write_text(json.dumps(draft), encoding='utf-8')
                with self.assertRaises(SystemExit):
                    exec(script, {})
                self.assertEqual(json.loads(path.read_text(encoding='utf-8')), draft)

    def test_direct_payment_status_requires_a_pending_before_screen_and_same_record(self):
        record = 'VX-76'
        details, saved = {record: 351200}, {}
        before = {'labels': [
            {'text': 'http://sample.local/detail/vx-76', 'center': [270, 62]},
            {'text': 'Trạng thái hiện tại: Chờ duyệt', 'center': [300, 290]},
        ]}
        after = {'ok': True, 'labels': [
            {'text': 'Phiếu chi VX-76', 'center': [200, 150]},
            {'text': 'Trạng thái hiện tại: Đã duyệt', 'center': [300, 275]},
        ], 'resolved_clicks': [{'text': 'Duyệt phiếu'}]}
        actions = [{'type': 'click_control', 'text': 'Duyệt phiếu'}]
        approval_report_readback(details, saved, None, after, actions, {})
        self.assertFalse(saved)
        approval_report_readback(details, saved, before, after, actions, {})
        self.assertEqual(saved, {record: ('approved', 351200)})

    def test_last_turn_can_finish_a_previously_requested_scoped_approval(self):
        record = 'VX-78'
        frame = {'ok': True, 'labels': [
            {'text': 'Xác nhận thao tác', 'center': [330, 150]},
            {'text': 'Bạn sắp duyệt phiếu chi', 'center': [400, 201]},
            {'text': record, 'center': [420, 330]},
        ], 'controls': [{'text': 'Xác nhận', 'kind': 'button', 'center': [301, 244], 'bounds': [260, 230, 345, 258]}],
                 'resolved_clicks': [{'text': 'Duyệt phiếu'}]}
        actions = [{'type': 'click_control', 'text': 'Duyệt phiếu'}, {'type': 'wait'}]
        self.assertIsNone(final_approval_confirmation(frame, actions, {}, {}))
        self.assertIsNone(final_approval_confirmation({**frame, 'resolved_clicks': []}, actions, {record: 120}, {}))
        self.assertIsNone(final_approval_confirmation(frame, actions, {record: 120}, {record: (('approved', ()), 'Đã duyệt')}))
        self.assertEqual(final_approval_confirmation(frame, actions, {record: 120}, {}), {'type': 'click', 'x': 301, 'y': 244})

    def test_scope_reminder_keeps_ambiguous_rows_and_skips_visible_final_status(self):
        def match(record, status, department='Phòng Vận hành'):
            cells = [{'text': value} for value in [record, department, 'Ngô Lâm', '400.000 đ', status]]
            return {'phrase': 'Phòng Vận hành', 'text': department, 'same_row': cells}

        self.assertEqual(scoped_review_rows([
            match('REQ-72', 'Đã duyệt'), match('REQ-84', 'c5'), match('903', 'Chờ duyệt'),
            match('REQ-33', 'Chờ duyệt', 'Phòng Tài chính'),
        ]), [
            'REQ-84 | Phòng Vận hành | Ngô Lâm | 400.000 đ | c5',
            '903 | Phòng Vận hành | Ngô Lâm | 400.000 đ | Chờ duyệt',
        ])

    def test_saved_decision_routes_a_missing_link_only_when_queue_recovery_is_enabled(self):
        select = {'actions': [{'type': 'click_link', 'text': 'Xem hồ sơ'}, {'type': 'capture'}]}
        self.assertIsNone(return_to_queue_after_save(select))
        self.assertIsNone(return_to_queue_after_save(select, observed_links=[{'text': 'Xem hồ sơ đã lưu'}]))
        self.assertEqual(return_to_queue_after_save(select, observed_links=[]),
                         {'actions': [{'type': 'return_to_start'}]})
        select['actions'].insert(1, {'type': 'click', 'x': 300, 'y': 400})
        self.assertIsNone(return_to_queue_after_save(select, observed_links=[]))

        link = {'type': 'click_link', 'x': 308, 'y': 446}
        capture = {'type': 'capture'}
        self.assertEqual(return_to_queue_after_save({'actions': [link, capture]}, observed_links=[]),
                         {'actions': [{'type': 'return_to_start'}]})
        self.assertIsNone(return_to_queue_after_save({'actions': [link]}))
        self.assertIsNone(return_to_queue_after_save(
            {'actions': [link]}, observed_links=[{'text': 'Danh sách', 'center': [308, 446]}]))
        self.assertIsNone(return_to_queue_after_save({'actions': [{**link, 'type': 'click'}]}, observed_links=[]))

    def test_form_edits_stop_before_coordinates_on_the_undo_button(self):
        frame = {'ok': True, 'controls': [
            {'kind': 'button', 'text': 'Hoàn tác', 'bounds': [135, 305, 210, 331]},
        ]}
        select = {'type': 'choose_option', 'x': 302, 'y': 423, 'text': 'RETURNED'}
        fill = {'type': 'fill_label', 'text': 'Mã lý do', 'values': ['NOT_ELIGIBLE']}
        undo = {'type': 'click', 'x': 181, 'y': 310}
        wait = {'type': 'wait', 'ms': 300}
        self.assertEqual(stop_before_visible_undo(frame, json.dumps({'actions': [select, fill, undo, wait]})),
                         {'actions': [select, fill]})
        for actions in ([undo], [select, fill, {**undo, 'x': 95}],
                        [fill, {'type': 'click_control', 'text': 'Hoàn tác'}],
                        [fill, {'type': 'scroll', 'x': 260, 'y': 300, 'dy': 2}, undo]):
            self.assertIsNone(stop_before_visible_undo(frame, json.dumps({'actions': actions})))
        self.assertIsNone(stop_before_visible_undo({**frame, 'region': [0, 0, 500, 500]},
                                                   json.dumps({'actions': [fill, undo]})))

    def test_fill_reason_before_repeated_rejection_when_the_field_is_visible(self):
        label = {'text': 'Mã lý do', 'center': [225, 322]}
        field = {'kind': 'field', 'center': [505, 320], 'bounds': [350, 305, 660, 335]}
        frame = {'ok': True, 'labels': [label], 'controls': [field]}
        click = {'type': 'click_control', 'text': 'Từ chối phiếu'}
        fill = {'type': 'fill', 'x': 505, 'y': 320, 'values': ['OUT_OF_SCOPE']}
        readback = {'type': 'capture'}
        actions = {'actions': [click, fill, click, readback]}
        self.assertEqual(fill_visible_reason_first(frame, json.dumps(actions)),
                         {'actions': [fill, click, readback]})
        wrong_field = {**fill, 'y': 360}
        self.assertIsNone(fill_visible_reason_first(frame, json.dumps({'actions': [click, wrong_field, click]})))
        self.assertIsNone(fill_visible_reason_first({**frame, 'controls': []}, json.dumps(actions)))
        different = {'type': 'click_control', 'text': 'Lưu'}
        self.assertIsNone(fill_visible_reason_first(frame, json.dumps({'actions': [click, fill, different]})))

        button = {'kind': 'button', 'text': 'Khéng duyệt', 'center': [250, 364], 'bounds': [180, 350, 321, 380]}
        positioned = {'type': 'click_control', 'x': 250, 'y': 364}
        wait = {'type': 'wait', 'ms': 500}
        outgoing = json.dumps({'actions': [positioned, fill, wait, positioned, readback]})
        self.assertEqual(fill_visible_reason_first({**frame, 'controls': [field, button]}, outgoing),
                         {'actions': [fill, wait, {**positioned, 'text': button['text']}, readback]})
        self.assertIsNone(fill_visible_reason_first(frame, outgoing))
        accept = {**button, 'text': 'Duyệt phiếu'}
        self.assertIsNone(fill_visible_reason_first({**frame, 'controls': [field, accept]}, outgoing))

    def test_policy_notes_keep_observed_rule_order_without_caching_other_documents(self):
        notes = {}
        remember_document_text(notes, {
            'document_label': 'records.local/report.pdf', 'document_text': 'Báo cáo vận chuyển', 'path': '/tmp/report.png',
        }, policy_only=True)
        self.assertEqual(notes, {})
        remember_document_text(notes, {
            'document_label': 'records.local/quy_che.pdf', 'document_text': 'Quy chế - Chrome',
            'path': '/tmp/preview.png', 'document_text_unreadable': True,
        }, policy_only=True)
        self.assertEqual(notes, {})
        remember_document_text(notes, {
            'document_label': 'records.local/quy_che.pdf#page=1', 'path': '/tmp/rules.png',
            'document_text': 'Điều 1. Xét hạn mức trước. Điều 2. Kiểm chữ ký.',
        }, policy_only=True)
        message = document_text_message(notes)['content']
        self.assertIn('Xét hạn mức trước. Điều 2. Kiểm chữ ký.', message)
        self.assertIn('/tmp/rules.png', message)

    def test_remembers_named_desktop_observations_after_leaving_the_page(self):
        evidence = {}
        labels = [
            {"text": "Địa chỉ ứng dụng", "center": [350, 63]},
            {"text": "Hồ sơ số 14", "center": [60, 120]},
            {"text": "Ngày lập 02/01/2026", "center": [340, 365]},
            {"text": "Dấu xác nhận", "center": [710, 540]},
            {"text": "Thanh tác vụ", "center": [250, 705]},
        ]
        first = {"target_label": "HS-14", "path": "/tmp/one.png", "taskbar_top": 691, "labels": labels}
        second = {**first, "target_label": "HS-15", "path": "/tmp/two.png"}
        remember_desktop_checkpoints(evidence, {"checkpoints": [first, second]})
        text = desktop_checkpoint_message(evidence)["content"]
        self.assertIn('/tmp/one.png', text)
        self.assertIn('Dấu xác nhận', text)
        self.assertNotIn('Địa chỉ ứng dụng', text)
        self.assertNotIn('Thanh tác vụ', text)
        self.assertNotIn('/tmp/one.png', desktop_checkpoint_message(evidence, limit=180)["content"])

    def test_merges_progress_and_clears_a_completed_action_after_read_back(self):
        notes = {}
        opened = {"item": "Hồ sơ A", "observed": "Tài liệu khớp mã 12", "to_do": "Lưu quyết định"}
        self.assertTrue(update_desktop_progress(notes, {"items": [opened]})["ok"])
        self.assertIn("Lưu quyết định", desktop_progress_message(notes)["content"])

        saved = {"item": "Hồ sơ A", "read_back": "Ứng dụng hiện Đã đóng"}
        self.assertTrue(update_desktop_progress(notes, {"items": [saved]})["ok"])
        self.assertEqual(notes, {"Hồ sơ A": {
            "observed": "Tài liệu khớp mã 12", "read_back": "Ứng dụng hiện Đã đóng",
        }})

    def test_keeps_column_values_and_calculation_for_the_same_visible_row(self):
        labels = [{'text': text, 'center': [x, y]} for text, x, y in [
            ('Được hưởng', 670, 280), ('Đã dùng', 895, 279), ('Còn lại', 1080, 280),
            ('20', 710, 307), ('13', 920, 308), ('7', 1100, 306), ('19', 931, 364),
        ]]
        values = {'allocated': 20, 'used': 13, 'remaining_visible': 7, 'allocated_minus_used': 7}
        self.assertEqual(visible_balance_rows(labels), [values])
        without_remaining = {key: value for key, value in values.items() if key != 'remaining_visible'}
        self.assertEqual(visible_balance_rows([*labels[:5], labels[-1]]), [without_remaining])
        ambiguous = {'text': '12', 'center': [912, 306]}
        self.assertEqual(visible_balance_rows([*labels, ambiguous]), [])
        evidence = {}
        frame = {'target_label': 'REQ-18', 'path': '/tmp/record.png', 'labels': labels, 'balance_rows': [values]}
        remember_desktop_checkpoints(evidence, {'checkpoints': [frame]})
        self.assertIn('"allocated_minus_used": 7', desktop_checkpoint_message(evidence)['content'])

    def test_stores_confirmation_readback_only_for_the_same_record_and_confirm_button(self):
        before = {'path': '/tmp/preview.png', 'labels': [
            {'text': 'Xác nhận thao tác', 'center': [100, 170]},
            {'text': 'REF-438', 'center': [600, 320]},
            {'text': 'LIMIT_EXCEEDED', 'center': [630, 360]},
        ], 'controls': [{'text': 'Xác nhận', 'kind': 'button', 'bounds': [300, 230, 390, 260]}]}
        after = {'path': '/tmp/detail.png', 'ok': True, 'labels': [
            {'text': 'Hồ sơ REF-438', 'center': [100, 150]},
            {'text': 'Tình trạng: Từ chối', 'center': [101, 250]},
        ]}
        action = {'type': 'click', 'x': 322, 'y': 244}
        evidence = {}
        self.assertFalse(remember_confirmation_readback(evidence, before, after, [{**action, 'y': 280}]))
        self.assertFalse(remember_confirmation_readback(evidence, before, {**after, 'labels': after['labels'][1:]}, [action]))
        self.assertTrue(remember_confirmation_readback(evidence, before, after, [action]))
        message = desktop_checkpoint_message(evidence)['content']
        self.assertIn('LIMIT_EXCEEDED', message)
        self.assertIn('Tình trạng: Từ chối', message)
        self.assertIn('/tmp/preview.png', message)
        self.assertIn('/tmp/detail.png', message)

    def test_reopened_preview_blocks_only_the_same_decision_with_saved_evidence(self):
        preview = {'path': '/tmp/preview.png', 'labels': [
            {'text': 'Xác nhận thao tác', 'center': [100, 170]},
            {'text': 'Bạn sắp từ chối hồ sơ', 'center': [100, 205]},
            {'text': 'RQ-817', 'center': [600, 320]},
            {'text': 'MISSING_RECEIPT', 'center': [630, 360]},
        ], 'controls': [{'text': 'Xác nhận', 'kind': 'button', 'bounds': [300, 230, 390, 260]}]}
        detail = {'path': '/tmp/detail.png', 'ok': True, 'labels': [
            {'text': 'Hồ sơ RQ-817', 'center': [100, 150]},
            {'text': 'Tình trạng: Từ chối', 'center': [101, 250]},
        ]}
        confirm = {'type': 'click', 'x': 322, 'y': 244}
        capture = {'type': 'capture'}
        arguments = json.dumps({'actions': [confirm, capture]})
        confirmed = {}
        self.assertEqual(confirmation_preview_summary(preview, confirmed), {
            'record': 'RQ-817', 'confirm_center': [345, 245], 'decision': 'rejected',
            'reason_labels': ('missing_receipt',), 'already_saved': False,
        })
        unclear_approval = {**preview, 'labels': [
            *preview['labels'][:1], {'text': 'Bạn Sip duyệt hồ sơ', 'center': [100, 205]}, preview['labels'][2],
        ]}
        self.assertEqual(confirmation_preview_summary(unclear_approval, confirmed)['decision'], 'approved')
        self.assertIsNone(repeated_desktop_confirmation(confirmed, preview, arguments))
        self.assertTrue(remember_confirmation_readback({}, preview, detail, [confirm, capture], confirmed=confirmed))

        reopened = {**preview, 'labels': list(reversed(preview['labels']))}
        self.assertTrue(confirmation_preview_summary(reopened, confirmed)['already_saved'])
        self.assertIsNone(confirmation_preview_summary(detail, confirmed))
        _, result = repeated_desktop_confirmation(confirmed, reopened, arguments)
        self.assertEqual((result['error'], result['record']), ('decision_already_saved', 'RQ-817'))
        for original, replacement in [('RQ-817', 'RQ-912'), ('MISSING_RECEIPT', 'MISSING_DATE'),
                                      ('Bạn sắp từ chối hồ sơ', 'Bạn sắp duyệt hồ sơ')]:
            changed = {**preview, 'labels': [{**label, 'text': replacement if label['text'] == original else label['text']}
                                             for label in preview['labels']]}
            self.assertIsNone(repeated_desktop_confirmation(confirmed, changed, arguments))
        self.assertIsNone(repeated_desktop_confirmation(confirmed, preview, json.dumps({'actions': [{'type': 'back'}]})))

    def test_rejection_preview_reads_the_reason_row_independently_of_notes(self):
        preview = {'labels': [
            {'text': 'Xác nhận thao tác', 'center': [140, 151]},
            {'text': 'Bạn sắp không duyệt hồ sơ.', 'center': [370, 206]},
            {'text': 'FZ-532', 'center': [640, 310]},
            {'text': 'Mã lý do', 'center': [220, 342]},
            {'text': 'Ghi chú', 'center': [220, 377]},
            {'text': 'CHECK_DATE', 'center': [640, 377]},
        ], 'controls': [{'text': 'Xác nhận', 'kind': 'button', 'bounds': [290, 226, 375, 257]}]}
        empty = confirmation_preview_summary(preview, {})
        self.assertEqual(empty['decision'], 'rejected')
        self.assertEqual(empty['reason_labels'], ())
        self.assertTrue(empty['reason_value_unread'])
        filled = {**preview, 'labels': [*preview['labels'], {'text': 'REVIEW_LATER', 'center': [643, 346]}]}
        result = confirmation_preview_summary(filled, {})
        self.assertEqual(result['reason_labels'], ('review_later',))
        self.assertNotIn('reason_value_unread', result)

    def test_rejects_the_whole_batch_if_an_item_is_invalid(self):
        notes = {"Hồ sơ A": {"observed": "Đã mở"}}
        valid = {"item": "Hồ sơ A", "read_back": "Đã đóng"}
        invalid = {"item": "Hồ sơ B", "unrecognized": "Sai trường"}
        self.assertFalse(update_desktop_progress(notes, {"items": [valid, invalid]})["ok"])
        self.assertEqual(notes, {"Hồ sơ A": {"observed": "Đã mở"}})

    def test_blank_optional_field_does_not_reject_data_for_other_records(self):
        notes = {}
        items = [{"item": "Hồ sơ A", "observed": "Ngoài phạm vi", "to_do": ""},
                 {"item": "Hồ sơ B", "observed": "Chờ lưu", "to_do": "Lưu"}]
        self.assertTrue(update_desktop_progress(notes, {"items": items})["ok"])
        self.assertEqual(notes, {"Hồ sơ A": {"observed": "Ngoài phạm vi"},
                                 "Hồ sơ B": {"observed": "Chờ lưu", "to_do": "Lưu"}})

    def test_keeps_rule_observations_longer_than_a_pending_action(self):
        notes = {}
        source = "Điều khoản và số liệu đã quan sát. " * 18
        observed = {"item": "Quy chế", "observed": source}
        self.assertTrue(update_desktop_progress(notes, {"items": [observed]})["ok"])
        self.assertEqual(notes["Quy chế"]["observed"], source.strip())

        invalid = {"item": "Quy chế", "to_do": source}
        result = update_desktop_progress(notes, {"items": [observed, invalid]})
        self.assertEqual(result["error"], "item_too_long")
        self.assertEqual((result["index"], result["field"], result["max_length"]), (2, "to_do", 360))

    def test_bounds_context_to_recent_progress(self):
        notes = {f"Bản ghi {i}": {"observed": 'Nội dung đã đọc ' * 10} for i in range(6)}
        message = desktop_progress_message(notes, limit=500)
        self.assertIn("Bản ghi 5", message["content"])
        self.assertNotIn("Bản ghi 0", message["content"])
        self.assertLess(len(message["content"]), 650)
