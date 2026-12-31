import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from personal_harness.web.transport.reader import WEB_READER_PROGRAM
from personal_harness.web.workflows.programs.warranties import WARRANTY_PROGRAM
from personal_harness.web.workflows.warranties import warranty_scope

URL = 'http://shop.test/admin'
POLICY = {
    'replacement': 'REPLACED', 'repair': 'REPAIR', 'merge': True, 'excluded_notes': ['Không gia hạn (khác)'],
}


class WarrantyTests(unittest.TestCase):
    def setUp(self):
        self.runtime = {}
        exec(WEB_READER_PROGRAM, self.runtime)
        exec(WARRANTY_PROGRAM, self.runtime)
        self.ticket = {'ticket': 'REQ-1', 'status': 'mở', 'order': 'ORD-1', 'order_url': URL + '/order',
                       'text': 'Yêu cầu kiểm tra bảo hành, thư MAIL-1.'}
        self.message = {'serial': 'WIDGET1', 'id': 'MAIL-1', 'recipient': 'buyer@example.test', 'title': 'Yêu cầu REQ-1',
                        'form': {'page': URL + '/mail', 'action': URL + '/mail/send',
                                 'fields': ['to', 'subject', 'in_reply_to', 'body']}}
        self.data = {
            'scope': {'today': '11/03/2028'}, 'catalogue': {'PRINTER': 12},
            'history': {'WIDGET1': [
                {'kind': 'REPLACED', 'start': '2027-01-03', 'end': '2027-01-19', 'note': ''},
                {'kind': 'REPLACED', 'start': '2027-02-01', 'end': '2027-02-28', 'note': ''},
                {'kind': 'REPAIR', 'start': '2027-04-01', 'end': '2027-04-08', 'note': ''},
                {'kind': 'REPAIR', 'start': '2027-04-04', 'end': '2027-04-12', 'note': ''},
                {'kind': 'REPAIR', 'start': '2027-05-01', 'end': '2027-05-12', 'note': 'Không gia hạn (khác)'},
            ]},
            'requests': {'REQ-1': {'url': URL + '/ticket/REQ-1', 'ticket': self.ticket, 'message': self.message,
                                    'order': {'delivery': '2026-12-19', 'sku': 'PRINTER'}}},
            'rules': POLICY, 'inbox': URL + '/mail',
        }

    def test_scope_requires_open_requests_output_and_day_from_instruction(self):
        instruction = (
            'Hôm nay là ngày **11/03/2028**. Xử lý tất cả **yêu cầu kiểm tra bảo hành** đang mở. '
            'Trạng thái bảo hành: CON_HAN | HET_HAN | KHONG_DU_DIEU_KIEN. Hạn bảo hành: Không áp dụng. '
            '{"yeu_cau":{"REQ-...":{"trang_thai":"","han_bao_hanh":null,"dong_ticket":false}}}. Dấu ✓.'
        )
        output = '/app/output/status.json'
        self.assertEqual(warranty_scope(instruction, output, URL),
                         {'entry': URL, 'output': output, 'today': '11/03/2028', 'require_mark': True})
        self.assertIsNone(warranty_scope(instruction.replace('đang mở', 'đã đóng'), output, URL))

    def test_replacement_merged_periods_excluded_note_and_day_boundary(self):
        report, plan, basis = self.runtime['checked_warranty_plan'](self.data, {'serials': []})
        self.assertEqual(report, {'yeu_cau': {'REQ-1': {
            'trang_thai': 'HET_HAN', 'han_bao_hanh': '2028-03-10', 'dong_ticket': True,
        }}})
        self.assertEqual(plan['REQ-1']['reply'], 'MAIL-1')
        self.assertEqual(len(basis[0]['repairs']), 2)
        self.data['scope']['today'] = '10/03/2028'
        report, _, _ = self.runtime['checked_warranty_plan'](self.data, {'serials': []})
        self.assertEqual(report['yeu_cau']['REQ-1']['trang_thai'], 'CON_HAN')
        self.data['requests']['REQ-1']['order']['delivery'] = None
        report, plan, _ = self.runtime['checked_warranty_plan'](self.data, {'serials': []})
        self.assertEqual(report['yeu_cau']['REQ-1'],
                         {'trang_thai': 'KHONG_DU_DIEU_KIEN', 'han_bao_hanh': None, 'dong_ticket': False})
        self.assertIn('Hạn bảo hành: Không áp dụng', plan['REQ-1']['body'])

    def test_serial_maps_only_missing_scoped_serials_and_validates_observed_notes(self):
        plan = self.runtime['checked_warranty_plan']
        declared = {'ticket': 'REQ-1', 'serial': 'WIDGET1'}
        self.assertEqual(self.runtime['serial_in_message']('Số serial thiết bị: ABZ-217.'), 'ABZ-217')
        with self.assertRaisesRegex(ValueError, 'thừa'):
            plan(self.data, {'serials': [declared]})
        self.message['serial'] = None
        self.data['rules'] = None
        for rows in ([], [declared, declared], [{**declared, 'ticket': 'REQ-9'}]):
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                plan(self.data, {'serials': rows, 'rules': POLICY})
        _, _, basis = plan(self.data, {'serials': [declared], 'rules': POLICY})
        self.assertEqual(basis[0]['serial'], 'WIDGET1')
        with self.assertRaises(KeyError):
            plan(self.data, {'serials': [declared], 'rules': {**POLICY, 'excluded_notes': ['không có trong sổ']}})

    def test_policy_text_extracts_rule_codes_and_note_even_with_pdf_spacing(self):
        text = ('Từ Ngày trả của lần REPLACED gần nhất. Hợp nhất khoảng sửa chữa (REPAIR), '
                'không cộng trùng. Không gia hạn (kh ác).')
        self.assertEqual(self.runtime['read_warranty_policy'](text, ['Không gia hạn (khác)']), POLICY)

    def test_reply_and_ticket_changes_are_verified_and_replies_cannot_be_duplicated(self):
        def case(saved):
            submit, close = Mock(), Mock()
            sent = {'2': ('buyer@example.test', 'Re: Yêu cầu REQ-1', 'MAIL-1')} if saved else {}
            with TemporaryDirectory() as directory, patch.dict(
                self.runtime, warranty_sent=Mock(side_effect=[{}, sent]), submit_form=submit,
                shop_page=lambda url, cookie: url, close_warranty_ticket=close,
                warranty_ticket=Mock(side_effect=[self.ticket, {**self.ticket, 'status': 'đã đóng'}]),
            ):
                output = Path(directory) / 'report.json'
                self.data['scope']['output'] = str(output)
                source = Path(directory) / 'sources.json'
                source.write_text(json.dumps(self.data), encoding='utf-8')
                result = self.runtime['apply_warranties'](source, {'serials': []}, 'session-file')
                self.assertEqual(result['ok'], saved)
                self.assertEqual(output.is_file(), saved)
                self.assertEqual(submit.call_args.args[1]['in_reply_to'], 'MAIL-1')
                self.assertEqual(submit.call_args.args[1]['to'], 'buyer@example.test')
                self.assertEqual(close.call_count, int(saved))
                if saved:
                    with patch.dict(self.runtime, warranty_sent=Mock(return_value=sent)):
                        repeat = self.runtime['apply_warranties'](source, {'serials': []}, 'session-file')
                    self.assertFalse(repeat['ok'])
                    self.assertEqual(submit.call_count, 1)
        for saved in (False, True):
            with self.subTest(saved=saved):
                case(saved)
