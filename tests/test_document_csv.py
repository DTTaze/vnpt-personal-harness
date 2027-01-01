import csv
import io
import shlex
import sys
import unittest
from codecs import BOM_UTF8
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from personal_harness.documents.csv_output import (
    purchase_table_command,
    receipt_field_update_command,
)
from personal_harness.documents.purchase_tables import filtered_purchase_table


def run_program(command):
    _, _, _, _, program, *arguments = shlex.split(command)
    with patch.object(sys, "argv", ["csv-writer", *arguments]):
        exec(program, {})  # noqa: S102 - exercise the generated container writer


class DocumentCsvTests(unittest.TestCase):
    def test_failed_staged_readback_keeps_the_previous_csv(self):
        with TemporaryDirectory() as directory:
            output = Path(directory) / "purchases.csv"
            previous = b"P0,Previous,40\r\n"
            output.write_bytes(previous)
            command = purchase_table_command(str(output), [("P1", "Hộp giấy, loại A", 1250)])
            real_open = Path.open

            def corrupt_staged_read(path, mode="r", **options):
                if mode == "r" and path.name == output.name:
                    return io.StringIO("P1,Dữ liệu sai,1250\n")
                return real_open(path, mode, **options)

            with (
                patch.object(Path, "open", corrupt_staged_read),
                self.assertRaisesRegex(ValueError, "Đọc lại CSV không khớp"),
            ):
                run_program(command)

            self.assertEqual(output.read_bytes(), previous)
            self.assertEqual(list(output.parent.iterdir()), [output])
            run_program(command)
            with output.open(encoding="utf-8", newline="") as stream:
                self.assertEqual(list(csv.reader(stream)), [["P1", "Hộp giấy, loại A", "1250"]])

    def test_receipt_edit_preserves_bom_row_order_and_unselected_fields(self):
        with TemporaryDirectory() as directory:
            output = Path(directory) / "receipts.csv"
            original = [["so_phieu", "nguoi_nop", "ly_do"], ["0001", "Lê An", "Dòng 1\nDòng 2"],
                        ["0010", "Trần Hòa", "Giữ nguyên, có phẩy"]]
            with output.open("w", encoding="utf-8-sig", newline="") as stream:
                csv.writer(stream).writerows(original)

            run_program(receipt_field_update_command(str(output), "nguoi_nop", {"0001": "Lê Anh"}))
            run_program(receipt_field_update_command(str(output), "ly_do", {"0010": 'Nộp phí "A"'}))

            self.assertTrue(output.read_bytes().startswith(BOM_UTF8))
            original[1][1], original[2][2] = "Lê Anh", 'Nộp phí "A"'
            with output.open(encoding="utf-8-sig", newline="") as stream:
                self.assertEqual(list(csv.reader(stream)), original)

    def test_receipt_edit_preserves_a_newer_file(self):
        with TemporaryDirectory() as directory:
            output = Path(directory) / "receipts.csv"
            output.write_bytes(b"so_phieu,nguoi_nop\r\n0001,First\r\n")
            newer = b"so_phieu,nguoi_nop\r\n0001,Newer\r\n"
            real_read = Path.read_bytes
            reads = 0

            def change_file_on_check(path):
                nonlocal reads
                if path == output:
                    reads += 1
                    if reads == 2:
                        output.write_bytes(newer)
                return real_read(path)

            command = receipt_field_update_command(str(output), "nguoi_nop", {"0001": "Lê Anh"})
            with (
                patch.object(Path, "read_bytes", change_file_on_check),
                self.assertRaisesRegex(ValueError, "CSV đã thay đổi"),
            ):
                run_program(command)

            self.assertEqual(output.read_bytes(), newer)
            self.assertEqual(list(output.parent.iterdir()), [output])

    def test_receipt_edit_requires_a_unique_row_for_each_target(self):
        with TemporaryDirectory() as directory:
            output = Path(directory) / "receipts.csv"
            command = receipt_field_update_command(str(output), "nguoi_nop", {"0001": "Lê Anh"})
            for body in ("0002,Other\r\n", "0001,First\r\n0001,Second\r\n"):
                with self.subTest(body=body):
                    previous = ("so_phieu,nguoi_nop\r\n" + body).encode("utf-8")
                    output.write_bytes(previous)
                    with self.assertRaisesRegex(ValueError, "Cần đúng một dòng CSV"):
                        run_program(command)
                    self.assertEqual(output.read_bytes(), previous)

    def test_purchase_projection_requires_complete_parseable_rows(self):
        instruction = (
            "Lọc các dòng thỏa cả hai điều kiện: ngày mua trong tháng 2/2024 và số lượng từ 3 trở lên. "
            "Ghi mỗi dòng một mặt hàng theo khuôn `ma,ten,gia`, `ma` là mã hàng, `ten` là tên hàng, "
            "`gia` là số nguyên ở cột thành tiền. Không cần dòng tiêu đề."
        )
        header = "Mã Tên hàng Số lượng Ngày mua Thành tiền"
        document = {
            "ok": True, "format": "pdf", "page": 1, "start_line": 1, "start_column": 1,
            "page_count": 1, "end_page": 1, "lines": [header, "P1 Giấy loại A 3 29/02/2024 1.250 đ"],
        }
        self.assertEqual(filtered_purchase_table(instruction, document), [("P1", "Giấy loại A", 1250)])
        for invalid in (
            {"lines": None}, {"lines": [header, None]}, {"next_page": 2}, {"page_count": True},
            {"lines": [header, "P1 Giấy loại A 3 30/02/2024 1.250 đ"]},
        ):
            with self.subTest(invalid=invalid):
                self.assertIsNone(filtered_purchase_table(instruction, {**document, **invalid}))
