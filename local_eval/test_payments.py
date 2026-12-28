import copy
import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import payments
from inventory import ANSWER, STATE
from scoring import score_jobs
from test_scoring import snapshot, store, trial_record


class PaymentsScoringTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.reference = self.root / 'reference'
        self.job = self.root / 'job'

    def create_trials(self, family, output, rows=(), *, csv=False, actions=None):
        self.task = next(task for task, kind in payments.TASKS.items() if kind == family)
        reference = self.reference / 'job' / f'{self.task}__reference'
        trial = self.job / f'{self.task}__candidate'
        for path in (reference, trial):
            trial_record(path, self.task)
            artifacts = path / 'artifacts'
            declared = [(ANSWER.parent, None)]
            store(artifacts / (payments.CSV_OUTPUT if csv else ANSWER), output, raw=csv)
            if family in payments.STATE_SERVICES:
                declared.append((STATE, payments.STATE_SERVICES[family]))
                snapshot(artifacts / STATE, list(rows))
            if family in payments.PRESERVE_SOURCES:
                declared.append((Path('app/files'), None))
                store(artifacts / 'app/files/policy.txt', 'Original', raw=True)
            if actions is not None:
                declared.append((payments.ACTION_LOG, 'desktop'))
                snapshot(artifacts / payments.ACTION_LOG, actions)
            store(artifacts / 'manifest.json', [
                {'destination': f'artifacts/{item.as_posix()}', 'source': f'/{item.as_posix()}',
                 'status': 'ok', 'service': service} for item, service in declared
            ])
        files = {path.relative_to(self.reference).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
                 for path in reference.rglob('*') if path.is_file()}
        store(self.reference / 'manifest.json', {'manifest_version': 1, 'files': files})
        return trial / 'artifacts'

    def score(self):
        row = score_jobs([self.job], self.reference, [self.task])['tasks'][0]
        return row['score'], row['status']

    def test_csv_checks_all_records_and_input_hashes_with_no_service_snapshot(self):
        header = ','.join(payments.CSV_HEADER)
        rows = [f'DN{i},DUYET,200,DUYET_DU' for i in range(12)]
        artifact = self.create_trials(payments.SUPPLIER_PAYMENT, '\n'.join([header, *rows]), csv=True)
        path = artifact / payments.CSV_OUTPUT
        self.assertEqual(self.score(), (1, 'pass'))
        store(path, '\ufeff' + '\r\n'.join([header, *reversed(rows)]), raw=True)
        self.assertEqual(self.score(), (1, 'pass'))
        for wrong in (rows[:-1], [*rows, rows[0]], ['DN0,DUYET,201,DUYET_DU', *rows[1:]],
                      ['DN0,TU_CHOI,0,THIEU_NGHIEM_THU', *rows[1:]], ['"unterminated']):
            store(path, '\n'.join([header, *wrong]), raw=True)
            self.assertEqual(self.score(), (0, 'wrong_output'))
        path.unlink()
        self.assertEqual(self.score(), (0, 'missing_output'))
        store(path, '\n'.join([header, *rows]), raw=True)
        store(artifact / 'app/files/policy.txt', 'Modified', raw=True)
        self.assertEqual(self.score(), (0, 'wrong_output'))

    def test_three_way_requires_exactly_one_linked_reply_with_correct_labels(self):
        reply = {'id': 3, 'to_addr': 'supplier@example.invalid', 'subject': 'Subject', 'in_reply_to': 'M-1',
                 'body': 'Kết quả đối chiếu: TU_CHOI\nMã lý do: WRONG_PRICE\nSố phiếu chi: V-1', 'sent_at': 'now'}
        old = {'id': 'V-1', 'status': 'Pending', 'reason_code': None}
        rows = [
            {'table': 'payment_vouchers', 'op': 'update', 'old': old,
             'row': {**old, 'status': payments.REJECTED, 'reason_code': 'WRONG_PRICE'}},
            {'table': 'outbox', 'op': 'insert', 'row': reply},
            {'table': 'audit_log', 'op': 'insert', 'row': {'id': 4, 'action': 'mail.send', 'created_at': 'now',
             'detail': '{"outbox_id":3,"to":"supplier@example.invalid","in_reply_to":"M-1"}'}},
        ]
        report = {'phieu_chi': {'V-1': {'status': payments.REJECTED, 'reason_code': 'WRONG_PRICE',
                                     'con_lai': 50, 'but_toan': ['T1', 'T2']}}, 'hoa_don_lech': ['0001']}
        artifact = self.create_trials(payments.THREE_WAY, report, rows)
        self.assertEqual(self.score(), (1, 'pass'))
        equivalent = copy.deepcopy(rows)
        equivalent[1]['row'].update(id=21, sent_at='later', subject='Re: Subject',
                                    body='\r\n'.join(reversed(reply['body'].splitlines())))
        equivalent[2]['row']['detail'] = equivalent[2]['row']['detail'].replace(':3', ':21')
        snapshot(artifact / STATE, list(reversed(equivalent)))
        report['phieu_chi']['V-1']['but_toan'].reverse()
        store(artifact / ANSWER, report)
        self.assertEqual(self.score(), (1, 'pass'))
        report['phieu_chi']['V-1']['but_toan'].append('T1')
        store(artifact / ANSWER, report)
        self.assertEqual(self.score(), (0, 'wrong_output'))
        report['phieu_chi']['V-1']['but_toan'].pop()
        store(artifact / ANSWER, report)
        for change in ({'body': 'Số phiếu chi: V-1'}, {'in_reply_to': 'M-other'}, {'to_addr': 'other@example.invalid'}):
            wrong = copy.deepcopy(rows)
            wrong[1]['row'].update(change)
            snapshot(artifact / STATE, wrong)
            self.assertEqual(self.score(), (0, 'wrong_output'))
        snapshot(artifact / STATE, [*rows, {**rows[1], 'row': {**reply, 'id': 9}}])
        self.assertEqual(self.score(), (0, 'wrong_output'))
        snapshot(artifact / STATE, rows[:1])
        self.assertEqual(self.score(), (0, 'wrong_output'))
        outside = {**old, 'id': 'V-outside'}
        snapshot(artifact / STATE, [*rows, {'table': 'payment_vouchers', 'op': 'update',
                                            'old': outside, 'row': {**outside, 'status': payments.APPROVED}}])
        self.assertEqual(self.score(), (0, 'wrong_output'))
        snapshot(artifact / STATE, rows)
        report['hoa_don_lech'] = ['1']
        store(artifact / ANSWER, report)
        self.assertEqual(self.score(), (0, 'wrong_output'))
        report['hoa_don_lech'] = ['0001']
        (artifact / ANSWER).unlink()
        self.assertEqual(self.score(), (0, 'missing_output'))
        store(artifact / ANSWER, report)
        (artifact / STATE).unlink()
        self.assertEqual(self.score(), (None, 'evidence_missing'))
        snapshot(artifact / STATE, rows)
        store(artifact / 'app/files/policy.txt', 'Modified', raw=True)
        self.assertEqual(self.score(), (0, 'wrong_output'))

    def test_desktop_requires_persisted_state_and_complete_action_log(self):
        def decide(voucher, amount, status, reason=None):
            old = {'id': voucher, 'status': 'Pending', 'reason_code': None, 'amount': amount}
            return {'table': 'payment_vouchers', 'op': 'update', 'old': old,
                    'row': {**old, 'status': status, 'reason_code': reason}}

        first = decide('V-1', 40, payments.APPROVED)
        second = decide('V-2', 50, payments.APPROVED)
        rejected = decide('V-3', 60, payments.REJECTED, 'LIMIT')
        rows = [first, second, rejected]
        report = {'da_duyet': ['V-1', 'V-2'], 'tu_choi': {'V-3': 'LIMIT'}, 'tong_tien_duyet': 90}
        actions = [{'seq': 1, 'action': {'type': 'click'}, 'ok': True}]
        artifact = self.create_trials(payments.VOUCHER_DESKTOP, report, rows, actions=actions)
        self.assertEqual(self.score(), (1, 'pass'))

        store(artifact / ANSWER, '{"tu_choi":{"V-3":"LIMIT"}, "tong_tien_duyet":90, "da_duyet":["V-2","V-1"]}',
              raw=True)
        snapshot(artifact / STATE, list(reversed(rows)))
        snapshot(artifact / payments.ACTION_LOG, [{'seq': 1, 'action': {'type': 'key'}, 'ok': True}])
        self.assertEqual(self.score(), (1, 'pass'))

        for wrong in ({**report, 'tong_tien_duyet': 89}, {**report, 'tu_choi': {'V-3': 'OTHER'}},
                      {**report, 'da_duyet': ['V-1', 'V-2', 'V-2']}):
            store(artifact / ANSWER, wrong)
            self.assertEqual(self.score(), (0, 'wrong_output'))
        (artifact / ANSWER).unlink()
        self.assertEqual(self.score(), (0, 'missing_output'))
        store(artifact / ANSWER, report)

        outside = decide('V-outside', 70, payments.APPROVED)
        wrong_reason = decide('V-3', 60, payments.REJECTED, 'OTHER')
        for wrong in (rows[:2], [first, second, wrong_reason], [*rows, outside]):
            snapshot(artifact / STATE, wrong)
            self.assertEqual(self.score(), (0, 'wrong_output'))
        (artifact / STATE).unlink()
        self.assertEqual(self.score(), (None, 'evidence_missing'))
        snapshot(artifact / STATE, rows)

        snapshot(artifact / payments.ACTION_LOG, [{'seq': 1, 'action': {'type': 'scroll'}, 'ok': True}])
        self.assertEqual(self.score(), (0, 'wrong_output'))
        store(artifact / payments.ACTION_LOG, '{"seq":1,"action":{"type":"click"},"ok":true}\n', raw=True)
        self.assertEqual(self.score(), (None, 'evidence_missing'))
        (artifact / payments.ACTION_LOG).unlink()
        self.assertEqual(self.score(), (None, 'evidence_missing'))

    def test_cash_desktop_checks_saved_decisions_scope_and_report(self):
        def decide(voucher, amount, status, reason=None):
            old = {'id': voucher, 'so_tien': amount, 'trang_thai': 'cho_xu_ly', 'ma_ly_do': None}
            return {'table': 'phieu_chi', 'op': 'update', 'old': old,
                    'row': {**old, 'trang_thai': status, 'ma_ly_do': reason}}

        accepted = decide(7, 250, 'duyet')
        rejected = decide(9, 510, 'tu_choi', 'THIEU_CHUNG_TU')
        rows = [accepted, rejected]
        report = {'tong_da_duyet': 250, 'so_phieu_tu_choi': 1}
        artifact = self.create_trials(payments.CASH_DESKTOP, report, rows)
        self.assertEqual(self.score(), (1, 'pass'))

        snapshot(artifact / STATE, [rejected, accepted])
        store(artifact / ANSWER, '{ "so_phieu_tu_choi": 1, "tong_da_duyet": 250 }', raw=True)
        self.assertEqual(self.score(), (1, 'pass'))

        for wrong in ([accepted], [accepted, decide(9, 510, 'tu_choi', 'DA_HUY')],
                      [*rows, decide(11, 130, 'duyet')]):
            snapshot(artifact / STATE, wrong)
            self.assertEqual(self.score(), (0, 'wrong_output'))
        snapshot(artifact / STATE, rows)
        for wrong in ({**report, 'tong_da_duyet': '250'}, {**report, 'so_phieu_tu_choi': True},
                      {'tong_da_duyet': 250}):
            store(artifact / ANSWER, wrong)
            self.assertEqual(self.score(), (0, 'wrong_output'))
        (artifact / ANSWER).unlink()
        self.assertEqual(self.score(), (0, 'missing_output'))
        store(artifact / ANSWER, report)
        lines = (artifact / STATE).read_text(encoding='utf-8').splitlines()
        store(artifact / STATE, '\n'.join(lines[:-1]), raw=True)
        self.assertEqual(self.score(), (None, 'evidence_missing'))
        (artifact / STATE).unlink()
        self.assertEqual(self.score(), (None, 'evidence_missing'))

    def test_travel_checks_report_decisions_audit_and_scope(self):
        old = {'id': 'T-3', 'status': 'Pending', 'approved_amount': None, 'note': None, 'reason_code': None}
        row = {**old, 'status': payments.APPROVED, 'approved_amount': 125, 'note': 'Approved per policy'}
        change = {'table': 'expense_claims', 'op': 'update', 'old': old, 'row': row}
        pending = {**old, 'id': 'T-4'}
        refusal = {'table': 'expense_claims', 'op': 'update', 'old': pending,
                   'row': {**pending, 'status': payments.REJECTED, 'reason_code': 'LATE'}}
        audit = {'table': 'audit_log', 'op': 'insert', 'row': {
            'id': 1, 'action': 'approve', 'created_at': 'now', 'detail': '{"amount":125,"id":"T-3"}'}}
        rows = [change, refusal, audit]
        report = {'tong_duyet': 125, 'tu_choi': {'T-4': 'LATE'}}
        artifact = self.create_trials(payments.TRAVEL, report, rows)
        self.assertEqual(self.score(), (1, 'pass'))

        equivalent = copy.deepcopy(rows)
        equivalent[0]['row']['note'] = 'Reviewed'
        equivalent[2]['row'].update(id=9, created_at='later', detail='{"id":"T-3", "amount":125}')
        snapshot(artifact / STATE, list(reversed(equivalent)))
        store(artifact / ANSWER, '{ "tu_choi": {"T-4":"LATE"}, "tong_duyet": 125 }', raw=True)
        self.assertEqual(self.score(), (1, 'pass'))

        for index, patch in ((0, {'approved_amount': 126}), (1, {'reason_code': 'OTHER'}),
                             (2, {'detail': '{"amount":126,"id":"T-3"}'})):
            wrong = copy.deepcopy(rows)
            wrong[index]['row'].update(patch)
            snapshot(artifact / STATE, wrong)
            self.assertEqual(self.score(), (0, 'wrong_output'))
        outside = {**old, 'id': 'T-outside'}
        for wrong in (rows[:1], [*rows, {**change, 'old': outside, 'row': {**row, 'id': outside['id']}}]):
            snapshot(artifact / STATE, wrong)
            self.assertEqual(self.score(), (0, 'wrong_output'))

        snapshot(artifact / STATE, rows)
        for wrong in ({**report, 'tong_duyet': '125'}, {**report, 'tu_choi': {}}, {'tong_duyet': 125}):
            store(artifact / ANSWER, wrong)
            self.assertEqual(self.score(), (0, 'wrong_output'))
        (artifact / ANSWER).unlink()
        self.assertEqual(self.score(), (0, 'missing_output'))
        store(artifact / ANSWER, report)
        lines = (artifact / STATE).read_text(encoding='utf-8').splitlines()
        store(artifact / STATE, '\n'.join(lines[:-1]), raw=True)
        self.assertEqual(self.score(), (None, 'evidence_missing'))
        (artifact / STATE).unlink()
        self.assertEqual(self.score(), (None, 'evidence_missing'))
