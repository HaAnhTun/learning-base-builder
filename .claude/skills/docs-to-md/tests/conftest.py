"""Shared fixtures: synthetic .docx / .xlsx / .pdf / .pptx files generated on the fly.

No real-world documents are shipped with the repo; every input is built
here from scratch.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
TOOLS = ROOT / "tools"
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))


@pytest.fixture(scope="session")
def samples(tmp_path_factory) -> Path:
    d = tmp_path_factory.mktemp("samples")
    _make_docx(d / "Sample_FRD_v1.2.docx")
    _make_xlsx(d / "sample_design.xlsx")
    _make_pdf(d / "sample report.pdf")
    _make_pptx(d / "Sample Deck v2.0.pptx")
    return d


def _make_docx(path: Path) -> None:
    from docx import Document

    doc = Document()
    doc.core_properties.title = "Sample Spec"
    doc.add_heading("Overview", level=1)
    doc.add_paragraph("This document describes the sample feature.")
    doc.add_heading("Details", level=2)
    table = doc.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "Name"
    table.cell(0, 1).text = "Value"
    table.cell(1, 0).text = "alpha"
    table.cell(1, 1).text = "a|b"
    doc.add_paragraph("First item", style="List Bullet")
    doc.add_paragraph("Second item", style="List Bullet")
    code = doc.add_paragraph()
    run = code.add_run('procedure DoWork() begin exit(Result := 1); end;')
    run.font.name = "Consolas"
    doc.save(str(path))


def _make_xlsx(path: Path) -> None:
    from openpyxl import Workbook
    from openpyxl.cell.rich_text import CellRichText, TextBlock
    from openpyxl.cell.text import InlineFont

    wb = Workbook()
    ws = wb.active
    ws.title = "Screen"
    ws["A1"] = "1. Purpose"
    ws["A2"] = "Explain the screen layout."
    ws["A4"] = "2. Items"
    ws["A5"] = "Item"
    ws["B5"] = "Type"
    ws["A6"] = "code"
    ws["B6"] = "text"
    ws["A7"] = "name"
    ws["B7"] = "text"
    ws["A9"] = CellRichText(
        "keep ", TextBlock(InlineFont(strike=True), "DROPPED"), " end"
    )
    wb.save(str(path))


def _make_pdf(path: Path) -> None:
    import pymupdf

    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 72), "Quarterly Report", fontsize=22)
    page.insert_text((72, 120), "Revenue grew steadily during the period.", fontsize=11)
    page.insert_text((72, 140), "Costs remained flat compared to last year.", fontsize=11)
    doc.set_metadata({"title": "Quarterly Report"})
    doc.save(str(path))
    doc.close()


def _make_pptx(path: Path) -> None:
    import io

    from PIL import Image
    from pptx import Presentation
    from pptx.chart.data import CategoryChartData
    from pptx.enum.chart import XL_CHART_TYPE
    from pptx.util import Inches

    prs = Presentation()
    prs.core_properties.title = "Sample Deck"

    s1 = prs.slides.add_slide(prs.slide_layouts[1])  # Title and Content
    s1.shapes.title.text = "Agenda"
    body = s1.placeholders[1].text_frame
    body.text = "First point"
    body.add_paragraph().text = "Second point"
    sub = body.add_paragraph()
    sub.text = "Nested point"
    sub.level = 1
    s1.notes_slide.notes_text_frame.text = "Remember to smile."

    s2 = prs.slides.add_slide(prs.slide_layouts[5])  # Title Only
    s2.shapes.title.text = "Numbers"
    tbl = s2.shapes.add_table(2, 2, Inches(1), Inches(2), Inches(4), Inches(1)).table
    tbl.cell(0, 0).text = "Name"
    tbl.cell(0, 1).text = "Value"
    tbl.cell(1, 0).text = "alpha"
    tbl.cell(1, 1).text = "a|b"
    box = s2.shapes.add_textbox(Inches(1), Inches(4), Inches(4), Inches(1))
    box.text_frame.text = "Plain caption text."
    buf = io.BytesIO()
    Image.new("RGB", (8, 8), "red").save(buf, format="PNG")
    buf.seek(0)
    s2.shapes.add_picture(buf, Inches(6), Inches(2))

    s3 = prs.slides.add_slide(prs.slide_layouts[5])
    s3.shapes.title.text = "Trend"
    data = CategoryChartData()
    data.categories = ["Q1", "Q2"]
    data.add_series("Sales", (10, 20))
    s3.shapes.add_chart(
        XL_CHART_TYPE.COLUMN_CLUSTERED, Inches(1), Inches(2), Inches(6), Inches(4), data
    )
    prs.save(str(path))
