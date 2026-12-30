import json
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import AsyncMock

from personal_harness.desktop_quotations import (
    attachment_action, collect_quotation_evidence, mailbox_quotations, modal_body_center, observed_quote,
    quotation_report, quotation_report_tool, quotation_source_facts, quotation_task, send_quotation_reply, supplier_reply,
)


def label(text, x, y):
    return {'text': text, 'center': [x, y]}


def listing():
    links = [label('ML-10', 88, 300), label('ML-11', 88, 340), label('ML-12', 88, 380)]
    return {'size': [1280, 720], 'link_labels': links, 'labels': [
        label('Hộp thư', 96, 175), label('Đang hiện 3/3', 1090, 220), label('Tệp kèm', 975, 260),
        label('Yêu cầu tổng hợp báo giá', 400, 300), label('buyer@example.test', 215, 301),
        label('policy.pdf', 980, 300), label('Báo giá thiết bị', 401, 340), label('quote.png', 980, 340),
        label('Thông báo lịch bảo trì', 401, 380), label('calendar.png', 980, 380), *links,
    ]}


class QuotationTests(TestCase):
    def test_report_prices_each_warehouse_and_keeps_costlier_valid_quotes_eligible(self):
        policy = ('Giá đã gồm VAT. Mua trọn kiện và làm tròn lên cho từng kho. Áp dụng chiết khấu '
                  'trên toàn bộ tiền hàng của kho nếu số kiện đạt ngưỡng. So tiền hàng sau chiết khấu '
                  'với ngưỡng miễn phí giao, bằng hoặc cao hơn thì miễn, thấp hơn thì tính phí giao một lần cho kho. '
                  'Chọn theo tổng tiền hàng và phí giao của các kho thấp nhất. Mã quá hạn là EXPIRED_QUOTE.')
        evidence = {'request': {'policy': policy}, 'quotes': [
            {'supplier': 'BID-W'}, {'supplier': 'BID-Z'}, {'supplier': 'BID-U'},
        ]}
        standard = {'supplier': 'BID-W', 'units_per_pack': 5, 'pack_price': 320,
                    'discount_from_packs': 3, 'discount_percent': 12.5, 'shipping_fee': 80, 'free_shipping_from': 870}
        quotes = [{**standard, 'supplier': 'BID-U', 'pack_price': 350},
                  {'supplier': 'BID-Z', 'rejection_code': 'EXPIRED_QUOTE'}, standard]
        inputs = {'warehouse_quantities': [16, 6, 13], 'quotes': quotes}

        self.assertIsNotNone(quotation_report_tool(evidence))
        self.assertIsNone(quotation_report_tool({'request': {'policy': policy.replace('sau chiết khấu', 'trước chiết khấu')}}))
        self.assertEqual(quotation_report(inputs, evidence), {
            'de_xuat': 'BID-W', 'tong_gia_tri': 2760, 'bi_loai': {'BID-Z': 'EXPIRED_QUOTE'},
        })
        with self.assertRaisesRegex(ValueError, 'Cần đủ báo giá'):
            quotation_report({**inputs, 'quotes': quotes[:-1]}, evidence)
        with self.assertRaisesRegex(ValueError, 'Kiểm ngày hiệu lực'):
            quotation_report({**inputs, 'quotes': [quotes[0], {**quotes[1], 'rejection_code': 'HIGH_PRICE'}, standard]}, evidence)

        tied = {**inputs, 'quotes': [{**standard, 'supplier': 'BID-U'}, quotes[1], standard]}
        with self.assertRaisesRegex(ValueError, 'phân xử'):
            quotation_report(tied, evidence)
        evidence['request']['policy'] += ' Nếu bằng nhau, chọn mã nhà cung cấp nhỏ hơn theo thứ tự chữ cái.'
        self.assertEqual(quotation_report(tied, evidence)['de_xuat'], 'BID-U')

    def test_quotation_report_completes_readable_terms_and_proven_expiry(self):
        policy = ('Ngày xét báo giá là 23/08/2026. Báo giá hết hạn bị loại với mã QUOTE_EXPIRED. '
                  'Giá đã gồm VAT và làm tròn lên cho từng kho. Chiết khấu trên toàn bộ tiền hàng của kho '
                  'nếu số kiện đạt ngưỡng, so tiền hàng sau chiết khấu với ngưỡng miễn phí giao: bằng hoặc '
                  'cao hơn thì miễn, thấp hơn thì tính phí giao một lần cho kho. Chọn theo tổng tiền hàng '
                  'và phí giao của các kho thấp nhất.')
        active = ('7 chiếc/kiện | 4.250.000 đ/kiện | Từ 2 kiện: 5% | 320.000 d/kho | '
                  'Tir 12.000.000 d/kho | Có hiệu lực đến hết ngày 23/08/2026.')
        evidence = {'request': {'policy': policy}, 'quotes': [
            {'supplier': 'BID-X', 'text': active.replace('23/08/2026', '21/08/2026')},
            {'supplier': 'BID-Y', 'text': active},
        ]}
        facts = quotation_source_facts(evidence)
        self.assertEqual(facts['BID-X'], {'expired_code': 'QUOTE_EXPIRED'})
        self.assertEqual(facts['BID-Y']['costs'], {
            'units_per_pack': 7, 'pack_price': 4250000, 'discount_from_packs': 2,
            'discount_percent': 5, 'shipping_fee': 320000, 'free_shipping_from': 12000000,
        })
        schema = quotation_report_tool(evidence)['function']['parameters']['properties']['quotes']
        self.assertEqual((schema['minItems'], schema['maxItems']), (1, 2))
        inputs = {'warehouse_quantities': [8, 14], 'quotes': [{'supplier': 'BID-Y'}]}
        self.assertEqual(quotation_report(inputs, evidence), {
            'de_xuat': 'BID-Y', 'tong_gia_tri': 16790000, 'bi_loai': {'BID-X': 'QUOTE_EXPIRED'},
        })
        inputs['quotes'][0]['shipping_fee'] = 400000
        self.assertEqual(quotation_report(inputs, evidence)['tong_gia_tri'], 16950000)
        evidence['quotes'][1]['text'] += ' | 450.000 d/kho'
        del inputs['quotes'][0]['shipping_fee']
        with self.assertRaisesRegex(ValueError, 'BID-Y.*shipping_fee'):
            quotation_report(inputs, evidence)
        evidence['quotes'][1]['text'] = active.replace('4.250.000', '4.25')
        with self.assertRaisesRegex(ValueError, 'BID-Y.*pack_price'):
            quotation_report(inputs, evidence)
        evidence['request']['policy'] += ' Báo giá hết hạn bị loại với mã OUT_OF_DATE.'
        self.assertNotIn('expired_code', quotation_source_facts(evidence)['BID-X'])

    def test_quotation_list_scopes_to_request_pdf_and_quote_images(self):
        frame = listing()
        request, quotes = mailbox_quotations(frame)
        self.assertEqual(request['sender'], 'buyer@example.test')
        self.assertEqual([quote['record'] for quote in quotes], ['ML-11'])
        self.assertTrue(quotation_task('Đọc báo giá đính kèm theo quy chế, trả lời có dòng Nhà cung cấp đề xuất, '
                                       'Tổng giá trị, Báo giá bị loại.'))
        self.assertIsNone(mailbox_quotations({**frame, 'link_labels': frame['link_labels'][1:]}))
        frame['labels'][1]['text'] = 'Đang hiện 3/5'
        self.assertIsNone(mailbox_quotations(frame))

    def test_quotation_source_requires_actual_heading_and_terms_from_image(self):
        frame = {'size': [1280, 720], 'path': 'screen.png', 'labels': [
            label('Bảng báo giá cạnh tranh (VENDOR-X)', 620, 290),
            label('Quy cách', 310, 335), label('6 chiếc/kiện', 310, 360), label('Giao trong 4 ngày', 480, 415),
            label('Hiệu lực đến 27/09/2026', 740, 415),
        ]}
        evidence = observed_quote(frame, 'ML-11')
        self.assertEqual(evidence['supplier'], 'VENDOR-X')
        self.assertEqual(evidence['source'], 'screen.png')
        self.assertIsNone(observed_quote({**frame, 'labels': frame['labels'][:2]}, 'ML-11'))

    def test_mailbox_ignores_duplicate_side_navigation_heading(self):
        frame = listing()
        for item in frame['labels']:
            item['center'] = [item['center'][0] + 165, item['center'][1]]
        for item in frame['link_labels']:
            if item['center'][0] < 240:
                item['center'][0] += 165
        frame['labels'].append(label('Thư', 37, 205))
        self.assertIsNotNone(mailbox_quotations(frame))

    def test_unreadable_detail_attachment_uses_the_visible_list_filename(self):
        row, _ = mailbox_quotations(listing())
        self.assertEqual(attachment_action({'size': [1280, 720], 'link_labels': []}, row),
                         {'type': 'click_link', 'text': 'policy.pdf', 'region': [0, 150, 1280, 380]})

    def test_reply_uses_exact_supplier_codes_and_grounded_reason_codes(self):
        evidence = {'request': {'policy': 'Hết hạn có mã OUT_OF_DATE.', 'sender': 'buyer@example.test', 'record': 'ML-10'},
                    'quotes': [{'supplier': 'VENDOR-X'}, {'supplier': 'VENDOR-Y'}]}
        report = {'de_xuat': 'VENDOR-X', 'tong_gia_tri': 25000, 'bi_loai': {'VENDOR-Y': 'OUT_OF_DATE'}}
        path = '/app/output/test.json'
        output = lambda value: f'Đã ghi {path}: {json.dumps(value)}'
        reply = supplier_reply(path, output(report), evidence)
        self.assertEqual(reply[0:3:2], ['buyer@example.test', 'ML-10'])
        self.assertIn('Báo giá bị loại: VENDOR-Y', reply[3])
        self.assertIsNone(supplier_reply(path, output({**report, 'de_xuat': 'VENDOR-X-INC'}), evidence))
        self.assertIsNone(supplier_reply(path, output({**report, 'bi_loai': {'VENDOR-Y': 'EXPENSIVE'}}), evidence))
        empty = supplier_reply(path, output({**report, 'bi_loai': {}}), evidence)
        self.assertIn('Báo giá bị loại: Không', empty[3])
        evidence['request']['policy'] += ' Ngày xét báo giá là 12/06/2026.'
        evidence['quotes'][1]['text'] = 'Báo giá có hiệu lực đến hết ngày 11/06/2026.'
        self.assertIsNone(supplier_reply(path, output({**report, 'bi_loai': {}}), evidence))
        evidence['quotes'][1]['text'] = 'Báo giá có hiệu lực đến hết ngày 12/06/2026.'
        self.assertIsNotNone(supplier_reply(path, output({**report, 'bi_loai': {}}), evidence))

    def test_modal_body_requires_visible_origin_and_submit_boundary(self):
        frame = {'size': [1280, 720], 'labels': [
            label('Soạn thư', 441, 168), label('Trả lời thư số', 450, 351), label('Nội dung', 431, 418),
        ], 'controls': [{**label('ML-10', 640, 381), 'kind': 'field'}, {**label('Gửi', 850, 600), 'kind': 'button'}]}
        self.assertEqual(modal_body_center(frame, 'ML-10'), [640, 502])
        self.assertIsNone(modal_body_center(frame, 'ML-11'))


