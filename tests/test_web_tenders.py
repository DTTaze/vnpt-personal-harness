import json
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

from personal_harness.web_reader import WEB_READER_PROGRAM
from personal_harness.web_tenders import TENDER_PROGRAM, prepare_tender


class TenderPreparationTests(unittest.IsolatedAsyncioTestCase):
    async def test_preparation_uses_a_recovered_complete_index_before_collecting_mail(self):
        args = {'path': '/app/documents/', 'max_pages': 6, 'row_layout': True, 'visual_check': True}
        partial = {'ok': True, 'index_path': '/tmp/partial.json', 'ocr_error': 'Failed to locate OCR',
                   'documents': [{'file': 'card.pdf', 'unread': [1, 2]}]}
        clean = {'ok': True, 'index_path': '/tmp/complete.json', 'documents': [{'file': 'card.pdf', 'unread': []}]}
        prepared = [
            {'tool': 'read_web', 'result': {'pages': [{'url': 'http://mail.local/inbox'}]}},
            {'tool': 'index_pdfs', 'arguments': args, 'result': partial},
        ]
        trace = Mock()
        collect = AsyncMock(return_value={'ok': True, 'images': []})
        retry = AsyncMock(side_effect=[(args, partial), (args, clean)])
        with patch('personal_harness.web_tenders.run_tool', retry), patch(
            'personal_harness.web_tenders.run_tenders', collect,
        ):
            scope = {'directory': args['path']}
            batch, _ = await prepare_tender(None, '/tmp/web', scope, prepared, '/app/.session', trace)
            self.assertIsNone(batch)
            collect.assert_not_awaited()
            batch, _ = await prepare_tender(None, '/tmp/web', scope, prepared, '/app/.session', trace)
        self.assertTrue(batch['ok'])
        self.assertEqual(json.loads(retry.await_args.args[1].arguments), {**args, 'ocr': True})
        self.assertEqual(collect.await_args.kwargs['pdf_index'], clean['index_path'])
        self.assertEqual(prepared[1]['result'], clean)


class TenderTests(unittest.TestCase):
    def setUp(self):
        self.runtime = {'__name__': 'tender_fixture'}
        exec(WEB_READER_PROGRAM, self.runtime)
        exec(TENDER_PROGRAM, self.runtime)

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
        with tempfile.TemporaryDirectory() as root:
            index = Path(root) / 'index.json'
            index.write_text(json.dumps({'documents': documents, 'duplicates': {'signed.pdf': ['signed-copy.pdf']}}))
            policy = {'catalog': [
                {'code': 'FIN', 'title': 'Báo cáo tài chính', 'name': 'Financial.pdf'},
                {'code': 'CON', 'title': 'Hợp đồng tương tự', 'name': 'Contract.pdf'},
            ], 'audit_code': 'FIN', 'contract': {'code': 'CON', 'months': 12, 'minimum': 200_000_000},
                'opening': '2028-03-01', 'validity_days': 1}
            checked_plan = self.runtime['checked_tender_plan']
            package, report, basis = checked_plan({'pdf_index': str(index)}, policy)
            self.assertEqual(package, {'Financial.pdf': 'signed.pdf'})
            self.assertEqual(report, {'hop_le': ['FIN'], 'het_han': ['CON'],
                                      'trung_lap': [['signed-copy.pdf', 'signed.pdf']]})
            self.assertEqual(basis['documents']['draft.pdf'], 'technical_rejection')
            self.assertEqual(basis['documents']['internal.pdf'], 'out_of_catalogue')
            with self.assertRaisesRegex(ValueError, 'công văn làm rõ'):
                checked_plan({'pdf_index': str(index), 'policies': {'p.pdf': 'Ngày mở thầu chính thức: 03/03/2028'}},
                             policy)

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
