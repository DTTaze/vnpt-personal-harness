import json
import shlex
import subprocess
import sys
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase, TestCase, skipUnless
from unittest.mock import AsyncMock

from personal_harness.agent.run_state import LoopAction, RunState
from personal_harness.spreadsheets.payroll import (
    ATTENDANCE_HEADERS,
    PAYROLL_HEADERS,
    payroll_rules,
    payroll_workbook_command,
)
from personal_harness.spreadsheets.preparation import prepare_workbook_sources
from personal_harness.spreadsheets.task_profile import WorkbookTask

MONTH = "02/2028"
DAYS = tuple(range(1, 30))
SOURCE = "/app/input/chấm công.xlsx"
DESTINATION = "/app/output/bảng lương.xlsx"
INSTRUCTION = f"Lập bảng lương tháng {MONTH}.\n| " + " | ".join(PAYROLL_HEADERS) + " |"
POLICY = (
    "Số ngày từ thứ hai đến thứ sáu trong tháng, kể cả ngày nghỉ lễ.",
    "Lương cơ bản × (ngày công thực tế + ngày nghỉ phép có lương + số ngày nghỉ lễ).",
    "Phần tiền làm thêm chịu thuế là đơn giá một giờ × tổng số giờ làm thêm.",
    "Phần trả cao hơn so với giờ làm việc bình thường được miễn thuế.",
    "Phụ cấp ăn trưa không tính vào thu nhập chịu thuế.",
    "Tiền bảo hiểm làm tròn riêng. Chỉ làm tròn số thuế cuối cùng.",
    "Từ 0,5 đồng trở lên làm tròn lên.",
    "Thu nhập tính thuế = lương theo công + phần tiền làm thêm chịu thuế + phụ cấp trách nhiệm − bảo hiểm.",
    "Thực lĩnh = lương theo công + làm thêm + phụ cấp − khấu trừ.",
    "Đơn giá một giờ = lương cơ bản / ngày công chuẩn / 8.",
    (
        "Thử việc hưởng 75% lương theo công và 80% tiền làm thêm, "
        "không hưởng phụ cấp trách nhiệm; không phải đóng bảo hiểm."
    ),
    "Hệ số: ngày thường 150%, ngày nghỉ hằng tuần (thứ bảy, chủ nhật) 200%, ngày nghỉ lễ 300%.",
    "Phụ cấp ăn trưa 10.000 đồng cho mỗi ngày công thực tế.",
    (
        "Trưởng nhóm được phụ cấp trách nhiệm 30.000 đồng/tháng nếu tổng ngày công thực tế "
        "và ngày nghỉ phép có lương trong tháng đạt ít nhất 10% ngày công chuẩn."
    ),
    "Đi muộn: 1 lần đầu trong tháng được miễn, từ lần tiếp theo mỗi lần trừ 3.000 đồng.",
    "Bảo hiểm bắt buộc phần người lao động đóng: 4% lương cơ bản.",
    (
        "Nhân viên thử việc: khấu trừ 5% tổng thu nhập trong tháng "
        "(lương theo công + làm thêm + phụ cấp) nếu tổng này từ 140.000 đồng trở lên."
    ),
    "Giảm trừ bản thân 20.000 đồng − 10.000 đồng cho mỗi người phụ thuộc.",
    "Biểu lũy tiến từng phần theo tháng: đến 1 triệu 6%; trên 1 triệu 10%.",
    "Ngày nghỉ lễ trong năm 2028: 1/2, 29/2, 1/7.",
)


def workbook_observations(source=SOURCE, lines=POLICY):
    def sample(values):
        return {"sample": [{"cells_by_column": {str(i): value for i, value in enumerate(values, 1)}}]}

    return [
        {
            "tool": "read_table",
            "result": {
                "path": source,
                "overview": [sample((*ATTENDANCE_HEADERS, *DAYS)), sample(("Mã NV", *DAYS))],
            },
        },
        {
            "tool": "read_document",
            "result": {"format": "pdf", "page": 1, "end_page": 2, "page_count": 2, "lines": lines},
        },
    ]


