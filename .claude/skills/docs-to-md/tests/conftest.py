"""Shared fixtures: synthetic .docx / .xlsx / .pdf files generated on the fly.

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
