import json
import subprocess
import sys
import unittest
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory

from personal_harness.spreadsheets.programs.scoped_edits import WRITE_SCOPED_WORKBOOK
from personal_harness.spreadsheets.review import NumericExpansionReview


class ExpansionNotesTests(unittest.TestCase):
    def test_review_requires_distinct_source_notes_and_reuses_the_verified_layout(self):
        plan = {"target_sheet": "Summary", "keep_notes": ["đã duyệt"], "exclude_notes": []}
        for notes in (None, [1], {"note": "approved"}, ["đã duyệt", "đã duyệt"], [" "]):
            with self.subTest(notes=notes):
                result = {"stdout": json.dumps({"note_examples": notes})}
                self.assertIsNone(NumericExpansionReview.from_write(plan, result))

        result = {"stdout": json.dumps({"note_examples": ["đã duyệt", "đã hủy"]})}
        self.assertEqual(
            NumericExpansionReview.from_write(plan, result),
            NumericExpansionReview({"target_sheet": "Summary"}, ("đã duyệt", "đã hủy")),
        )


@unittest.skipUnless(find_spec("openpyxl"), "openpyxl is required to execute scoped workbook writes")
class WorkbookReadbackTests(unittest.TestCase):
    def test_reviewed_updates_reject_different_excel_types_on_the_same_latest_date(self):
        from openpyxl import Workbook

        with TemporaryDirectory() as directory:
            source = Path(directory) / "source.xlsx"
            output = Path(directory) / "output.xlsx"
            workbook = Workbook()
            workbook.active.title = "Summary"
            workbook.active.append(["Mã", "Giá trị"])
            workbook.active.append(["R-1", "Chưa ghi"])
            approvals = workbook.create_sheet("Approvals")
            approvals.append(["Mã", "Ngày", "Trạng thái", "Giá trị"])
            approvals.append(["R-1", "2026-01-04", "Duyệt", True])
            approvals.append(["R-1", "2026-01-04", "Duyệt", 1])
            workbook.save(source)
            workbook.close()
            previous = source.read_bytes()
            output.write_bytes(previous)
            requirements = {"same_sheets": True, "protected_sheets": ["Approvals"], "workbook_source": str(source)}
            plan = {
                "source_sheet": "Approvals", "target_sheet": "Summary", "source_first_row": 2,
                "target_first_row": 2, "source_id_column": 1, "source_date_column": 2,
                "status_column": 3, "source_value_column": 4, "target_id_column": 1,
                "target_value_column": 2, "status_groups": {"apply": ["Duyệt"]}, "date_order": "ymd",
            }

            result = subprocess.run(
                [sys.executable, "-X", "utf8", "-c", WRITE_SCOPED_WORKBOOK,
                 str(output), json.dumps(requirements), "pass", json.dumps(plan)],
                capture_output=True, encoding="utf-8", check=False, timeout=20,
            )

            self.assertNotEqual(result.returncode, 0)
            self.assertIn("Nhiều phiếu cùng ngày với kết quả khác nhau", result.stderr)
            self.assertEqual(output.read_bytes(), previous)

    def test_saved_excel_booleans_are_distinct_from_numeric_values(self):
        from openpyxl import Workbook, load_workbook

        with TemporaryDirectory() as directory:
            source = Path(directory) / "source.xlsx"
            output = Path(directory) / "output.xlsx"
            workbook = Workbook()
            workbook.active.title = "Summary"
            workbook.active["A1"] = "Before"
            workbook.save(source)
            workbook.close()
            edit = {"sheet": "Summary", "cells": "A1"}
            requirements = {
                "same_sheets": True, "protected_sheets": [], "workbook_source": str(source),
                "workbook_edit_ranges": [edit],
            }
            previous = source.read_bytes()
            for written, expected, verified in ((True, 1, False), (0, False, False), (True, True, True), (1, 1.0, True)):
                with self.subTest(written=written, expected=expected):
                    output.write_bytes(previous)
                    script = (f"workbook['Summary']['A1'] = {written!r}\n"
                              f"expected_workbook_table = ({edit!r}, [[{expected!r}]])")
                    result = subprocess.run(
                        [sys.executable, "-X", "utf8", "-c", WRITE_SCOPED_WORKBOOK,
                         str(output), json.dumps(requirements), script],
                        capture_output=True, encoding="utf-8", check=False, timeout=20,
                    )
                    self.assertEqual(result.returncode, 0, result.stderr)
                    receipt = json.loads(result.stdout.rsplit("HARNESS_WORKBOOK_CHECK=", 1)[1])
                    if verified:
                        self.assertEqual(receipt["status"], "ok")
                        self.assertIs(receipt["workbook_values_verified"], True)
                        saved = load_workbook(output)
                        try:
                            self.assertIs(type(saved.active["A1"].value), type(written))
                        finally:
                            saved.close()
                    else:
                        self.assertEqual(receipt["status"], "workbook_readback_mismatch")
                        self.assertEqual(output.read_bytes(), previous)
