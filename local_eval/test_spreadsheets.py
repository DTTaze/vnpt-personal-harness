import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from xml.etree import ElementTree
from zipfile import ZipFile

from openpyxl import Workbook, load_workbook

import spreadsheets
from inventory import SnapshotError
from scoring import score_jobs


class SpreadsheetScoringTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.reference = self.root / 'reference'
        self.job = self.root / 'job'

    def fixture(self, task, write):
        self.task = task
        expected = self.reference / 'job' / (task + '__reference')
        trial = self.job / (task + '__attempt')
        self.manifest = trial / 'artifacts/manifest.json'
        self.output = trial / 'artifacts' / spreadsheets.output_path(task)
        self.source = trial / 'artifacts' / spreadsheets.ATTENDANCE
        for directory in (expected, trial):
            output = directory / 'artifacts' / spreadsheets.output_path(task)
            output.parent.mkdir(parents=True)
            write(output)
            artifacts = [spreadsheets.OUTPUT]
            if spreadsheets.TASKS[task] == spreadsheets.PAYROLL:
                source = directory / 'artifacts' / spreadsheets.ATTENDANCE
                source.parent.mkdir(parents=True)
                source.write_bytes(b'unchanged input bytes')
                artifacts.append(spreadsheets.ATTENDANCE)
            (directory / 'artifacts/manifest.json').write_text(json.dumps([
                {'destination': f'artifacts/{path.as_posix()}', 'source': f'/{path.as_posix()}',
                 'status': 'ok', 'service': None}
                for path in artifacts
            ]))
            (directory / 'result.json').write_text(json.dumps({
                'task_name': 'btc/' + task, 'task_checksum': 'a' * 64,
                'finished_at': '2026-01-01T00:00:00Z', 'exception_info': None,
            }))
        files = {path.relative_to(self.reference).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
                 for path in expected.rglob('*') if path.is_file()}
        (self.reference / 'manifest.json').write_text(json.dumps({'manifest_version': 1, 'files': files}))

    def points(self):
        row = score_jobs([self.job], self.reference, [self.task])['tasks'][0]
        return row['score'], row['status']

    def edit(self, change):
        book = load_workbook(self.output)
        change(book.active)
        book.save(self.output)
        book.close()

    def test_workbook_types_order_and_untouched_sheets(self):
        def write(path):
            book = Workbook()
            book.active.title = 'Kết quả'
            for row in [('Mã nhân viên', 'Số hiệu đơn'), ('A', 7), ('A', 11), ('B', None)]:
                book.active.append(row)
            book.create_sheet('Dữ liệu').append(['A', '#7, #11'])
            book.save(path)

        self.fixture('d2.tach-thanh-dong.s0100', write)
        self.assertEqual(self.points(), (1, 'pass'))
        self.edit(lambda sheet: setattr(sheet['B2'], 'number_format', '0.00'))
        self.assertEqual(self.points(), (1, 'pass'))
        self.edit(lambda sheet: setattr(sheet['B2'], 'value', '7'))
        self.assertEqual(self.points(), (0, 'wrong_output'))
        self.edit(lambda sheet: (setattr(sheet['B2'], 'value', 11), setattr(sheet['B3'], 'value', 7)))
        self.assertEqual(self.points(), (0, 'wrong_output'))
        write(self.output)
        self.edit(lambda sheet: setattr(sheet.parent['Dữ liệu']['B1'], 'value', '#7'))
        self.assertEqual(self.points(), (0, 'wrong_output'))
        write(self.output)
        self.edit(lambda sheet: sheet.parent.create_sheet('Thừa'))
        self.assertEqual(self.points(), (0, 'wrong_output'))
        self.output.write_bytes(b'invalid file')
        self.assertEqual(self.points(), (0, 'wrong_output'))
        self.output.unlink()
        self.assertEqual(self.points(), (0, 'missing_output'))

    def test_formula_recalculates_and_immutable_cells_still_match(self):
        def write(path):
            book = Workbook()
            book.active.title = 'Sổ chi'
            book.active.append(['Kỳ', 'Chốt', 'Chi'])
            book.active.append(['01/2026', 25, 10])
            book.save(path)

        self.fixture('d2.cong-theo-thang.s0100', write)
        self.edit(lambda sheet: setattr(sheet['C2'], 'value', '=B2-15'))
        calc = {'Sổ chi': spreadsheets.Sheet({(2, 3): ('n', 10)}, frozenset())}
        with patch.object(spreadsheets, 'recalculate', return_value=calc) as recalculate:
            self.assertEqual(self.points(), (1, 'pass'))
            recalculate.assert_called_once_with(self.output)
            self.edit(lambda sheet: setattr(sheet['B2'], 'value', '=25'))
            self.assertEqual(self.points(), (0, 'wrong_output'))
        with patch.object(spreadsheets, 'recalculate', side_effect=SnapshotError('calc unavailable')):
            self.assertEqual(self.points(), (None, 'evidence_missing'))

    def test_mark_workbook_keeps_merged_classes(self):
        def write(path):
            book = Workbook()
            sheet = book.active
            sheet.title = 'Bảng điểm'
            sheet.append(['Tên', 'Mã', 'Lớp', 'KT15', 'KT45', 'Thi cuối'])
            sheet.append(['A', '1', 'K', 5, 7, 9])
            sheet.append(['B', '2', None, 6, None, 8])
            sheet.merge_cells('C2:C3')
            book.create_sheet('Phiếu phúc khảo')
            book.save(path)

        self.fixture('d2.dien-gia-tri.s0100', write)
        self.assertEqual(self.points(), (1, 'pass'))
        self.edit(lambda sheet: sheet.unmerge_cells('C2:C3'))
        self.assertEqual(self.points(), (0, 'wrong_output'))

    def test_group_maximum_is_written_only_at_the_reference_row(self):
        def write(path):
            book = Workbook()
            book.active.title = 'Doanh thu'
            book.active.append(['Mã', 'Tiền', 'Tháng', 'Ghi chú', 'Cao nhất'])
            book.active.append(['A', 10, '01/2026', None, 10])
            book.active.append(['A', 10, '02/2026', None, None])
            book.save(path)

        self.fixture('d2.max-theo-nhom.s0100', write)
        self.assertEqual(self.points(), (1, 'pass'))
        self.edit(lambda sheet: setattr(sheet['E3'], 'value', 10))
        self.assertEqual(self.points(), (0, 'wrong_output'))
        self.edit(lambda sheet: setattr(sheet['E2'], 'value', None))
        self.assertEqual(self.points(), (0, 'wrong_output'))

    def test_payroll_unique_employees_and_source_evidence(self):
        def write(path, rows=None):
            book = Workbook()
            book.active.append(spreadsheets.PAYROLL_HEADERS)
            for row in rows or [('A', 11, 3, 2, 1, 15), ('B', 20, 0, 2, 2, 20)]:
                book.active.append(row)
            book.save(path)

        self.fixture('d2.bang-cong-luong.s0100', write)
        self.assertEqual(self.points(), (1, 'pass'))
        write(self.output, [('B', 20, 0, 2, 2, 20), ('A', 11, 3, 2, 1, 15)])
        self.assertEqual(self.points(), (1, 'pass'))
        self.edit(lambda sheet: setattr(sheet['A3'], 'value', 'B'))
        self.assertEqual(self.points(), (0, 'wrong_output'))
        write(self.output)
        self.edit(lambda sheet: setattr(sheet['F3'], 'value', '=20'))
        self.assertEqual(self.points(), (0, 'wrong_output'))
        cached = self.output.with_name('cached.xlsx')
        with ZipFile(self.output) as pending, ZipFile(cached, 'w') as ready:
            for name in pending.namelist():
                data = pending.read(name)
                if name == 'xl/worksheets/sheet1.xml':
                    sheet = ElementTree.fromstring(data)
                    sheet.find(".//{*}c[@r='F3']/{*}v").text = '20'
                    data = ElementTree.tostring(sheet)
                ready.writestr(name, data)
        cached.replace(self.output)
        self.assertEqual(self.points(), (1, 'pass'))
        write(self.output)
        self.source.write_bytes(b'changed source')
        self.assertEqual(self.points(), (0, 'wrong_output'))
        entries = json.loads(self.manifest.read_bytes())
        self.manifest.write_text(json.dumps(entries[:1]))
        self.assertEqual(self.points(), (None, 'evidence_missing'))
