"""Regression tests for the Excel path and the CLI (bug hunt 2026-12-11)."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from openpyxl import Workbook

from openpyxl.cell.rich_text import CellRichText, TextBlock
from openpyxl.cell.text import InlineFont
from openpyxl.comments import Comment


def md_of(wb: Workbook, tmp_path: Path, name: str = "t.xlsx", **kw) -> str:
    from parse_excel import parse_excel
    from render_excel import render_ir

    path = tmp_path / name
    wb.save(path)
    return render_ir(parse_excel(str(path), **kw))


def ir_of(wb: Workbook, tmp_path: Path, name: str = "t.xlsx") -> dict:
    from parse_excel import parse_excel
    from to_canonical_ir import to_canonical

    path = tmp_path / name
    wb.save(path)
    return to_canonical(parse_excel(str(path)), path, slim=True)


def table_rows(md: str) -> list[str]:
    return [l for l in md.splitlines() if l.startswith("|")]


# ── cell content ──────────────────────────────────────────────────────────────

def test_rich_text_keeps_spaces(tmp_path):
    wb = Workbook()
    ws = wb.active
    ws["A1"] = CellRichText([TextBlock(InlineFont(b=True), "Hello"), " world"])
    ws["A3"] = CellRichText(["keep ", TextBlock(InlineFont(strike=True), "gone"), " tail"])
    ws["A5"] = CellRichText(["a ", TextBlock(InlineFont(strike=True), "struck words "), "b"])
    assert "Hello world" in md_of(wb, tmp_path)
    assert "keep tail" in md_of(wb, tmp_path, strikethrough="remove")
    assert "keep gone tail" in md_of(wb, tmp_path, strikethrough="ignore")
    preserved = md_of(wb, tmp_path, strikethrough="preserve")
    assert "keep ~~gone~~ tail" in preserved
    assert "a ~~struck words~~ b" in preserved


def test_number_formats_follow_display(tmp_path):
    import datetime as dt

    wb = Workbook()
    ws = wb.active
    rows = [
        ("pct", 0.15, "0%"), ("pct2", 0.1234, "0.00%"), ("money", 1234.5, '"$"#,##0.00'),
        ("thou", 1234567, "#,##0"), ("zeros", 123, "00000"), ("fixed", 2.5, "0.00"),
        ("float", 0.1 + 0.2, "General"), ("bool", True, "General"),
        ("date", dt.datetime(2026, 1, 2), "yyyy-mm-dd"), ("midnight", dt.time(0, 0), "h:mm"),
        ("time", dt.time(9, 30, 15), "h:mm:ss"),
    ]
    for i, (k, v, fmt) in enumerate(rows, 1):
        ws.cell(i, 1, k)
        c = ws.cell(i, 2, v)
        c.number_format = fmt
        ws.cell(i, 3, "x")  # three columns: a plain table, not key-value
    md = md_of(wb, tmp_path)
    for expected in ("| pct | 15% |", "| pct2 | 12.34% |", "| money | $1,234.50 |",
                     "| thou | 1,234,567 |", "| zeros | 00123 |", "| fixed | 2.50 |",
                     "| float | 0.3 |", "| bool | TRUE |", "| date | 2026-01-02 |",
                     "| midnight | 00:00 |", "| time | 09:30:15 |"):
        assert expected in md, expected


def test_formula_without_cached_value_shows_formula(tmp_path):
    wb = Workbook()
    ws = wb.active
    ws.append(["a", "b", "sum"])
    ws.append([1, 2, "=A2+B2"])
    md = md_of(wb, tmp_path)
    assert "| 1 | 2 | =A2+B2 |" in md


def test_formula_with_cached_empty_string_stays_empty(tmp_path):
    from parse_excel import _uncached_formula_cells
    import zipfile

    wb = Workbook()
    wb.active["A1"] = "x"
    src = tmp_path / "s.xlsx"
    wb.save(src)
    out = tmp_path / "cached.xlsx"
    with zipfile.ZipFile(src) as zin, zipfile.ZipFile(out, "w") as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename == "xl/worksheets/sheet1.xml":
                data = data.replace(b"</row>", b'<c r="B1" t="str"><f>IF(1,"","")</f><v></v></c>'
                                                b'<c r="C1"><f>1+1</f><v></v></c></row>')
            zout.writestr(item, data)
    assert _uncached_formula_cells(out) == {"1": {"C1"}}


def test_hyperlink_and_comment_kept(tmp_path):
    wb = Workbook()
    ws = wb.active
    ws["A1"] = "Click"
    ws["A1"].hyperlink = "https://example.com/x"
    ws["A2"] = "Noted"
    ws["A2"].comment = Comment("check this", "me")
    md = md_of(wb, tmp_path)
    assert "Click (https://example.com/x)" in md
    assert "check this" in md


def test_ir_cells_are_raw_not_markdown_escaped(tmp_path):
    wb = Workbook()
    ws = wb.active
    ws.append(["name", "value", "note"])
    ws.append(["SECRET_D", "a|b", "line1\nline2"])
    ir = ir_of(wb, tmp_path)
    table = next(b for b in ir["blocks"] if b["type"] == "table")
    assert table["rows"][0] == ["SECRET_D", "a|b", "line1\nline2"]
    md = md_of(wb, tmp_path)
    assert "| SECRET\\_D | a\\|b | line1<br>line2 |" in md


# ── structure ─────────────────────────────────────────────────────────────────

def test_text_after_table_is_separated_by_blank_line(tmp_path):
    wb = Workbook()
    ws = wb.active
    ws.append(["item", "qty"])
    ws.append(["apple", 3])
    ws.append(["Note: totals exclude tax"])
    lines = md_of(wb, tmp_path).splitlines()
    i = lines.index("| apple | 3 |")
    assert lines[i + 1] == ""


def test_text_lines_are_escaped_and_not_merged(tmp_path):
    wb = Workbook()
    ws = wb.active
    for v in ("# not a heading", "<script>x</script>", "* star item", "---", "plain"):
        ws.append([v])
    md = md_of(wb, tmp_path)
    assert "\\# not a heading" in md
    assert "\\<script>" in md
    assert "\\* star item" in md
    assert "\n---\n" not in md.split("## Sheet", 1)[1].rsplit("\n---\n", 1)[0]
    assert "plain" in md


def test_hidden_column_range_is_hidden(tmp_path):
    wb = Workbook()
    ws = wb.active
    ws.append(["A", "B", "C", "D"])
    ws.append(["1", "SECRET_B", "SECRET_C", "4"])
    ws.column_dimensions.group("B", "C", hidden=True)
    md = md_of(wb, tmp_path)
    assert "SECRET" not in md


def test_hidden_sheet_not_in_ir(tmp_path):
    wb = Workbook()
    wb.active["A1"] = "visible text"
    h = wb.create_sheet("hid")
    h["A1"] = "hidden content"
    h.sheet_state = "hidden"
    text = json.dumps(ir_of(wb, tmp_path), ensure_ascii=False)
    assert "visible text" in text
    assert "hidden content" not in text


def test_one_blank_row_separates_tables(tmp_path):
    wb = Workbook()
    ws = wb.active
    ws.append(["T1a", "T1b"])
    ws.append(["1", "2"])
    ws.append([])
    ws.append(["T2x", "T2y", "T2z"])
    ws.append(["3", "4", "5"])
    lines = md_of(wb, tmp_path).splitlines()
    assert lines[lines.index("| T2x | T2y | T2z |") + 1] == "| --- | --- | --- |"
    assert "| T1a | T1b |" in lines


def test_side_by_side_tables_split(tmp_path):
    wb = Workbook()
    ws = wb.active
    ws.append(["L1", "L2", None, None, "R1", "R2"])
    ws.append(["a", "b", None, None, "c", "d"])
    ws.append([])
    ws.append(["W1", "W2", None, "W3", "W4"])  # one blank column: still one wide table
    ws.append(["e", "f", None, "g", "h"])
    lines = md_of(wb, tmp_path).splitlines()
    assert "| L1 | L2 |" in lines and "| R1 | R2 |" in lines
    assert "| W1 | W2 | W3 | W4 |" in lines


def test_numbered_rows_stay_in_table(tmp_path):
    wb = Workbook()
    ws = wb.active
    ws.append(["No.", "Fruit"])
    for i, f in enumerate(["Apple", "Pear", "Plum"], 1):
        ws.append([f"{i}.", f])
    ws2 = wb.create_sheet("rev")
    ws2.append(["Version", "Change"])
    ws2.append([1.0, "first"])
    ws2.append([1.1, "first change"])
    ws2.append(["1.2", "second change"])
    md = md_of(wb, tmp_path)
    assert "### " not in md and "#### " not in md
    assert "| 2. | Pear |" in md
    assert "| 1.1 | first change |" in md


def test_real_section_headings_still_detected(tmp_path):
    wb = Workbook()
    ws = wb.active
    ws["A1"] = "1. Overview"
    ws["A2"] = "Some text"
    ws["A4"] = "1.1 Detail"
    ws["A5"] = "More text"
    ws["A7"] = "2. Next"
    ws["A8"] = "Body"
    md = md_of(wb, tmp_path)
    assert "### 1. Overview" in md
    assert "#### 1.1 Detail" in md
    assert "### 2. Next" in md


def test_struck_header_removed_in_remove_mode(tmp_path):
    from openpyxl.styles import Font

    wb = Workbook()
    ws = wb.active
    ws["A1"] = "1. Old section"
    ws["A1"].font = Font(strike=True)
    ws["A2"] = "body"
    assert "Old section" not in md_of(wb, tmp_path, strikethrough="remove")


def test_kv_table_has_no_fake_header(tmp_path):
    wb = Workbook()
    ws = wb.active
    ws.append(["Name", "Alice"])
    ws.append(["Role", "Dev"])
    ws.append(["Team", "A"])
    rows = table_rows(md_of(wb, tmp_path))
    assert rows[0].replace(" ", "") == "|||"
    assert "| Name | Alice |" in rows


def test_title_row_not_pulled_into_kv_table(tmp_path):
    wb = Workbook()
    ws = wb.active
    ws.append(["Customer info"])
    ws.append(["Name", "Alice"])
    ws.append(["Role", "Dev"])
    md = md_of(wb, tmp_path)
    assert not any("Customer info" in r for r in table_rows(md))


def test_heading_text_escaped(tmp_path):
    wb = Workbook()
    wb.active.title = "a&b<c>"
    wb.active["A1"] = "x"
    assert "## a&b\\<c>" in md_of(wb, tmp_path)


def test_code_fence_survives_backticks(tmp_path):
    from render_excel import _render_code

    out = _render_code({"type": "code", "content": "a\n```\nb"})
    assert out.startswith("````") and out.endswith("````")


def test_drawings_mapped_by_workbook_order(tmp_path):
    from parse_excel import _detect_drawings_per_sheet

    import re
    import zipfile

    from openpyxl.drawing.image import Image as XLImage
    from PIL import Image

    png = tmp_path / "dot.png"
    Image.new("RGB", (4, 4), "red").save(png)
    wb = Workbook()
    wb.active["A1"] = "x"
    second = wb.create_sheet("second")
    second.add_image(XLImage(str(png)), "B2")
    src = tmp_path / "d.xlsx"
    wb.save(src)
    assert _detect_drawings_per_sheet(src) == {"1": False, "2": True}

    # Move the sheet with the picture (sheet2.xml) to the first tab.
    swapped = tmp_path / "swapped.xlsx"
    with zipfile.ZipFile(src) as zin, zipfile.ZipFile(swapped, "w") as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename == "xl/workbook.xml":
                text = data.decode("utf-8")
                tags = re.findall(r"<sheet [^>]*/>", text)
                text = text.replace(tags[0], "\0").replace(tags[1], tags[0]).replace("\0", tags[1])
                data = text.encode("utf-8")
            zout.writestr(item, data)
    assert _detect_drawings_per_sheet(swapped) == {"1": True, "2": False}


# ── CLI ───────────────────────────────────────────────────────────────────────

def _book(path: Path, text: str) -> Path:
    wb = Workbook()
    wb.active["A1"] = text
    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)
    return path


def run_cli(args, cwd: Path, capsys) -> tuple[int, str, str]:
    import os
    from docs_to_md import main

    old = os.getcwd()
    os.chdir(cwd)
    try:
        code = main([str(a) for a in args])
    finally:
        os.chdir(old)
    out, err = capsys.readouterr()
    return code, out, err


def test_same_stem_outputs_do_not_overwrite(tmp_path, capsys):
    _book(tmp_path / "a" / "same.xlsx", "FROMA")
    _book(tmp_path / "b" / "same.xlsx", "FROMB")
    code, out, err = run_cli(["a", "b", "-o", "out"], tmp_path, capsys)
    assert code == 0
    texts = [p.read_text(encoding="utf-8") for p in (tmp_path / "out").glob("*.md")]
    assert len(texts) == 2
    assert any("FROMA" in t for t in texts) and any("FROMB" in t for t in texts)


def test_absolute_glob_and_brackets(tmp_path, capsys):
    _book(tmp_path / "in" / "x.xlsx", "X")
    _book(tmp_path / "in" / "report[1].xlsx", "BR")
    code, *_ = run_cli([str(tmp_path / "in" / "*.xlsx"), "-o", "o1"], tmp_path, capsys)
    assert code == 0 and len(list((tmp_path / "o1").glob("*.md"))) == 2
    code, *_ = run_cli([str(tmp_path / "in" / "report[1].xlsx"), "-o", "o2"], tmp_path, capsys)
    assert code == 0 and (tmp_path / "o2" / "report[1].md").is_file()


def test_lock_files_skipped(tmp_path, capsys):
    _book(tmp_path / "in" / "Book.xlsx", "B")
    (tmp_path / "in" / "~$Book.xlsx").write_bytes(b"lock")
    code, *_ = run_cli(["in", "-o", "o"], tmp_path, capsys)
    assert code == 0
    assert [p.name for p in (tmp_path / "o").glob("*.md")] == ["Book.md"]


def test_missing_and_legacy_inputs_fail(tmp_path, capsys):
    _book(tmp_path / "ok.xlsx", "OK")
    (tmp_path / "old.xls").write_bytes(b"x")
    code, out, err = run_cli(["ok.xlsx", "nope.xlsx", "-o", "o"], tmp_path, capsys)
    assert code == 1 and "nope.xlsx" in err
    code, out, err = run_cli(["old.xls"], tmp_path, capsys)
    assert code == 1 and ".xls" in err and "not supported" in err


def test_skip_existing_writes_missing_ir(tmp_path, capsys):
    _book(tmp_path / "s.xlsx", "S")
    run_cli(["s.xlsx", "-o", "o"], tmp_path, capsys)
    code, *_ = run_cli(["s.xlsx", "-o", "o", "--skip-existing", "--ir"], tmp_path, capsys)
    assert code == 0 and (tmp_path / "o" / "s.ir.json").is_file()


def test_verify_bad_file_no_traceback(tmp_path, capsys):
    (tmp_path / "bad.xlsx").write_bytes(b"not a zip")
    code, out, err = run_cli(["bad.xlsx", "--verify"], tmp_path, capsys)
    assert code == 1 and "Traceback" not in err


def test_verify_excel_counts_blocks(tmp_path, capsys):
    _book(tmp_path / "v.xlsx", "hello")
    code, out, err = run_cli(["v.xlsx", "--verify"], tmp_path, capsys)
    assert code == 0 and "Total blocks: 0" not in out


def test_empty_and_encrypted_messages(tmp_path, capsys):
    (tmp_path / "empty.xlsx").write_bytes(b"")
    (tmp_path / "enc.xlsx").write_bytes(bytes.fromhex("D0CF11E0A1B11AE1") + b"\0" * 504)
    code, out, err = run_cli(["empty.xlsx", "enc.xlsx", "-o", "o"], tmp_path, capsys)
    assert code == 1
    assert "empty file" in err
    assert "password-protected" in err


def test_markdown_uses_lf(tmp_path, capsys):
    _book(tmp_path / "n.xlsx", "N")
    run_cli(["n.xlsx", "-o", "o"], tmp_path, capsys)
    assert b"\r\n" not in (tmp_path / "o" / "n.md").read_bytes()


def test_excel_runs_sequentially(tmp_path, monkeypatch):
    import threading
    import docs_to_md

    seen = []

    def fake(src, out, opts):
        seen.append((src.suffix, threading.current_thread() is threading.main_thread()))
        return docs_to_md.ConversionResult(src, out, "converted")

    monkeypatch.setattr(docs_to_md, "convert_one", fake)
    srcs = [tmp_path / f"{i}.xlsx" for i in range(3)] + [tmp_path / f"{i}.docx" for i in range(3)]
    docs_to_md.run_batch(srcs, tmp_path, {}, workers=4)
    assert all(main for ext, main in seen if ext == ".xlsx")


# ── second round (re-verification findings) ──────────────────────────────────

def test_two_column_table_with_header_keeps_header(tmp_path):
    from openpyxl.styles import Font

    wb = Workbook()
    ws = wb.active
    ws.append(["Name", "Age"])
    ws.append(["Ann", 30])
    ws.append(["Bob", 41])
    ws2 = wb.create_sheet("bold")
    ws2.append(["Item", "Owner"])
    ws2.append(["Spec", "Ann"])
    ws2.append(["Test", "Bob"])
    for c in ws2[1]:
        c.font = Font(bold=True)
    md = md_of(wb, tmp_path)
    lines = md.splitlines()
    assert lines[lines.index("| Name | Age |") + 1] == "| --- | --- |"
    assert lines[lines.index("| Item | Owner |") + 1] == "| --- | --- |"


def test_struck_cell_keeps_row_in_table(tmp_path):
    from openpyxl.styles import Font

    wb = Workbook()
    ws = wb.active
    ws.append(["a", "b"])
    ws.append(["old", "keep"])
    ws.append(["c", "d"])
    ws["A2"].font = Font(strike=True)
    md = md_of(wb, tmp_path, strikethrough="remove")
    assert "|  | keep |" in md
    assert "old" not in md


def test_list_items_not_given_extra_bullets(tmp_path):
    wb = Workbook()
    ws = wb.active
    for v in ("・first", "・second", "・third"):
        ws.append([v])
    md = md_of(wb, tmp_path)
    assert "・first" in md and "- ・" not in md


def test_rounding_half_away_from_zero(tmp_path):
    from parse_excel import format_number

    assert format_number(506.5, "#,##0") == "507"
    assert format_number(451.625, "0.00") == "451.63"
    assert format_number(2.5, "0") == "3"
    assert format_number(0.125, "0%") == "13%"
    assert format_number(1.005, "0.00") == "1.01"
    assert format_number(-2.5, "0") == "-3"


def test_fraction_format_falls_back_to_number(tmp_path):
    from parse_excel import format_number

    assert "?" not in format_number(0.5, "# ?/?")


def test_lone_cell_row_inside_table_stays_in_table(tmp_path):
    wb = Workbook()
    ws = wb.active
    ws.append(["No", "Item", "Check"])
    ws.append([None, "Common"])  # category row: one cell
    ws.append([1, "Scope", "ok"])
    ws.append([2, "Plan", "ok"])
    ws.append([None, "Premises"])
    ws.append([3, "Cost", "ok"])
    lines = md_of(wb, tmp_path).splitlines()
    table = [l for l in lines if l.startswith("|")]
    assert table[0] == "| No | Item | Check |"
    assert any("Common" in l for l in table) and any("Premises" in l for l in table)
    assert sum(1 for l in table if l.startswith("| ---")) == 1


def test_deep_numbering_heading_capped_at_six(tmp_path):
    wb = Workbook()
    ws = wb.active
    ws["A1"] = "1. Top"
    ws["A2"] = "intro"
    ws["A4"] = "1.1.1.1.1.1.1 Deep"
    ws["A5"] = "text"
    md = md_of(wb, tmp_path)
    assert "###### 1.1.1.1.1.1.1 Deep" in md and "####### " not in md


def test_summary_counts_rejected_inputs(tmp_path, capsys):
    _book(tmp_path / "ok.xlsx", "OK")
    code, out, err = run_cli(["ok.xlsx", "nope.xlsx", "-o", "o"], tmp_path, capsys)
    assert code == 1 and "failed=1" in out


def test_formula_warning_names_file(tmp_path, capsys, caplog):
    wb = Workbook()
    ws = wb.active
    ws.append([1, 2, "=A1+B1"])
    with caplog.at_level("WARNING"):
        md_of(wb, tmp_path, name="calc.xlsx")
    assert any("calc.xlsx" in r.getMessage() for r in caplog.records)
