# -*- coding: utf-8 -*-
"""作文描摹工作台 - 实时预览、段落排版与答题卡 PDF 导出。

基于更新模板的固定网格：每栏 17 格 × 27 行，共三栏、1377 格。
模板 PDF 本身作为底图，程序仅叠加文字，不重绘网格。
"""
from __future__ import annotations

import json
import math
import os
import sys
import tempfile
import traceback
from dataclasses import dataclass
from pathlib import Path
from typing import Optional
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

try:
    import fitz  # PyMuPDF
    from PIL import Image, ImageTk
except ImportError as exc:  # friendly message if launched before dependencies installed
    raise SystemExit(
        "缺少程序依赖。请运行“启动程序.bat”自动安装，或执行：\n"
        "python -m pip install -r requirements.txt\n\n"
        f"原始错误：{exc}"
    )

APP_TITLE = "作文描摹工作台"
APP_VERSION = "1.2.4"
DEVELOPER_NAME = "旷淡"
TEMPLATE_NAME = "答题卡模板.pdf"

# Exact grid coordinates from the current approved vector template, in PDF points.
PAGE_WIDTH = 841.8900146484375
PAGE_HEIGHT = 589.322998046875
GRID_X_STARTS = (13.4702396393, 290.452, 569.1176)
GRID_TOP = 37.9887084961
CELL_WIDTH = 15.352111799
CELL_HEIGHT = 18.926934433  # vertical pitch between rows, including the white gap
CELL_DRAW_HEIGHT = 15.352111799  # actual square cell height; row gap is not part of the cell
COLS = 17
ROWS_PER_COLUMN = 27
COLUMN_COUNT = 3
TOTAL_ROWS = ROWS_PER_COLUMN * COLUMN_COUNT
TOTAL_CELLS = COLS * TOTAL_ROWS
DEFAULT_FONT_SIZE = 12.5
DEFAULT_TEXT_GRAY = 0.68

BG = "#f3f5f9"
SURFACE = "#ffffff"
SURFACE_SOFT = "#f8f9fc"
TEXT = "#202838"
MUTED = "#687386"
ACCENT = "#4966d8"
ACCENT_DARK = "#344db5"
BORDER = "#e0e5ef"
SUCCESS = "#217a58"
DANGER = "#b83b4b"


def resource_path(filename: str) -> Path:
    bundle_dir = getattr(sys, "_MEIPASS", None)
    base = Path(bundle_dir) if bundle_dir else Path(__file__).resolve().parent
    candidate = base / filename
    if candidate.is_file():
        return candidate
    # The EXE builder embeds this PDF under an ASCII-only name so Windows CMD
    # encoding cannot corrupt the --add-data argument. Keep the original Chinese
    # name for normal source runs and transparently fall back inside the bundle.
    if filename == TEMPLATE_NAME:
        for alternative in ("answer_template.pdf", "答题卡模板.pdf"):
            fallback = base / alternative
            if fallback.is_file():
                return fallback
    return candidate


def find_chinese_font() -> Optional[Path]:
    """Use a font already installed on the user's system; do not bundle fonts."""
    windir = os.environ.get("WINDIR", r"C:\Windows")
    candidates = [
        Path(windir) / "Fonts" / "simkai.ttf",
        Path(windir) / "Fonts" / "simkai.ttc",
        Path(windir) / "Fonts" / "KaiTi.ttf",
        Path(windir) / "Fonts" / "simsun.ttc",
        Path(windir) / "Fonts" / "msyh.ttc",
        Path("/usr/share/fonts/truetype/arphic-gkai00mp/gkai00mp.ttf"),
        Path("/usr/share/fonts/truetype/wqy/wqy-microhei.ttc"),
        Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"),
    ]
    for candidate in candidates:
        if candidate.is_file():
            try:
                # Validate the font instead of assuming every existing file is readable.
                fitz.Font(fontfile=str(candidate))
                return candidate
            except Exception:
                continue
    return None


@dataclass
class PlacedRow:
    cells: list[str]
    kind: str = "body"  # title / body / blank / critique / critique_box_start / critique_box_cont
    note_text: str = ""
    note_rows: int = 0
    note_mode: str = ""


def split_paragraphs(body: str) -> list[str]:
    """Treat each non-empty editor line as a paragraph; long paragraphs auto-wrap."""
    normalized = body.replace("\r\n", "\n").replace("\r", "\n")
    result = []
    for line in normalized.split("\n"):
        # A pasted blank line does not add a second blank row; paragraph spacing is controlled separately.
        paragraph = line.strip()
        if paragraph:
            result.append(paragraph)
    return result


def _filled_row(text: str, start_cell: int = 0, kind: str = "body") -> PlacedRow:
    cells = [""] * COLS
    for i, ch in enumerate(text):
        target = start_cell + i
        if 0 <= target < COLS:
            cells[target] = ch
    return PlacedRow(cells, kind)


