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


# --- An output is replaced only by its own source, and only when untouched ---


def _docx(path: Path, text: str, mtime: float | None = None) -> Path:
    from docx import Document

    doc = Document()
    doc.add_paragraph(text)
    path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(path))
    if mtime is not None:
        os.utime(path, (mtime, mtime))
    return path


def _convert(capsys, out: Path, *args) -> tuple[int, str, str]:
    from docs_to_md import main

    code = main([str(a) for a in args] + ["-o", str(out)])
    streams = capsys.readouterr()
    return code, streams.out, streams.err


def _names(out: Path) -> list[str]:
    return sorted(p.name for p in out.iterdir())


def test_last_line_names_the_source(samples: Path, tmp_path: Path, capsys) -> None:
    import re

    out = tmp_path / "out"
    code, _, err = _convert(capsys, out, samples, "--ir")
    assert code == 0, err
    for src in samples.iterdir():
        text = (out / f"{src.stem}.md").read_text(encoding="utf-8")
        m = re.search(r'\n\n<!-- docs-to-md source="(.*)" id=([0-9a-f]{12}) '
                      r'text=[0-9a-f]{12} -->\n\Z', text)
        assert m and m[1] == src.name
        ir = json.loads((out / f"{src.stem}.ir.json").read_text(encoding="utf-8"))
        assert ir["source_id"] == m[2]


def test_source_name_is_safe_inside_the_comment(tmp_path: Path, capsys) -> None:
    src = _docx(tmp_path / "a --& b---.docx", "x")
    out = tmp_path / "out"
    for _ in range(2):
        assert _convert(capsys, out, src)[0] == 0
    assert _names(out) == ["a --& b---.md", "images"]
    last = (out / "a --& b---.md").read_text(encoding="utf-8").splitlines()[-1]
    assert "--" not in last.removeprefix("<!--").removesuffix("-->")


def test_rerun_replaces_untouched_output(tmp_path: Path, capsys) -> None:
    src = _docx(tmp_path / "report.docx", "OLD")
    out = tmp_path / "out"
    _convert(capsys, out, src)
    _docx(src, "NEW")  # the source was edited since the last run
    for args in ([], ["--ir"], ["--ir"], []):
        code, _, err = _convert(capsys, out, src, *args)
        assert code == 0 and "[warn]" not in err
    assert [n for n in _names(out) if n != "images"] == ["report.ir.json", "report.md"]
    text = (out / "report.md").read_text(encoding="utf-8")
    assert "NEW" in text and "OLD" not in text


def test_editor_line_endings_are_not_an_edit(tmp_path: Path, capsys) -> None:
    src = _docx(tmp_path / "report.docx", "BODY")
    out = tmp_path / "out"
    _convert(capsys, out, src)
    md = out / "report.md"
    md.write_bytes(b"\xef\xbb\xbf" + md.read_bytes().replace(b"\n", b"\r\n") + b"\r\n\r\n")
    code, _, err = _convert(capsys, out, src)
    assert code == 0 and "[warn]" not in err
    assert _names(out) == ["images", "report.md"]


def test_marker_matches_any_text() -> None:
    """Text the digest could read back differently would add a new file on every run."""
    from docs_to_md import _MARKER_RE, _text_digest, _with_marker

    for text in ("", "a", "a\n", "a\r", "a\r\n\r\n", "\n\na\n  \n", "\ufeffa", "a\x0b\x85b\u2028",
                 _with_marker("a", Path("x.docx"))):
        written = _with_marker(text, Path("x.docx"))
        read = written.replace("\r\n", "\n").replace("\r", "\n").removeprefix("\ufeff")
        m = _MARKER_RE.search(read)
        assert m and m[2] == _text_digest(read[:m.start()]), repr(text)


def test_edited_output_is_kept(tmp_path: Path, capsys) -> None:
    src = _docx(tmp_path / "report.docx", "BODY")
    out = tmp_path / "out"
    _convert(capsys, out, src)
    md = out / "report.md"
    edited = md.read_text(encoding="utf-8").replace("BODY", "BODY, my note")
    md.write_text(edited, encoding="utf-8")
    for _ in range(3):  # names do not pile up
        code, _, err = _convert(capsys, out, src)
        assert code == 0
        assert "[warn]" in err and "report (2).md" in err and "it was kept" in err
        assert md.read_text(encoding="utf-8") == edited
        assert [n for n in _names(out) if n != "images"] == ["report (2).md", "report.md"]


