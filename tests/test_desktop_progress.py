from unittest import TestCase

from personal_harness.desktop.workflows.confirmations import (
    remember_confirmation_readback,
)
from personal_harness.desktop.workflows.progress import (
    desktop_checkpoint_message,
    desktop_progress_message,
    remember_desktop_checkpoints,
    update_desktop_progress,
    visible_balance_rows,
)


class DesktopProgressTests(TestCase):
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
