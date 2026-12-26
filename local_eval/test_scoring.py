import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from inventory import ANSWER, STATE, app_state, close_reason
from scoring import Reference, grade_trial, score_jobs


PRICE_TASK = 'd1.cap-nhat-gia-hang-loat.s0100'
GUI_TASK = 'd4.doi-chieu-nhap-kho.s0100'
CHECKSUM = 'a' * 64


def store(path, value, *, raw=False):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(value if raw else json.dumps(value, ensure_ascii=False), encoding='utf-8')


def snapshot(path, entries):
    store(path, '\n'.join(json.dumps(entry, ensure_ascii=False) for entry in
                         [*entries, {'_end': True, 'n': len(entries)}]), raw=True)


def trial_record(trial, task, **fields):
    store(trial / 'result.json', {'task_name': task, 'task_checksum': CHECKSUM,
                                'finished_at': '2026-01-01T01:00:10Z', 'exception_info': None, **fields})
    service = 'gui' if task == GUI_TASK else 'shop'
    store(trial / 'artifacts/manifest.json', [
        {'destination': f'artifacts/{path}', 'source': f'/{path}', 'status': 'ok', 'service': source_service}
        for path, source_service in ((STATE.as_posix(), service), (ANSWER.parent.as_posix(), None), ('app/files', None))
    ])


def price_reference(root, rows, values):
    trial = root / 'job' / f'{PRICE_TASK}__reference'
    trial_record(trial, PRICE_TASK)
    snapshot(trial / 'artifacts' / STATE, rows)
    store(trial / 'artifacts' / ANSWER, values)
    store(trial / 'artifacts/app/files/policy.txt', 'Quy chế thử', raw=True)
    files = {path.relative_to(root).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
             for path in trial.rglob('*') if path.is_file()}
    store(root / 'manifest.json', {'manifest_version': 1, 'files': files})
    return trial


class ScoringTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.reference = self.root / 'reference'
        self.job = self.root / 'job'
        self.trial = self.job / f'{PRICE_TASK}__attempt'
        trial_record(self.trial, PRICE_TASK)
        self.rows = [
            {'table': 'products', 'op': 'update', 'row': {'sku': 'A', 'cost': 12}, 'old': {'sku': 'A', 'cost': 10}},
            {'table': 'audit_log', 'op': 'insert', 'row': {
                'id': 1, 'created_at': 'now', 'action': 'product.price', 'detail': '{"sku":"A", "cost":12}',
            }},
        ]
        self.values = {'da_doi_gia_ban': ['A', 'B'], 'giu_gia_ban': [{'ma_hang': 'C', 'ma_ly_do': 'KEEP'}]}
        self.reference_trial = price_reference(self.reference, self.rows, self.values)
        snapshot(self.trial / 'artifacts' / STATE, self.rows)
        store(self.trial / 'artifacts' / ANSWER, self.values)
        store(self.trial / 'artifacts/app/files/policy.txt', 'Quy chế thử', raw=True)

    def points(self):
        task = score_jobs([self.job], self.reference, [PRICE_TASK])['tasks'][0]
        return task['score'], task['status']

    def test_correct_and_equivalent(self):
        self.assertEqual(self.points(), (1, 'pass'))
        rows = list(reversed(self.rows))
        rows[0]['row'].update(id=9, created_at='later', detail='{"cost":12,"sku":"A"}')
        snapshot(self.trial / 'artifacts' / STATE, rows)
        store(self.trial / 'artifacts' / ANSWER, {**self.values, 'da_doi_gia_ban': ['B', 'A']})
        self.assertEqual(self.points(), (1, 'pass'))

    def test_wrong_state_or_unrequested_mutation(self):
        rows = [*self.rows, {'table': 'suppliers', 'op': 'insert', 'row': {'id': 'extra'}}]
        snapshot(self.trial / 'artifacts' / STATE, rows)
        self.assertEqual(self.points(), (0, 'wrong_output'))
        snapshot(self.trial / 'artifacts' / STATE, self.rows)
        store(self.trial / 'artifacts/app/files/policy.txt', 'Đã bị sửa', raw=True)
        self.assertEqual(self.points(), (0, 'wrong_output'))

    def test_app_state_requires_evidence_captured_from_the_task_service(self):
        path = self.trial / 'artifacts/manifest.json'
        manifest = json.loads(path.read_bytes())
        manifest[0]['service'] = None
        store(path, manifest)
        self.assertEqual(self.points(), (None, 'evidence_missing'))

    def test_wrong_or_duplicate_json(self):
        for value in (['B'], ['B', 'A', 'A'], ['B', True]):
            store(self.trial / 'artifacts' / ANSWER, {**self.values, 'da_doi_gia_ban': value})
            self.assertEqual(self.points(), (0, 'wrong_output'))

    def test_missing_output_missing_evidence_and_failed_run(self):
        (self.trial / 'artifacts' / ANSWER).unlink()
        self.assertEqual(self.points(), (0, 'missing_output'))
        store(self.trial / 'artifacts' / ANSWER, self.values)
        (self.trial / 'artifacts' / STATE).unlink()
        self.assertEqual(self.points(), (None, 'evidence_missing'))
        trial_record(self.trial, PRICE_TASK, exception_info={'exception_type': 'RateLimitError'})
        self.assertEqual(self.points(), (None, 'run_error'))

    def test_missing_reference_and_wrong_task_revision(self):
        trial_record(self.trial, PRICE_TASK, task_checksum='b' * 64)
        self.assertEqual(self.points(), (None, 'task_mismatch'))
        (self.reference_trial / 'artifacts' / ANSWER).unlink()
        self.assertEqual(self.points(), (None, 'reference_insufficient'))

    def test_interrupted_attempt_does_not_hide_a_complete_attempt_in_another_job(self):
        second_job = self.root / 'second-job'
        interrupted = second_job / f'{PRICE_TASK}__interrupted'
        interrupted.mkdir(parents=True)
        result = score_jobs([self.job, second_job], self.reference, [PRICE_TASK])['tasks'][0]
        self.assertEqual(result['score'], 1)
        self.assertEqual([attempt['status'] for attempt in result['attempts']], ['pass', 'run_missing'])
        trial_record(interrupted, PRICE_TASK)
        result = score_jobs([self.job, second_job], self.reference, [PRICE_TASK])['tasks'][0]
        self.assertEqual(result['status'], 'ambiguous_run')
        self.assertIsNone(result['score'])
        result = score_jobs([self.job, second_job], self.reference, [PRICE_TASK], latest_completed=True)['tasks'][0]
        self.assertEqual(result['trial'], interrupted.name)
        self.assertEqual(result['status'], 'missing_output')

    def test_gui_integer_formats_and_missing_field(self):
        def field(key, kind, value):
            old = {'truong': key, 'dinh_dang': kind, 'gia_tri': None}
            return {'table': 'form_dap_an', 'op': 'update', 'row': {**old, 'gia_tri': value}, 'old': old}

        task = self.job / f'{GUI_TASK}__attempt'
        trial_record(task, GUI_TASK)
        path = task / 'artifacts' / STATE
        rows = [field('mat_hang_thieu', 'chu', 'Đường cát'), field('so_luong_thieu', 'so_tien', '4'),
                field('so_tien_thanh_toan', 'so_tien', '1234000')]
        snapshot(path, rows)
        _, changes = app_state(path)
        reference = Reference(CHECKSUM, changes, None, None)
        rows[-1]['row']['gia_tri'] = '1.234.000 đ'
        snapshot(path, list(reversed(rows)))
        self.assertEqual(grade_trial(GUI_TASK, reference, task)['score'], 1)
        rows[-1]['row']['gia_tri'] = '12.34.000 đ'
        snapshot(path, rows)
        self.assertEqual(grade_trial(GUI_TASK, reference, task)['score'], 0)
        snapshot(path, rows[:-1])
        self.assertEqual(grade_trial(GUI_TASK, reference, task)['score'], 0)

    def test_inventory_compensation_preserves_the_quantity_and_reference(self):
        def adjustment(slip_id, quantity, ref, note):
            return [
                {'table': 'stock_slips', 'op': 'insert', 'row': {
                    'kind': 'Điều chỉnh kiểm kê', 'id': slip_id, 'warehouse_id': 'A', 'ref_doc': ref, 'note': note,
                }},
                {'table': 'stock_slip_items', 'op': 'insert', 'row': {'slip_id': slip_id, 'sku': 'B', 'qty': quantity}},
                {'table': 'audit_log', 'op': 'insert', 'row': {'action': 'stock.count_adjust', 'detail': json.dumps({
                    'slip_id': slip_id, 'sku': 'B', 'qty': quantity, 'warehouse_id': 'A', 'count_ref': ref,
                })}},
            ]

        path = self.root / 'state.jsonl'
        snapshot(path, adjustment('1', 4, 'REF', 'Đợt kiểm kê'))
        _, expected = app_state(path)
        snapshot(path, adjustment('2', 5, 'REF', '') + adjustment('3', -1, 'REF', 'Điều chỉnh bù'))
        self.assertEqual(app_state(path)[1], expected)
        snapshot(path, adjustment('2', 5, 'REF', '') + adjustment('3', -1, 'OTHER', 'Điều chỉnh bù'))
        self.assertNotEqual(app_state(path)[1], expected)

    def test_receipt_note_is_optional_but_delivery_reference_is_required(self):
        path = self.root / 'state.jsonl'
        rows = [
            {'table': 'stock_slips', 'op': 'insert', 'row': {
                'id': '1', 'kind': 'Nhập kho', 'po_id': 'ORDER', 'ref_slip': 'REF', 'note': None,
            }},
            {'table': 'stock_slip_items', 'op': 'insert', 'row': {'slip_id': '1', 'sku': 'A', 'qty': 4}},
        ]
        snapshot(path, rows)
        _, expected = app_state(path)
        rows[0]['row']['note'] = 'Nhập theo REF'
        snapshot(path, rows)
        self.assertEqual(app_state(path)[1], expected)
        rows[0]['row']['ref_slip'] = 'OTHER'
        snapshot(path, rows)
        self.assertNotEqual(app_state(path)[1], expected)

    def test_close_reason_requires_final_delivery_and_no_remaining_delivery(self):
        expected = close_reason('Giao lần cuối. Bên bán không giao tiếp phần còn thiếu.')
        self.assertEqual(close_reason('Đợt giao cuối, số còn lại không giao thêm.'), expected)
        self.assertNotEqual(close_reason('Chưa phải đợt giao cuối, bên bán vẫn giao thêm.'), expected)

    def test_cancelled_receipt_is_equivalent_only_with_an_exact_reversal_and_replacement(self):
        def slip(slip_id, kind, ref, quantity, action, detail):
            return [
                {'table': 'stock_slips', 'op': 'insert', 'row': {'id': slip_id, 'kind': kind,
                    'po_id': 'ORDER', 'warehouse_id': 'WH', 'slip_date': '2026-01-01', 'ref_slip': ref}},
                {'table': 'stock_slip_items', 'op': 'insert', 'row': {'slip_id': slip_id, 'sku': 'A', 'qty': quantity}},
                {'table': 'audit_log', 'op': 'insert', 'row': {'action': action, 'detail': json.dumps({
                    'slip_id': slip_id, 'po_id': 'ORDER', **detail,
                })}},
            ]

        def receive(slip_id, quantity):
            return slip(slip_id, 'Nhập kho', 'REF', quantity, 'po.receive', {
                'warehouse_id': 'WH', 'delivery_ref': 'REF', 'lines': {'A': quantity},
            })

        path = self.root / 'state.jsonl'
        snapshot(path, receive('PN1', 4))
        _, expected = app_state(path)
        original = receive('PN1', 6)
        cancelled = slip('HN1', 'Hủy nhập', 'PN1', -6, 'po.cancel_receipt', {'receipt': 'PN1'})
        snapshot(path, original + cancelled + receive('PN2', 4))
        self.assertEqual(app_state(path)[1], expected)
        snapshot(path, original + cancelled)
        with self.assertRaises(ValueError):
            app_state(path)
        cancelled[1]['row']['qty'] = -5
        snapshot(path, original + cancelled + receive('PN2', 4))
        with self.assertRaises(ValueError):
            app_state(path)


if __name__ == '__main__':
    unittest.main()