def test_unmarked_output_is_kept(tmp_path: Path, capsys) -> None:
    """Written by hand or by a version without the marker line."""
    src = _docx(tmp_path / "report.docx", "BODY")
    out = tmp_path / "out"
    out.mkdir()
    (out / "report.md").write_text("HAND\n", encoding="utf-8")
    for args in ([], ["--skip-existing"], []):
        assert _convert(capsys, out, src, *args)[0] == 0
    assert (out / "report.md").read_text(encoding="utf-8") == "HAND\n"
    assert "BODY" in (out / "report (2).md").read_text(encoding="utf-8")
    assert not (out / "report (3).md").exists()


def test_same_name_in_a_later_run_is_kept_apart(tmp_path: Path, capsys) -> None:
    a = _docx(tmp_path / "a" / "same.docx", "FROMA")
    b = _docx(tmp_path / "b" / "same.docx", "FROMB", mtime=1_000_000_000)  # older
    for name, args in (("plain", []), ("skip", ["--skip-existing"])):
        out = tmp_path / name
        _convert(capsys, out, a, *args)
        code, stdout, _ = _convert(capsys, out, b, *args)
        assert code == 0 and "converted=1" in stdout
        # Another order and both sources at once: every source finds its own file.
        _convert(capsys, out, b, a, "-j", "4", *args)
        assert "FROMA" in (out / "same.md").read_text(encoding="utf-8")
        assert "FROMB" in (out / "same (2).md").read_text(encoding="utf-8")
        assert not (out / "same (3).md").exists()


def test_skip_existing_leaves_own_edited_output(tmp_path: Path, capsys) -> None:
    src = _docx(tmp_path / "report.docx", "BODY", mtime=1_000_000_000)
    out = tmp_path / "out"
    _convert(capsys, out, src)
    md = out / "report.md"
    edited = md.read_text(encoding="utf-8").replace("BODY", "MINE")
    md.write_text(edited, encoding="utf-8")
    code, stdout, _ = _convert(capsys, out, src, "--skip-existing")
    assert code == 0 and "skipped=1" in stdout
    assert _names(out) == ["images", "report.md"]
    # A missing .ir.json means a conversion: the edited text must survive it.
    _convert(capsys, out, src, "--skip-existing", "--ir")
    assert md.read_text(encoding="utf-8") == edited
    assert (out / "report (2).ir.json").is_file() and (out / "report (2).md").is_file()


def test_ir_of_another_source_is_kept(tmp_path: Path, capsys) -> None:
    a = _docx(tmp_path / "a" / "same.docx", "FROMA")
    b = _docx(tmp_path / "b" / "same.docx", "FROMB")
    out = tmp_path / "out"
    _convert(capsys, out, a, "--parse-only")
    code, _, err = _convert(capsys, out, b, "--parse-only")
    assert code == 0 and "same (2).ir.json" in err
    assert "FROMA" in (out / "same.ir.json").read_text(encoding="utf-8")
    assert "FROMB" in (out / "same (2).ir.json").read_text(encoding="utf-8")
    # Without --ir too: a .md beside the .ir.json of another source would mislead.
    _convert(capsys, out, b)
    assert not (out / "same.md").exists() and (out / "same (2).md").is_file()


def test_stopped_write_leaves_the_old_file_whole(tmp_path: Path, monkeypatch) -> None:
    import docs_to_md

    target = tmp_path / "report.md"
    target.write_text("OLD\n", encoding="utf-8")

    def stop(src, dst):
        assert Path(src).parent == tmp_path and Path(src).read_text(encoding="utf-8") == "NEW\n"
        assert target.read_text(encoding="utf-8") == "OLD\n"
        raise KeyboardInterrupt

    monkeypatch.setattr(docs_to_md.os, "replace", stop)
    try:
        docs_to_md._write_text(target, "NEW\n")
    except KeyboardInterrupt:
        pass
    else:
        raise AssertionError("os.replace was not used")
    assert target.read_text(encoding="utf-8") == "OLD\n"
    assert _names(tmp_path) == ["report.md"]


# --- PDF and PowerPoint images: one folder per output, and links that work ---


def _png(color: str) -> bytes:
    import io

    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (8, 8), color).save(buf, format="PNG")
    return buf.getvalue()


def _picture_pdf(path: Path, color: str) -> Path:
    import pymupdf

    doc = pymupdf.open()
    doc.new_page().insert_image((72, 72, 144, 144), stream=_png(color))
    doc.save(str(path))
    doc.close()
    return path