def make_layout_rows(
    title: str,
    body: str,
    indent: int = 2,
    paragraph_gap: int = 0,
    body_align: str = "左对齐",
    title_align: str = "居中",
) -> list[PlacedRow]:
    """Generate reading-order rows that flow top-to-bottom, then left-to-right columns."""
    rows: list[PlacedRow] = []

    title = title.strip()
    if title:
        title_chunks = [title[i:i + COLS] for i in range(0, len(title), COLS)]
        for chunk in title_chunks:
            if title_align == "左对齐":
                start = 0
            else:
                start = max(0, (COLS - len(chunk)) // 2)
            rows.append(_filled_row(chunk, start, "title"))

    paragraphs = split_paragraphs(body)
    for p_index, paragraph in enumerate(paragraphs):
        if p_index and paragraph_gap:
            rows.extend(PlacedRow([""] * COLS, "blank") for _ in range(paragraph_gap))

        chars = list(paragraph)
        if body_align == "居中":
            # Center every wrapped row; indent is intentionally not applied in center mode.
            for start in range(0, len(chars), COLS):
                chunk = "".join(chars[start:start + COLS])
                offset = max(0, (COLS - len(chunk)) // 2)
                rows.append(_filled_row(chunk, offset, "body"))
            continue

        # Left-aligned paragraphs: reserve cells on first row for first-line indent.
        pos = 0
        first_line = True
        while pos < len(chars):
            prefix = min(max(int(indent), 0), COLS - 1) if first_line else 0
            available = COLS - prefix
            chunk = "".join(chars[pos:pos + available])
            rows.append(_filled_row(chunk, prefix, "body"))
            pos += len(chunk)
            first_line = False

    return rows


def make_critique_grid_rows(text: str, align: str = "左对齐") -> list[PlacedRow]:
    """Format the independent black critique text into grid-sized rows."""
    rows: list[PlacedRow] = []
    paragraphs = split_paragraphs(text)
    for p_index, paragraph in enumerate(paragraphs):
        chars = list(paragraph)
        for pos in range(0, len(chars), COLS):
            chunk = "".join(chars[pos:pos + COLS])
            offset = max(0, (COLS - len(chunk)) // 2) if align == "居中" else 0
            rows.append(_filled_row(chunk, offset, "critique"))
        if p_index < len(paragraphs) - 1:
            rows.append(PlacedRow([""] * COLS, "blank"))
    return rows


def estimate_critique_box_rows(text: str, font_size: float, mode: str) -> int:
    """Estimate how many grid rows an overlay note needs; the box spans one column."""
    width = COLS * CELL_WIDTH - 22
    chars_per_line = max(7, int(width / max(font_size * 1.02, 1)))
    wrapped_lines = 0
    paragraphs = (text or "").replace("\r\n", "\n").replace("\r", "\n").split("\n")
    for paragraph in paragraphs:
        paragraph = paragraph.strip()
        if not paragraph:
            wrapped_lines += 1
        else:
            wrapped_lines += max(1, (len(paragraph) + chars_per_line - 1) // chars_per_line)
    # Header, inner padding and breathing room are included in the reserved height.
    title_height = font_size * (1.8 if mode == "点评卡片（推荐）" else 1.6)
    total_height = 18 + title_height + max(1, wrapped_lines) * font_size * 1.42 + 10
    return max(3, min(ROWS_PER_COLUMN, int((total_height + CELL_HEIGHT - 1) // CELL_HEIGHT)))


def make_composition_rows(title: str, body: str, critique: str, options: dict) -> tuple[list[PlacedRow], dict]:
    """Build the essay plus an independent critique block and report capacity conflicts."""
    base_rows = make_layout_rows(
        title, body, int(options.get("indent", 2)), int(options.get("paragraph_gap", 0)),
        options.get("body_align", "左对齐"), options.get("title_align", "居中"),
    )
    critique = (critique or "").strip()
    info = {
        "body_rows": len(base_rows), "critique_rows": 0, "needed_rows": len(base_rows),
        "conflict": False, "overflow": False,
        "chars": len(title.strip()) + sum(len(p) for p in split_paragraphs(body)) + len(critique),
    }
    if not critique:
        info["overflow"] = len(base_rows) > TOTAL_ROWS
        return base_rows, info

    mode = options.get("critique_mode", "格内黑字")
    placement = options.get("critique_placement", "正文后留空")
    gap_rows = max(0, min(5, int(options.get("critique_gap", 2))))
    critique_font_size = float(options.get("critique_font_size", 10.0))
    critique_align = options.get("critique_align", "左对齐")
    is_grid = mode == "格内黑字"

    if is_grid:
        note_rows = make_critique_grid_rows(critique, critique_align)
        span = len(note_rows)
    else:
        span = estimate_critique_box_rows(critique, critique_font_size, mode)
        note_rows = []
    info["critique_rows"] = span

    if placement == "最后一行贴近页底":
        start = TOTAL_ROWS - span
        if len(base_rows) > start:
            info["conflict"] = True
            info["needed_rows"] = max(len(base_rows), TOTAL_ROWS)
            info["overflow"] = len(base_rows) > TOTAL_ROWS
            return base_rows[:TOTAL_ROWS], info
        result = list(base_rows)
        result.extend(PlacedRow([""] * COLS, "blank") for _ in range(start - len(result)))
        if is_grid:
            result.extend(note_rows)
        else:
            result.append(PlacedRow([""] * COLS, "critique_box_start", critique, span, mode))
            result.extend(PlacedRow([""] * COLS, "critique_box_cont") for _ in range(span - 1))
        info["needed_rows"] = TOTAL_ROWS
    else:
        result = list(base_rows)
        result.extend(PlacedRow([""] * COLS, "blank") for _ in range(gap_rows))
        if is_grid:
            result.extend(note_rows)
        else:
            # A box must fit within one column. If it would cross a column boundary,
            # move the box to the next column's first row rather than clipping it.
            row_in_column = len(result) % ROWS_PER_COLUMN
            if row_in_column + span > ROWS_PER_COLUMN:
                pad = ROWS_PER_COLUMN - row_in_column
                result.extend(PlacedRow([""] * COLS, "blank") for _ in range(pad))
            result.append(PlacedRow([""] * COLS, "critique_box_start", critique, span, mode))
            result.extend(PlacedRow([""] * COLS, "critique_box_cont") for _ in range(span - 1))
        info["needed_rows"] = len(result)

    info["overflow"] = info["needed_rows"] > TOTAL_ROWS
    return result, info


def draw_critique_box(page: fitz.Page, overall_row: int, row: PlacedRow,
                      font_path: Path, font_size: float, align: str) -> None:
    """Draw a black-text note/card over a reserved rectangular portion of the grid."""
    col = overall_row // ROWS_PER_COLUMN
    row_in_col = overall_row % ROWS_PER_COLUMN
    x0 = GRID_X_STARTS[col] + 1.4
    y0 = GRID_TOP + row_in_col * CELL_HEIGHT + 1.4
    x1 = GRID_X_STARTS[col] + COLS * CELL_WIDTH - 1.4
    y1 = GRID_TOP + (row_in_col + row.note_rows) * CELL_HEIGHT - 1.4
    rect = fitz.Rect(x0, y0, x1, y1)

    if row.note_mode == "便利贴（遮盖格线）":
        fill = (1.0, 0.975, 0.79)
        border = (0.82, 0.68, 0.28)
        accent = (0.60, 0.43, 0.12)
    else:
        fill = (0.985, 0.99, 1.0)
        border = (0.58, 0.66, 0.82)
        accent = (0.24, 0.34, 0.57)
    page.draw_rect(rect, color=border, fill=fill, width=0.8, overlay=True)

    font_name = "TraceChineseFont"
    header_size = max(7.5, min(11.5, font_size + 0.5))
    text_x = x0 + 8
    header_y = y0 + 8 + header_size
    page.insert_text((text_x, header_y), "范文点评", fontname=font_name,
                     fontsize=header_size, color=(0, 0, 0), overlay=True)
    if row.note_mode == "点评卡片（推荐）":
        line_y = header_y + 5
        page.draw_line((x0 + 7, line_y), (x1 - 7, line_y), color=accent, width=0.8, overlay=True)
        body_y = line_y + 5
    else:
        body_y = header_y + 5
    body_rect = fitz.Rect(x0 + 8, body_y, x1 - 8, y1 - 6)
    body_text = row.note_text.strip()
    # Retry at progressively smaller sizes if the user entered a long evaluation.
    current_size = float(font_size)
    while current_size >= 6:
        spare = page.insert_textbox(body_rect, body_text, fontname=font_name,
                                    fontsize=current_size, color=(0, 0, 0),
                                    align=fitz.TEXT_ALIGN_CENTER if align == "居中" else fitz.TEXT_ALIGN_LEFT,
                                    lineheight=1.25, overlay=True)
        if spare >= 0:
            break
        current_size -= 0.5


def get_layout_stats(title: str, body: str, indent: int, paragraph_gap: int,
                     body_align: str, title_align: str) -> tuple[list[PlacedRow], int, int]:
    rows = make_layout_rows(title, body, indent, paragraph_gap, body_align, title_align)
    chars = len(title.strip()) + sum(len(p) for p in split_paragraphs(body))
    return rows, chars, len(rows)


def _font_metrics(font_path: Path):
    font = fitz.Font(fontfile=str(font_path))
    return font


def draw_rows_on_page(
    page: fitz.Page,
    rows: list[PlacedRow],
    font_path: Path,
    font_size: float = DEFAULT_FONT_SIZE,
    gray: float = DEFAULT_TEXT_GRAY,
    critique_font_size: float = 10.0,
    critique_align: str = "左对齐",
) -> None:
    """Stamp essay glyphs and independent all-black critique on top of the template."""
    font_name = "TraceChineseFont"
    page.insert_font(fontname=font_name, fontfile=str(font_path))
    font = _font_metrics(font_path)
    for overall_row, row in enumerate(rows[:TOTAL_ROWS]):
        if row.kind == "critique_box_start":
            draw_critique_box(page, overall_row, row, font_path, critique_font_size, critique_align)
            continue
        if row.kind == "critique_box_cont":
            continue
        column_index = overall_row // ROWS_PER_COLUMN
        row_in_column = overall_row % ROWS_PER_COLUMN
        x_start = GRID_X_STARTS[column_index]
        cell_center_y = GRID_TOP + row_in_column * CELL_HEIGHT + CELL_DRAW_HEIGHT / 2
        size = critique_font_size if row.kind == "critique" else font_size
        color_value = 0.0 if row.kind == "critique" else gray
        baseline = cell_center_y + (font.ascender + font.descender) * size / 2
        for cell_index, char in enumerate(row.cells):
            if not char or char.isspace():
                continue
            center_x = x_start + (cell_index + 0.5) * CELL_WIDTH
            width = font.text_length(char, fontsize=size)
            page.insert_text(
                (center_x - width / 2, baseline), char,
                fontname=font_name, fontsize=size,
                color=(color_value, color_value, color_value), overlay=True,
            )


def make_pdf_bytes(title: str, body: str, options: dict, critique: str,
                   font_path: Path) -> tuple[bytes, dict]:
    template = resource_path(TEMPLATE_NAME)
    if not template.is_file():
        raise FileNotFoundError(f"找不到答题卡模板：{template}")
    if not font_path or not font_path.is_file():
        raise FileNotFoundError("找不到可用的中文字体，请在程序中选择字体文件。")
    rows, info = make_composition_rows(title, body, critique, options)
    if info["conflict"]:
        raise ValueError("点评区选择了贴近页底，但正文已经占用其位置。请减少正文，或改为‘正文后留空’。")
    if info["overflow"] or len(rows) > TOTAL_ROWS:
        raise ValueError(f"当前内容需要 {len(rows)} 行，模板最多容纳 {TOTAL_ROWS} 行（17×27×3）。")
    source = fitz.open(template)
    try:
        page = source[0]
        draw_rows_on_page(page, rows, font_path,
                          float(options.get("font_size", DEFAULT_FONT_SIZE)),
                          float(options.get("gray", DEFAULT_TEXT_GRAY)),
                          float(options.get("critique_font_size", 10.0)),
                          options.get("critique_align", "左对齐"))
        return source.tobytes(garbage=3, deflate=True), info
    finally:
        source.close()


def export_pdf(title: str, body: str, critique: str, options: dict,
               font_path: Path, out_path: Path) -> tuple[int, int]:
    pdf_bytes, info = make_pdf_bytes(title, body, options, critique, font_path)
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    # Atomic replacement keeps an existing PDF intact if writing is interrupted.
    with tempfile.NamedTemporaryFile("wb", dir=out_path.parent,
                                     prefix=f".{out_path.name}.", suffix=".tmp",
                                     delete=False) as handle:
        temp_name = handle.name
        handle.write(pdf_bytes)
        handle.flush()
        os.fsync(handle.fileno())
    try:
        os.replace(temp_name, out_path)
    finally:
        if os.path.exists(temp_name):
            os.unlink(temp_name)
    return info["chars"], info["needed_rows"]


class EssayTraceApp:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title(f"{APP_TITLE}  |  v{APP_VERSION}")
        self.root.geometry("1240x820")
        self.root.minsize(1040, 660)
        self.root.configure(bg=BG)
        self.font_path = find_chinese_font()
        self.current_project: Optional[Path] = None
        self.last_pdf_path: Optional[Path] = None
        self._preview_after_id = None
        self._preview_image = None
        self._page_pil: Optional[Image.Image] = None
        self._last_render_error = None

        self.title_var = tk.StringVar()
        self.indent_var = tk.StringVar(value="2 格")
        self.gap_var = tk.StringVar(value="不空行")
        self.body_align_var = tk.StringVar(value="左对齐")
        self.title_align_var = tk.StringVar(value="居中")
        self.font_size_var = tk.StringVar(value="12.5")
        self.gray_var = tk.StringVar(value="浅灰")
        self.critique_mode_var = tk.StringVar(value="点评卡片（推荐）")
        self.critique_placement_var = tk.StringVar(value="正文后留空")
        self.critique_gap_var = tk.StringVar(value="2 行")
        self.critique_font_size_var = tk.StringVar(value="10.0")
        self.critique_align_var = tk.StringVar(value="左对齐")
        self.zoom_var = tk.StringVar(value="适合窗口")
        self.status_var = tk.StringVar(value="准备就绪")
        self.stats_var = tk.StringVar(value="0 字 · 0 / 81 行 · 1377 格容量")
        self._composition_info = {"conflict": False, "overflow": False, "needed_rows": 0, "chars": 0}
        self.font_label_var = tk.StringVar(value=self.font_path.name if self.font_path else "未选择字体")

        self._configure_styles()
        self._build_ui()
        self._bind_events()
        self.schedule_preview()

    def _configure_styles(self):
        style = ttk.Style()
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        style.configure("App.TFrame", background=BG)
        style.configure("Card.TFrame", background=SURFACE)
        style.configure("Soft.TFrame", background=SURFACE_SOFT)
        style.configure("Title.TLabel", background=BG, foreground=TEXT, font=("Segoe UI", 19, "bold"))
        style.configure("Subtitle.TLabel", background=BG, foreground=MUTED, font=("Segoe UI", 9))
        style.configure("CardTitle.TLabel", background=SURFACE, foreground=TEXT, font=("Segoe UI", 11, "bold"))
        style.configure("Muted.TLabel", background=SURFACE, foreground=MUTED, font=("Segoe UI", 9))
        style.configure("Field.TLabel", background=SURFACE, foreground=TEXT, font=("Segoe UI", 9, "bold"))
        style.configure("Status.TLabel", background=BG, foreground=MUTED, font=("Segoe UI", 9))
        style.configure("Accent.TButton", font=("Segoe UI", 10, "bold"), padding=(13, 8),
                        background=ACCENT, foreground="#ffffff", borderwidth=0)
        style.map("Accent.TButton", background=[("active", ACCENT_DARK), ("pressed", ACCENT_DARK)])
        style.configure("Secondary.TButton", font=("Segoe UI", 9), padding=(10, 7),
                        background="#eef1f8", foreground=TEXT, borderwidth=0)
        style.map("Secondary.TButton", background=[("active", "#e3e8f5")])
        style.configure("TCombobox", padding=5, arrowsize=12, fieldbackground="#ffffff", background="#eef1f8", foreground=TEXT)
        style.configure("TEntry", padding=7)

    def _build_ui(self):
        # Header
        header = ttk.Frame(self.root, style="App.TFrame", padding=(22, 17, 22, 11))
        header.pack(fill="x")
        header_left = ttk.Frame(header, style="App.TFrame")
        header_left.pack(side="left", fill="x", expand=True)
        ttk.Label(header_left, text="作文描摹工作台", style="Title.TLabel").pack(anchor="w")
        ttk.Label(header_left, text="排版可控 · 实时预览 · 一键导出描摹 PDF", style="Subtitle.TLabel").pack(anchor="w", pady=(3, 0))
        ttk.Button(header, text="关于软件", style="Secondary.TButton", command=self.show_about).pack(side="right", padx=(8, 0))
        ttk.Button(header, text="选择字体", style="Secondary.TButton", command=self.choose_font).pack(side="right", padx=(8, 0))

        # Main split workspace
        main = ttk.Panedwindow(self.root, orient="horizontal")
        self._main_paned = main
        self._initial_sash_set = False
        left = ttk.Frame(main, style="App.TFrame", width=520)
        right = ttk.Frame(main, style="App.TFrame", width=850)
        # Equal weights prevent some Windows/Tk themes from letting the preview
        # consume nearly all spare width. The sash is positioned only after the
        # Panedwindow has a real mapped size.
        main.add(left, weight=1)
        main.add(right, weight=1)

        # Left: editor card
        edit_card = ttk.Frame(left, style="Card.TFrame", padding=17)
        edit_card.pack(fill="both", expand=True, padx=(0, 7))
        ttk.Label(edit_card, text="内容编辑", style="CardTitle.TLabel").pack(anchor="w")
        ttk.Label(edit_card, text="标题与正文分开编辑；正文每个非空行视为一个段落。", style="Muted.TLabel").pack(anchor="w", pady=(4, 14))

        # Two independent editors: the essay is gray and grid-traced; the critique is separate and pure black.
        self.editor_notebook = ttk.Notebook(edit_card)
        self.editor_notebook.pack(fill="both", expand=True)
        body_tab = ttk.Frame(self.editor_notebook, style="Card.TFrame", padding=(8, 9, 8, 6))
        critique_tab = ttk.Frame(self.editor_notebook, style="Card.TFrame", padding=(8, 9, 8, 6))
        self.editor_notebook.add(body_tab, text="作文正文（浅灰描摹）")
        self.editor_notebook.add(critique_tab, text="范文点评（纯黑）")

        # Essay-only title and trace-format controls live inside the essay tab,
        # leaving enough vertical room for the separate critique text box.
        ttk.Label(body_tab, text="作文标题", style="Field.TLabel").pack(anchor="w", pady=(0, 4))
        self.title_entry = ttk.Entry(body_tab, textvariable=self.title_var, font=("Microsoft YaHei UI", 11))
        self.title_entry.pack(fill="x", pady=(0, 7))
        settings_header = ttk.Frame(body_tab, style="Card.TFrame")
        settings_header.pack(fill="x", pady=(0, 3))
        ttk.Label(settings_header, text="正文描摹设置", style="CardTitle.TLabel").pack(side="left")
        self._pill_label(settings_header, "17 格 × 27 行 / 栏").pack(side="right")
        settings = ttk.Frame(body_tab, style="Card.TFrame")
        settings.pack(fill="x", pady=(0, 6))
        self._add_field(settings, "标题对齐", self.title_align_var, ["居中", "左对齐"], 0, 0)
        self._add_field(settings, "正文对齐", self.body_align_var, ["左对齐", "居中"], 0, 1)
        self._add_field(settings, "首行缩进", self.indent_var, ["0 格", "1 格", "2 格", "3 格"], 0, 2)
        self._add_field(settings, "段落间距", self.gap_var, ["不空行", "空 1 行", "空 2 行"], 1, 0)
        self._add_field(settings, "字体大小", self.font_size_var, ["10.0", "10.5", "11.0", "11.5", "12.0", "12.5", "13.0", "13.5", "14.0"], 1, 1)
        self._add_field(settings, "文字颜色", self.gray_var, ["浅灰", "中灰", "深灰"], 1, 2)

        text_header = ttk.Frame(body_tab, style="Card.TFrame")
        text_header.pack(fill="x", pady=(0, 6))
        ttk.Label(text_header, text="作文正文", style="CardTitle.TLabel").pack(side="left")
        ttk.Label(text_header, text="Enter 分段 · 超长段落自动换行", style="Muted.TLabel").pack(side="right")

        text_frame = ttk.Frame(body_tab, style="Card.TFrame")
        text_frame.pack(fill="both", expand=True)
        self.body_text = tk.Text(
            text_frame, wrap="word", undo=True, font=("Microsoft YaHei UI", 11),
            padx=12, pady=10, relief="flat", borderwidth=0, bg="#fbfcff", fg=TEXT,
            insertbackground=ACCENT, selectbackground="#dce4ff", spacing1=2, spacing3=4,
        )
        yscroll = ttk.Scrollbar(text_frame, orient="vertical", command=self.body_text.yview)
        self.body_text.configure(yscrollcommand=yscroll.set)
        self.body_text.pack(side="left", fill="both", expand=True)
        yscroll.pack(side="right", fill="y")

        ttk.Label(critique_tab, text="独立点评区", style="CardTitle.TLabel").pack(anchor="w")
        ttk.Label(
            critique_tab,
            text="这里用于范文评价或教师批注。文字始终纯黑，字号、排版和正文描摹互不影响。",
            style="Muted.TLabel", wraplength=440, justify="left",
        ).pack(anchor="w", pady=(4, 8))
        critique_controls = ttk.Frame(critique_tab, style="Card.TFrame")
        critique_controls.pack(fill="x", pady=(0, 5))
        self._add_field(critique_controls, "呈现方式", self.critique_mode_var,
                        ["格内黑字", "便利贴（遮盖格线）", "点评卡片（推荐）"], 0, 0)
        self._add_field(critique_controls, "点评位置", self.critique_placement_var,
                        ["正文后留空", "最后一行贴近页底"], 0, 1)
        self._add_field(critique_controls, "正文后空行", self.critique_gap_var,
                        ["0 行", "1 行", "2 行", "3 行", "4 行", "5 行"], 1, 0)
        self._add_field(critique_controls, "点评字号", self.critique_font_size_var,
                        ["8.0", "9.0", "10.0", "11.0", "12.0", "13.0", "14.0"], 1, 1)
        self._add_field(critique_controls, "点评对齐", self.critique_align_var,
                        ["左对齐", "居中"], 1, 2)

        critique_text_frame = ttk.Frame(critique_tab, style="Card.TFrame")
        critique_text_frame.pack(fill="both", expand=True, pady=(3, 0))
        self.critique_text = tk.Text(
            critique_text_frame, wrap="word", undo=True, font=("Microsoft YaHei UI", 10),
            padx=12, pady=10, relief="flat", borderwidth=0, bg="#fffdf4", fg="#111111",
            insertbackground=ACCENT, selectbackground="#dce4ff", spacing1=2, spacing3=4,
        )
        critique_scroll = ttk.Scrollbar(critique_text_frame, orient="vertical", command=self.critique_text.yview)
        self.critique_text.configure(yscrollcommand=critique_scroll.set)
        self.critique_text.pack(side="left", fill="both", expand=True)
        critique_scroll.pack(side="right", fill="y")
        ttk.Button(critique_tab, text="清空点评", style="Secondary.TButton", command=self.clear_critique).pack(anchor="e", pady=(6, 0))

        self.title_var.set("在平凡中看见成长")
        sample_paragraphs = [
            "成长不只发生在耀眼的时刻，也藏在一次次认真面对问题的过程中。遇到困难时，先停下来思考，再把问题拆成可以完成的小步骤，往往比急着放弃更有帮助。",
            "日常的努力不一定立刻看见结果，但练习、订正与反思会逐渐积累成真正的能力。把眼前的小事做好，就是在为下一次挑战准备底气。",
            "因此，我们不必要求自己一下子做到完美，而应在每次尝试后看见问题、及时调整。成长不是突然发生的奇迹，而是普通日子里的认真与坚持。",
        ]
        self.body_text.insert("1.0", "\n".join(sample_paragraphs))
        self.body_text.edit_modified(False)
        self.critique_text.insert(
            "1.0",
            "优点：文章围绕成长展开，结构清楚，表达自然，能从日常学习中提炼观点。\n"
            "建议：可以增加一处更具体的经历，让论述更有画面感；部分抽象词语也可适当换成细节。",
        )
        self.critique_text.edit_modified(False)

        edit_actions = ttk.Frame(edit_card, style="Card.TFrame")
        edit_actions.pack(fill="x", pady=(13, 0))
        ttk.Button(edit_actions, text="导入 TXT", style="Secondary.TButton", command=self.import_txt).pack(side="left")
        ttk.Button(edit_actions, text="清空正文", style="Secondary.TButton", command=self.clear_body).pack(side="left", padx=(7, 0))
        ttk.Button(edit_actions, text="保存项目", style="Secondary.TButton", command=self.save_project).pack(side="left", padx=(7, 0))
        ttk.Button(edit_actions, text="打开项目", style="Secondary.TButton", command=self.open_project).pack(side="left", padx=(7, 0))

        # Right: preview card
        preview_card = ttk.Frame(right, style="Card.TFrame", padding=15)
        preview_card.pack(fill="both", expand=True, padx=(7, 0))
        preview_header = ttk.Frame(preview_card, style="Card.TFrame")
        preview_header.pack(fill="x", pady=(0, 9))
        header_titles = ttk.Frame(preview_header, style="Card.TFrame")
        header_titles.pack(side="left", fill="x", expand=True)
        ttk.Label(header_titles, text="实时答题卡预览", style="CardTitle.TLabel").pack(anchor="w")
        ttk.Label(header_titles, text="与导出 PDF 使用同一套排版坐标", style="Muted.TLabel").pack(anchor="w", pady=(3, 0))
        zoom = ttk.Combobox(preview_header, textvariable=self.zoom_var, values=["适合窗口", "75%", "100%", "125%"], width=10, state="readonly")
        zoom.pack(side="right", padx=(8, 0))
        zoom.bind("<<ComboboxSelected>>", lambda _e: self._display_page())

        canvas_frame = ttk.Frame(preview_card, style="Soft.TFrame")
        canvas_frame.pack(fill="both", expand=True)
        self.preview_canvas = tk.Canvas(canvas_frame, bg="#e9edf4", highlightthickness=0, bd=0)
        vbar = ttk.Scrollbar(canvas_frame, orient="vertical", command=self.preview_canvas.yview)
        hbar = ttk.Scrollbar(canvas_frame, orient="horizontal", command=self.preview_canvas.xview)
        self.preview_canvas.configure(yscrollcommand=vbar.set, xscrollcommand=hbar.set)
        self.preview_canvas.grid(row=0, column=0, sticky="nsew")
        vbar.grid(row=0, column=1, sticky="ns")
        hbar.grid(row=1, column=0, sticky="ew")
        canvas_frame.rowconfigure(0, weight=1)
        canvas_frame.columnconfigure(0, weight=1)
        self.preview_canvas.bind("<Configure>", lambda _e: self._display_page())

        bottom_actions = ttk.Frame(self.root, style="App.TFrame", padding=(20, 0, 20, 12))
        self.export_button = ttk.Button(bottom_actions, text="导出 PDF", style="Accent.TButton", command=self.export_dialog)
        self.export_button.pack(side="right")
        ttk.Button(bottom_actions, text="刷新预览", style="Secondary.TButton", command=self.refresh_preview).pack(side="right", padx=(0, 8))
        bottom_actions.pack(side="bottom", fill="x")

        footer = ttk.Frame(self.root, style="App.TFrame", padding=(22, 0, 22, 8))
        ttk.Label(footer, textvariable=self.status_var, style="Status.TLabel").pack(side="left")
        ttk.Label(footer, textvariable=self.stats_var, style="Status.TLabel").pack(side="right")
        footer.pack(side="bottom", fill="x")

        main.pack(fill="both", expand=True, padx=20, pady=(0, 10))
        main.bind("<Configure>", self._on_main_paned_configure, add="+")
        # Mapping and first preview rendering can affect initial geometry. Retry
        # after idle and at two short delays; once set, never override user drags.
        self.root.after_idle(self._set_initial_sash_position)
        self.root.after(350, self._set_initial_sash_position)
        self.root.after(900, self._set_initial_sash_position)
        self._status_message("编辑内容会自动更新右侧预览。")

    def _on_main_paned_configure(self, _event=None):
        if not self._initial_sash_set:
            self.root.after_idle(self._set_initial_sash_position)

    def _set_initial_sash_position(self):
        """Initialize the split after Tk has laid out both panes."""
        if self._initial_sash_set:
            return
        try:
            self.root.update_idletasks()
            width = self._main_paned.winfo_width()
            # Width 1 means Tk has not completed layout yet; retries will follow.
            if width < 760 or not self._main_paned.winfo_ismapped():
                return
            # Aim for ~45% editing area, retaining at least 520 px for preview.
            target = max(470, min(560, int(width * 0.45)))
            if width - target < 520:
                target = width - 520
            target = max(420, min(target, width - 420))
            self._main_paned.sashpos(0, target)
            self._initial_sash_set = True
        except tk.TclError:
            # The sash may not exist until both panes are mapped.
            return

    def _pill_label(self, parent, text):
        return tk.Label(parent, text=text, bg="#edf1ff", fg=ACCENT_DARK, font=("Segoe UI", 8, "bold"), padx=9, pady=4)

    def _add_field(self, parent, label, var, values, row, col):
        frame = ttk.Frame(parent, style="Card.TFrame")
        frame.grid(row=row, column=col, sticky="ew", padx=(0 if col == 0 else 10, 0), pady=(0, 7))
        ttk.Label(frame, text=label, style="Field.TLabel").pack(anchor="w", pady=(0, 4))
        combo = ttk.Combobox(frame, textvariable=var, values=values, state="readonly", width=14)
        combo.pack(fill="x")
        combo.bind("<<ComboboxSelected>>", self._on_format_changed)
        parent.columnconfigure(col, weight=1)

    def _bind_events(self):
        self.title_var.trace_add("write", lambda *_: self.schedule_preview())
        self.body_text.bind("<<Modified>>", self._on_body_modified)
        self.critique_text.bind("<<Modified>>", self._on_body_modified)
        self.body_text.edit_modified(False)
        self.critique_text.edit_modified(False)
        self.root.bind("<Control-o>", lambda _e: self.open_project())
        self.root.bind("<Control-s>", lambda _e: self.save_project())
        self.root.bind("<Control-e>", lambda _e: self.export_dialog())
        self.root.bind("<F1>", lambda _e: self.show_about())

    def _on_body_modified(self, event=None):
        widget = event.widget if event is not None and isinstance(event.widget, tk.Text) else self.body_text
        if widget.edit_modified():
            widget.edit_modified(False)
            self.schedule_preview()

    def _on_format_changed(self, _event=None):
        self.schedule_preview()

    def _status_message(self, message: str):
        self.status_var.set(message)

    def get_options(self) -> dict:
        indent_text = self.indent_var.get().split()[0]
        gap_map = {"不空行": 0, "空 1 行": 1, "空 2 行": 2}
        gray_map = {"浅灰": 0.72, "中灰": 0.58, "深灰": 0.42}
        try:
            size = float(self.font_size_var.get())
        except ValueError:
            size = DEFAULT_FONT_SIZE
        try:
            critique_size = float(self.critique_font_size_var.get())
        except ValueError:
            critique_size = 10.0
        critique_gap = int(self.critique_gap_var.get().split()[0]) if self.critique_gap_var.get() else 2
        return {
            "indent": int(indent_text),
            "paragraph_gap": gap_map.get(self.gap_var.get(), 0),
            "body_align": self.body_align_var.get(),
            "title_align": self.title_align_var.get(),
            "font_size": size,
            "gray": gray_map.get(self.gray_var.get(), DEFAULT_TEXT_GRAY),
            "critique_mode": self.critique_mode_var.get(),
            "critique_placement": self.critique_placement_var.get(),
            "critique_gap": critique_gap,
            "critique_font_size": critique_size,
            "critique_align": self.critique_align_var.get(),
        }

    def get_title_body(self) -> tuple[str, str]:
        return self.title_var.get(), self.body_text.get("1.0", "end-1c")

    def get_critique(self) -> str:
        return self.critique_text.get("1.0", "end-1c")

    def schedule_preview(self):
        title, body = self.get_title_body()
        critique = self.get_critique()
        options = self.get_options()
        rows, info = make_composition_rows(title, body, critique, options)
        self._composition_info = info
        count_label = f"{info['chars']} 字 · {info['needed_rows']} / {TOTAL_ROWS} 行 · 1377 格容量"
        if info["conflict"]:
            self.stats_var.set(count_label + " · 点评与正文重叠")
            self.export_button.state(["disabled"])
            self._status_message("点评选择了底部对齐，但正文占用了点评位置。请缩短正文或改为正文后排版。")
        elif info["overflow"] or len(rows) > TOTAL_ROWS:
            self.stats_var.set(count_label + " · 超出容量")
            self.export_button.state(["disabled"])
            self._status_message("正文与点评超出答题卡容量，请缩短内容或减少段落间距。")
        else:
            self.stats_var.set(count_label)
            self.export_button.state(["!disabled"])
            self._status_message("正在更新预览…")
        if self._preview_after_id:
            try:
                self.root.after_cancel(self._preview_after_id)
            except tk.TclError:
                pass
        self._preview_after_id = self.root.after(220, self.refresh_preview)

    def refresh_preview(self):
        self._preview_after_id = None
        if not self.font_path:
            self._page_pil = self._render_blank_template()
            self._display_page()
            self._status_message("尚未找到楷体字体，请点击‘选择字体’。")
            return
        try:
            title, body = self.get_title_body()
            critique = self.get_critique()
            options = self.get_options()
            rows, info = make_composition_rows(title, body, critique, options)
            if len(rows) > TOTAL_ROWS:
                rows = rows[:TOTAL_ROWS]
            template = fitz.open(resource_path(TEMPLATE_NAME))
            try:
                page = template[0]
                draw_rows_on_page(page, rows, self.font_path,
                                  options["font_size"], options["gray"],
                                  options["critique_font_size"], options["critique_align"])
                data = template.tobytes(garbage=2, deflate=True)
            finally:
                template.close()
            rendered = fitz.open(stream=data, filetype="pdf")
            try:
                pix = rendered[0].get_pixmap(matrix=fitz.Matrix(1.45, 1.45), alpha=False)
                self._page_pil = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
            finally:
                rendered.close()
            self._display_page()
            if info["conflict"]:
                self._status_message("预览显示正文；点评与正文重叠，请缩短正文或改为‘正文后留空’。")
            elif info["overflow"] or len(rows) > TOTAL_ROWS:
                self._status_message("预览已截到容量边界；请精简正文或点评后再导出。")
            else:
                self._status_message("预览已更新。")
        except Exception as exc:
            self._status_message(f"预览失败：{exc}")
            self._last_render_error = traceback.format_exc()

    def _render_blank_template(self) -> Image.Image:
        doc = fitz.open(resource_path(TEMPLATE_NAME))
        try:
            pix = doc[0].get_pixmap(matrix=fitz.Matrix(1.45, 1.45), alpha=False)
            return Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
        finally:
            doc.close()

    def _display_page(self):
        if self._page_pil is None or not hasattr(self, "preview_canvas"):
            return
        canvas = self.preview_canvas
        cw = max(canvas.winfo_width(), 100)
        ch = max(canvas.winfo_height(), 100)
        original_w, original_h = self._page_pil.size
        zoom = self.zoom_var.get()
        if zoom == "适合窗口":
            scale = min((cw - 28) / original_w, (ch - 28) / original_h)
            scale = max(0.05, scale)
        else:
            percent = int(zoom.rstrip("%")) / 100
            scale = percent * 0.9  # source raster is 145% of page-point size
        target_w = max(1, int(original_w * scale))
        target_h = max(1, int(original_h * scale))
        img = self._page_pil.resize((target_w, target_h), Image.Resampling.LANCZOS)
        self._preview_image = ImageTk.PhotoImage(img)
        canvas.delete("all")
        x = max(12, (cw - target_w) // 2) if target_w < cw - 24 else 12
        y = max(12, (ch - target_h) // 2) if target_h < ch - 24 else 12
        canvas.create_image(x, y, image=self._preview_image, anchor="nw")
        canvas.configure(scrollregion=(0, 0, max(cw, x + target_w + 12), max(ch, y + target_h + 12)))

    def import_txt(self):
        name = filedialog.askopenfilename(title="导入作文正文", filetypes=[("文本文件", "*.txt"), ("所有文件", "*.*")])
        if not name:
            return
        try:
            path = Path(name)
            try:
                content = path.read_text(encoding="utf-8-sig")
            except UnicodeDecodeError:
                content = path.read_text(encoding="gb18030")
            self.body_text.delete("1.0", "end")
            self.body_text.insert("1.0", content)
            self.body_text.edit_modified(False)
            self.current_project = None
            self.schedule_preview()
            self._status_message(f"已导入正文：{path.name}")
        except Exception as exc:
            messagebox.showerror("导入失败", str(exc), parent=self.root)

    def clear_body(self):
        if self.body_text.get("1.0", "end-1c").strip() and not messagebox.askyesno("确认清空", "确定清空当前正文吗？", parent=self.root):
            return
        self.body_text.delete("1.0", "end")
        self.body_text.edit_modified(False)
        self.schedule_preview()

    def clear_critique(self):
        if self.get_critique().strip() and not messagebox.askyesno("确认清空", "确定清空范文点评吗？", parent=self.root):
            return
        self.critique_text.delete("1.0", "end")
        self.critique_text.edit_modified(False)
        self.schedule_preview()

    def save_project(self):
        name = filedialog.asksaveasfilename(
            title="保存作文项目", defaultextension=".essay.json",
            initialfile=self.current_project.name if self.current_project else "作文项目.essay.json",
            filetypes=[("作文项目", "*.essay.json"), ("JSON 文件", "*.json")],
        )
        if not name:
            return
        title, body = self.get_title_body()
        data = {"app": APP_TITLE, "version": APP_VERSION, "title": title, "body": body,
                "critique": self.get_critique(), "options": self.get_options()}
        try:
            target = Path(name)
            target.parent.mkdir(parents=True, exist_ok=True)
            payload = json.dumps(data, ensure_ascii=False, indent=2)
            # Write beside the destination and replace atomically to avoid partial project files.
            with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=target.parent,
                                             prefix=f".{target.name}.", suffix=".tmp",
                                             delete=False) as handle:
                temp_name = handle.name
                handle.write(payload)
                handle.flush()
                os.fsync(handle.fileno())
            try:
                os.replace(temp_name, target)
            finally:
                if os.path.exists(temp_name):
                    os.unlink(temp_name)
            self.current_project = target
            self._status_message(f"项目已保存：{self.current_project.name}")
        except Exception as exc:
            messagebox.showerror("保存失败", str(exc), parent=self.root)

    def open_project(self):
        name = filedialog.askopenfilename(
            title="打开作文项目或 TXT 正文",
            filetypes=[("作文项目", "*.json *.essay.json"), ("文本文件", "*.txt"), ("所有文件", "*.*")],
        )
        if not name:
            return
        path = Path(name)
        try:
            if path.suffix.lower() == ".txt":
                try:
                    body = path.read_text(encoding="utf-8-sig")
                except UnicodeDecodeError:
                    body = path.read_text(encoding="gb18030")
                title = ""
                critique = ""
                options = {}
            else:
                data = json.loads(path.read_text(encoding="utf-8-sig"))
                title = str(data.get("title", ""))
                body = str(data.get("body", ""))
                critique = str(data.get("critique", ""))
                options = data.get("options", {})
            self.title_var.set(title)
            self.body_text.delete("1.0", "end")
            self.body_text.insert("1.0", body)
            self.body_text.edit_modified(False)
            self.critique_text.delete("1.0", "end")
            self.critique_text.insert("1.0", critique)
            self.critique_text.edit_modified(False)
            self._load_options(options)
            self.current_project = path
            self.schedule_preview()
            self._status_message(f"已打开：{path.name}")
        except Exception as exc:
            messagebox.showerror("打开失败", f"无法读取文件：\n{exc}", parent=self.root)

    def _load_options(self, options: dict):
        """Load project settings defensively; malformed values fall back to safe defaults."""
        if not isinstance(options, dict):
            options = {}

        def safe_int(key, default, low, high):
            try:
                value = int(options.get(key, default))
            except (TypeError, ValueError, OverflowError):
                value = default
            return max(low, min(high, value))

        def safe_float(key, default, low, high):
            try:
                value = float(options.get(key, default))
                if not math.isfinite(value):
                    raise ValueError
            except (TypeError, ValueError, OverflowError):
                value = default
            return max(low, min(high, value))

        indent = safe_int("indent", 2, 0, 3)
        self.indent_var.set(f"{indent} 格")
        gap = safe_int("paragraph_gap", 0, 0, 2)
        self.gap_var.set({0: "不空行", 1: "空 1 行", 2: "空 2 行"}[gap])

        body_align = options.get("body_align", "左对齐")
        title_align = options.get("title_align", "居中")
        self.body_align_var.set(body_align if body_align in ("左对齐", "居中") else "左对齐")
        self.title_align_var.set(title_align if title_align in ("左对齐", "居中") else "居中")

        font_size = safe_float("font_size", DEFAULT_FONT_SIZE, 10.0, 14.0)
        allowed_sizes = [10.0, 10.5, 11.0, 11.5, 12.0, 12.5, 13.0, 13.5, 14.0]
        font_size = min(allowed_sizes, key=lambda value: abs(value - font_size))
        self.font_size_var.set(f"{font_size:.1f}")

        gray = safe_float("gray", DEFAULT_TEXT_GRAY, 0.0, 1.0)
        gray_values = {"浅灰": 0.72, "中灰": 0.58, "深灰": 0.42}
        self.gray_var.set(min(gray_values, key=lambda key: abs(gray_values[key] - gray)))

        critique_mode = options.get("critique_mode", "点评卡片（推荐）")
        critique_modes = ("格内黑字", "便利贴（遮盖格线）", "点评卡片（推荐）")
        self.critique_mode_var.set(critique_mode if critique_mode in critique_modes else "点评卡片（推荐）")

        placement = options.get("critique_placement", "正文后留空")
        self.critique_placement_var.set(placement if placement in ("正文后留空", "最后一行贴近页底") else "正文后留空")
        critique_gap = safe_int("critique_gap", 2, 0, 5)
        self.critique_gap_var.set(f"{critique_gap} 行")

        critique_size = safe_float("critique_font_size", 10.0, 8.0, 14.0)
        critique_sizes = [8.0, 9.0, 10.0, 11.0, 12.0, 13.0, 14.0]
        critique_size = min(critique_sizes, key=lambda value: abs(value - critique_size))
        self.critique_font_size_var.set(f"{critique_size:.1f}")

        critique_align = options.get("critique_align", "左对齐")
        self.critique_align_var.set(critique_align if critique_align in ("左对齐", "居中") else "左对齐")

    def choose_font(self):
        name = filedialog.askopenfilename(title="选择中文字体（优先选择楷体）", filetypes=[("字体文件", "*.ttf *.ttc *.otf"), ("所有文件", "*.*")])
        if not name:
            return
        try:
            fitz.Font(fontfile=name)
            self.font_path = Path(name)
            self.font_label_var.set(self.font_path.name)
            self.schedule_preview()
            self._status_message(f"当前字体：{self.font_path.name}")
        except Exception as exc:
            messagebox.showerror("字体不可用", str(exc), parent=self.root)

    def export_dialog(self):
        title, body = self.get_title_body()
        critique = self.get_critique()
        if not title.strip() and not body.strip() and not critique.strip():
            messagebox.showwarning("没有内容", "请先输入作文正文或范文点评。", parent=self.root)
            return
        if not self.font_path:
            messagebox.showwarning("缺少字体", "尚未找到可用的中文字体，请点击‘选择字体’。", parent=self.root)
            self.choose_font()
            if not self.font_path:
                return
        options = self.get_options()
        rows, info = make_composition_rows(title, body, critique, options)
        if info["conflict"]:
            messagebox.showerror("点评区与正文重叠", "点评区选择了贴近页底，但正文已经占用其位置。请缩短正文，或改为‘正文后留空’。", parent=self.root)
            return
        if info["overflow"] or len(rows) > TOTAL_ROWS:
            messagebox.showerror("超过模板容量", f"正文和点评合计需要 {len(rows)} 行，模板最多 {TOTAL_ROWS} 行。\n请减少内容、缩小点评字号或调整段落间距。", parent=self.root)
            return
        name = filedialog.asksaveasfilename(title="导出描摹 PDF", defaultextension=".pdf", initialfile="作文描摹稿.pdf", filetypes=[("PDF 文件", "*.pdf")])
        if not name:
            return
        try:
            char_count, row_count = export_pdf(title, body, critique, options, self.font_path, Path(name))
            self.last_pdf_path = Path(name)
            self._status_message(f"已导出：{Path(name).name}")
            messagebox.showinfo("导出成功", f"PDF 已生成。\n\n正文与点评字符：{char_count}\n占用布局：{row_count}/{TOTAL_ROWS} 行\n文件：{name}", parent=self.root)
            try:
                if sys.platform == "win32":
                    os.startfile(name)
                elif sys.platform == "darwin":
                    import subprocess; subprocess.Popen(["open", name])
                else:
                    import subprocess; subprocess.Popen(["xdg-open", name])
            except Exception:
                pass
        except Exception as exc:
            messagebox.showerror("导出失败", f"生成 PDF 时发生错误：\n{exc}\n\n{traceback.format_exc()}", parent=self.root)

    def show_about(self):
        dialog = tk.Toplevel(self.root)
        dialog.title("关于软件")
        dialog.geometry("410x330")
        dialog.resizable(False, False)
        dialog.transient(self.root)
        dialog.grab_set()
        dialog.configure(bg=SURFACE)
        wrap = ttk.Frame(dialog, style="Card.TFrame", padding=24)
        wrap.pack(fill="both", expand=True)
        mark = tk.Label(wrap, text="字", bg=ACCENT, fg="white", font=("Microsoft YaHei UI", 22, "bold"), width=3, height=2)
        mark.pack(anchor="center", pady=(2, 11))
        tk.Label(wrap, text=APP_TITLE, bg=SURFACE, fg=TEXT, font=("Segoe UI", 16, "bold")).pack()
        tk.Label(wrap, text=f"Version {APP_VERSION}", bg=SURFACE, fg=MUTED, font=("Segoe UI", 9)).pack(pady=(3, 12))
        tk.Label(wrap, text=f"开发者：{DEVELOPER_NAME}", bg=SURFACE, fg=TEXT, font=("Microsoft YaHei UI", 10, "bold")).pack(pady=2)
        tk.Label(wrap, text="用于作文排版、答题卡实时预览与描摹 PDF 生成。", bg=SURFACE, fg=MUTED, font=("Microsoft YaHei UI", 9), wraplength=320).pack(pady=(7, 12))
        tk.Label(wrap, text="© 2026 · 个人开发项目", bg=SURFACE, fg=MUTED, font=("Segoe UI", 8)).pack()
        ttk.Button(wrap, text="关闭", style="Accent.TButton", command=dialog.destroy).pack(pady=(17, 0))


def main():
    root = tk.Tk()
    EssayTraceApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
