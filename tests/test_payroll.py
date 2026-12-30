import hashlib
import shlex
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from openpyxl import Workbook, load_workbook

from personal_harness.payroll import ATTENDANCE_HEADERS, PAYROLL_HEADERS, payroll_workbook_command


POLICY = [
    "Ngày công chuẩn = số ngày từ thứ Hai đến thứ Sáu trong tháng, kể cả ngày nghỉ lễ.",
    "Lương theo công = lương cơ bản × (ngày công thực tế + ngày nghỉ phép có lương + số ngày nghỉ lễ"
    " vào ngày làm việc) / ngày công chuẩn.",
    "Đơn giá một giờ = lương cơ bản / ngày công chuẩn / 8.",
    "Thử việc hưởng 85% lương theo công và 85% tiền làm thêm, không hưởng phụ cấp trách nhiệm; "
    "không phải đóng bảo hiểm.",
    "Hệ số: ngày thường 150%, ngày nghỉ hằng tuần (thứ Bảy, Chủ nhật) 200%, ngày nghỉ lễ 300%.",
    "Phụ cấp ăn trưa 35.000 đồng cho mỗi ngày công thực tế.",
    "Trưởng nhóm được phụ cấp trách nhiệm 800.000 đồng/tháng nếu tổng ngày công thực tế "
    "và ngày nghỉ phép có lương trong tháng đạt ít nhất 90% ngày công chuẩn.",
    "Đi muộn: 2 lần đầu trong tháng được miễn, từ lần tiếp theo mỗi lần trừ 30.000 đồng.",
    "Bảo hiểm bắt buộc phần người lao động đóng: 10,5% lương cơ bản.",
    "Nhân viên thử việc: khấu trừ 10% tổng thu nhập trong tháng "
    "(lương theo công + làm thêm + phụ cấp) nếu tổng này từ 2.000.000 đồng trở lên.",
    "Phần tiền làm thêm chịu thuế là đơn giá một giờ × tổng số giờ làm thêm. "
    "Phần trả cao hơn so với giờ làm việc bình thường được miễn thuế.",
    "Phụ cấp ăn trưa không tính vào thu nhập chịu thuế. Tiền bảo hiểm làm tròn riêng, "
    "chỉ làm tròn số thuế cuối cùng. Từ 0,5 đồng trở lên làm tròn lên.",
    "Thu nhập tính thuế = lương theo công + phần tiền làm thêm chịu thuế + phụ cấp trách nhiệm "
    "− bảo hiểm − giảm trừ bản thân 11.000.000 đồng − 4.400.000 đồng cho mỗi người phụ thuộc.",
    "Biểu lũy tiến từng phần theo tháng: đến 5 triệu 5%; trên 5 đến 10 triệu 10%; trên 10 triệu 15%.",
    "Ngày nghỉ lễ trong năm 2027: 2/2, 6/2, 15/4.",
    "Thực lĩnh = lương theo công + làm thêm + phụ cấp − khấu trừ.",
]
INSTRUCTION = "Lập bảng lương tháng 02/2027.\n\n| " + " | ".join(PAYROLL_HEADERS) + " |"


def observations(source, attendance_header, overtime_header, lines=POLICY):
    return [
        {"tool": "read_document", "result": {
            "format": "pdf", "page": 1, "end_page": 2, "page_count": 2, "lines": lines,
        }},
        {"tool": "read_table", "result": {
            "path": str(source),
            "overview": [
                {"sample": [{"cells_by_column": dict(enumerate(header, 1))}]}
                for header in (overtime_header, attendance_header)
            ],
        }},
    ]


class PayrollTests(unittest.TestCase):
    def test_joins_source_rows_by_employee_and_preserves_source(self):
        days = list(range(1, 29))
        attendance_days = days[::-1]
        attendance_header = [*ATTENDANCE_HEADERS[1:], *attendance_days, ATTENDANCE_HEADERS[0]]
        overtime_header = [ATTENDANCE_HEADERS[0], *days]
        full_time = {
            day: "P" if day == 3 else "X"
            for day in (1, 3, 4, 5, 8, 9, 10, 11, 12, 15, 16, 17, 18, 19, 22, 23, 24, 25, 26)
        }
        probation = {day: "X" for day in (3, 4, 5, 8, 9, 10, 11, 12, 15, 16, 17, 18)}
        with TemporaryDirectory() as directory:
            source = Path(directory) / "Thời gian tháng.xlsx"
            output = Path(directory) / "result" / "Lương.xlsx"
            book = Workbook()
            overtime = book.active
            overtime.title = "Giờ ngoài ca"
            overtime.append(overtime_header)
            for employee, hours in (("STAFF-6", {6: 1.25}), ("STAFF-18", {1: 1, 6: 1.5, 7: 2})):
                overtime.append([employee, *(hours.get(day) for day in days)])
            attendance = book.create_sheet("Công hàng ngày")
            attendance.append(attendance_header)
            attendance.append(["Trưởng nhóm", "Chính thức", 20_000_000, 1, 3,
                               *(full_time.get(day) for day in attendance_days), "STAFF-18"])
            attendance.append(["Trưởng nhóm", "Thử việc", 6_400_000, None, 2,
                               *(probation.get(day) for day in attendance_days), "STAFF-6"])
            book.save(source)
            book.close()
            before = hashlib.sha256(source.read_bytes()).digest()

            prepared = observations(source, attendance_header, overtime_header)
            command = payroll_workbook_command(INSTRUCTION, prepared, str(output))
            self.assertIsNotNone(command)
            exec(shlex.split(command)[-1], {})

            workbook = load_workbook(output, read_only=True, data_only=True)
            try:
                self.assertEqual(list(workbook.active.values), [
                    PAYROLL_HEADERS,
                    ("STAFF-18", 20_000_000, 1_250_000, 1_430_000, 2_323_125, 20_356_875),
                    ("STAFF-6", 3_536_000, 127_500, 420_000, 408_350, 3_675_150),
                ])
            finally:
                workbook.close()
            self.assertEqual(hashlib.sha256(source.read_bytes()).digest(), before)

    def test_declines_incomplete_tax_policy_or_missing_pages(self):
        days = list(range(1, 29))
        attendance = [*ATTENDANCE_HEADERS, *days]
        overtime = ["Mã NV", *days]
        for document in ([line for line in POLICY if "lũy tiến" not in line], POLICY):
            with self.subTest(complete_policy=document is POLICY):
                prepared = observations("/app/files/attendance.xlsx", attendance, overtime, document)
                if document is POLICY:
                    prepared[0]["result"]["next_page"] = 3
                self.assertIsNone(payroll_workbook_command(INSTRUCTION, prepared, "/app/output/payroll.xlsx"))