def _picture_pptx(path: Path, color: str) -> Path:
    import io

    from pptx import Presentation

    prs = Presentation()
    prs.slides.add_slide(prs.slide_layouts[6]).shapes.add_picture(io.BytesIO(_png(color)), 0, 0)
    prs.save(str(path))
    return path


def _linked_colors(md: Path) -> list[tuple]:
    """Colour of every picture the Markdown links to, read through the link."""
    import re
    from urllib.parse import unquote

    from PIL import Image

    links = re.findall(r"!\[.*?\]\((\S+)\)", md.read_text(encoding="utf-8"))
    return [Image.open(md.parent / unquote(l)).convert("RGB").getpixel((0, 0)) for l in links]


def test_similar_names_keep_their_own_images(tmp_path: Path, capsys) -> None:
    for ext, make in (("pdf", _picture_pdf), ("pptx", _picture_pptx)):
        red = make(tmp_path / f"a b.{ext}", "red")
        blue = make(tmp_path / f"a&b.{ext}", "blue")
        dot = make(tmp_path / f"a b..{ext}", "lime")  # Windows drops a folder's final dot
        out = tmp_path / ext
        assert _convert(capsys, out, red, blue)[0] == 0
        assert _convert(capsys, out, dot)[0] == 0
        assert _linked_colors(out / "a b.md") == [(255, 0, 0)]
        assert _linked_colors(out / "a&b.md") == [(0, 0, 255)]
        assert _linked_colors(out / "a b (2).md") == [(0, 255, 0)]


def test_renamed_output_links_to_its_images(tmp_path: Path, capsys) -> None:
    word = _docx(tmp_path / "r.docx", "x")
    for ext, make in (("pdf", _picture_pdf), ("pptx", _picture_pptx)):
        src = make(tmp_path / f"r.{ext}", "red")
        out = tmp_path / ext
        assert _convert(capsys, out, word, src)[0] == 0
        assert _linked_colors(out / "r (2).md") == [(255, 0, 0)]


# --- What could not be read or was left out is reported and counted per file ---


def _text_pdf(path: Path, *pages: str) -> Path:
    import pymupdf

    doc = pymupdf.open()
    for text in pages:
        page = doc.new_page()
        if text:
            page.insert_text((72, 72), text)
    doc.save(str(path))
    doc.close()
    return path


def _broken_picture_pdf(path: Path) -> Path:
    """Two pictures on page 1; the first one cannot be decoded."""
    import pymupdf

    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 40), "Text")
    page.insert_image((72, 72, 144, 144), stream=_png("red"))
    page.insert_image((172, 72, 244, 144), stream=_png("blue"))
    doc.xref_set_key(page.get_images(full=True)[0][0], "ColorSpace", "/Nope")
    doc.save(str(path))
    doc.close()
    return path


def test_blank_pdf_is_a_warning(tmp_path: Path, capsys) -> None:
    src = _text_pdf(tmp_path / "blank.pdf", "")
    code, out, err = _convert(capsys, tmp_path / "out", src, "--ir")
    assert code == 0
    assert ("[warn] blank.pdf: 1 of 1 pages has no extractable text "
            "(page 1; blank or scanned, no OCR)") in err.splitlines()
    assert out.splitlines()[-1] == "Done. converted=1 skipped=0 failed=0 warnings=1"
    assert "_warnings" not in (tmp_path / "out" / "blank.ir.json").read_text(encoding="utf-8")


def test_pages_without_text_are_named_up_to_ten(tmp_path: Path) -> None:
    from parse_pdf import parse_pdf

    some = _text_pdf(tmp_path / "some.pdf", *["" if n in (3, 7) else "Text" for n in range(1, 11)])
    assert parse_pdf(some)["_warnings"] == [
        "2 of 10 pages have no extractable text (pages 3, 7; blank or scanned, no OCR)"]
    many = _text_pdf(tmp_path / "many.pdf", "Text", *[""] * 12)
    assert parse_pdf(many)["_warnings"] == [
        "12 of 13 pages have no extractable text "
        "(pages 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, ...; blank or scanned, no OCR)"]


def test_pdf_image_that_cannot_be_extracted_is_a_warning(tmp_path: Path, capsys) -> None:
    src = _broken_picture_pdf(tmp_path / "pic.pdf")
    code, out, err = _convert(capsys, tmp_path / "out", src)
    assert code == 0 and out.rstrip().endswith("warnings=1")
    assert "[warn] pic.pdf: page 1: image 1 could not be extracted" in err.splitlines()
    assert _linked_colors(tmp_path / "out" / "pic.md") == [(0, 0, 255)]


