import json
from unittest import TestCase

from personal_harness.agent.turns.prompts import SYSTEM_PROMPT
from personal_harness.spreadsheets.guidance import workbook_system_prompt
from personal_harness.spreadsheets.task_profile import analyze_workbook

SOURCE = "/app/input/Đối chiếu.XLSM"
DESTINATION = "/app/output/Đối chiếu.XLSM"
COPY = f"Đọc `{SOURCE}` rồi lưu vào `{DESTINATION}`."
PRESERVE_SHEETS = "Không thêm sheet."
SCOPE = "Không sửa ô nào khác.\nCập nhật `D3:D20` trong sheet `Tổng`."
MAXIMA = "Tìm giá trị cao nhất cùng tháng sau điều chỉnh."
LEDGER = (
    "Loại chứng từ hủy theo kỳ kế toán. Chốt sổ ngày 25, "
    "từ ngày 26 của tháng liền trước đến hết ngày 25.\n"
    "Nhật ký: tiêu đề ở dòng 2, dữ liệu ở dòng 3 đến 20."
)
EXPANSION = (
    "Giữ nguyên sheet `Tổng`. Tách các mục có ngoặc, mỗi dòng một mã dạng số. Không có gì khác trên sheet."
)
REVIEW = "Cột `Nhóm lớp` được gộp ô.\n1. Tính điểm nhóm lớp.\n2. Áp dụng trạng thái phúc khảo mới nhất."


def workbook_profile(*parts, outputs=(DESTINATION,), desktop=False, app_write=False):
    instruction = "\n".join((COPY, *parts))
    workbook = analyze_workbook(instruction, list(outputs), desktop=desktop, app_write=app_write)
    return workbook, workbook_system_prompt(workbook, list(outputs), instruction.casefold())


class WorkbookProfileTests(TestCase):
    def test_source_reads_require_a_file_workflow_and_workbook_destinations(self):
        options = (
            {},
            {"desktop": True},
            {"app_write": True},
            {"outputs": (DESTINATION, "/app/output/a.json")},
        )
        for arguments in options:
            with self.subTest(arguments=arguments):
                workbook, prompt = workbook_profile(PRESERVE_SHEETS, **arguments)

                if arguments:
                    self.assertEqual(workbook.reads, [])
                    self.assertEqual(prompt, SYSTEM_PROMPT)
                else:
                    self.assertEqual(
                        json.loads(workbook.reads[0].arguments), {"path": SOURCE, "overview": True}
                    )
                    self.assertEqual(workbook.requirements[DESTINATION]["workbook_source"], SOURCE)

    def test_protected_sheet_guidance_applies_when_edit_plans_are_unavailable(self):
        workbook, prompt = workbook_profile(EXPANSION)

        self.assertIsNone(workbook.plan)
        self.assertEqual(workbook.requirements[DESTINATION]["protected_sheets"], ["Tổng"])
        self.assertIn(SOURCE, prompt)
        self.assertNotIn("workbook_script", prompt)

    def test_period_ledger_precedes_monthly_plan_and_keeps_the_journal_range(self):
        workbook, prompt = workbook_profile(PRESERVE_SHEETS, SCOPE, MAXIMA, LEDGER)

        self.assertEqual(workbook.plan, "period_ledger")
        self.assertTrue(workbook.monthly_maxima)
        self.assertEqual(workbook.requirements[DESTINATION]["workbook_journal_rows"], [3, 20])
        self.assertIn("dòng 3 đến dòng 20", prompt)
        self.assertLess(prompt.index("chấp nhận period_ledger"), prompt.index("chấp nhận monthly_maxima"))

    def test_plans_use_explicit_scope_and_preserve_general_expansion_guidance(self):
        workbook, prompt = workbook_profile(PRESERVE_SHEETS, SCOPE, MAXIMA, EXPANSION)
        self.assertEqual(workbook.plan, "monthly_maxima")
        self.assertIn("expand_workbook_items(rows", prompt)
        self.assertNotIn("chấp nhận numeric_expansion", prompt)

        workbook, prompt = workbook_profile(PRESERVE_SHEETS, MAXIMA, EXPANSION)
        self.assertEqual(workbook.plan, "numeric_expansion")
        self.assertTrue(json.loads(workbook.reads[0].arguments)["embedded_notes"])
        self.assertIn("chấp nhận numeric_expansion", prompt)
        self.assertNotIn("chấp nhận monthly_maxima", prompt)

    def test_reviewed_updates_require_final_step_and_group_reference_in_earlier_steps(self):
        workbook, prompt = workbook_profile(PRESERVE_SHEETS, REVIEW)
        self.assertEqual(workbook.plan, "reviewed_updates")
        self.assertTrue(workbook.merged_group_steps)
        self.assertIn("workbook_merged_column(sheet, column)", prompt)

        for step in ("2. Áp dụng trạng thái phúc khảo mới nhất cho nhóm lớp.", "3. Kiểm lại workbook."):
            with self.subTest(step=step):
                first = REVIEW.replace("điểm nhóm lớp", "điểm chung")
                instruction = first.rsplit("\n", 1)[0] + "\n" + step
                workbook, prompt = workbook_profile(PRESERVE_SHEETS, instruction)

                self.assertEqual(workbook.reviewed_updates, step.startswith("2."))
                self.assertFalse(workbook.merged_group_steps)
                self.assertNotIn("workbook_merged_column(sheet, column)", prompt)
