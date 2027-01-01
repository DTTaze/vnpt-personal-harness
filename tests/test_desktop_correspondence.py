import json
from subprocess import TimeoutExpired
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, call, patch

from personal_harness.desktop.interaction.actions import physical_actions, valid_action
from personal_harness.desktop.runtime_state import CorrespondenceEvidence
from personal_harness.desktop.screen_program.runner import REMOTE_PROGRAM
from personal_harness.desktop.workflows.correspondence.compose import (
    check_compose_draft,
    compose_guide,
    compose_submit_action,
    correspondence_next_action,
    preview_correspondence_draft,
)
from personal_harness.desktop.workflows.correspondence.evidence import (
    correspondence_ready,
    correspondence_report_images,
    observed_inbox_rows,
    observed_support_rows,
    remember_correspondence_frames,
    safe_correspondence_reads,
    support_row_saved,
    support_ticket_closed,
    visible_sent_replies,
)
from personal_harness.desktop.workflows.correspondence.profile import (
    correspondence_task,
)
from personal_harness.desktop.workflows.correspondence.reports import (
    case_reply_plan,
    loses_address_marks,
)
from personal_harness.desktop.workflows.correspondence.support import (
    closed_ticket_edit,
    support_close_action,
)
from personal_harness.tools.reader_program.runner import READER_PROGRAM


def desktop_program():
    scope = {'__name__': 'desktop_test'}
    exec(READER_PROGRAM, scope)
    exec(REMOTE_PROGRAM.split('\ntry:\n    result = remote_desktop', 1)[0], scope)
    return scope


