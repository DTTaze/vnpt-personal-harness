import unittest
from pathlib import Path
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
