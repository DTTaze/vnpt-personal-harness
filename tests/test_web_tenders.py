import hashlib
import json
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import Mock, patch

from personal_harness.web.transport.reader import WEB_READER_PROGRAM
from personal_harness.web.workflows.programs.tenders import TENDER_PROGRAM


class TenderTests(unittest.TestCase):
    def setUp(self):
        self.runtime = {'__name__': 'tender_fixture'}
        exec(WEB_READER_PROGRAM, self.runtime)
        exec(TENDER_PROGRAM, self.runtime)

    def tender_package(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        originals, package = root / 'originals', root / 'package'
        originals.mkdir()
        package.mkdir()
        (package / 'old.pdf').write_bytes(b'old package bytes')
        (originals / 'selected.pdf').write_bytes(b'approved package bytes')
        report, source = root / 'report.json', root / 'source.json'
        report.write_bytes(b'{"previous":true}\n')
        index = root / 'index.json'
        index.write_text(json.dumps({
            'directory': str(originals),
            'documents': {'selected.pdf': {'sha256': hashlib.sha256(b'approved package bytes').hexdigest()}},
            'duplicates': {},
        }), encoding='utf-8')
        data = {
            'scope': {'package': str(package), 'directory': str(originals), 'output': str(report)},
            'pdf_index': str(index),
        }
        source.write_text(json.dumps(data), encoding='utf-8')
        plan = {'Contract.pdf': 'selected.pdf'}, {'hop_le': ['CON']}, {'opening': '2028-03-01'}
        self.runtime.update(checked_tender_plan=Mock(return_value=plan))
        return source, package, report

    def test_apply_replaces_existing_deliverables_before_sending_a_reply(self):
        source, package, report = self.tender_package()
        reply = {'to': 'invite@example.com'}

        def check_before_reply(data, verified_report, cookie):
            self.assertEqual(list(package.iterdir()), [package / 'Contract.pdf'])
            self.assertEqual((package / 'Contract.pdf').read_bytes(), b'approved package bytes')
            self.assertEqual(json.loads(report.read_bytes()), verified_report)
            return reply

        send = Mock(side_effect=check_before_reply)
        self.runtime['tender_reply'] = send
        result = self.runtime['apply_tender'](source, {}, None)

        self.assertIs(result['ok'], True)
        self.assertEqual(result['verified'], {'package': {'Contract.pdf': 'selected.pdf'}, 'reply': reply})
        send.assert_called_once()

    def test_failed_package_readback_restores_previous_deliverables_before_reply(self):
        source, package, report = self.tender_package()
        digest = self.runtime['publication_file_digest']
        send = Mock()

        def mismatch_after_publication(path):
            return 'different bytes' if path.parent == package else digest(path)

        with patch.dict(self.runtime, publication_file_digest=mismatch_after_publication, tender_reply=send):
            result = self.runtime['apply_tender'](source, {}, None)

        self.assertIs(result['ok'], False)
        self.assertEqual(result['verified'], {})
        self.assertEqual((package / 'old.pdf').read_bytes(), b'old package bytes')
        self.assertEqual(report.read_bytes(), b'{"previous":true}\n')
        self.assertEqual(list(package.iterdir()), [package / 'old.pdf'])
        self.assertFalse(list(package.parent.glob('.harness-*')))
        send.assert_not_called()

    def test_changed_pdf_scope_keeps_existing_package_and_sends_no_reply(self):
        for changed in ('selected', 'duplicate', 'new', 'nohash'):
            with self.subTest(changed=changed):
                source, package, report = self.tender_package()
                data = json.loads(source.read_bytes())
                originals, index_path = Path(data['scope']['directory']), Path(data['pdf_index'])
                index = json.loads(index_path.read_bytes())
                if changed == 'selected':
                    (originals / 'selected.pdf').write_bytes(b'replacement')
                elif changed == 'duplicate':
                    index['duplicates'] = {'selected.pdf': ['copy.pdf']}
                    (originals / 'copy.pdf').write_bytes(b'different version')
                elif changed == 'new':
                    (originals / 'new.PDF').write_bytes(b'new attachment')
                else:
                    index['documents']['selected.pdf'] = {}
                index_path.write_text(json.dumps(index), encoding='utf-8')
                send = Mock()

                with patch.dict(self.runtime, tender_reply=send):
                    result = self.runtime['apply_tender'](source, {}, None)

                self.assertIs(result['ok'], False)
                self.assertIn('chỉ mục', result['message'].casefold())
                self.assertEqual((package / 'old.pdf').read_bytes(), b'old package bytes')
                self.assertEqual(report.read_bytes(), b'{"previous":true}\n')
                send.assert_not_called()

    def test_marked_row_overrides_other_expiry_row(self):
        expiry = self.runtime['tender_expiry']
        issue = {'text': 'Chứng chỉ kỹ thuật\nNgày cấp / lập: 20/02/2028'}
        selected = {'mark': 'selected', 'text': 'Thời hạn hiệu lực 10 ngày kể từ ngày cấp'}
        crossed = {'mark': 'crossed', 'text': 'Ngày hết hiệu lực 31/12/2030'}
        table = {'text': 'Chỉ áp dụng dòng có dấu tích.', 'marked_rows': [crossed, selected]}
        self.assertEqual(expiry([issue, table]), date(2028, 3, 1))
        with self.assertRaisesRegex(ValueError, 'dấu tích'):
            expiry([issue, {'text': 'Ngày hết hiệu lực 10/06/2028\nChỉ áp dụng dòng có dấu tích.'}])

    def test_technical_rejection_and_expiry_are_distinct(self):
        def document(text):
            return {'page_count': 1, 'pages': [{'source': 'text', 'text': text}]}

        documents = {
            'signed.pdf': document('Báo cáo tài chính\nTình trạng: Đã kiểm toán độc lập\nNgày hết hiệu lực: 10/06/2028'),
            'draft.pdf': document('Báo cáo tài chính bản nháp\nTình trạng: Chưa kiểm toán\nNgày hết hiệu lực: 01/01/2028'),
            'contract.pdf': document('Hợp đồng tương tự\nTrạng thái: Đã nghiệm thu ngày 28/02/2028. '
                                     'Giá trị hợp đồng: 300 triệu đồng.\nNgày hết hiệu lực: 01/03/2028'),
            'internal.pdf': document('Biên bản nội bộ\nNgày hết hiệu lực: 07/03/2028'),
        }
        index = {'documents': documents, 'duplicates': {'signed.pdf': ['signed-copy.pdf']}}
        policy = {'catalog': [
            {'code': 'FIN', 'title': 'Báo cáo tài chính', 'name': 'Financial.pdf'},
            {'code': 'CON', 'title': 'Hợp đồng tương tự', 'name': 'Contract.pdf'},
        ], 'audit_code': 'FIN', 'contract': {'code': 'CON', 'months': 12, 'minimum': 200_000_000},
            'opening': '2028-03-01', 'validity_days': 1}
        checked_plan = self.runtime['checked_tender_plan']
        package, report, basis = checked_plan({}, policy, index)
        self.assertEqual(package, {'Financial.pdf': 'signed.pdf'})
        self.assertEqual(report, {'hop_le': ['FIN'], 'het_han': ['CON'],
                                  'trung_lap': [['signed-copy.pdf', 'signed.pdf']]})
        self.assertEqual(basis['documents']['draft.pdf'], 'technical_rejection')
        self.assertEqual(basis['documents']['internal.pdf'], 'out_of_catalogue')
        with self.assertRaisesRegex(ValueError, 'công văn làm rõ'):
            checked_plan({'policies': {'p.pdf': 'Ngày mở thầu chính thức: 03/03/2028'}}, policy, index)

    def test_reply_checks_confirmation_and_reads_one_new_mail(self):
        routes = {'kind': 'html', 'inbox': 'http://mail.local/inbox', 'outbox': 'http://mail.local/send',
                  'fields': ['nguoi_nhan', 'tieu_de', 'tra_loi', 'noi_dung']}
        data = {'scope': {'labels': ['Hợp lệ', 'Hết hạn']}, 'routes': routes,
                'recipient': 'invite@example.com', 'subject': 'Re: Invitation', 'original': 'ABC'}
        sent = {1: ('invite@example.com', 'Re: Invitation', 'ABC')}
        submit = Mock()
        self.runtime.update(tender_sent=Mock(side_effect=[{}, sent]), submit_checked_form=submit)
        report = {'hop_le': ['FIN'], 'het_han': []}
        verified = self.runtime['tender_reply'](data, report, '/app/.session')
        self.assertEqual(verified['body'], 'Hợp lệ: 1\nHết hạn: Không')
        self.assertEqual(submit.call_args.kwargs['expected_preview']['Trả lời thư số'], 'ABC')
        self.runtime['tender_sent'] = Mock(return_value=sent)
        with self.assertRaisesRegex(ValueError, 'Đã có phản hồi'):
            self.runtime['tender_reply'](data, report, '/app/.session')
        submit.assert_called_once()

    def test_html_mail_routes_allow_scripts_without_dialog_actions(self):
        address = 'http://mail.local/inbox'
        fields = ('to', 'subject', 'in_reply_to', 'body')
        view = {'url': address, 'links': [],
                'forms': [{'url': address, 'method': 'POST',
                           'fields': [{'name': name, 'type': 'input'} for name in fields]}]}
        self.runtime.update(fetch_page=Mock(return_value=view),
                            mail_rows=Mock(return_value=[{'id': 'INV', 'url': address + '/INV'}]))
        entry = {**view, 'script_files': [{'routes': [{'route': '/inbox'}]}]}
        routes = self.runtime['tender_routes']([entry], '/app/.session')
        self.assertEqual(routes, {'kind': 'html', 'inbox': address, 'outbox': address, 'fields': fields})