class PayrollRulesTests(TestCase):
    def test_policy_requires_unique_values_and_continuous_brackets(self):
        rules = payroll_rules(POLICY, 2028, 2)
        self.assertEqual(rules["brackets"], [(1_000_000, "6"), (None, "10")])
        self.assertEqual(rules["holidays"], [1, 29])

        for replacement in (
            "trên 2 triệu 10%",
            "trên 1 triệu 10%; trên 1 triệu 11%",
            "trên 1 đến 2 triệu 10%",
        ):
            with self.subTest(replacement=replacement):
                policy = tuple(line.replace("trên 1 triệu 10%", replacement) for line in POLICY)
                self.assertIsNone(payroll_rules(policy, 2028, 2))

        self.assertIsNone(payroll_rules(POLICY + (POLICY[9],), 2028, 2))
        self.assertIsNone(payroll_rules(POLICY[1:], 2028, 2))

    def test_dates_and_hourly_divisor_must_be_valid(self):
        for source, replacement in (("29/2", "30/2"), ("29/2", "1/2"), ("/ 8.", "/ 0.")):
            with self.subTest(replacement=replacement):
                self.assertIsNone(
                    payroll_rules(tuple(line.replace(source, replacement) for line in POLICY), 2028, 2)
                )

    def test_writer_requires_confirmed_complete_policy_pages(self):
        evidence = workbook_observations()
        self.assertIsNotNone(payroll_workbook_command(INSTRUCTION, evidence, DESTINATION))
        policy = evidence[1]["result"]
        policy.pop("end_page")
        policy.pop("page_count")

        self.assertIsNone(payroll_workbook_command(INSTRUCTION, evidence, DESTINATION))

        for incomplete in ({"next_page": 3}, {"ocr": True}, {"truncated_lines": 1}, {"page": 2}):
            with self.subTest(incomplete=incomplete):
                policy.update({"end_page": 2, "page_count": 2})
                evidence[1]["result"] = {**policy, **incomplete}
                self.assertIsNone(payroll_workbook_command(INSTRUCTION, evidence, DESTINATION))

    def test_writer_checks_the_reporting_month_and_workbook_headers(self):
        for broken_month in ("00/2028", "13/2028", "02/0000"):
            with self.subTest(month=broken_month):
                text = INSTRUCTION.replace(MONTH, broken_month)
                self.assertIsNone(payroll_workbook_command(text, workbook_observations(), DESTINATION))
        evidence = workbook_observations()
        evidence[0]["result"]["overview"][0]["sample"].append(
            {"cells_by_column": {"1": "Bảng chấm công tháng", "2": "1/2028"}}
        )
        self.assertIsNone(payroll_workbook_command(INSTRUCTION, evidence, DESTINATION))
        evidence[0]["result"]["overview"][0]["sample"].pop()
        evidence[0]["result"]["overview"][1]["sample"][0]["cells_by_column"].pop("30")
        self.assertIsNone(payroll_workbook_command(INSTRUCTION, evidence, DESTINATION))


@skipUnless(find_spec("openpyxl"), "openpyxl is required to execute the container workbook program")
class PayrollProgramTests(TestCase):
    def test_joined_workbook_preserves_literal_ids_and_exact_accounting_rows(self):
        from openpyxl import load_workbook

        with TemporaryDirectory() as directory:
            source = Path(directory) / "Nguồn.xlsx"
            destination = Path(directory) / "Đích.xlsx"
            make_workbook(source, first_id="=NV-01")
            result = run_payroll_program(source, destination)

            self.assertEqual(result.returncode, 0, result.stderr)
            with_sheet = load_workbook(destination, read_only=True, data_only=True)
            try:
                self.assertEqual(with_sheet.sheetnames, ["Bảng lương"])
                self.assertEqual(
                    list(with_sheet.active.values),
                    [
                        PAYROLL_HEADERS,
                        ("=NV-01", 400_000, 77_500, 50_000, 95_568, 431_932),
                        ("NV-02", 180_000, 12_000, 10_000, 10_100, 191_900),
                    ],
                )
            finally:
                with_sheet.close()

    def test_mismatched_employee_sets_preserve_the_previous_report(self):
        with TemporaryDirectory() as directory:
            source = Path(directory) / "Nguồn.xlsx"
            destination = Path(directory) / "Đích.xlsx"
            make_workbook(source, overtime_id="NV-03")
            destination.write_bytes(b"previous output")

            result = run_payroll_program(source, destination)

            self.assertNotEqual(result.returncode, 0)
            self.assertIn("cùng tập mã nhân viên", result.stderr)
            self.assertEqual(destination.read_bytes(), b"previous output")


def make_workbook(source, *, first_id="NV-01", overtime_id="NV-02"):
    from openpyxl import Workbook

    workbook = Workbook()
    attendance = workbook.active
    attendance.title = "Công"
    attendance.append((*ATTENDANCE_HEADERS, *DAYS))
    overtime = workbook.create_sheet("Giờ làm thêm")
    overtime.append(("Mã NV", *DAYS))
    for identifier, role, contract, dependents, late, codes in (
        (first_id, "Trưởng nhóm", "Chính thức", 1, 3, {1: "L", 2: "X", 3: "P", 8: "X"}),
        ("NV-02", "Nhân viên", "Thử việc", None, None, {2: "X"}),
    ):
        attendance.append(
            (identifier, role, contract, 1_680_000, dependents, late, *(codes.get(day) for day in DAYS))
        )
        attendance.cell(row=attendance.max_row, column=1).data_type = "s"
    for identifier, hours in ((overtime_id, {2: 1}), (first_id, {1: 0.5, 2: 1.5, 5: 2})):
        overtime.append((identifier, *(hours.get(day) for day in DAYS)))
        overtime.cell(row=overtime.max_row, column=1).data_type = "s"
    workbook.save(source)
    workbook.close()