class QuotationCollectionTests(IsolatedAsyncioTestCase):
    async def test_reads_policy_and_a_quote_from_observed_attachment_then_returns(self):
        inbox = listing()
        request = {'size': [1280, 720], 'labels': [
            label('Thư ML-10', 255, 143), label('Nhu cầu kho 8 chiếc', 300, 350),
        ], 'link_labels': [label('policy.pdf', 400, 400)]}
        pdf = {'document_text': 'Yêu cầu không quá 4 ngày.'}
        quote_mail = {'size': [1280, 720], 'labels': [label('Thư ML-11', 254, 143)],
                      'link_labels': [label('quote.png', 400, 400)]}
        quote = {'size': [1280, 720], 'path': 'quote.png', 'labels': [
            label('Bảng báo giá (VENDOR-Z)', 620, 290),
            label('Quy cách của gói: 6 chiếc/kiện. Giao trong 4 ngày. Hiệu lực đến 27/09/2026.', 490, 370),
        ]}
        screen = AsyncMock(side_effect=[request, pdf, inbox, quote_mail, quote, inbox])
        images = AsyncMock(return_value=[{'type': 'text', 'text': 'Ảnh chứng từ'}])
        end, evidence, _ = await collect_quotation_evidence(inbox, screen, images, lambda: True)
        self.assertEqual(end, inbox)
        self.assertEqual(evidence['request']['policy'], pdf['document_text'])
        self.assertEqual(evidence['quotes'][0]['supplier'], 'VENDOR-Z')
        self.assertEqual(screen.await_args_list[2].args[0], [{'type': 'return_to_start'}])
        self.assertEqual(screen.await_args_list[4].args[0], [{'type': 'click', 'x': 400, 'y': 400}])

    async def test_reply_modal_uses_saved_body_and_checks_before_clicking_send(self):
        inbox = listing()
        request = {'size': [1280, 720], 'labels': [label('Thư ML-10', 230, 151)],
                   'controls': [{**label('Trả lời', 1020, 190), 'kind': 'button'}]}
        draft = {'ok': True, 'size': [1280, 720], 'labels': [
            label('Soạn thư', 441, 168), label('Trả lời thư số', 450, 351), label('Nội dung', 431, 418),
        ], 'controls': [{**label('ML-10', 640, 381), 'kind': 'field'}, {**label('Gửi', 850, 600), 'kind': 'button'}]}
        receipt = {'ok': True, 'controls': [{**label('Đã lưu', 640, 652), 'kind': 'button'}]}
        screen = AsyncMock(side_effect=[request, draft, draft, receipt])
        draft_text = AsyncMock(return_value='buyer@example.test\nML-10')
        reply = ['buyer@example.test', 'Tờ trình', 'ML-10', 'Nội dung đã kiểm']
        final, attempted, verified = await send_quotation_reply(inbox, reply, screen, draft_text)
        self.assertTrue(attempted and verified)
        self.assertIs(final, receipt)
        self.assertEqual(screen.await_args_list[2].args[0][0]['values'], [reply[-1]])
        self.assertEqual(screen.await_args_list[3].args[0], [{'type': 'click', 'x': 850, 'y': 600}])
        bad_screen = AsyncMock(side_effect=[request, draft, draft])
        draft_text.return_value = 'wrong@example.test\nML-10'
        _, attempted, verified = await send_quotation_reply(inbox, reply, bad_screen, draft_text)
        self.assertFalse(attempted or verified)
        self.assertEqual(bad_screen.await_count, 3)

    async def test_existing_sent_reply_requires_the_subject_and_skips_a_second_send(self):
        frame = {**listing(), 'path': '/tmp/sent.png'}
        frame['labels'] = [*frame['labels'], label('Thư đã gửi', 245, 490),
                           label('buyer@example.test', 340, 550), label('Tờ trình mua linh kiện', 590, 550),
                           label('ML-10', 850, 550), label('Gửi thư', 245, 610)]
        reply = ['buyer@example.test', 'Tờ trình mua linh kiện', 'ML-10', 'Nội dung đã kiểm']
        screen = AsyncMock()

        final, attempted, verified = await send_quotation_reply(frame, reply, screen, AsyncMock())

        self.assertIs(final, frame)
        self.assertFalse(attempted)
        self.assertTrue(verified)
        screen.assert_not_awaited()

        screen = AsyncMock(return_value={'size': [1280, 720], 'labels': []})
        _, attempted, verified = await send_quotation_reply(
            frame, [reply[0], 'Một tiêu đề khác', *reply[2:]], screen, AsyncMock(),
        )
        self.assertFalse(attempted or verified)
        self.assertGreater(screen.await_count, 0)
