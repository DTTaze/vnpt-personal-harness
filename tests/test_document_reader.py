import json
import shlex
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, patch

from personal_harness.container_reader import READER_PROGRAM
from personal_harness.document_tables import (
    confirmed_receipt_reason, receipt_entry, receipt_field_update_command, receipt_payer_observation, receipt_payer_update_command,
    receipt_reason_observation,
    receipt_workbook_command, receipt_workbook_rows, receipt_workbook_scope,
)


class TextReaderTests(unittest.TestCase):
    def test_encoding_comparison_keeps_samples_when_one_candidate_fails(self):
        reader = {"__name__": "test_reader"}
        exec(READER_PROGRAM, reader)
        path = Mock()
        path.read_bytes.return_value = "Cà phê".encode("cp1258")

        result = reader["read_text"](path, encodings=["utf-8", "cp1258"])

        self.assertEqual(result["candidates"][0]["error"], "decode_failed")
        self.assertEqual(result["candidates"][1], {"encoding": "cp1258", "lines": ["Cà phê"]})


class DocumentReaderTests(unittest.TestCase):
    def test_receipt_payer_correction_keeps_the_receipt_number_and_other_columns(self):
        observation = receipt_payer_observation(
            'Quyển số: 71\nNgày 1/3/2028; Số: 00482\nHọ và tên người nộp tiền: Tô Liên Hà\n'
            'Kế toán | Người nộp tiền: Hà | Thủ quỹ',
        )
        self.assertEqual(observation, {'receipt': '00482', 'name': 'Tô Liên Hà', 'signature': 'Hà'})
        self.assertIsNone(receipt_payer_observation('Họ và tên người nộp tiền: ?'))
        with TemporaryDirectory() as directory:
            result = Path(directory) / 'receipts.csv'
            result.write_text('so_phieu,so_tien,nguoi_nop,ly_do\n00482,39,Tô Liên Hạ,"Chi phí, hoàn lại"\n'
                              '00490,90,Lục Minh Vân,Ký quỹ\n', encoding='utf-8')
            before = result.read_bytes()
            for names in ({'482': 'Tô Liên Hà'}, {'00482': 'Tô Liên Hà'}):
                argv = shlex.split(receipt_payer_update_command(str(result), names))
                with patch.object(sys, 'argv', argv[4:]):
                    if '482' in names:
                        with self.assertRaisesRegex(ValueError, 'đúng một dòng'):
                            exec(argv[4], {})
                        self.assertEqual(result.read_bytes(), before)
                    else:
                        exec(argv[4], {})
            self.assertEqual(result.read_text(encoding='utf-8').splitlines(), [
                'so_phieu,so_tien,nguoi_nop,ly_do', '00482,39,Tô Liên Hà,"Chi phí, hoàn lại"',
                '00490,90,Lục Minh Vân,Ký quỹ',
            ])

    def test_receipt_reason_correction_preserves_the_other_values_and_csv_quoting(self):
        reason = receipt_reason_observation('Lý do nộp: Bổ sung quỹ, đợt ba\nSố tiền: 9000')
        self.assertEqual(reason, 'Bổ sung quỹ, đợt ba')
        self.assertIsNone(receipt_reason_observation('Lý do nộp: ?'))
        self.assertIsNone(receipt_reason_observation('Lý do nộp: Chi phí\nLý do nộp: Tạm ứng'))
        original, alternative = 'Nộp tiền hợp tác', 'Nộp biên hợp tác'
        self.assertIsNone(confirmed_receipt_reason(original, {alternative}, set()))
        self.assertIsNone(confirmed_receipt_reason(original, {alternative}, {original}))
        self.assertIsNone(confirmed_receipt_reason(original, {alternative}, {'Bản đọc thứ ba'}))
        self.assertEqual(confirmed_receipt_reason(original, {original}, set()), original)
        self.assertEqual(confirmed_receipt_reason(original, {alternative}, {alternative}), alternative)
        self.assertIsNone(confirmed_receipt_reason(original, {original, alternative}, {alternative}))
        with TemporaryDirectory() as directory:
            result = Path(directory) / 'receipts.csv'
            result.write_text('so_phieu,nguoi_nop,so_tien,ly_do\n00261,Trần Quỳnh,9000,Tạm ứng\n'
                              '00266,Nguyễn Linh,7500,Ký quỹ\n', encoding='utf-8-sig')
            argv = shlex.split(receipt_field_update_command(str(result), 'ly_do', {'00261': reason}))
            with patch.object(sys, 'argv', argv[4:]):
                exec(argv[4], {})
            self.assertTrue(result.read_bytes().startswith(bytes.fromhex('efbbbf')))
            self.assertEqual(result.read_text(encoding='utf-8-sig').splitlines(), [
                'so_phieu,nguoi_nop,so_tien,ly_do', '00261,Trần Quỳnh,9000,"Bổ sung quỹ, đợt ba"',
                '00266,Nguyễn Linh,7500,Ký quỹ',
            ])

    def test_ocr_refreshes_existing_package_lists_when_required_packages_are_missing(self):
        reader = {'__name__': 'test_reader'}
        exec(READER_PROGRAM, reader)
        missing = reader['ReadError']('dependency_unavailable', 'apt-get returned 100. Unable to locate package tesseract-ocr')
        apt = Mock(side_effect=[missing, '', ''])
        with patch.dict(reader, shutil=SimpleNamespace(which=Mock(return_value=None)),
                        os=SimpleNamespace(geteuid=Mock(return_value=0)), execute=apt,
                        Path=Mock(return_value=SimpleNamespace(glob=Mock(return_value=[Path('Packages')])))):
            reader['ensure_ocr']('vie+eng')
        install, refresh, retry = [call.args[0] for call in apt.call_args_list]
        self.assertEqual(install, retry)
        self.assertEqual(refresh[-2:], ['update', '-qq'])
        self.assertIn('tesseract-ocr-vie', install)

    def test_receipt_workbook_preserves_store_names_and_marks_only_its_unreadable_group(self):
        from openpyxl import load_workbook

        instruction = (
            'Có 4 ảnh hóa đơn của 2 cửa hàng khác nhau. Ghi một sheet tên `Chi phí`. '
            'Dòng đầu có hai cột: `Điểm bán` và `Số tiền`. Mỗi cửa hàng đúng một dòng. '
            'Nếu không biết tổng, ghi đúng cụm `không rõ` vào ô tổng tiền.'
        )
        scope = receipt_workbook_scope(instruction)
        texts = {
            '/app/receipts/a.png': 'Cửa hàng: Quán Sông Lam (số 14/2 Lê Thánh Tông, Phường 3)\nTổng tiền thanh toán: 120.000 đ',
            '/app/receipts/b.png': 'Quán Sông Lam (Địa chỉ: 88 Phan Đình Phùng) | Tổng cộng: 30,000 (50,000 - 20,000)',
            '/app/receipts/c.png': 'Quán Sông Lâm\nTổng tiền: 425.000 đ',
            '/app/receipts/d.png': 'Quán Sông Lâm\nTổng tiền thanh toán: không rõ',
        }
        images = set(texts)
        self.assertIsNone(receipt_workbook_rows(scope, images, {key: value for key, value in texts.items() if key.endswith('a.png')}))
        rows = receipt_workbook_rows(scope, images, texts)
        self.assertEqual(rows, [['Điểm bán', 'Số tiền'], ['Quán Sông Lam', 150000], ['Quán Sông Lâm', 'không rõ']])
        self.assertEqual(receipt_entry('Tên cửa hàng: Quán Sông Lam (Số 2)\nTổng tiền: 15000 đ', 'không rõ'),
                         ('Quán Sông Lam (Số 2)', 15000))
        with TemporaryDirectory() as directory:
            output = Path(directory) / 'result.xlsx'
            argv = shlex.split(receipt_workbook_command(str(output), scope, rows))
            with patch.object(sys, 'argv', argv[4:]):
                exec(argv[4], {'__name__': '__main__'})
            workbook = load_workbook(output, read_only=True, data_only=True)
            try:
                self.assertEqual(workbook.sheetnames, ['Chi phí'])
                self.assertEqual(list(workbook.active.values), list(map(tuple, rows)))
            finally:
                workbook.close()

    def test_boxed_mark_distinguishes_ticks_crosses_and_uncertain_shapes(self):
        reader = {'__name__': 'test_reader'}
        exec(READER_PROGRAM, reader)

        def pixels(rows):
            return bytes(0 if pixel == '#' else 255 for line in rows for pixel in line)

        tick = ('.........##', '.........##', '........###', '.#.....###.', '###...###..',
                '.###.###...', '..#####....', '...###.....', '....#......')
        cross = ('##......#', '###....##', '.###..###', '..######.', '...####..',
                 '...####..', '..######.', '.###.####', '###....##', '##......#')
        self.assertEqual(reader['boxed_mark'](pixels(tick), len(tick[0]), len(tick)), 'selected')
        self.assertEqual(reader['boxed_mark'](pixels(cross), len(cross[0]), len(cross)), 'crossed')
        self.assertIsNone(reader['boxed_mark'](bytes([255]) * 90, 9, 10))

    def test_pdf_marked_rows_keeps_a_column_with_only_selected_items(self):
        reader = {'__name__': 'test_reader'}
        exec(READER_PROGRAM, reader)
        reader['pdf_mark_boxes'] = Mock(return_value=[
            {'mark': 'selected', 'box': [100, 20, 16, 16]},
            {'mark': 'selected', 'box': [100, 39, 16, 16]},
        ])
        rows = reader['pdf_marked_rows'](Path('/tmp/source.png'), [
            {'text': 'Item A', 'top': 22, 'bottom': 34},
            {'text': 'Item B', 'top': 41, 'bottom': 53},
        ])
        self.assertEqual([(row['mark'], row['text']) for row in rows], [('selected', 'Item A'), ('selected', 'Item B')])

    def test_pdf_mark_boxes_keeps_separate_aligned_columns_and_excludes_isolated_boxes(self):
        reader = {'__name__': 'test_reader'}
        exec(READER_PROGRAM, reader)
        boxes = [(100, 20), (100, 60), (130, 120), (130, 160), (190, 160)]
        components = '\n'.join(line for x, y in boxes for line in (
            f'  1: 20x20+{x}+{y} 1.0,1.0 100 gray(0)',
            f'  2: 10x10+{x + 5}+{y + 5} 1.0,1.0 35 gray(0)',
        ))
        reader['shutil'] = SimpleNamespace(which=Mock(return_value='convert'))
        reader['execute'] = Mock(return_value=components)
        reader['subprocess'] = SimpleNamespace(run=Mock(return_value=SimpleNamespace(stdout=b' ' * 100)))
        reader['boxed_mark'] = Mock(side_effect=['selected', 'crossed', 'crossed', 'selected'])
        rows = reader['pdf_mark_boxes'](Path('/tmp/source.png'))
        self.assertEqual([(row['mark'], tuple(row['box'][:2])) for row in rows],
                         list(zip(['selected', 'crossed', 'crossed', 'selected'], boxes[:4])))

    def test_pdf_selected_row_crop_recovers_omitted_cells_in_separate_tables(self):
        reader = {'__name__': 'test_reader'}
        exec(READER_PROGRAM, reader)
        image = Path('/tmp/document.png')
        reader['image_text'] = Mock(side_effect=['row | 8 | 12 | 96', 'supplier | 012345'])
        rows = [{'mark': 'selected', 'box': [200, 20, 20, 20], 'text': 'row 12 96'},
                {'mark': 'crossed', 'box': [200, 50, 20, 20], 'text': 'invalid'},
                {'mark': 'selected', 'box': [250, 110, 20, 20], 'text': 'supplier 012345'}]
        reader['read_selected_row_crops'](image, rows, 'vie+eng')
        self.assertEqual(rows[0]['row_ocr'], 'row | 8 | 12 | 96')
        self.assertNotIn('row_ocr', rows[1])
        self.assertEqual(rows[2]['row_ocr'], 'supplier | 012345')
        self.assertEqual(reader['image_text'].call_args.args, (image, 'vie+eng', 7, [0, 105, 250, 30]))

    def test_ocr_image_renders_only_the_requested_pdf_page_and_passes_the_region(self):
        reader = {'__name__': 'test_reader'}
        exec(READER_PROGRAM, reader)
        rendered = Path('/tmp/rendered.png')
        source = Path('/tmp/source.pdf')
        reader['render_pdf_page'] = Mock(return_value=rendered)
        reader['image_text'] = Mock(return_value='Dòng yêu cầu')
        result = reader['ocr_image'](source, page=4, region=[10, 30, 120, 40])
        self.assertEqual(reader['render_pdf_page'].call_args.args[:2], (source, 4))
        reader['image_text'].assert_called_once_with(rendered, 'vie+eng', 3, [10, 30, 120, 40],
                                                     adaptive=False, characters=None)
        self.assertEqual(result['page'], 4)
        self.assertEqual(result['lines'], ['Dòng yêu cầu'])

    def test_raster_ocr_passes_positions_to_the_marked_row_reader(self):
        reader = {'__name__': 'test_reader'}
        exec(READER_PROGRAM, reader)
        reader['ensure_ocr'] = Mock()
        tsv = ('level\tblock_num\tpar_num\tline_num\ttop\theight\ttext\n'
               '5\t1\t1\t1\t15\t10\tActive\n')
        reader['execute'] = Mock(side_effect=['', tsv])
        marked = [{'mark': 'selected', 'text': 'Active', 'box': [100, 14, 16, 16]}]
        reader['pdf_marked_rows'] = Mock(return_value=marked)

        output = reader['ocr_image'](Path('/tmp/notice.png'), visual_check=True)

        self.assertEqual(output['lines'], ['Active'])
        self.assertEqual(output['marked_rows'], marked)
        self.assertEqual(reader['pdf_marked_rows'].call_args.args[1],
                         [{'text': 'Active', 'top': 15, 'bottom': 25}])

    def test_pdf_index_deduplicates_bytes_and_keeps_ocr_page_provenance(self):
        reader = {'__name__': 'test_reader'}
        exec(READER_PROGRAM, reader)
        reader['pdf_page_count'] = Mock(return_value=2)
        reader['pdf_text'] = Mock(side_effect=lambda path, first, last: 'Cover' if first == 1 else '')
        reader['ensure_ocr'] = Mock()
        reader['render_pdf_page'] = Mock(side_effect=lambda path, page, prefix: prefix.with_suffix('.png'))
        tsv = ('level\tblock_num\tpar_num\tline_num\ttop\theight\ttext\n'
               '5\t1\t1\t1\t18\t9\tNgày hiệu lực: 2026-12-29\n')
        reader['execute'] = Mock(return_value=tsv)
        marked = [{'mark': 'selected', 'text': 'Ngày hiệu lực: 2026-12-29', 'box': [32, 18, 16, 16]}]
        reader['pdf_marked_rows'] = Mock(return_value=marked)
        with TemporaryDirectory() as directory:
            path = Path(directory)
            reader['ROOTS'] = (path.resolve(),)
            reader['PDF_OCR_CACHE'] = path / 'ocr-cache'
            for name in ('a.pdf', 'copy.pdf'):
                (path / name).write_bytes(b'identical')
            (path / 'unrelated.PDF').write_bytes(b'outside the declared pattern')
            result = reader['index_pdfs'](path, terms=['hiệu lực'], visual_check=True, file_pattern='*.pdf')
            output = Path(result['index_path'])
            self.addCleanup(output.unlink)
            index = json.loads(output.read_bytes())
        self.assertEqual(result['total_files'], 2)
        self.assertEqual(result['duplicates'], {'a.pdf': ['copy.pdf']})
        self.assertEqual(result['documents'][0]['hits'][0]['page'], 2)
        self.assertEqual([page['source'] for page in index['documents']['a.pdf']['pages']], ['text', 'ocr'])
        self.assertEqual(index['documents']['a.pdf']['hits'], result['documents'][0]['hits'])
        self.assertEqual(index['documents']['a.pdf']['pages'][1]['lines'][0]['bottom'], 27)
        marked_pages = [{'page': 2, 'rows': marked}]
        self.assertEqual(result['documents'][0]['marked_pages'], marked_pages)
        self.assertEqual(index['documents']['a.pdf']['marked_pages'], marked_pages)
        self.assertEqual(index['documents']['a.pdf']['pages'][1]['marked_rows'], marked)
        reader['ensure_ocr'].assert_called_once_with('vie+eng')

    def test_pdf_index_reads_table_rows_as_a_block_when_visual_marks_are_absent(self):
        reader = {'__name__': 'test_reader'}
        exec(READER_PROGRAM, reader)
        reader['pdf_page_count'] = Mock(return_value=1)
        reader['pdf_text'] = Mock(return_value='')
        reader['ensure_ocr'] = Mock()
        reader['render_pdf_page'] = Mock(side_effect=lambda path, page, prefix: prefix.with_suffix('.png'))
        reader['pdf_marked_rows'] = Mock(return_value=[])
        header = 'level\tblock_num\tpar_num\tline_num\ttop\theight\ttext\n'
        reader['execute'] = Mock(side_effect=[header + '5\t1\t1\t1\t20\t10\trow\n',
                                             header + '5\t1\t1\t1\t20\t10\trow is active\n'])
        with TemporaryDirectory() as directory:
            folder = Path(directory)
            reader['ROOTS'] = (folder.resolve(),)
            reader['PDF_OCR_CACHE'] = folder / 'cache'
            (folder / 'source.pdf').write_bytes(b'scanned table')
            result = reader['index_pdfs'](folder, visual_check=True, row_layout=True)
            index = Path(result['index_path'])
            self.addCleanup(index.unlink)
            page = json.loads(index.read_text(encoding='utf-8'))['documents']['source.pdf']['pages'][0]
        self.assertEqual(result['documents'][0]['row_preview'], 'row is active')
        self.assertEqual(page['text'], 'row is active')
        self.assertEqual([call.args[0][-2] for call in reader['execute'].call_args_list], ['3', '6'])

    def test_pdf_index_reuses_ocr_and_reports_remaining_pages(self):
        reader = {'__name__': 'test_reader'}
        exec(READER_PROGRAM, reader)
        reader['pdf_page_count'] = Mock(return_value=3)
        reader['pdf_text'] = Mock(return_value='')
        reader['ensure_ocr'] = Mock()
        reader['render_pdf_page'] = Mock(side_effect=lambda path, page, prefix: prefix.with_suffix('.png'))
        reader['execute'] = Mock(return_value=('level\tblock_num\tpar_num\tline_num\ttop\theight\ttext\n'
                                               '5\t1\t1\t1\t18\t9\tMã xác nhận\n'))
        with TemporaryDirectory() as directory:
            path = Path(directory)
            reader['ROOTS'] = (path.resolve(),)
            reader['PDF_OCR_CACHE'] = path / 'ocr-cache'
            (path / 'source.pdf').write_bytes(b'scanned document')
            first = reader['index_pdfs'](path, max_pages=2, terms=['Mã'])
            self.addCleanup(Path(first['index_path']).unlink)
            self.assertEqual(first['unindexed_files'], ['source.pdf'])
            self.assertEqual(first['next_max_pages'], 3)
            self.assertEqual(reader['render_pdf_page'].call_count, 2)
            second = reader['index_pdfs'](path, max_pages=3, terms=['xác nhận'])
            self.addCleanup(Path(second['index_path']).unlink)
            self.assertNotIn('next_max_pages', second)
            self.assertEqual(reader['render_pdf_page'].call_count, 3)
            self.assertEqual([hit['page'] for hit in second['documents'][0]['hits']], [1, 2, 3])

    def test_pdf_index_locates_marked_pages_when_ocr_is_unavailable(self):
        reader = {'__name__': 'test_reader'}
        exec(READER_PROGRAM, reader)
        reader['pdf_page_count'] = Mock(return_value=2)
        reader['pdf_text'] = Mock(return_value='')
        reader['ensure_ocr'] = Mock(side_effect=reader['ReadError']('dependency_unavailable', 'unavailable'))
        reader['render_pdf_page'] = Mock(side_effect=lambda path, page, prefix: prefix.with_name(f'page-{page}.png'))
        marks = [{'mark': 'selected', 'box': [100, 25, 14, 14]},
                 {'mark': 'crossed', 'box': [100, 60, 14, 14]}]
        reader['pdf_mark_boxes'] = Mock(side_effect=lambda image: marks if image.stem == 'page-2' else [])
        reader['view_pdf_matches'] = Mock(return_value={'panels': [{'file': 'form.pdf', 'page': 2, 'label': 1}],
                                                        'image_base64': 'image', 'next_start': None})
        with TemporaryDirectory() as directory:
            path = Path(directory)
            reader['ROOTS'] = (path.resolve(),)
            (path / 'form.pdf').write_bytes(b'form without a text layer')
            result = reader['index_pdfs'](path, visual_check=True)
            output = Path(result['index_path'])
            self.addCleanup(output.unlink)
            index = json.loads(output.read_bytes())

        self.assertEqual(result['ocr_error'], 'unavailable')
        self.assertEqual(result['visual_match_files'], 1)
        self.assertEqual(result['checkpoints'][0]['panels'][0]['page'], 2)
        self.assertEqual(index['documents']['form.pdf']['pages'][1]['visual_marks'], marks)
        reader['view_pdf_matches'].assert_called_once_with(output, term='*')

    def test_ocr_matches_group_words_and_keep_the_full_line_height(self):
        reader = {'__name__': 'test_reader'}
        exec(READER_PROGRAM, reader)
        tsv = ('level\tblock_num\tpar_num\tline_num\ttop\theight\ttext\n'
               '5\t1\t1\t3\t18\t9\tSố\n'
               '5\t1\t1\t3\t15\t10\thiệu\n'
               '5\t2\t1\t3\t28\t11\tĐã duyệt\n')
        lines = reader['ocr_text_lines'](tsv)
        self.assertEqual(lines, [{'text': 'Số hiệu', 'top': 15, 'bottom': 27},
                                 {'text': 'Đã duyệt', 'top': 28, 'bottom': 39}])
        self.assertEqual(reader['normalized_search_text'](lines[1]['text']), 'da duyet')

    def test_image_rulers_keep_regions_in_original_coordinates(self):
        reader = {'__name__': 'test_reader'}
        exec(READER_PROGRAM, reader)
        reader['execute'] = Mock(return_value='320 210')
        reader['shutil'] = SimpleNamespace(which=Mock(return_value='convert'))
        convert = Mock(return_value=SimpleNamespace(returncode=0, stdout=b'png'))
        reader['subprocess'] = SimpleNamespace(run=convert)
        path = Mock(suffix='.png')
        path.read_bytes.return_value = b'input'

        overview = reader['view_image'](path, coordinates=True)
        self.assertEqual(overview['size'], [320, 210])
        self.assertTrue(overview['coordinates'])
        self.assertIn('392x282', convert.call_args.args[0])
        self.assertIn('line 136,27 136,35', ' '.join(convert.call_args.args[0]))

        crop = reader['view_image'](path, coordinates=True, region=[100, 50, 70, 25])
        self.assertNotIn('coordinates', crop)
        self.assertIn('70x25+100+50', convert.call_args.args[0])
        self.assertNotIn('-border', convert.call_args.args[0])

        upper = reader['view_image'](path, section='upper')
        lower = reader['view_image'](path, section='lower')
        self.assertEqual(upper['region'], [0, 0, 320, 140])
        self.assertEqual(lower['region'], [0, 70, 320, 140])

    def test_document_end_crop_includes_text_above_a_large_blank_margin(self):
        reader = {'__name__': 'test_reader'}
        exec(READER_PROGRAM, reader)
        width, height = 180, 240
        sketch = bytearray([255]) * (width * height)
        for row in [*range(15, 19), *range(49, 54), 228]:
            sketch[row * width + 90:row * width + 120] = bytes([20]) * 30
        for row in range(233, 238):
            sketch[row * width:(row + 1) * width] = bytes([20]) * width
        reader['execute'] = Mock(return_value='1600 2100')
        reader['shutil'] = SimpleNamespace(which=Mock(return_value='convert'))
        path = Mock(suffix='.png')
        path.read_bytes.return_value = b'input'
        convert = Mock(side_effect=[
            SimpleNamespace(returncode=0, stdout=bytes(sketch)),
            SimpleNamespace(returncode=0, stdout=b'png'),
        ])
        reader['subprocess'] = SimpleNamespace(run=convert)
        result = reader['view_image'](path, section='content_end')
        left, top, span, depth = result['region']
        self.assertEqual((left, span), (0, 1600))
        self.assertLess(top, 420)
        self.assertGreater(top + depth, 500)
        self.assertLess(top + depth, 800)

    def test_workbook_overview_keeps_wide_tail_and_other_sheets(self):
        reader = {'__name__': 'test_reader'}
        exec(READER_PROGRAM, reader)
        wide = [None] * 74
        wide[0], wide[50], wide[73] = 'Mã', 'Cột giữa', 'Số lần'
        data_rows = Mock(return_value=iter([wide]))
        info_rows = Mock(return_value=iter([('Đơn vị', 'đồng')]))
        book = Mock(sheetnames=['Nhật ký', 'Thông tin'], worksheets=[
            SimpleNamespace(title='Nhật ký', max_row=120, max_column=74, iter_rows=data_rows),
            SimpleNamespace(title='Thông tin', max_row=1, max_column=2, iter_rows=info_rows),
        ])
        reader['open_excel'] = Mock(return_value=book)

        result = reader['read_table'](Path('input.xlsx'), overview=True)

        self.assertEqual(result['sheets'], ['Nhật ký', 'Thông tin'])
        self.assertEqual(result['overview'][0]['sample'][0]['cells_by_column'], {1: 'Mã', 74: 'Số lần'})
        self.assertEqual(result['overview'][0]['rows_total'], 120)
        self.assertEqual(result['overview'][1]['sample'][0]['cells_by_column'][2], 'đồng')
        self.assertFalse(result['overview_partial'])
        self.assertEqual(data_rows.call_args_list[0].kwargs, {'max_row': 4, 'values_only': True})
        book.close.assert_called_once()

    def test_workbook_overview_infers_sample_width_without_a_dimension_record(self):
        reader = {'__name__': 'test_reader'}
        exec(READER_PROGRAM, reader)
        legend = 'A: đã xác nhận; B: đang chờ; C: yêu cầu bổ sung; ô trống: không có dữ liệu'
        sheet = SimpleNamespace(title='Chú giải', max_row=None, max_column=None,
                                iter_rows=Mock(return_value=iter([('Ký hiệu', legend), ('Đơn vị',)])))
        result = reader['workbook_overview'](SimpleNamespace(sheetnames=['Chú giải'], worksheets=[sheet]))
        summary = result['overview'][0]
        self.assertIsNone(summary['columns_total'])
        self.assertEqual(summary['sample_width'], 2)
        self.assertEqual(summary['sample'][0]['cells_by_column'][2], legend)
        self.assertEqual(summary['sample'][1]['cells_by_column'], {1: 'Đơn vị'})

    def test_small_workbook_snapshot_keeps_rows_by_sheet_and_rejects_partial_snapshot(self):
        reader = {'__name__': 'test_reader'}
        exec(READER_PROGRAM, reader)
        rows = [('Report title', None), ('Identifier', 'Amount'), ('A-1', 50), ('A-2', None)]
        first = SimpleNamespace(title='Records', max_row=4, max_column=2, iter_rows=Mock(return_value=iter(rows)))
        second = SimpleNamespace(title='Notes', max_row=None, max_column=None,
                                 iter_rows=Mock(return_value=iter([('Current',)])))
        book = SimpleNamespace(worksheets=[first, second])
        source = Path(reader['workbook_snapshot'](book))
        self.addCleanup(source.unlink)
        self.assertEqual(json.loads(source.read_bytes()), {
            'Records': [list(row) for row in rows], 'Notes': [['Current']],
        })
        second.iter_rows.return_value = iter([('X',)] * 3001)
        self.assertIsNone(reader['workbook_snapshot'](book))

    def test_workbook_profiles_notes_below_a_summary_and_keeps_negations(self):
        reader = {'__name__': 'test_reader'}
        exec(READER_PROGRAM, reader)
        data = [('Tổng hợp',), (), ('Mã', 'Ghi chú'), ('A', 'Đã xử lý'), ('B', 'Chưa xử lý'), ('C', 'Đã xử lý')]

        def rows(*, max_row, max_col, min_row=1, values_only=True):
            return (row + (None,) * (max_col - len(row)) for row in data[min_row - 1:max_row])

        sheet = SimpleNamespace(title='Dữ liệu', max_row=6, iter_rows=rows)
        profile, = reader['workbook_text_values'](sheet)
        self.assertEqual(profile['header_row'], 3)
        self.assertEqual(profile['sampled_through_row'], 6)
        self.assertEqual(profile['text_count'], 3)
        self.assertFalse(profile['values_partial'])
        self.assertEqual([(item['text'], item['row'], item['count']) for item in profile['values']],
                         [('Đã xử lý', 4, 2), ('Chưa xử lý', 5, 1)])

    def test_workbook_profile_marks_unread_rows_and_clipped_notes_as_partial(self):
        reader = {'__name__': 'test_reader'}
        exec(READER_PROGRAM, reader)
        data = [('Mã', 'Ghi chú'), ('R1', 'Giữ nguồn theo biên bản ' * 10), ('R2', 'Đã duyệt')]

        def rows(*, max_row, max_col, min_row=1, values_only=True):
            return (row + (None,) * (max_col - len(row)) for row in data[min_row - 1:max_row])

        sheet = SimpleNamespace(title='Tổng hợp', max_row=3, iter_rows=rows)
        profile, = reader['workbook_text_values'](sheet)
        self.assertTrue(profile['values_partial'])
        self.assertTrue(profile['values'][0]['text_truncated'])
        data[1] = ('R1', 'Chờ duyệt')
        sheet.max_row = 260
        profile, = reader['workbook_text_values'](sheet)
        self.assertTrue(profile['values_partial'])
        self.assertEqual(profile['sampled_through_row'], 200)
        self.assertFalse(any(value['text_truncated'] for value in profile['values']))

    def test_workbook_profiles_inline_notes_without_combining_opposite_meanings(self):
        reader = {'__name__': 'test_reader'}
        exec(READER_PROGRAM, reader)
        rows = [('R7 (7)', 'A-82 (đã rút), A-99 (không rút)'),
                ('R6', 'A-14 (đã rút)')]
        worksheet = SimpleNamespace(title='Orders', max_row=2, max_column=2,
                                    iter_rows=Mock(return_value=iter(rows)))
        profile = reader['workbook_embedded_notes']([worksheet])
        self.assertFalse(profile['partial'])
        self.assertEqual(profile['values'], [
            {'text': 'đã rút', 'sheet': 'Orders', 'row': 1, 'column': 2, 'count': 2},
            {'text': 'không rút', 'sheet': 'Orders', 'row': 1, 'column': 2, 'count': 1},
        ])

    def test_screen_text_uses_native_pixel_coordinates(self):
        reader = {'__name__': 'test_reader'}
        exec(READER_PROGRAM, reader)
        tsv = ('block_num\tpar_num\tline_num\tleft\ttop\twidth\theight\tconf\ttext\n'
               '1\t1\t1\t230\t742\t30\t20\t90\tNext\n'
               '1\t1\t1\t267\t744\t28\t18\t91\tpage\n'
               '2\t1\t1\t30\t60\t8\t8\t12\tNoise\n')

        self.assertEqual(reader['screen_label_positions'](tsv), [
            {'text': 'Next page', 'center': [262, 752]},
        ])

    def test_pdf_page_range_stops_at_end_and_reports_next_page(self):
        reader = {"__name__": "test_reader"}
        exec(READER_PROGRAM, reader)
        reader["execute"] = Mock(side_effect=["Pages: 5\n", "Page 2\fPage 3\f"])

        result = reader["read_document"](Path("guide.pdf"), page=2, max_pages=2)

        self.assertEqual(result["end_page"], 3)
        self.assertEqual(result["next_page"], 4)
        self.assertEqual(result["next_args"]["page"], 4)
        self.assertEqual(reader["execute"].call_args.args[0][:5], ["pdftotext", "-f", "2", "-l", "3"])

    def test_pdf_line_cursor_preserves_the_page_range(self):
        reader = {"__name__": "test_reader"}
        exec(READER_PROGRAM, reader)
        reader["execute"] = Mock(side_effect=["Pages: 5\n", "Page 2\nMore\fPage 3\f"])

        result = reader["read_document"](Path("guide.pdf"), page=2, max_pages=2, max_lines=1)

        self.assertEqual(result["next_args"], {
            "page": 2, "max_pages": 2, "start_line": 2, "max_lines": 1, "ocr": False, "language": "vie+eng",
        })