def run_payroll_program(source, destination):
    command = payroll_workbook_command(INSTRUCTION, workbook_observations(str(source)), str(destination))
    arguments = shlex.split(command)
    return subprocess.run(
        [sys.executable, *arguments[1:]], capture_output=True, encoding="utf-8", check=False, timeout=15
    )


class PayrollPreparationTests(IsolatedAsyncioTestCase):
    async def test_explicit_payroll_readback_controls_early_completion(self):
        incomplete = [
            {"ok": True},
            {"ok": True, "output_checks": None},
            {"ok": True, "output_checks": [{"path": "/app/output/other.xlsx", "status": "ok"}]},
            {"ok": False, "error": "output_incomplete"},
        ]
        verified = {"ok": True, "output_checks": [{"path": DESTINATION, "status": "ok"}]}
        for result in [*incomplete, verified]:
            with self.subTest(result=result), TemporaryDirectory() as directory:
                writer = AsyncMock(return_value=({}, result))
                context = SimpleNamespace(metadata={}, n_input_tokens=0, n_output_tokens=0, n_cache_tokens=0)
                run = RunState(None, INSTRUCTION, object(), context, writer, None)
                run.gateway.api_key = ""
                run.task.workbook = WorkbookTask(reads=[SimpleNamespace(name="read_table")], requirements={})
                run.outputs.expected_outputs = [DESTINATION]
                run.outputs.json_outputs = ()
                run.outputs.output_requirements = {}
                run.sources.prepared = workbook_observations()
                run.history.trajectory = {"steps": []}
                run.history.path = Path(directory) / "trajectory.json"

                action = await prepare_workbook_sources(run)

                self.assertIs(action, LoopAction.BREAK if result is verified else None)
                self.assertEqual(run.outputs.output_check_current, result is verified)
                writer.assert_awaited_once()
                self.assertEqual(writer.await_args.args[1].name, "write_outputs")
                recorded = json.loads(run.history.path.read_text(encoding="utf-8"))
                written = recorded["steps"][0]["extra"]["payroll_workbook"]
                if result is verified or not result["ok"]:
                    self.assertEqual(written, result)
                else:
                    self.assertFalse(written["ok"])
                    self.assertEqual(written["output_checks"], [{"path": DESTINATION, "status": "check_unavailable"}])
                metadata = recorded["extra"]["run_metadata"]
                self.assertEqual(
                    metadata.get("stop_reason"), "payroll_workbook_verified" if result is verified else None
                )

    async def test_maxima_requires_complete_values_from_the_target_sheet(self):
        scope = {"workbook_source": SOURCE, "workbook_edit_ranges": [{"sheet": "Tổng", "cells": "C4:C17"}]}
        profile = {
            "sheet": "Tổng",
            "label": "Ghi chú",
            "sampled_through_row": 17,
            "distinct_count": 1,
            "values": [{"text": "đã xác nhận"}],
        }
        for source_edits, profile_edits, expected in (
            ({}, {}, True),
            ({"path": "/app/input/other.xlsx"}, {}, False),
            ({"text_profiles_partial": True}, {}, False),
            ({}, {"sheet": "Khác"}, False),
            ({}, {"sampled_through_row": 16}, False),
            ({}, {"distinct_count": 2}, False),
            ({}, {"values_partial": True}, False),
            ({}, {"values": [{"text_truncated": True}]}, False),
        ):
            with self.subTest(source=source_edits, profile=profile_edits):
                writer = AsyncMock()
                run = RunState(None, "", object(), None, writer, None)
                run.task.workbook = WorkbookTask(
                    reads=[], requirements={DESTINATION: scope}, edits=True, monthly_maxima=True
                )
                run.outputs.expected_outputs = [DESTINATION]
                run.sources.prepared = [
                    {"tool": "read_document", "result": {}},
                    {
                        "tool": "read_table",
                        "result": {
                            "path": SOURCE,
                            "overview": [{}],
                            "text_profiles": [{**profile, **profile_edits}],
                            **source_edits,
                        },
                    },
                ]

                self.assertIsNone(await prepare_workbook_sources(run))

                self.assertEqual(run.outputs.maxima_notes_complete, expected)
                writer.assert_not_awaited()
