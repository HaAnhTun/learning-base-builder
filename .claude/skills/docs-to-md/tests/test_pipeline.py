"""Smoke tests for the docs-to-md pipeline (Word / Excel / PDF / PowerPoint + CLI)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

from conftest import ROOT, TOOLS

CLI = TOOLS / "docs_to_md.py"


_META_KEYS = {"title", "type", "version", "date", "project", "domain", "tags"}


def _assert_neutral_metadata(meta: dict) -> None:
    assert _META_KEYS <= set(meta), f"missing: {_META_KEYS - set(meta)}"
    assert meta["domain"] == []
    assert meta["project"] == ""


def _sections_ok(ir: dict) -> None:
    blocks = ir["blocks"]
    heads = [i for i, b in enumerate(blocks) if b["type"] == "heading"]
    secs = ir["hierarchy"]["sections"]
    assert len(secs) == len(heads)
    for i, s in enumerate(secs):
        if i + 1 < len(heads):
            assert s["end_block"] < heads[i + 1]


def test_word(samples: Path, tmp_path: Path) -> None:
    from parse_word import parse_word
    from render_word import render_ir

    ir = parse_word(samples / "Sample_FRD_v1.2.docx", images_dir=tmp_path)
    meta = ir["metadata"]
    assert meta["title"] == "Sample Spec"
    assert meta["type"] == "FRD"
    assert meta["version"] == "1.2"
    assert meta["tags"] == ["technical-doc"]
    _assert_neutral_metadata(meta)
    _sections_ok(ir)

    types = {b["type"] for b in ir["blocks"]}
    assert {"heading", "paragraph", "table", "list", "code"} <= types

    md = render_ir(ir)
    assert "# Overview" in md
    assert "a\\|b" in md
    assert "```" in md


def test_excel(samples: Path) -> None:
    from parse_excel import parse_excel
    from render_excel import render_ir
    from to_canonical_ir import to_canonical

    src = samples / "sample_design.xlsx"
    ir = parse_excel(str(src))  # default strikethrough='remove'
    _assert_neutral_metadata(ir["metadata"])
    assert ir["metadata"]["type"] == "Excel-Design"
    assert ir["metadata"]["tags"] == ["excel", "design"]

    md = render_ir(ir)
    assert "Purpose" in md and "Items" in md
    assert "DROPPED" not in md
    assert "keep" in md

    preserved = render_ir(parse_excel(str(src), strikethrough="preserve"))
    assert "~~DROPPED~~" in preserved

    slim = to_canonical(ir, src, slim=True)
    assert "sheets" not in slim
    _sections_ok(slim)


def test_pdf(samples: Path, tmp_path: Path) -> None:
    from parse_pdf import parse_pdf
    from render_word import render_ir

    ir = parse_pdf(samples / "sample report.pdf", images_dir=tmp_path)
    meta = ir["metadata"]
    assert meta["title"] == "Quarterly Report"
    assert meta["type"] == "PDF"
    assert "pdf" in meta["tags"]
    _assert_neutral_metadata(meta)
    md = render_ir(ir)
    assert "Revenue grew steadily" in md


def test_pptx(samples: Path, tmp_path: Path) -> None:
    from parse_pptx import parse_pptx
    from render_word import render_ir

    ir = parse_pptx(samples / "Sample Deck v2.0.pptx", images_dir=tmp_path / "img")
    meta = ir["metadata"]
    assert meta["title"] == "Sample Deck"
    assert meta["type"] == "PowerPoint"
    assert meta["version"] == "2.0"
    assert "pptx" in meta["tags"]
    _assert_neutral_metadata(meta)
    _sections_ok(ir)

    types = {b["type"] for b in ir["blocks"]}
    assert {"heading", "paragraph", "table", "list", "image"} <= types
    imgs = [b for b in ir["blocks"] if b["type"] == "image"]
    assert len(imgs) == 1
    assert (tmp_path / "img" / Path(imgs[0]["image_path"]).name).is_file()

    md = render_ir(ir)
    assert "# Sample Deck" in md
    assert "## Slide 1: Agenda" in md
    assert "- First point\n- Second point\n  - Nested point" in md
    assert "Remember to smile." in md
    assert "a\\|b" in md
    assert "Plain caption text." in md
    assert "Q1" in md and "Sales" in md and "20" in md

    # Without images_dir no image files and no image blocks.
    ir2 = parse_pptx(samples / "Sample Deck v2.0.pptx")
    assert not any(b["type"] == "image" for b in ir2["blocks"])


def test_pptx_layout(tmp_path: Path) -> None:
    """Generator title, title-less slides, footers and column layouts."""
    from pptx import Presentation
    from pptx.util import Inches
    from parse_pptx import parse_pptx
    from render_word import render_ir

    prs = Presentation()
    prs.core_properties.title = "PptxGenJS Presentation"

    def box(slide, x, y, w, h, text):
        slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h)).text_frame.text = text

    for n in (1, 2, 3):
        s = prs.slides.add_slide(prs.slide_layouts[6])  # Blank: no title placeholder
        box(s, 0.5, 0.2, 8, 0.6, f"Topic {n}")
        box(s, 0.5, 1.0, 8, 0.5, f"Lead text {n}")
        box(s, 8.5, 6.9, 1, 0.4, str(n))        # page number
        box(s, 6.5, 6.9, 1.5, 0.4, "Internal")  # repeated footer
    s2 = prs.slides[1]
    # Two-column timeline: labels on one row, descriptions on the next.
    box(s2, 0.5, 3.0, 4, 0.5, "Week 1")
    box(s2, 0.5, 3.6, 4, 0.8, "Send questions")
    box(s2, 5.0, 3.0, 4, 0.5, "Week 2")
    box(s2, 5.0, 3.6, 4, 0.8, "Submit numbers")
    box(prs.slides[2], 0.5, 6.9, 4, 0.4, "Footnote once")
    # PptxGenJS writes duplicate shape ids: the table shares the page number's id.
    s1 = prs.slides[0]
    page_no = next(s for s in s1.shapes if s.has_text_frame and s.text_frame.text == "1")
    tbl = s1.shapes.add_table(2, 2, Inches(0.5), Inches(2), Inches(8), Inches(1))
    tbl.table.cell(0, 0).text = "Plan"
    tbl.table.cell(1, 0).text = "Ume"
    tbl._element.nvGraphicFramePr.cNvPr.id = page_no.shape_id
    src = tmp_path / "deck layout.pptx"
    prs.save(str(src))

    ir = parse_pptx(src)
    assert ir["metadata"]["title"] == "deck layout"
    _sections_ok(ir)
    md = render_ir(ir)
    assert "## Slide 1: Topic 1" in md and "## Slide 3: Topic 3" in md
    assert "Lead text 1" in md
    assert "Internal" not in md
    lines = md.splitlines()
    assert not any(l.strip() in {"1", "2", "3"} for l in lines)
    assert "Footnote once" in md
    assert "| Plan |" in md and "| Ume |" in md
    order = [lines.index(t) for t in ("Week 1", "Send questions", "Week 2", "Submit numbers")]
    assert order == sorted(order)


def test_cli_batch(samples: Path, tmp_path: Path) -> None:
    out = tmp_path / "out"
    r = subprocess.run(
        [sys.executable, str(CLI), str(samples), "-o", str(out), "--ir", "-j", "2"],
        capture_output=True, text=True, encoding="utf-8",
    )
    assert r.returncode == 0, r.stderr
    for stem in ("Sample_FRD_v1.2", "sample_design", "sample report", "Sample Deck v2.0"):
        assert (out / f"{stem}.md").is_file()
        ir = json.loads((out / f"{stem}.ir.json").read_text(encoding="utf-8"))
        assert ir["blocks"]
        _assert_neutral_metadata(ir["metadata"])

    # Incremental run skips everything.
    r2 = subprocess.run(
        [sys.executable, str(CLI), str(samples), "-o", str(out), "--skip-existing"],
        capture_output=True, text=True, encoding="utf-8",
    )
    assert "converted=0" in r2.stdout and "skipped=4" in r2.stdout


def test_cli_no_match(tmp_path: Path) -> None:
    r = subprocess.run(
        [sys.executable, str(CLI), str(tmp_path / "nothing.txt")],
        capture_output=True, text=True, encoding="utf-8",
    )
    assert r.returncode == 1
    assert ".pdf" in r.stderr and ".pptx" in r.stderr


def test_profile_override(samples: Path, tmp_path: Path) -> None:
    profile = tmp_path / "custom.profile.json"
    profile.write_text(json.dumps({
        "DEFAULT_TAGS": ["custom"],
        "DOC_TYPE_KEYWORDS": [["Sample", "SPEC"]],
    }), encoding="utf-8")
    code = (
        "import json, sys; sys.path.insert(0, sys.argv[1]);"
        "from parse_word import parse_word;"
        "m = parse_word(__import__('pathlib').Path(sys.argv[2]))['metadata'];"
        "print(json.dumps([m['type'], m['tags']]))"
    )
    env = dict(os.environ, DOCS_TO_MD_PROFILE=str(profile))
    r = subprocess.run(
        [sys.executable, "-c", code, str(TOOLS), str(samples / "Sample_FRD_v1.2.docx")],
        capture_output=True, text=True, encoding="utf-8", env=env,
    )
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout.strip()) == ["SPEC", ["custom"]]


def test_no_install_location_assumptions() -> None:
    """Code and docs must not assume where the skill is installed."""
    import re

    bad = re.compile(r"\.claude[/\\]skills[/\\]|[a-z]:[/\\]users[/\\]", re.IGNORECASE)
    for p in list(TOOLS.glob("*.py")) + [ROOT / "SKILL.md"]:
        m = bad.search(p.read_text(encoding="utf-8"))
        assert m is None, f"{m.group(0)!r} found in {p.name}"


# --- Regression tests for review findings (2026-12-03) ---


def test_excel_subsection_heading_level(tmp_path: Path) -> None:
    """SKILL.md: `1.` -> level 3, `1.1` -> level 4."""
    from openpyxl import Workbook
    from parse_excel import parse_excel
    from render_excel import render_ir

    src = tmp_path / "levels.xlsx"
    wb = Workbook()
    ws = wb.active
    ws["A1"] = "1. Main"
    ws["A2"] = "Intro text."
    ws["A3"] = "1.1 Sub"
    ws["A4"] = "Sub text."
    wb.save(str(src))

    md = render_ir(parse_excel(str(src)))
    assert "### 1. Main" in md
    assert "#### 1.1 Sub" in md
    assert "##### 1.1 Sub" not in md


def test_word_numbered_list_style(tmp_path: Path) -> None:
    """A Word 'List Number' paragraph is an ordered list, not a bullet."""
    from docx import Document
    from parse_word import parse_word

    src = tmp_path / "lists.docx"
    doc = Document()
    doc.add_paragraph("Bullet one", style="List Bullet")
    doc.add_paragraph("Step one", style="List Number")
    doc.add_paragraph("Step two", style="List Number")
    doc.save(str(src))

    lists = [b for b in parse_word(src)["blocks"] if b["type"] == "list"]
    assert [l["ordered"] for l in lists] == [False, True]
    assert lists[1]["items"] == ["Step one", "Step two"]


def test_pdf_closed_on_error(samples: Path, tmp_path: Path, monkeypatch) -> None:
    """A parse error must not leave the PDF handle open (file stays locked on Windows)."""
    import shutil

    import parse_pdf

    src = tmp_path / "locked.pdf"
    shutil.copy(samples / "sample report.pdf", src)

    def boom(page):
        raise RuntimeError("boom")

    monkeypatch.setattr(parse_pdf, "_extract_page_tables", boom)
    opened = []
    real_open = parse_pdf.fitz.open

    def tracking_open(*a, **kw):
        d = real_open(*a, **kw)
        opened.append(d)
        return d

    monkeypatch.setattr(parse_pdf.fitz, "open", tracking_open)
    try:
        parse_pdf.parse_pdf(src)
    except RuntimeError:
        pass
    assert opened and all(d.is_closed for d in opened)


def test_shapes_follow_output_dir(samples: Path, tmp_path: Path, monkeypatch) -> None:
    """--shapes writes under -o, not under the current working directory."""
    import extract_shapes
    from docs_to_md import convert_excel

    seen = {}

    def fake_extract(xlsx_path, out_root=None, stem=None):
        seen["out_root"] = out_root
        return []

    monkeypatch.setattr(extract_shapes, "extract_shapes", fake_extract)
    out = tmp_path / "custom-out"
    res = convert_excel(
        samples / "sample_design.xlsx", out,
        capture_shapes=True, save_ir=False, parse_only=False,
        skip_existing=False, strikethrough="remove",
    )
    assert res.status == "converted"
    assert seen["out_root"] == out
