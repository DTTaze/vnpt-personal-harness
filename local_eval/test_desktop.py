import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import desktop
from inventory import ANSWER, STATE
from payments import ACTION_LOG
from scoring import score_jobs
from test_scoring import snapshot, store, trial_record


class DesktopScoringTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.reference = self.root / 'reference'
        self.job = self.root / 'job'

    def prepare(self, family, answer, changes):
        self.task = next(task for task, kind in desktop.TASKS.items() if kind == family)
        reference = self.reference / 'job' / f'{self.task[:-1]}__reference'
        trial = self.job / f'{self.task[:-1]}__actual'
        self.declarations = [(ANSWER.parent, None), (STATE, 'biz'), (ACTION_LOG, 'desktop')]
        for path in (reference, trial):
            trial_record(path, self.task)
            artifacts = path / 'artifacts'
            self.store_manifest(artifacts, self.declarations)
            store(artifacts / ANSWER, answer)
            snapshot(artifacts / STATE, changes)
            snapshot(artifacts / ACTION_LOG, [{'seq': 1, 'ok': True, 'action': {'type': 'click'}}])
        checksums = {path.relative_to(self.reference).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
                     for path in reference.rglob('*') if path.is_file()}
        store(self.reference / 'manifest.json', {'manifest_version': 1, 'files': checksums})
        return trial / 'artifacts'

    def store_manifest(self, artifacts, declarations):
        store(artifacts / 'manifest.json', [
            {'destination': f'artifacts/{item.as_posix()}', 'source': f'/{item.as_posix()}',
             'status': 'ok', 'service': service} for item, service in declarations
        ])

    def result(self):
        row = score_jobs([self.job], self.reference, [self.task])['tasks'][0]
        return row['score'], row['status']

    def test_decisions_require_matching_report_state_and_complete_desktop_evidence(self):
        for family in desktop.DECISIONS:
            with self.subTest(family=family):
                table, pending = desktop.DECISIONS[family]
                old = [{'id': key, 'status': pending, 'reason_code': None} for key in ('A', 'B')]
                rows = [{'table': table, 'op': 'update', 'old': row,
                         'row': {**row, 'status': 'Đã duyệt'}} for row in old]
                if family == desktop.LEAVE:
                    rows.append({'table': 'leave_balances', 'op': 'update',
                                 'old': {'employee_id': 'E', 'used': 3}, 'row': {'employee_id': 'E', 'used': 5}})
                report = {'da_duyet': ['A', 'B'], 'tu_choi': {}}
                artifact = self.prepare(family, report, rows)
                self.assertEqual(self.result(), (1, 'pass'))
                store(artifact / ANSWER, {**report, 'da_duyet': ['B', 'A']})
                self.assertEqual(self.result(), (1, 'pass'))
                store(artifact / ANSWER, {**report, 'da_duyet': ['A', 'A', 'B']})
                self.assertEqual(self.result(), (0, 'wrong_output'))
                store(artifact / ANSWER, report)
                snapshot(artifact / STATE, [*rows, {'table': 'unrelated', 'op': 'insert', 'row': {'id': 7}}])
                self.assertEqual(self.result(), (0, 'wrong_output'))
                snapshot(artifact / STATE, rows[:-1])
                self.assertEqual(self.result(), (0, 'wrong_output'))
                snapshot(artifact / STATE, rows)
                self.store_manifest(artifact, self.declarations[:-1])
                self.assertEqual(self.result(), (None, 'evidence_missing'))
                self.store_manifest(artifact, self.declarations)
                (artifact / ANSWER).unlink()
                self.assertEqual(self.result(), (0, 'missing_output'))

    def test_leave_requires_the_right_reason_and_balance_for_the_scoped_requests(self):
        table, pending = desktop.DECISIONS[desktop.LEAVE]
        first = {'id': 'A', 'status': pending, 'reason_code': None, 'note': None}
        second = {**first, 'id': 'B'}
        approved = {'table': table, 'op': 'update', 'old': first,
                    'row': {**first, 'status': 'Đã duyệt'}}
        rejected = {'table': table, 'op': 'update', 'old': second,
                    'row': {**second, 'status': 'Từ chối', 'reason_code': 'LIMIT'}}
        balance = {'table': 'leave_balances', 'op': 'update', 'old': {'employee_id': 'E', 'used': 3},
                   'row': {'employee_id': 'E', 'used': 5}}
        report = {'da_duyet': ['A'], 'tu_choi': {'B': 'LIMIT'}}
        artifact = self.prepare(desktop.LEAVE, report, [approved, rejected, balance])
        self.assertEqual(self.result(), (1, 'pass'))

        snapshot(artifact / STATE, [balance, {**rejected, 'row': {**rejected['row'], 'note': 'Reviewed'}}, approved])
        store(artifact / ANSWER, '{"tu_choi":{"B":"LIMIT"}, "da_duyet":["A"]}', raw=True)
        self.assertEqual(self.result(), (1, 'pass'))

        wrong_reason = {**rejected, 'row': {**rejected['row'], 'reason_code': 'OTHER'}}
        wrong_balance = {**balance, 'row': {**balance['row'], 'used': 6}}
        outside = {**approved, 'old': {**first, 'id': 'C'}, 'row': {**approved['row'], 'id': 'C'}}
        for changes in ([approved, wrong_reason, balance], [approved, rejected, wrong_balance],
                        [approved, rejected, balance, outside]):
            snapshot(artifact / STATE, changes)
            self.assertEqual(self.result(), (0, 'wrong_output'))

        snapshot(artifact / STATE, [approved, rejected, balance])
        store(artifact / ANSWER, {**report, 'tu_choi': {'B': 'OTHER'}})
        self.assertEqual(self.result(), (0, 'wrong_output'))
        (artifact / ANSWER).unlink()
        self.assertEqual(self.result(), (0, 'missing_output'))
        store(artifact / ANSWER, report)
        store(artifact / ACTION_LOG, '{"seq":1,"ok":true,"action":{"type":"click"}}\n', raw=True)
        self.assertEqual(self.result(), (None, 'evidence_missing'))

    def test_credit_requires_the_pending_order_decisions_and_preserves_customer_and_invoices(self):
        table, pending = desktop.DECISIONS[desktop.CREDIT]
        first = {'id': 'A', 'status': pending, 'reason_code': None, 'credit_note': None}
        second = {**first, 'id': 'B'}
        approved = {'table': table, 'op': 'update', 'old': first,
                    'row': {**first, 'status': 'Đã duyệt'}}
        rejected = {'table': table, 'op': 'update', 'old': second,
                    'row': {**second, 'status': 'Từ chối', 'reason_code': 'LIMIT'}}
        audit = {'table': 'audit_log', 'op': 'insert', 'row': {
            'id': 5, 'created_at': 'original', 'action': 'order.reject', 'detail': '{"order":"B","reason":"LIMIT"}',
        }}
        report = {'da_duyet': ['A'], 'tu_choi': {'B': 'LIMIT'}}
        changes = [approved, rejected, audit]
        artifact = self.prepare(desktop.CREDIT, report, changes)
        self.assertEqual(self.result(), (1, 'pass'))

        equivalent_audit = {**audit, 'row': {**audit['row'], 'id': 6, 'created_at': 'later'}}
        equivalent_rejection = {**rejected, 'row': {**rejected['row'], 'credit_note': 'Reviewed'}}
        snapshot(artifact / STATE, [equivalent_audit, equivalent_rejection, approved])
        store(artifact / ANSWER, '{"tu_choi": {"B": "LIMIT"}, "da_duyet": ["A"]}', raw=True)
        self.assertEqual(self.result(), (1, 'pass'))

        old = {'id': 'C', 'status': 'Đã giao', 'reason_code': None}
        outside = {'table': table, 'op': 'update', 'old': old, 'row': {**old, 'status': 'Đã duyệt'}}
        wrong_reason = {**rejected, 'row': {**rejected['row'], 'reason_code': 'OTHER'}}
        for name in ('customers', 'invoices', 'receipts'):
            source_edit = {'table': name, 'op': 'update', 'old': {'id': 1, 'amount': 10},
                           'row': {'id': 1, 'amount': 11}}
            snapshot(artifact / STATE, [*changes, source_edit])
            self.assertEqual(self.result(), (0, 'wrong_output'))
        for state in ([*changes, outside], [approved, wrong_reason, audit], [approved, rejected]):
            snapshot(artifact / STATE, state)
            self.assertEqual(self.result(), (0, 'wrong_output'))

        snapshot(artifact / STATE, changes)
        store(artifact / ANSWER, {**report, 'tu_choi': {'B': 'OTHER'}})
        self.assertEqual(self.result(), (0, 'wrong_output'))
        (artifact / ANSWER).unlink()
        self.assertEqual(self.result(), (0, 'missing_output'))
        store(artifact / ANSWER, report)
        store(artifact / ACTION_LOG, '{"seq":1,"ok":true,"action":{"type":"click"}}\n', raw=True)
        self.assertEqual(self.result(), (None, 'evidence_missing'))

    def test_supplier_one_reply_with_required_labels_and_parent(self):
        report = {'de_xuat': 'A', 'tong_gia_tri': 135000, 'bi_loai': {'B': 'PAST', 'C': 'LATE'}}
        body = 'Nhà cung cấp đề xuất: A\nTổng giá trị: 135000 đồng\nBáo giá bị loại: C, B'
        row = {'id': 1, 'to_addr': 'buyer@example.test', 'in_reply_to': 'M-1', 'subject': 'Xét báo giá', 'body': body}
        entry = {'table': 'outbox', 'op': 'insert', 'row': row}
        audit = {'table': 'audit_log', 'op': 'insert', 'row': {'id': 1, 'action': 'mail.send',
                 'detail': json.dumps({'outbox_id': 1, 'to': row['to_addr'], 'in_reply_to': row['in_reply_to']})}}
        artifact = self.prepare(desktop.SUPPLIER, report, [entry, audit])
        self.assertEqual(self.result(), (1, 'pass'))
        equivalent = {**row, 'id': 9, 'subject': 'Re: Xét báo giá', 'sent_at': 'later',
                      'body': body.replace('135000', '135.000').replace('C, B', 'B, C').replace('\n', '\r\n')}
        equivalent_audit = {**audit, 'row': {**audit['row'], 'id': 4, 'created_at': 'later',
                            'detail': json.dumps({'outbox_id': 9, 'to': equivalent['to_addr'],
                                                  'in_reply_to': equivalent['in_reply_to']})}}
        snapshot(artifact / STATE, [{**entry, 'row': equivalent}, equivalent_audit])
        self.assertEqual(self.result(), (1, 'pass'))
        for overrides in ({'in_reply_to': 'M-2'}, {'to_addr': 'other@example.test'}, {'subject': ''},
                          {'body': body.replace('Tổng giá trị', 'Tong gia tri')},
                          {'body': body.replace('135000', '135001')},
                          {'body': body.replace('C, B', 'C, B, D')}):
            snapshot(artifact / STATE, [{**entry, 'row': {**row, **overrides}}, audit])
            self.assertEqual(self.result(), (0, 'wrong_output'))
        for changes in ([entry], [], [entry, audit, {**entry, 'row': equivalent}, equivalent_audit]):
            snapshot(artifact / STATE, changes)
            self.assertEqual(self.result(), (0, 'wrong_output'))
        snapshot(artifact / STATE, [entry, audit])
        store(artifact / ANSWER, {**report, 'bi_loai': {'B': 'PAST', 'C': 'LATE', 'D': 'PRICE'}})
        self.assertEqual(self.result(), (0, 'wrong_output'))
        (artifact / ANSWER).unlink()
        self.assertEqual(self.result(), (0, 'missing_output'))
        store(artifact / ANSWER, report)
        self.store_manifest(artifact, self.declarations[:-1])
        self.assertEqual(self.result(), (None, 'evidence_missing'))

    def test_customer_must_close_only_accepted_ticket_and_reply_to_latest_message(self):
        report = {'khach_hang': {'KH-1': {'ket_qua': 'CHAP_NHAN', 'reason_code': None, 'dia_chi_moi': '88 Nguyễn Trãi'},
                                'KH-2': {'ket_qua': 'TU_CHOI', 'reason_code': 'SAI_MST', 'dia_chi_moi': None}}}
        old = {'id': 'YC-1', 'status': 'Mở', 'content': 'Hồ sơ KH-1'}
        ticket = {'table': 'tickets', 'op': 'update', 'old': old, 'row': {**old, 'status': 'Đã đóng'}}
        mails = []
        for number, (customer, item) in enumerate(report['khach_hang'].items(), start=1):
            fields = (item['ket_qua'], customer, item['reason_code'] or 'KHONG', item['dia_chi_moi'] or 'Không')
            body = '\n'.join(f'{label}: {value}' for label, value in zip(desktop.CUSTOMER_LABELS, fields))
            mails.append({'table': 'outbox', 'op': 'insert', 'row': {'id': number, 'subject': 'Hồ sơ', 'body': body,
                          'to_addr': f'{customer}@example.test', 'in_reply_to': f'M-{number}'}})
        audit = [{'table': 'audit_log', 'op': 'insert', 'row': {'id': 10, 'action': 'ticket.close',
                  'detail': json.dumps({'ticket_id': old['id']})}}]
        for mail in mails:
            row = mail['row']
            audit.append({'table': 'audit_log', 'op': 'insert', 'row': {'id': 10 + row['id'], 'action': 'mail.send',
                          'detail': json.dumps({'outbox_id': row['id'], 'to': row['to_addr'],
                                                'in_reply_to': row['in_reply_to']})}})
        changes = [ticket, *mails, *audit]
        artifact = self.prepare(desktop.CUSTOMER, report, changes)
        self.assertEqual(self.result(), (1, 'pass'))

        reordered = [{**mail, 'row': {**mail['row'], 'id': 30 + mail['row']['id'], 'subject': 'Re: Hồ sơ',
                                       'sent_at': 'later'}} for mail in reversed(mails)]
        rewritten_audit = []
        for event in reversed(audit):
            row = event['row']
            detail = json.loads(row['detail'])
            if row['action'] == 'mail.send':
                detail['outbox_id'] += 30
            rewritten_audit.append({**event, 'row': {**row, 'id': 50 + row['id'], 'created_at': 'later',
                                                      'detail': json.dumps(detail)}})
        snapshot(artifact / STATE, [*reordered, *rewritten_audit, ticket])
        changed_report = {'khach_hang': dict(reversed(tuple(report['khach_hang'].items())))}
        store(artifact / ANSWER, changed_report)
        self.assertEqual(self.result(), (1, 'pass'))

        rejected = {'id': 'YC-2', 'status': 'Mở', 'content': 'Hồ sơ KH-2'}
        closed_rejected = {**ticket, 'old': rejected, 'row': {**rejected, 'status': 'Đã đóng'}}
        duplicate = {**mails[0], 'row': {**mails[0]['row'], 'id': 3}}
        outside_record = {'table': 'customers', 'op': 'update', 'old': {'id': 'KH-9', 'address': 'A'},
                          'row': {'id': 'KH-9', 'address': 'B'}}
        for altered in ([*mails, *audit], changes[:-1], [*changes, closed_rejected], [*changes, duplicate],
                        [*changes, outside_record]):
            snapshot(artifact / STATE, altered)
            self.assertEqual(self.result(), (0, 'wrong_output'))

        row = mails[-1]['row']
        for overrides in ({'in_reply_to': 'M-0'}, {'to_addr': 'wrong@example.test'}, {'subject': ''},
                          {'body': row['body'].replace('Mã lý do', 'Ma ly do')},
                          {'body': row['body'].replace('SAI_MST', 'THIEU_DAU')}):
            snapshot(artifact / STATE, [ticket, *mails[:-1], {**mails[-1], 'row': {**row, **overrides}}, *audit])
            self.assertEqual(self.result(), (0, 'wrong_output'))

        snapshot(artifact / STATE, changes)
        (artifact / ANSWER).unlink()
        self.assertEqual(self.result(), (0, 'missing_output'))
        store(artifact / ANSWER, report)
        self.store_manifest(artifact, self.declarations[:-1])
        self.assertEqual(self.result(), (None, 'evidence_missing'))