def test_word_image_that_cannot_be_extracted_is_a_warning(tmp_path: Path, capsys) -> None:
    import io

    from docx import Document

    doc = Document()
    doc.add_paragraph("Text")
    doc.add_picture(io.BytesIO(_png("red")))
    blip = next(e for e in doc.element.body.iter() if e.tag.endswith("}blip"))
    blip.set(next(k for k in blip.keys() if k.endswith("}embed")), "rId999")
    doc.save(str(tmp_path / "pic.docx"))
    code, out, err = _convert(capsys, tmp_path / "out", tmp_path / "pic.docx")
    assert code == 0 and out.rstrip().endswith("warnings=1")
    assert "[warn] pic.docx: image 1 could not be extracted" in err.splitlines()


def test_warnings_of_parallel_files_stay_apart(tmp_path: Path) -> None:
    from docs_to_md import run_batch

    want = {}
    for n in range(1, 9):
        src = _text_pdf(tmp_path / f"f{n}.pdf", "Text", *[""] * n)
        want[src] = [n + 1]
    for n in range(4):
        want[_docx(tmp_path / f"w{n}.docx", "x")] = []
    opts = dict(stems={}, no_images=False, capture_shapes=False, save_ir=False, parse_only=False,
                skip_existing=False, debug=False, strikethrough="remove")
    results = run_batch(list(want), tmp_path / "out", opts, workers=4)
    assert {r.source: [int(w.split(" of ")[1].split()[0]) for w in r.warnings]
            for r in results} == want


def test_warning_follows_the_ok_line_of_its_file(tmp_path: Path) -> None:
    for name in ("a", "b"):
        _text_pdf(tmp_path / f"{name}.pdf", "")
    r = subprocess.run(
        [sys.executable, str(CLI), "a.pdf", "b.pdf", "-o", "out"], cwd=tmp_path,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8",
    )
    starts = [l[:12] for l in r.stdout.splitlines() if l.startswith(("[", "Done"))]
    assert starts == ["[ok]   a.pdf", "[warn] a.pdf", "[ok]   b.pdf", "[warn] b.pdf", "Done. conver"]


def test_legacy_files_in_a_folder_are_named(tmp_path: Path, capsys) -> None:
    docs = tmp_path / "docs"
    _docx(docs / "ok.docx", "x")
    (docs / "sub").mkdir()
    for name in ("old.doc", "b.xls", "sub/c.ppt"):
        (docs / name).write_bytes(b"x")
    code, out, err = _convert(capsys, tmp_path / "out", docs)
    assert code == 0 and out.rstrip().endswith("failed=0 warnings=1")
    assert f"[warn] {docs}: not supported, skipped: b.xls, old.doc, sub/c.ppt" in err.splitlines()


def test_skipped_shapes_are_a_warning(samples: Path, tmp_path: Path, capsys, monkeypatch) -> None:
    import extract_shapes

    def not_available(*args, **kw):
        extract_shapes.log.warning("Excel COM unavailable -- shapes skipped")
        return []

    def crash(*args, **kw):
        raise RuntimeError("boom")

    for n, (fake, message) in enumerate((
            (not_available, "Excel COM unavailable -- shapes skipped"),
            (crash, "shape extraction skipped: boom"))):
        monkeypatch.setattr(extract_shapes, "extract_shapes", fake)
        code, out, err = _convert(capsys, tmp_path / str(n), samples / "sample_design.xlsx", "--shapes")
        assert code == 0 and "warnings=2" in out  # and one struck-through text in the sample
        assert f"[warn] sample_design.xlsx: {message}" in err.splitlines()


