import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import app

class LayoutTests(unittest.TestCase):
    def test_grid_capacity(self):
        self.assertEqual(app.TOTAL_CELLS, 1377)
        self.assertEqual(app.TOTAL_ROWS, 81)

    def test_first_line_indent(self):
        rows = app.make_layout_rows("", "这是正文", indent=2)
        self.assertEqual(rows[0].cells[:2], ["", ""])
        self.assertEqual("".join(rows[0].cells[2:]), "这是正文")

    def test_paragraph_gap(self):
        rows = app.make_layout_rows("", "甲\n乙", paragraph_gap=1)
        self.assertEqual(rows[1].kind, "blank")

    def test_overflow_reported(self):
        rows, info = app.make_composition_rows("", "甲" * (app.TOTAL_ROWS * app.COLS + 1), "", {})
        self.assertTrue(info["overflow"])
        self.assertGreater(len(rows), app.TOTAL_ROWS)

    def test_pdf_export_smoke(self):
        font = app.find_chinese_font()
        if not font:
            self.skipTest("No supported Chinese font installed in this environment")
        options = {
            "indent": 2, "paragraph_gap": 1, "body_align": "左对齐",
            "title_align": "居中", "font_size": 12.5, "gray": 0.72,
            "critique_mode": "格内黑字", "critique_placement": "正文后留空",
            "critique_gap": 2, "critique_font_size": 10.0, "critique_align": "左对齐",
        }
        pdf_bytes, info = app.make_pdf_bytes("测试标题", "第一段正文。\n第二段正文。", options, "", font)
        import fitz
        doc = fitz.open(stream=pdf_bytes, filetype="pdf")
        try:
            self.assertEqual(doc.page_count, 1)
            self.assertGreater(len(doc[0].get_fonts(full=True)), 0)
            self.assertFalse(info["overflow"])
        finally:
            doc.close()

if __name__ == "__main__":
    unittest.main()
