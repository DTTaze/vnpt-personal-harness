import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from openpyxl import Workbook

import documents
import spreadsheets
from inventory import SnapshotError
from scoring import score_jobs


class DocumentScoringTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        self.reference = root / 'reference'
        self.job = root / 'job'

    def fixture(self, task, write):
        self.task = task
        source = documents.source_path(task)
        expected = self.reference / 'job' / (task + '__reference')
        trial = self.job / (task + '__attempt')
        for directory in (expected, trial):
            artifacts = directory / 'artifacts'
            output = artifacts / documents.output_path(task)
            output.parent.mkdir(parents=True)
            write(output)
            self.output = output
            paths = [documents.OUTPUT]
            if source:
                self.source = artifacts / source
                self.source.parent.mkdir(parents=True)
                self.source.write_bytes(b'source PDF bytes')
                paths.append(source.parent)
            self.manifest = artifacts / 'manifest.json'
            self.manifest.write_text(json.dumps([
                {'source': f'/{path.as_posix()}', 'destination': f'artifacts/{path.as_posix()}',
                 'status': 'ok', 'service': None} for path in paths
            ]), encoding='utf-8')
            (directory / 'result.json').write_text(json.dumps({
                'task_name': 'btc/' + task, 'task_checksum': 'a' * 64,
                'finished_at': '2026-01-01T00:00:00Z', 'exception_info': None,
            }), encoding='utf-8')
        files = {path.relative_to(self.reference).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
                 for path in expected.rglob('*') if path.is_file()}
        (self.reference / 'manifest.json').write_text(json.dumps({'manifest_version': 1, 'files': files}),
                                                     encoding='utf-8')

    def points(self):
        row = score_jobs([self.job], self.reference, [self.task])['tasks'][0]
        return row['score'], row['status']

    def test_invoice_checks_csv_address_and_single_row(self):
        header = ','.join(documents.INVOICE_HEADER)
        row = 'Tiệm A,"số 1, Hà Nội",20/10/2026 01:02,không đọc được,không đọc được'
        self.fixture('d4.tim-hoa-don.s0100', lambda p: p.write_text(f'{header}\n{row}\n', encoding='utf-8'))
        self.assertEqual(self.points(), (1, 'pass'))
        self.output.write_bytes(f'{header}\r\n{row.replace("Tiệm A", "TIỆM A")}'.encode('utf-8-sig'))
        self.assertEqual(self.points(), (1, 'pass'))
        for bad_row in (row.replace('"', ''), row + '\n' + row,
                        row.replace('không đọc được', '1000', 1)):
            self.output.write_text(f'{header}\n{bad_row}', encoding='utf-8')
            self.assertEqual(self.points(), (0, 'wrong_output'))
        self.output.unlink()
        self.assertEqual(self.points(), (0, 'missing_output'))

    def test_receipts_enforce_exact_ids_and_only_two_payer_exceptions(self):
        header = ','.join(documents.RECEIPT_HEADER)
        for variant, code in (('0100', '0077'), ('0102', '0319'), ('0104', '0570')):
            with self.subTest(variant=variant):
                first = f'{code},01/01/2026,An,1234,Nộp tiền'
                second = '0042,02/01/2026,Bình,4500,Hoàn ứng'
                self.fixture(f'd4.hoa-don-viet-tay.s{variant}',
                             lambda p: p.write_text(f'{header}\n{first}\n{second}', encoding='utf-8'))
                self.assertEqual(self.points(), (1, 'pass'))
                changed = first.replace(',An,', ',,')
                self.output.write_text(f'{header}\n{second}\n{changed}', encoding='utf-8')
                self.assertEqual(self.points(), (0, 'wrong_output') if variant == '0100' else (1, 'pass'))
                for invalid in (first.replace(code, code.lstrip('0'), 1), first.replace('1234', '1.234'),
                                first.replace('Nộp tiền', 'Hoàn ứng'), first + '\n' + first):
                    self.output.write_text(f'{header}\n{invalid}\n{second}', encoding='utf-8')
                    self.assertEqual(self.points(), (0, 'wrong_output'))
                self.output.unlink()
                self.assertEqual(self.points(), (0, 'missing_output'))

    def test_products_use_headerless_rows_and_preserve_pdf(self):
        rows = ['A1,"Bút, xanh",1234', 'A2,Giấy,4500']
        self.fixture('d4.tra-danh-sach.s0102', lambda p: p.write_text('\n'.join(rows), encoding='utf-8'))
        self.assertEqual(self.points(), (1, 'pass'))
        self.output.write_text('\n'.join(reversed(rows)), encoding='utf-8')
        self.assertEqual(self.points(), (1, 'pass'))
        self.output.write_text('ma,ten,gia\n' + '\n'.join(rows), encoding='utf-8')
        self.assertEqual(self.points(), (0, 'wrong_output'))
        self.output.write_text('\n'.join(rows), encoding='utf-8')
        self.source.write_bytes(b'modified PDF')
        self.assertEqual(self.points(), (0, 'wrong_output'))
        self.source.unlink()
        self.assertEqual(self.points(), (0, 'missing_output'))
        self.manifest.write_text(json.dumps(json.loads(self.manifest.read_bytes())[:1]), encoding='utf-8')
        self.assertEqual(self.points(), (None, 'evidence_missing'))
        self.output.unlink()
        self.assertEqual(self.points(), (0, 'missing_output'))

    def test_letters_accept_line_order_but_require_verbatim_fields(self):
        for variant, field in (('0100', 'noi_nhan=Cơ quan A'), ('0101', 'chuc_danh=Giám đốc')):
            with self.subTest(variant=variant):
                rows = ['so_cv=1/CV', 'nguoi_ky=Nguyễn Văn An', field]
                self.fixture(f'd4.trich-cong-van.s{variant}',
                             lambda p: p.write_text('\n'.join(rows), encoding='utf-8'))
                self.assertEqual(self.points(), (1, 'pass'))
                self.output.write_text('\n'.join(reversed(rows)) + '\n', encoding='utf-8')
                self.assertEqual(self.points(), (1, 'pass'))
                for invalid in (rows[:2], rows + ['thua=1'], rows[:2] + [field + ';']):
                    self.output.write_text('\n'.join(invalid), encoding='utf-8')
                    self.assertEqual(self.points(), (0, 'wrong_output'))
                self.output.unlink()
                self.assertEqual(self.points(), (0, 'missing_output'))

    def test_store_workbook_checks_names_amount_types_and_sheet_count(self):
        rows = [('Quán A', 1234), ('Quán Á', documents.UNREADABLE), ('Quán B', 5000)]

        def write(path, data=rows, *, extra_sheet=False):
            book = Workbook()
            book.active.title = 'Tong hop'
            book.active.append(documents.TOTALS_HEADER)
            for row in data:
                book.active.append(row)
            if extra_sheet:
                book.create_sheet('Thừa')
            book.save(path)
            book.close()

        self.fixture('d4.tong-theo-cua-hang.s0104', write)
        self.assertEqual(self.points(), (1, 'pass'))
        write(self.output, reversed(rows))
        self.assertEqual(self.points(), (1, 'pass'))
        for bad in ([('Quán A', '1234'), *rows[1:]], [('Quán A', 1235), *rows[1:]],
                    [('QUÁN A', 1234), *rows[1:]],
                    [rows[0], rows[0], rows[2]], rows[:2]):
            write(self.output, bad)
            self.assertEqual(self.points(), (0, 'wrong_output'))
        write(self.output, extra_sheet=True)
        self.assertEqual(self.points(), (0, 'wrong_output'))
        write(self.output)
        calculated = spreadsheets.read_workbook(self.output)
        write(self.output, [('Quán A', '=1000+234'), *rows[1:]])
        with patch.object(spreadsheets, 'recalculate', return_value=calculated):
            self.assertEqual(self.points(), (1, 'pass'))
        with patch.object(spreadsheets, 'recalculate', side_effect=SnapshotError('calc unavailable')):
            self.assertEqual(self.points(), (None, 'evidence_missing'))
        self.output.unlink()
        self.assertEqual(self.points(), (0, 'missing_output'))