def test_locked_and_damaged_files_say_what_to_do(tmp_path: Path, capsys) -> None:
    import pymupdf

    doc = pymupdf.open()
    doc.new_page().insert_text((72, 72), "Text")
    doc.save(str(tmp_path / "locked.pdf"), encryption=pymupdf.PDF_ENCRYPT_AES_256,
             user_pw="u", owner_pw="o")
    doc.save(str(tmp_path / "open.pdf"), encryption=pymupdf.PDF_ENCRYPT_AES_256,
             user_pw="", owner_pw="o")  # opens without a password
    doc.close()
    whole = _docx(tmp_path / "whole.docx", "x").read_bytes()
    (tmp_path / "cut.docx").write_bytes(whole[:len(whole) // 2])
    (tmp_path / "text.docx").write_bytes(b"not a zip")
    code, out, err = _convert(capsys, tmp_path / "out", *sorted(tmp_path.glob("*.*")))
    assert code == 1 and "converted=2 skipped=0 failed=3 warnings=0" in out
    lines = err.splitlines()
    assert ("[fail] locked.pdf: password-protected PDF; remove the password and convert again"
            in lines)
    for name in ("cut", "text"):
        assert (f"[fail] {name}.docx: damaged .docx file (not a readable zip package); "
                "get a new copy") in lines


def test_extract_shapes_command_runs(samples: Path, monkeypatch) -> None:
    import extract_shapes
    import log

    calls = []
    monkeypatch.setattr(extract_shapes, "extract_shapes", lambda path: calls.append(path) or [])
    monkeypatch.setattr(log, "setup", lambda verbosity: None)  # keep pytest's log handlers
    src = (samples / "sample_design.xlsx").resolve()
    monkeypatch.setattr(sys, "argv", ["extract_shapes.py", str(src)])
    extract_shapes.main()
    assert calls == [str(src)]


def test_version_is_empty_when_the_file_name_has_none(samples: Path, tmp_path: Path) -> None:
    import shutil

    from parse_excel import parse_excel
    from parse_pdf import parse_pdf
    from parse_pptx import parse_pptx
    from parse_word import parse_word
    from to_canonical_ir import to_canonical

    parsers = {".docx": parse_word, ".xlsx": parse_excel, ".pdf": parse_pdf, ".pptx": parse_pptx}
    for sample in samples.iterdir():
        for name, version in (("plain", ""), ("spec v1.2", "1.2")):
            src = tmp_path / f"{name}{sample.suffix}"
            shutil.copy(sample, src)
            assert parsers[src.suffix](src)["metadata"]["version"] == version, src.name
    assert to_canonical({"sheets": []}, "plain.xlsx")["metadata"]["version"] == ""


# --- Invariants of references/converter-internals.md ---


def test_word_hyperlink_is_inline(tmp_path: Path) -> None:
    from docx import Document
    from docx.opc.constants import RELATIONSHIP_TYPE
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from parse_word import parse_word
    from render_word import render_ir

    doc = Document()
    p = doc.add_paragraph("See ")
    link = OxmlElement("w:hyperlink")
    link.set(qn("r:id"), doc.part.relate_to("https://example.com/a?b=1", RELATIONSHIP_TYPE.HYPERLINK,
                                            is_external=True))
    link.append(p.add_run("the guide")._r)
    p._p.append(link)
    p.add_run(" first.")
    doc.save(str(tmp_path / "link.docx"))
    md = render_ir(parse_word(tmp_path / "link.docx"))
    assert "See [the guide](https://example.com/a?b=1) first." in md


def test_word_cell_merged_across_columns_appears_once(tmp_path: Path) -> None:
    from docx import Document
    from parse_word import parse_word
    from render_word import render_ir

    doc = Document()
    table = doc.add_table(rows=2, cols=3)
    table.cell(0, 0).merge(table.cell(0, 2)).text = "Wide"
    for c, text in enumerate("abc"):
        table.cell(1, c).text = text
    doc.save(str(tmp_path / "merged.docx"))
    md = render_ir(parse_word(tmp_path / "merged.docx"))
    assert "| Wide |  |  |" in md and md.count("Wide") == 1
    assert "| a | b | c |" in md


def test_pdf_date_comes_from_the_document(tmp_path: Path) -> None:
    import pymupdf
    from parse_pdf import parse_pdf

    created, changed = "D:20200102030405", "D:20210203040506"
    for name, meta, date in (
            ("both", {"creationDate": created, "modDate": changed}, "2021-02-03T04:05:06"),
            ("created", {"creationDate": created}, "2020-01-02T03:04:05")):
        doc = pymupdf.open()
        doc.new_page()
        doc.set_metadata(meta)
        doc.save(str(tmp_path / f"{name}.pdf"))
        doc.close()
        assert parse_pdf(tmp_path / f"{name}.pdf")["metadata"]["date"] == date


def test_word_and_pdf_images_are_written_and_linked(tmp_path: Path, capsys) -> None:
    import io

    from docx import Document

    doc = Document()
    doc.add_picture(io.BytesIO(_png("red")))
    word = tmp_path / "my word.docx"
    doc.save(str(word))
    pdf = _picture_pdf(tmp_path / "my pdf.pdf", "blue")
    out = tmp_path / "out"
    assert _convert(capsys, out, word, pdf)[0] == 0
    assert _linked_colors(out / "my word.md") == [(255, 0, 0)]
    assert _linked_colors(out / "my pdf.md") == [(0, 0, 255)]


def test_word_code_needs_a_style_a_font_or_two_patterns(tmp_path: Path) -> None:
    from docx import Document
    from docx.enum.style import WD_STYLE_TYPE
    from parse_word import parse_word

    doc = Document()
    doc.styles.add_style("Source Code", WD_STYLE_TYPE.PARAGRAPH)
    doc.add_paragraph("by style", style="Source Code")
    doc.add_paragraph("Between.")
    doc.add_paragraph().add_run("by font").font.name = "Consolas"
    doc.add_paragraph("The procedure is short.")  # one pattern only
    doc.add_paragraph("procedure Post() begin end;")
    doc.save(str(tmp_path / "code.docx"))
    blocks = parse_word(tmp_path / "code.docx")["blocks"]
    assert [(b["type"], b["content"]) for b in blocks] == [
        ("code", "by style"), ("paragraph", "Between."), ("code", "by font"),
        ("paragraph", "The procedure is short."), ("code", "procedure Post() begin end;")]


def test_word_table_content_escapes_pipe_and_newline(tmp_path: Path) -> None:
    from docx import Document
    from parse_word import parse_word

    doc = Document()
    table = doc.add_table(rows=1, cols=2)
    table.cell(0, 0).text, table.cell(0, 1).text = "a|b\nc", "d"
    doc.save(str(tmp_path / "cells.docx"))
    block, = parse_word(tmp_path / "cells.docx")["blocks"]
    assert block["content"] == "a\\|b c | d"


def test_word_sections_end_before_the_next_heading(tmp_path: Path) -> None:
    from docx import Document
    from parse_word import parse_word

    for bullets in (1, 3):  # 3 bullets are merged into one block, which moves the indexes
        doc = Document()
        doc.add_heading("One", level=1)
        for n in range(bullets):
            doc.add_paragraph(f"item {n}", style="List Bullet")
        doc.add_heading("Two", level=1)
        doc.add_paragraph("Text")
        doc.save(str(tmp_path / f"{bullets}.docx"))
        ir = parse_word(tmp_path / f"{bullets}.docx")
        assert [b["type"] for b in ir["blocks"]] == ["heading", "list", "heading", "paragraph"]
        assert [(s["start_block"], s["end_block"]) for s in ir["hierarchy"]["sections"]] == [
            (0, 1), (2, 3)]


def test_pptx_generator_title_date_and_picture_format(tmp_path: Path) -> None:
    import datetime as dt
    import io

    from PIL import Image
    from parse_pptx import parse_pptx
    from pptx import Presentation

    gif = io.BytesIO()
    Image.new("P", (8, 8)).save(gif, format="GIF")
    src = tmp_path / "my deck.pptx"
    for title in ("PowerPoint Presentation", "Presentation1", "Untitled 2"):
        prs = Presentation()
        prs.core_properties.title = title
        prs.core_properties.modified = dt.datetime(2020, 1, 2, 3, 4, 5)
        gif.seek(0)
        prs.slides.add_slide(prs.slide_layouts[6]).shapes.add_picture(gif, 0, 0)
        prs.save(str(src))
        ir = parse_pptx(src, images_dir=tmp_path / "images" / "my deck")
        assert ir["metadata"]["title"] == "my deck", title
        assert ir["metadata"]["date"].startswith("2020-01-02T03:04:05")
        image, = [b for b in ir["blocks"] if b["type"] == "image"]
        assert image["image_path"].endswith(".gif")


def test_pptx_text_box_with_the_id_of_the_title_is_kept(tmp_path: Path) -> None:
    from parse_pptx import parse_pptx
    from pptx import Presentation
    from pptx.util import Inches

    prs = Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[5])  # Title Only
    slide.shapes.title.text = "Topic"
    box = slide.shapes.add_textbox(Inches(1), Inches(3), Inches(4), Inches(1))
    box.text_frame.text = "Body text"
    box._element.nvSpPr.cNvPr.id = slide.shapes.title.shape_id
    prs.save(str(tmp_path / "ids.pptx"))
    contents = [b["content"] for b in parse_pptx(tmp_path / "ids.pptx")["blocks"]]
    assert contents[1:] == ["Slide 1: Topic", "Body text"]