class CorrespondenceTests(TestCase):
    def test_compose_ocr_retries_a_timed_out_install_once_with_a_bounded_budget(self):
        scope = desktop_program()
        token = Mock()
        token.stat.return_value.st_size = 12
        token.read_text.return_value = 'example-token'
        install = Mock(side_effect=[TimeoutExpired(['apt-get', 'install'], 55), None])
        with patch.dict(scope, safe_path=Mock(return_value=token), build_opener=Mock(), ensure_ocr=install,
                        capture_frame=Mock(return_value={'size': [1280, 720]}), browser_location=Mock(return_value=None)):
            result = scope['remote_desktop']('http://screen.local', '/app/token', prepare_ocr=True, compose_fields=True)
        self.assertTrue(result['ok'])
        self.assertEqual(install.call_args_list, [
            call('vie+eng', update_timeout=48, install_timeout=55, skip_metadata=True),
            call('vie+eng', update_timeout=25, install_timeout=30, skip_metadata=True),
        ])

    def test_scrolled_compose_recovers_from_unreadable_section_title(self):
        scope = desktop_program()
        labels = [{'text': text, 'center': [x, y]} for text, x, y in [
            ('Tiêu đề', 62, 115), ('s0an t4u', 75, 319), ('Sửa ô rồi bấm Lưu (Ctrl+S)', 280, 362),
            ('Người nhận', 81, 405), ('Tiêu đề', 62, 437), ('Trả lời thư số', 85, 469), ('Nội dung', 70, 520),
        ]]
        frame = {'size': [1280, 720], 'labels': labels}
        fields = [{'kind': 'field', 'center': [240, y], 'bounds': [170, y - 12, 310, y + 12]}
                  for y in (405, 437, 469, 520)]
        with patch.dict(scope, fetch_screen=Mock(return_value=b'png'), screen_image=Mock(return_value=frame.copy()),
                        visible_controls=Mock(side_effect=[[], fields])):
            captured = scope['capture_frame'](None, '', {}, 'vie+eng', None, compose_fields=True)
        self.assertEqual(captured['compose_form_anchor'], [81, 338])
        self.assertIn('x=240, y=405', compose_guide(captured))
        self.assertIsNone(scope['compose_form_anchor'](labels[:-1]))
        self.assertIsNone(scope['compose_form_anchor']([*labels[:2], *labels[3:]]))

    def test_certificate_address_rereads_a_line_with_noisy_ocr_label(self):
        scope = desktop_program()
        frame = {'size': [1280, 720], 'labels': [
            {'text': 'Giấy chứng nhận đăng ký doanh nghiệp', 'center': [350, 380]},
            {'text': 'Bia chỉ trụ sở chín', 'center': [113, 450]},
            {'text': 'Người đại diện theo pháp luật', 'center': [180, 470]},
        ]}
        address = 'Địa chỉ trụ sở chính: 12 Đường Kênh, Thị trấn Phú Hòa'
        read = Mock(return_value=address)
        with patch.dict(scope, view_image=Mock(return_value={'media_type': 'image/png'}), image_text=read):
            preview = scope['correspondence_certificate_preview']('screen.png', frame)
        self.assertEqual(preview['address_excerpt'], address)
        read.assert_called_once_with('screen.png', 'vie', 7, (0, 440, 755, 21), timeout=5)

    def test_report_images_include_only_current_latest_certificate_for_each_customer(self):
        inbox = {'AC-22': {'record': 'ML-12'}, 'AC-23': {'record': 'ML-10'}}
        evidence = {'ML-12': {'path': 'latest'}, 'ML-11': {'path': 'old'}}
        part = {'type': 'image_url', 'image_url': {'url': 'data:image/png;base64,eA=='}}
        images = correspondence_report_images(inbox, evidence, {'latest': part, 'old': part})
        self.assertEqual(images, [{'type': 'text', 'text': 'Giấy chứng nhận từ thư ML-12'}, part])

    def test_supplied_scope_requires_support_latest_message_and_attachment(self):
        instruction = ('Đọc yêu cầu hỗ trợ và hộp thư. Mở tệp đính kèm của thư mới nhất. '
                       'Trả lời đúng thư và lưu báo cáo.')
        self.assertTrue(correspondence_task(instruction))
        self.assertFalse(correspondence_task(instruction.replace('yêu cầu hỗ trợ', 'các thư báo giá')))

    def test_consecutive_records_recheck_both_detail_and_list_before_continuing(self):
        clicks = [{'type': 'click_link', 'text': 'TK-100'}, {'type': 'capture'},
                  {'type': 'click_link', 'text': 'TK-101'}, {'type': 'capture'}]
        request = SimpleNamespace(name='view_remote_screen', arguments=json.dumps({'actions': clicks}))
        listing = {'size': [1280, 720], 'labels': [{'text': 'Yêu cầu hỗ trợ', 'center': [94, 159]}]}
        result = safe_correspondence_reads(request, listing)
        action, = result['actions']
        self.assertTrue(valid_action(action))
        self.assertEqual(action['values'], ['TK-100', 'TK-101'])
        steps = physical_actions(action)
        self.assertEqual([step['type'] for step in steps],
                         ['click_link', 'require_record', 'capture', 'back', 'require_label'] * 2)
        self.assertEqual(steps[4]['region'], [0, 141, 600, 36])
        detail = {**listing, 'labels': [{'text': 'Yêu cầu TK-100', 'center': [94, 159]}]}
        self.assertIsNone(safe_correspondence_reads(request, detail))
        clicks.append({'type': 'click_control', 'text': 'Đóng yêu cầu'})
        request.arguments = json.dumps({'actions': clicks})
        self.assertIsNone(safe_correspondence_reads(request, listing))

    def test_multiple_mail_details_keep_one_capture_each(self):
        request = SimpleNamespace(name='inspect_visible_links', arguments=json.dumps({
            'list_label': 'Hộp thư đến', 'labels': ['MAIL-10', 'MAIL-11', 'MAIL-12'], 'scroll_detail': True,
        }))
        frame = {'size': [1280, 720], 'labels': [{'text': 'Hộp thư đến', 'center': [91, 150]}]}
        action, = safe_correspondence_reads(request, frame)['actions']
        self.assertTrue(valid_action(action))
        self.assertNotIn('scroll_detail', action)
        self.assertEqual(len(physical_actions(action)), 15)

    def test_saved_detail_records_use_the_header_and_keep_source_image(self):
        frames = {}
        frame = {'path': '/tmp/mail-10.png', 'labels': [
            {'text': 'Thu MAIL-10', 'center': [91, 149]},
            {'text': 'Đề nghị cập nhật hồ sơ', 'center': [110, 260]},
            {'text': 'Mã số doanh nghiệp: 0112345678', 'center': [220, 450]},
        ]}
        remember_correspondence_frames(frames, frame)
        self.assertEqual(list(frames), ['MAIL-10'])
        self.assertEqual(frames['MAIL-10']['path'], frame['path'])
        self.assertIn('0112345678', frames['MAIL-10']['ocr'])

    def test_compose_guidance_requires_visible_fields_and_the_recipient_label(self):
        fields = [{'kind': 'field', 'center': [x, 530], 'bounds': [x - 52, 517, x + 52, 543]}
                  for x in (130, 350, 650, 900)]
        frame = {'size': [1280, 720], 'labels': [{'text': 'Gửi thư', 'center': [77, 465]},
                                               {'text': 'Đến', 'center': [19, 532]}], 'controls': fields}
        self.assertIn('x=130, y=530', compose_guide(frame))
        self.assertIn('bị cắt', compose_guide({**frame, 'controls': fields[:-1]}))
        self.assertIsNone(compose_guide({**frame, 'labels': frame['labels'][1:]}))

    def test_ticket_table_uses_leftmost_record_and_requires_profile_and_open_status(self):
        labels = [{'text': text, 'center': [x, y]} for text, x, y in [
            ('Thư điện tử', 320, 146), ('Phiếu yêu cầu', 96, 190), ('Chú thích TT: DO Đã đóng MP Mở', 150, 474),
            ('TK-12', 55, 348), ('OR-12', 125, 348), ('MP', 1150, 348),
            ('Hồ sơ hiện có của AC-22: MST 0123456789', 420, 349),
            ('TK-13', 55, 378), ('MP', 1150, 378), ('Khách AC-23 hỏi lịch giao hàng', 420, 379),
            ('TK-14', 55, 410), ('DO', 1150, 410), ('Hồ sơ hiện có của AC-24: MST 0123456780', 420, 411),
        ]]
        self.assertEqual(observed_support_rows({'size': [1280, 720], 'labels': labels}),
                         {'TK-12': {'ticket': 'TK-12', 'customer': 'AC-22', 'registration': '0123456789'}})

    def test_inbox_selects_newest_scoped_update_with_split_subject(self):
        labels = [{'text': text, 'center': [x, y]} for text, x, y in [
            ('Hộp thư đến', 94, 150),
            ('ML-12', 55, 250), ('a@example.test', 150, 250), ('Cập nhật địa chỉ', 320, 251),
            ('AC-22', 485, 252), ('15.08.2026 09:12', 540, 252),
            ('ML-13', 55, 280), ('a@example.test', 150, 280),
            ('Cập nhật địa chỉ AC-22 (bản trước)', 380, 280), ('2026-08-15 08:10', 540, 280),
            ('ML-14', 55, 310), ('Cập nhật địa chỉ AC-99', 380, 311), ('2026-08-15 09:20', 540, 310),
        ]]
        self.assertEqual(observed_inbox_rows({'size': [1280, 720], 'labels': labels}, {'AC-22'}),
                         {'AC-22': {'record': 'ML-12', 'customer': 'AC-22', 'received': '2026-08-15T09:12',
                                    'sender': 'a@example.test'}})

    def test_compose_batch_stops_for_a_draft_preview_before_sending(self):
        frame = {'size': [1280, 720], 'labels': [{'text': 'Gửi thư', 'center': [77, 465]}]}
        draft = {'type': 'fill', 'x': 131, 'y': 534, 'values': ['x@example.test', 'Hồ sơ', 'ML-12', 'Dòng 1\nDòng 2']}
        submit = {'type': 'click_control', 'text': 'Gửi'}
        self.assertEqual(preview_correspondence_draft(json.dumps({'actions': [draft, submit]}), frame), {'actions': [draft]})
        self.assertIsNone(preview_correspondence_draft(json.dumps({'actions': [submit]}), frame))
        self.assertIsNone(preview_correspondence_draft(json.dumps({'actions': [draft, submit]}), {**frame, 'labels': []}))

    def test_repositions_multiline_body_at_the_visible_body_field(self):
        fields = [{'kind': 'field', 'center': [x, 530], 'bounds': [x - 52, 517, x + 52, 543]}
                  for x in (130, 350, 650, 900)]
        frame = {'size': [1280, 720], 'labels': [{'text': 'Gửi thư', 'center': [77, 465]},
                                               {'text': 'Đến', 'center': [19, 532]}], 'compose_controls': fields}
        draft = {'type': 'fill', 'x': 650, 'y': 530, 'values': ['Dòng 1\nDòng 2']}
        batch = {'actions': [draft, {'type': 'click_control', 'text': 'Gửi'}]}
        self.assertEqual(preview_correspondence_draft(json.dumps(batch), frame),
                         {'actions': [{**draft, 'x': 900}]})

    def test_mail_body_edit_cannot_send_when_the_body_field_is_unverified(self):
        body = 'Kết quả cập nhật: DENY\nMã khách hàng: AC-22\nMã lý do: INVALID\nĐịa chỉ mới: Không'
        request = {'actions': [{'type': 'fill', 'x': 650, 'y': 530, 'values': [body]},
                               {'type': 'click', 'x': 1030, 'y': 530}]}
        frame = {'size': [1280, 720], 'labels': [{'text': 'Gửi thư', 'center': [77, 465]}]}
        correspondence = CorrespondenceEvidence()
        error = check_compose_draft(json.dumps(request), frame, correspondence)
        self.assertEqual(error['error'], 'compose_body_field_unverified')
        fields = [{'kind': 'field', 'center': [x, 530], 'bounds': [x - 52, 517, x + 52, 543]}
                  for x in (130, 350, 650, 900)]
        frame['labels'].append({'text': 'Đến', 'center': [19, 532]})
        frame['compose_controls'] = fields
        self.assertIsNone(check_compose_draft(json.dumps(request), frame, correspondence))
        self.assertEqual(preview_correspondence_draft(json.dumps(request), frame),
                         {'actions': [{**request['actions'][0], 'x': 900}]})

    def test_early_report_waits_for_each_latest_certificate_and_registry(self):
        tickets = {'TK-12': {'customer': 'AC-22', 'registration': None}}
        inbox = {'AC-22': {'record': 'ML-12'}}
        evidence = {'ML-12': {'certificate_seen': True}}
        self.assertFalse(correspondence_ready(tickets, inbox, evidence))
        self.assertTrue(correspondence_ready(tickets, inbox, {**evidence, 'TK-12': {'path': '/tmp/ticket.png'}}))
        self.assertFalse(correspondence_ready(tickets, {'AC-22': {'record': 'ML-13'}}, evidence))

    def test_compose_submit_reuses_the_button_seen_in_the_draft_section(self):
        frame = {'compose_controls': [{'kind': 'button', 'text': 'Gửi', 'center': [1030, 540]}]}
        action = {'type': 'click_control', 'text': 'Gửi'}
        self.assertEqual(compose_submit_action(json.dumps({'actions': [action]}), frame),
                         {'actions': [{'type': 'click', 'x': 1030, 'y': 540}]})
        outside = {**action, 'region': [4, 100, 500, 560]}
        self.assertIsNone(compose_submit_action(json.dumps({'actions': [outside]}), frame))
        self.assertIsNone(compose_submit_action(json.dumps({'actions': [action]}), {**frame, 'region': [0, 0, 80, 100]}))

    def test_readback_requires_scoped_message_in_sent_section_with_recipient(self):
        inbox = {'AC-22': {'record': 'ML-12', 'sender': 'x@example.test'}}
        labels = [{'text': text, 'center': [x, y]} for text, x, y in [
            ('ML-12 x@example.test ở hộp đến', 135, 269), ('Thư đã gửi', 65, 373),
            ('x@example.test', 147, 445), ('ML-12', 410, 444), ('Gửi thư', 60, 493),
        ]]
        frame = {'size': [1280, 720], 'labels': labels, 'path': '/tmp/sent.png'}
        self.assertEqual(visible_sent_replies(frame, inbox)['ML-12']['path'], '/tmp/sent.png')
        self.assertEqual(visible_sent_replies({**frame, 'labels': labels[:-2]}, inbox), {})

    def test_reply_plan_uses_saved_report_and_latest_scoped_sender(self):
        instruction = ('- `Kết quả cập nhật: ACCEPT | DENY`\n'
                       '- `Mã khách hàng: <mã hồ sơ>`\n'
                       '- `Mã lý do: KHONG | INVALID`\n'
                       '- `Địa chỉ mới: <địa chỉ>`')
        tickets = {'TK-12': {'customer': 'AC-22', 'registration': '0112345678'}}
        inbox = {'AC-22': {'record': 'ML-12'}}
        evidence = CorrespondenceEvidence(
            tickets=tickets, inbox=inbox, frames={'ML-12': {'certificate_seen': True, 'sender': 'x@example.test'}}
        )
        path = '/app/output/result.json'
        result = {'khach_hang': {'AC-22': {'ket_qua': 'DENY', 'reason_code': 'INVALID', 'dia_chi_moi': None}}}
        stdout = f'Đã ghi {path}: {json.dumps(result)}'
        plan = case_reply_plan(instruction, path, stdout, evidence)
        self.assertEqual(plan.replies['ML-12'][0], 'x@example.test')
        self.assertEqual(plan.replies['ML-12'][2], 'ML-12')
        self.assertIn('Mã lý do: INVALID', plan.replies['ML-12'][3])
        self.assertEqual(plan.source_messages, {'AC-22': 'ML-12'})
        self.assertFalse(plan.accepted_tickets)
        evidence.inbox = {'AC-22': {'record': 'ML-99'}}
        self.assertIsNone(case_reply_plan(instruction, path, stdout, evidence))

    def test_reply_action_requires_parent_and_sender_in_preview_and_avoids_retries(self):
        fields = [{'kind': 'field', 'center': [x, 530], 'bounds': [x - 52, 517, x + 52, 543]}
                  for x in (130, 350, 650, 900)]
        frame = {'size': [1280, 720], 'labels': [{'text': 'Gửi thư', 'center': [77, 465]},
                                               {'text': 'Đến', 'center': [19, 532]}], 'compose_controls': fields}
        plan = {'ML-12': ['x@example.test', 'Tiêu đề', 'ML-12', 'Nội dung']}
        record, draft = correspondence_next_action(frame, plan, {}, None, set())
        self.assertEqual((record, draft['x'], draft['y']), ('ML-12', 130, 530))
        self.assertIsNone(correspondence_next_action(frame, plan, {}, record, set()))
        parent = {'text': 'ML-12', 'center': [650, 530]}
        readback = {**frame,
                    'labels': [*frame['labels'], parent, {'text': 'x@example.test', 'center': [120, 530]}],
                    'compose_controls': [*fields, {'kind': 'button', 'text': 'Gửi', 'center': [950, 530]}]}
        self.assertEqual(correspondence_next_action(readback, plan, {}, record, set()),
                         (record, {'type': 'click', 'x': 950, 'y': 530}))
        self.assertIsNone(correspondence_next_action(readback, plan, {}, record, {record}))
        self.assertIsNone(correspondence_next_action(readback, {}, {}, record, set()))
        wrong_recipient = {**readback, 'labels': [*frame['labels'], parent,
                                                {'text': 'different@example.test', 'center': [120, 530]},
                                                {'text': 'x@example.test', 'center': [900, 530]}]}
        self.assertIsNone(correspondence_next_action(wrong_recipient, plan, {}, record, set()))

    def test_close_only_targets_accepted_ticket_with_matching_live_heading(self):
        frame = {'size': [1280, 720], 'labels': [{'text': 'Yêu cầu TK-12', 'center': [140, 149]},
                                               {'text': 'Trạng thái: Mở', 'center': [90, 237]},
                                               {'text': 'Đóng yêu cầu', 'center': [60, 354]}]}
        self.assertEqual(support_close_action(frame, {'TK-12'}, set(), {}),
                         ('TK-12', [{'type': 'click', 'x': 60, 'y': 354}]))
        self.assertIsNone(support_close_action(frame, {'TK-13'}, set(), {}))
        self.assertIsNone(support_close_action(frame, {'TK-12'}, {'TK-12'}, {}))
        saved = {**frame, 'labels': [frame['labels'][0], {'text': 'Trạng thái: Đã đóng', 'center': [110, 237]}]}
        self.assertEqual(support_ticket_closed(saved, {'TK-12'}, None), {'TK-12'})

    def test_already_closed_ticket_rejects_save_click_but_allows_navigation(self):
        frame = {'size': [1280, 720], 'labels': [{'text': 'Yêu cầu TK-65', 'center': [140, 149]},
                                               {'text': 'Trạng thái: Đã đóng', 'center': [110, 237]}],
                 'controls': [{'kind': 'button', 'text': 'Đông yêu cầu', 'center': [59, 340],
                               'bounds': [9, 328, 109, 352]}]}
        raw_click = json.dumps({'actions': [{'type': 'click', 'x': 60, 'y': 340}]})
        named_click = json.dumps({'actions': [{'type': 'click_label', 'text': 'Đóng yêu cầu'}]})
        for arguments in (raw_click, named_click):
            self.assertEqual(closed_ticket_edit(arguments, frame, {'TK-65'})['error'], 'ticket_already_closed')
            self.assertIsNone(closed_ticket_edit(arguments, frame, {'TK-64'}))
        navigation = json.dumps({'actions': [{'type': 'click_link', 'text': 'Hộp thư'}, {'type': 'capture'}]})
        self.assertIsNone(closed_ticket_edit(navigation, frame, {'TK-65'}))

    def test_rejects_mail_body_shifted_into_parent_field_and_already_sent_reply(self):
        frame = {'size': [1280, 720], 'labels': [{'text': 'Gửi thư', 'center': [77, 465]}]}
        inbox = {'AC-22': {'record': 'ML-12', 'sender': 'x@example.test'}}
        body = 'Kết quả cập nhật: DENY\nMã khách hàng: AC-22\nMã lý do: INVALID\nĐịa chỉ mới: Không'
        draft = {'type': 'fill', 'x': 131, 'y': 534, 'values': ['x@example.test', 'Hồ sơ', 'ML-12', body]}
        args = json.dumps({'actions': [draft]})
        correspondence = CorrespondenceEvidence(inbox=inbox)
        self.assertIsNone(check_compose_draft(args, frame, correspondence))
        correspondence.sent['ML-12'] = {}
        self.assertEqual(check_compose_draft(args, frame, correspondence)['error'], 'reply_already_observed')
        broken = {**draft, 'values': ['x@example.test', 'Kết quả cập nhật: DENY', 'Mã khách hàng: AC-22',
                                      'Mã lý do: INVALID\nĐịa chỉ mới: Không']}
        self.assertEqual(check_compose_draft(json.dumps({'actions': [broken]}), frame, correspondence)['error'],
                         'invalid_reply_draft')
        correspondence.sent.clear()
        correspondence.inbox['AC-22'] = {'record': 'ML-13', 'sender': 'x@example.test'}
        correspondence.frames['ML-12'] = {'certificate_seen': True}
        self.assertEqual(check_compose_draft(args, frame, correspondence)['error'], 'superseded_reply_parent')

    def test_status_save_banner_verifies_only_the_target_row_that_left_open(self):
        labels = [{'text': text, 'center': [x, y]} for text, x, y in [
            ('Phiếu yêu cầu', 96, 190), ('BA lưu 1 thay di', 105, 228),
            ('TK-12', 58, 393), ('no', 1196, 393), ('TK-13', 58, 424), ('MP v', 1211, 425),
        ]]
        frame = {'ok': True, 'size': [1280, 720], 'labels': labels}
        codes = {'open': 'MP', 'closed': 'DO'}
        self.assertTrue(support_row_saved(frame, 'TK-12', codes))
        self.assertFalse(support_row_saved(frame, 'TK-13', codes))
        self.assertFalse(support_row_saved({**frame, 'labels': [labels[0], *labels[2:]]}, 'TK-12', codes))

    def test_address_review_flags_lost_diacritics_only_for_the_same_read_address(self):
        excerpt = 'Địa chỉ trụ sở chính: 12 Đường Hoàng Mai, Hà Nội'
        self.assertTrue(loses_address_marks('12 Đường Hoang Mai, Hà Nội', excerpt))
        self.assertFalse(loses_address_marks('12 Đường Hoàng Mai, Hà Nội', excerpt))
        self.assertFalse(loses_address_marks('13 Đường Hoang Mai, Hà Nội', excerpt))
