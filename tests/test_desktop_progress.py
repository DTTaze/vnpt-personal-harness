from unittest import TestCase

from personal_harness.desktop_progress import (
    desktop_checkpoint_message, desktop_progress_message, remember_desktop_checkpoints, update_desktop_progress,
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
