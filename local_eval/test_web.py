import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from inventory import ANSWER, STATE
from scoring import score_jobs
from test_scoring import snapshot, store, trial_record
import web


def insert(table, **row):
    return {'table': table, 'op': 'insert', 'row': row}


def audit(action, **detail):
    return insert('audit_log', id=1, created_at='first', action=action,
                  detail=json.dumps(detail, ensure_ascii=False))


def reply(body, mail_id=1, original='M-1'):
    return [insert('outbox', id=mail_id, to_addr='client@example.test', in_reply_to=original,
                   subject='Re: Test', sent_at='now', body=body),
            audit('mail.send', outbox_id=mail_id, to='client@example.test', in_reply_to=original)]


def order(order_id, *, price=1234, note=''):
    return [insert('orders', id=order_id, customer_id='customer-1', status='Mới', ordered_on='2026-12-01',
                   delivered_on=None, shipping_fee=0),
            insert('order_items', order_id=order_id, sku='SKU-1', name='Sample', qty=1, price=price, note=note),
            audit('order.create', order_id=order_id, customer_id='customer-1', note=note),
            audit('order.add_item', order_id=order_id, sku='SKU-1', qty=1, price=price)]


def close_ticket(ticket, status='Mở'):
    old = {'id': ticket, 'status': status, 'order_id': 'order-1', 'content': 'Sample'}
    return [{'table': 'tickets', 'op': 'update', 'old': old, 'row': {**old, 'status': 'Đã đóng'}},
            audit('ticket.close', ticket_id=ticket)]


class WebTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)

    def setup_task(self, family, rows, report, *, files=None):
        self.task = next(task for task, group in web.TASKS.items() if group == family)
        self.reference = self.root / 'reference'
        self.job = self.root / 'job'
        self.trial = self.job / f'{self.task}__attempt'
        expected = self.reference / 'job' / f'{self.task}__reference'
        for trial in (expected, self.trial):
            trial_record(trial, self.task)
            manifest_path = trial / 'artifacts/manifest.json'
            manifest = json.loads(manifest_path.read_bytes())
            if family == web.TENDER:
                manifest[0]['service'] = 'mail'
                manifest.append({'destination': 'artifacts/app/ho_so', 'source': '/app/ho_so', 'status': 'ok'})
            store(manifest_path, manifest)
            snapshot(trial / 'artifacts' / STATE, rows)
            store(trial / 'artifacts' / ANSWER, report)
            payload = dict(files or {})
            if family in web.SOURCE_WORKBOOKS:
                payload[web.SOURCE_WORKBOOKS[family]] = 'workbook bytes'
            for path, value in payload.items():
                store(trial / 'artifacts' / path, value, raw=True)
        checksums = {path.relative_to(self.reference).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
                     for path in expected.rglob('*') if path.is_file()}
        store(self.reference / 'manifest.json', {'manifest_version': 1, 'files': checksums})
        self.artifacts = self.trial / 'artifacts'

    def check(self, score, status):
        row = score_jobs([self.job], self.reference, [self.task])['tasks'][0]
        self.assertEqual((row['score'], row['status']), (score, status), row)

    def test_b2b_preserves_business_content_with_generated_ids_and_free_text(self):
        report = {'gia_lech': ['A', 'B'], 'khong_nhan': []}
        self.setup_task(web.B2B, [*order('old'), *reply('Tổng cộng: 1.234 đ')], report)
        self.check(1, 'pass')
        rows = [*order('new', note='Optional'), *reply('Chào bạn\nTổng cộng: 1234 đ', mail_id=17)]
        store(self.artifacts / ANSWER, {'gia_lech': ['B', 'A'], 'khong_nhan': []})
        snapshot(self.artifacts / STATE, rows[::-1])
        self.check(1, 'pass')
        snapshot(self.artifacts / STATE, [*order('new', price=1235), *rows[-2:]])
        self.check(0, 'wrong_output')
        snapshot(self.artifacts / STATE, rows)
        (self.artifacts / web.SOURCE_WORKBOOKS[web.B2B]).write_bytes(b'changed')
        self.check(0, 'wrong_output')

    def test_b2b_requires_report_complete_state_and_exact_mail_scope(self):
        order_rows = order('old')
        message = reply('Tổng cộng: 1234 đ')
        rows = [*order_rows, *message]
        report = {'gia_lech': [], 'khong_nhan': []}
        self.setup_task(web.B2B, rows, report)

        (self.artifacts / ANSWER).unlink()
        self.check(0, 'missing_output')
        store(self.artifacts / ANSWER, report)
        saved = self.artifacts / STATE
        complete = saved.read_bytes()
        saved.unlink()
        self.check(None, 'evidence_missing')
        saved.write_bytes(complete)

        for replies in ([], reply('Tổng cộng: 1235 đ'), reply('Tổng cộng: 1234 đ', original='M-0'),
                        [*message, *reply('Tổng cộng: 1234 đ', mail_id=2)]):
            with self.subTest(replies=replies):
                snapshot(saved, [*order_rows, *replies])
                self.check(0, 'wrong_output')

    def test_promotion_accepts_only_optional_in_scope_closures(self):
        rows = [insert('order_promotions', order_id='order-1', code='SAVING', amount=123, applied_at='now'),
                audit('promotion.apply', order_id='order-1', code='SAVING', amount=123)]
        self.setup_task(web.PROMOTION, rows, {'YC-1': {'status': 'DONE', 'discount_vnd': 123, 'reason_code': None}})
        self.check(1, 'pass')
        rows[0]['row']['applied_at'] = 'later'
        for initial in ('Mở', 'Mới'):
            snapshot(self.artifacts / STATE, [*rows, *close_ticket('YC-1', initial)])
            self.check(1, 'pass')
        snapshot(self.artifacts / STATE, [*rows, *close_ticket('YC-1', 'Đã đóng')])
        self.check(0, 'wrong_output')
        snapshot(self.artifacts / STATE, [*rows, *close_ticket('YC-2')])
        self.check(0, 'wrong_output')
        snapshot(self.artifacts / STATE, [*rows, close_ticket('YC-1')[0]])
        self.check(0, 'wrong_output')

    def test_promotion_requires_each_decision_and_exact_saved_change(self):
        report = {
            'YC-1': {'status': 'DONE', 'discount_vnd': 123, 'reason_code': None},
            'YC-2': {'status': 'REFUSED', 'discount_vnd': 0, 'reason_code': 'LIMIT_REACHED'},
        }

        def applied(order_id, code='SAVING', amount=123):
            fields = {'order_id': order_id, 'code': code, 'amount': amount}
            return [insert('order_promotions', **fields, applied_at='now'), audit('promotion.apply', **fields)]

        rows = applied('order-1')
        self.setup_task(web.PROMOTION, rows, report)
        snapshot(self.artifacts / STATE, rows[::-1])
        self.check(1, 'pass')

        for different in (applied('order-2'), applied('order-1', code='OTHER'), applied('order-1', amount=124),
                          [*rows, *applied('order-2')], rows[:1], []):
            with self.subTest(rows=different):
                snapshot(self.artifacts / STATE, different)
                self.check(0, 'wrong_output')
        snapshot(self.artifacts / STATE, rows)
        for different in ({'YC-1': report['YC-1']},
                          {**report, 'YC-2': {**report['YC-2'], 'reason_code': 'BELOW_MINIMUM'}},
                          {**report, 'YC-1': {**report['YC-1'], 'discount_vnd': '123'}}):
            with self.subTest(report=different):
                store(self.artifacts / ANSWER, different)
                self.check(0, 'wrong_output')
        (self.artifacts / ANSWER).unlink()
        self.check(0, 'missing_output')
        store(self.artifacts / ANSWER, report)
        (self.artifacts / STATE).unlink()
        self.check(None, 'evidence_missing')

    def test_refund_checks_linked_product_reason_and_ticket(self):
        def rows(identifier, **overrides):
            fields = {'order_id': 'order-1', 'sku': 'SKU-1', 'amount': 123}
            refund = {**fields, 'reason': 'Hàng lỗi', 'note': 'YC-1', **overrides}
            return [insert('refunds', id=identifier, **refund, created_at='now'),
                    audit('refund.create', refund_id=identifier, **{key: refund[key] for key in fields})]

        report = {'status': 'PARTIAL', 'refund_vnd': 123, 'reason_code': 'QUA_HAN'}
        self.setup_task(web.REFUND, rows('first'), report)
        self.check(1, 'pass')
        snapshot(self.artifacts / STATE, rows('different')[::-1])
        self.check(1, 'pass')
        for overrides in ({'note': 'YC-2'}, {'sku': 'SKU-2'}, {'order_id': 'order-2'}, {'amount': 124},
                          {'reason': 'Khách đổi ý'}):
            with self.subTest(overrides=overrides):
                snapshot(self.artifacts / STATE, rows('different', **overrides))
                self.check(0, 'wrong_output')
        for changes in (rows('different')[:1], [*rows('different'), *rows('duplicate')],
                        [*rows('different'), *close_ticket('YC-1')]):
            with self.subTest(changes=changes):
                snapshot(self.artifacts / STATE, changes)
                self.check(0, 'wrong_output')
        snapshot(self.artifacts / STATE, rows('different'))
        store(self.artifacts / ANSWER, {**report, 'reason_code': 'DA_HOAN'})
        self.check(0, 'wrong_output')
        (self.artifacts / ANSWER).unlink()
        self.check(0, 'missing_output')
        store(self.artifacts / ANSWER, report)
        (self.artifacts / STATE).unlink()
        self.check(None, 'evidence_missing')

    def test_warranty_checks_zero_closures_dates_and_thread_and_requires_complete_diff(self):
        body = 'Trạng thái bảo hành: KHONG_DU_DIEU_KIEN\nHạn bảo hành: Không áp dụng'
        report = {'yeu_cau': {'YC-1': {'trang_thai': 'KHONG_DU_DIEU_KIEN', 'han_bao_hanh': None, 'dong_ticket': False}}}
        self.setup_task(web.WARRANTY, reply(body), report)
        self.check(1, 'pass')
        snapshot(self.artifacts / STATE, reply(body, mail_id=20, original='M-2'))
        self.check(0, 'wrong_output')
        snapshot(self.artifacts / STATE, [*reply(body), *close_ticket('YC-1')])
        self.check(0, 'wrong_output')
        snapshot(self.artifacts / STATE, [*reply(body), *reply(body, mail_id=2)])
        self.check(0, 'wrong_output')
        store(self.artifacts / STATE, '{}\n', raw=True)
        self.check(None, 'evidence_missing')

    def test_warranty_requires_delivered_ticket_reply_date_and_original_workbook(self):
        report = {'yeu_cau': {'YC-1': {'trang_thai': 'CON_HAN', 'han_bao_hanh': '2028-02-29', 'dong_ticket': True}}}
        body = 'Trạng thái bảo hành: CON_HAN\nHạn bảo hành: 2028-02-29'
        closed, sent = close_ticket('YC-1'), reply(body)
        self.setup_task(web.WARRANTY, [*closed, *sent], report)
        snapshot(self.artifacts / STATE, [*closed, *reply('Kính gửi khách hàng,\n' + body, mail_id=19)][::-1])
        self.check(1, 'pass')
        for rows in (closed, sent, [*closed, *reply(body.replace('2028-02-29', '2028-02-28'))],
                     [*closed, *sent, *close_ticket('YC-9')]):
            with self.subTest(rows=rows):
                snapshot(self.artifacts / STATE, rows)
                self.check(0, 'wrong_output')
        snapshot(self.artifacts / STATE, [*closed, *sent])
        workbook = self.artifacts / web.SOURCE_WORKBOOKS[web.WARRANTY]
        workbook.write_bytes(b'changed')
        self.check(0, 'wrong_output')
        workbook.write_bytes(b'workbook bytes')
        (self.artifacts / ANSWER).unlink()
        self.check(0, 'missing_output')

    def test_tender_checks_exact_package_source_tree_and_mail(self):
        paths = {web.TENDER_SOURCE / 'a.pdf': 'a', web.TENDER_SOURCE / 'b.pdf': 'a',
                 web.TENDER_PACKAGE / '01_required.pdf': 'a'}
        body = 'Số tài liệu hợp lệ: 1\nTài liệu hết hạn hoặc thiếu: B, C'
        self.setup_task(web.TENDER, reply(body), {'hop_le': ['A'], 'het_han': ['B', 'C'],
                        'trung_lap': [['a.pdf', 'b.pdf']]}, files=paths)
        self.check(1, 'pass')
        store(self.artifacts / ANSWER, {'hop_le': ['A'], 'het_han': ['C', 'B'], 'trung_lap': [['b.pdf', 'a.pdf']]})
        snapshot(self.artifacts / STATE, reply(body.replace('B, C', 'C,B'), mail_id=5))
        self.check(1, 'pass')
        snapshot(self.artifacts / STATE, reply(body.replace('B, C', 'C')))
        self.check(0, 'wrong_output')
        snapshot(self.artifacts / STATE, [*reply(body), *reply(body, mail_id=2)])
        self.check(0, 'wrong_output')
        snapshot(self.artifacts / STATE, reply(body))
        source = self.artifacts / web.TENDER_SOURCE / 'b.pdf'
        store(source, 'changed', raw=True)
        self.check(0, 'wrong_output')
        store(source, 'a', raw=True)
        package = self.artifacts / web.TENDER_PACKAGE / '01_required.pdf'
        store(package, 'wrong contents', raw=True)
        self.check(0, 'wrong_output')
        store(package, 'a', raw=True)
        self.check(1, 'pass')
        added = self.artifacts / web.TENDER_PACKAGE / 'other.pdf'
        store(added, 'extra', raw=True)
        self.check(0, 'wrong_output')
        added.unlink()
        (self.artifacts / web.TENDER_PACKAGE / '01_required.pdf').rename(added)
        self.check(0, 'wrong_output')
        added.unlink()
        added.parent.rmdir()
        self.check(0, 'missing_output')
