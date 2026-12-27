from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from inventory import ANSWER, STATE
from scoring import score_jobs, sha256
from test_scoring import snapshot, store, trial_record
import x11


LEAVE = f'{x11.LEAVE}.s0100'
REPORT = f'{x11.REPORT}.s0100'
CONTRACT = f'{x11.CONTRACT}.s0100'
RECEIPT = f'{x11.RECEIPT}.s0103'


def update(table, initial, **values):
    return {'table': table, 'op': 'update', 'old': initial, 'row': {**initial, **values}}


def form(task, entry_values):
    family = x11.TASKS[task]
    schema = x11.FORM_SCHEMAS.get(task) or x11.FORM_SCHEMAS[family]
    return [update('form_dap_an', {'id': index, 'truong': field, 'dinh_dang': kind, 'gia_tri': None},
                   gia_tri=value) for index, ((field, kind), value) in enumerate(zip(schema.items(), entry_values), 1)]


class X11ScoringTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.truth = self.root / 'truth'
        self.job = self.root / 'job'

    def fixture(self, task, rows, report=None):
        reference = self.truth / 'job' / f'{task}__reference'
        self.trial = self.job / f'{task}__run'
        self.state = self.trial / 'artifacts' / x11.state_path(task)
        self.manifest = [{'destination': f'artifacts/{path}', 'source': f'/{path}', 'status': 'ok', 'service': service}
                         for path, service in ((x11.state_path(task).as_posix(), 'gui'), ('app/output', None))]
        for trial in (reference, self.trial):
            trial_record(trial, task)
            store(trial / 'artifacts/manifest.json', self.manifest)
            snapshot(trial / 'artifacts' / x11.state_path(task), rows)
            if report is not None:
                store(trial / 'artifacts' / ANSWER, report)
        files = {path.relative_to(self.truth).as_posix(): sha256(path)
                 for path in reference.rglob('*') if path.is_file()}
        store(self.truth / 'manifest.json', {'manifest_version': 1, 'files': files})

    def points(self, task):
        row = score_jobs([self.job], self.truth, [task])['tasks'][0]
        return row['score'], row['status']

    def test_receipt_requires_saved_fields_of_the_correct_document(self):
        rows = form(RECEIPT, ['Nhà thuốc An Tâm', 'không đọc được', '20/03/2026 18:10', '171000'])
        self.fixture(RECEIPT, rows)
        self.assertEqual(self.points(RECEIPT), (1, 'pass'))
        rows[0]['row']['gia_tri'] = 'NHÀ THUỐC AN TÂM'
        snapshot(self.state, list(reversed(rows)))
        self.assertEqual(self.points(RECEIPT), (1, 'pass'))
        for index, value in ((0, 'NHÀ THUỐC TÂM AN'), (1, 'khong doc duoc'), (2, '20/03/2026 18:11'),
                             (3, '171.000'), (3, '171001')):
            with self.subTest(field=index, value=value):
                wrong = deepcopy(rows)
                wrong[index]['row']['gia_tri'] = value
                snapshot(self.state, wrong)
                self.assertEqual(self.points(RECEIPT), (0, 'wrong_output'))
        snapshot(self.state, [])
        self.assertEqual(self.points(RECEIPT), (0, 'wrong_output'))
        self.state.rename(self.trial / 'artifacts' / STATE)
        self.assertEqual(self.points(RECEIPT), (None, 'evidence_missing'))

    def test_report_accepts_both_decimal_separators_and_checks_literal_text(self):
        rows = form(REPORT, ['51.52', 'BC-111/TK', 'Cần Thơ'])
        self.fixture(REPORT, rows)
        rows[0]['row']['gia_tri'] = '51,52'
        snapshot(self.state, rows)
        self.assertEqual(self.points(REPORT), (1, 'pass'))
        rows[2]['row']['gia_tri'] = 'Can Tho'
        snapshot(self.state, rows)
        self.assertEqual(self.points(REPORT), (0, 'wrong_output'))
        rows[2]['row']['gia_tri'] = 'Cần Thơ'
        rows[0]['row']['gia_tri'] = '51.520'
        snapshot(self.state, rows)
        self.assertEqual(self.points(REPORT), (0, 'wrong_output'))

    def test_contract_accepts_money_format_and_requires_complete_snapshot(self):
        rows = form(CONTRACT, ['10.000.000', '500000', '10500000'])
        self.fixture(CONTRACT, rows)
        rows[2]['row']['gia_tri'] = '10.500.000 đ'
        snapshot(self.state, rows)
        self.assertEqual(self.points(CONTRACT), (1, 'pass'))
        self.manifest[0]['service'] = None
        store(self.trial / 'artifacts/manifest.json', self.manifest)
        self.assertEqual(self.points(CONTRACT), (None, 'evidence_missing'))
        self.manifest[0]['service'] = 'gui'
        store(self.trial / 'artifacts/manifest.json', self.manifest)
        snapshot(self.state, rows[:2])
        self.assertEqual(self.points(CONTRACT), (0, 'wrong_output'))
        store(self.state, '{"_end":true,"n":3}', raw=True)
        self.assertEqual(self.points(CONTRACT), (None, 'evidence_missing'))

    def test_leave_requires_report_correct_reason_and_unchanged_duty_roster(self):
        first = {'id': 1, 'trang_thai': 'cho_xu_ly', 'ma_ly_do': None, 'phong': 'Nhân sự'}
        second = {**first, 'id': 2}
        rows = [update('don_nghi_phep', first, trang_thai='duyet'),
                update('don_nghi_phep', second, trang_thai='tu_choi', ma_ly_do='TRUNG_CA_TRUC')]
        report = {'so_don_duyet': 1, 'so_don_tu_choi': 1}
        self.fixture(LEAVE, rows, report)
        output = self.trial / 'artifacts' / ANSWER
        snapshot(self.state, list(reversed(rows)))
        self.assertEqual(self.points(LEAVE), (1, 'pass'))
        store(output, {**report, 'so_don_duyet': True})
        self.assertEqual(self.points(LEAVE), (0, 'wrong_output'))
        output.unlink()
        self.assertEqual(self.points(LEAVE), (0, 'missing_output'))
        store(output, report)
        snapshot(self.state, [*rows, update('bang_cong', {'id': 1, 'ca': 'TR'}, ca='')])
        self.assertEqual(self.points(LEAVE), (0, 'wrong_output'))
        rows[1]['row']['ma_ly_do'] = 'HET_NGAY_PHEP'
        snapshot(self.state, rows)
        self.assertEqual(self.points(LEAVE), (0, 'wrong_output'))

    def test_reference_must_cover_all_form_fields(self):
        self.fixture(REPORT, form(REPORT, ['51.52', 'BC-111/TK', 'Cần Thơ'])[:2])
        self.assertEqual(self.points(REPORT), (None, 'reference_insufficient'))
