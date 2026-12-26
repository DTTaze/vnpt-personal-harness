import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

from personal_harness.container_reader import READER_PROGRAM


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
        self.assertEqual([(item['text'], item['row'], item['count']) for item in profile['values']],
                         [('Đã xử lý', 4, 2), ('Chưa xử lý', 5, 1)])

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
