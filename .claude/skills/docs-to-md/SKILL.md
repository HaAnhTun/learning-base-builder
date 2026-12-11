---
name: docs-to-md
description: "Python-source edition of the Word (.docx) / Excel (.xlsx) / PDF (.pdf) / PowerPoint (.pptx) to Markdown converter (pip install; same IR JSON schema as docs-to-md-exe). TRIGGER only when: the host is macOS/Linux; the user explicitly wants the Python/pip version (\"docs_to_md.py\", \"bản python\", \"pip install docs-to-md\", \"chạy bằng python\"); or the user wants to change, debug, test or rebuild the converter itself (parse_word / parse_excel / parse_pdf / parse_pptx, renderers, IR schema, corpus profile DOCS_TO_MD_PROFILE, PyInstaller build of the exe). For a plain \"convert this file to markdown\" request on Windows use docs-to-md-exe instead."
---

# docs-to-md — AI Operating Guide

Single entry point for `.docx` + `.xlsx` + `.pdf` + `.pptx` → IR JSON → Markdown. Auto-dispatches per extension. All four formats share the same canonical IR schema on disk, so any downstream tool (search index, chunker, LLM pipeline) can consume them uniformly.

**Paths:** every command below is relative to this skill's directory, written as `<skill-dir>` (the folder containing this `SKILL.md`). Substitute the real path when running, e.g. `python "<skill-dir>/tools/docs_to_md.py" ...`. If the package was installed with `pip install -e <skill-dir>`, the `docs-to-md` command is equivalent to `python <skill-dir>/tools/docs_to_md.py`.

## Setup

**Required (always):**
```bash
pip install -r "<skill-dir>/requirements.txt"
# = python-docx openpyxl pymupdf python-pptx
```

**Optional (Windows shape/diagram capture for Excel, `--shapes`):**
```bash
pip install pillow pywin32
python -m pywin32_postinstall -install
```
Also needs Microsoft Excel installed. If pywin32/Excel is missing the pipeline still runs; shape capture is skipped with a warning. No crash.

## Usage

```bash
# Single Word file → outputs/FILE.md (+ images extracted inline)
python "<skill-dir>/tools/docs_to_md.py" "FILE.docx"

# Single Excel file → outputs/FILE.md (text-only by default)
python "<skill-dir>/tools/docs_to_md.py" "FILE.xlsx"

# Single PDF file → outputs/FILE.md (+ images extracted)
python "<skill-dir>/tools/docs_to_md.py" "FILE.pdf"

# Single PowerPoint file → outputs/FILE.md (+ images extracted)
python "<skill-dir>/tools/docs_to_md.py" "FILE.pptx"

# Batch / mixed types / glob / directory (Word/PDF/PowerPoint run in parallel)
python "<skill-dir>/tools/docs_to_md.py" "*.docx" "*.xlsx" "*.pdf" "*.pptx" -j 4

# Also save canonical IR JSON, incremental
python "<skill-dir>/tools/docs_to_md.py" "docs/" --ir --skip-existing

# Inspect structure without rendering
python "<skill-dir>/tools/docs_to_md.py" "FILE.pdf" --verify

# Excel: opt-in shape/diagram capture (Windows COM, needs pywin32 + Excel)
python "<skill-dir>/tools/docs_to_md.py" "FILE.xlsx" --shapes
```

Output goes to `./outputs/` relative to the current working directory unless `-o` is given.

## CLI flags

| Flag | Applies to | Default | Notes |
|---|---|---|---|
| `inputs` | all | required | `.docx` / `.xlsx` / `.pdf` / `.pptx` files, directories (recursive), or glob patterns |
| `--output, -o` | all | `outputs` | Output directory |
| `--ir` | all | off | Save `FILE.ir.json` alongside MD |
| `--parse-only` | all | off | Stop after IR; skip MD render |
| `--verify` | all | off | Print structure skeleton for first input and exit |
| `--skip-existing` | all | off | Skip outputs newer than source (incremental) |
| `--workers, -j` | .docx/.pdf/.pptx | `min(4, CPU)` | Parallel workers for .docx/.pdf/.pptx; .xlsx files always run one at a time |
| `--debug` | all | off | Parse details to stderr |
| `--no-images` | .docx/.pdf/.pptx | off | Skip inline image extraction |
| `--shapes` | .xlsx | off | Opt-in: capture Excel shapes/diagrams via Windows COM (pywin32 + Excel). Default is text-only (fast, no COM). |
| `--strikethrough` | .xlsx | `remove` | `preserve` (`~~text~~`) / `remove` / `ignore` for struck-through text |

Exit code: `0` on success, `1` if any file failed, any explicit input is missing or unsupported (`.doc`/`.xls`/`.xlsm`/`.ppt` get a "save it as ..." message), or nothing matched; `2` for invalid arguments (argparse). Inputs: an existing path is taken literally (names with `[ ]` work); globs may be absolute; Office lock files `~$name.*` are skipped; legacy files inside a directory are skipped with a warning. Inputs that would write the same output name (e.g. `a/same.xlsx` + `b/same.xlsx`, or `report.docx` + `report.xlsx`) get `same.md`, `same (2).md`, with a warning. Empty, password-protected and non-zip files fail with a plain message. Outputs are UTF-8 with LF line endings. `--skip-existing` skips a file only when every requested output (`.md`, and `.ir.json` with `--ir`) is newer than the source. `--verify` errors are one `[fail]` line (exit 1); `--debug` also turns on debug logging (Excel parser included).

## Pipeline per file type

```
.docx → parse_word → IR (canonical, flat blocks[])
                       ↓
                   render_word → FILE.md

.xlsx → parse_excel → IR (nested sheets[])
                          ↓ (optional, --shapes)
                     extract_shapes (Windows COM)
                          ↓
                     merge_assets → IR enriched
                          ↓
                     render_excel → FILE.md
                          ↓ (only on --ir / --parse-only)
                     to_canonical_ir → flat blocks[] (slim, written to disk)

.pdf  → parse_pdf   → IR (canonical, flat blocks[])
                       ↓
                   render_word.render_ir → FILE.md   ← reused: canonical IR

.pptx → parse_pptx  → IR (canonical, flat blocks[])
                       ↓
                   render_word.render_ir → FILE.md   ← reused: canonical IR
```

Word/PDF/PowerPoint IR is already canonical/flat. Excel IR is nested in memory (used by the renderer) and flattened only when written to disk.

## Canonical IR schema (on disk)

All four formats produce the same disk schema:

```json
{
  "document_id": "uuid",
  "source": "FILE.docx | FILE.xlsx | FILE.pdf | FILE.pptx",
  "metadata": {"title", "type", "version", "date", "project", "domain": [], "tags": [...]},
  "hierarchy": {"sections": [{"level", "title", "start_block", "end_block"}]},
  "blocks": [...],
  "entities": [...],
  "semantic_structure": {...}
}
```

**Block types**: `heading` (level), `paragraph` (formatting), `table` (headers + rows), `list` (items + ordered), `code` (language), `image` (image_path + caption).

**Metadata:** every format writes `title`, `type`, `version`, `date`, `project`, `domain`, `tags`; Excel additionally writes `source` (file name).
- `type`: from filename keywords (`TDD` / `FRD` / `FDD` by default, case-sensitive), else `Unknown` (Word) / `Excel-Design` (Excel) / `PDF` (PDF) / `PowerPoint` (PowerPoint).
- `version`: `vX.Y` in the filename, else `1.0`.
- `tags`: `["technical-doc"]` (Word), `["technical-doc", "pdf"]` (PDF), `["technical-doc", "pptx"]` (PowerPoint), `["excel", "design"]` (Excel).
- `project` / `domain`: kept for schema compatibility, always empty.

**Heading levels:**
- Word: from style (Heading 1 → 1, Heading 2 → 2, Title → 1, Subtitle → 2).
- Excel: numbering depth (`1.` → 3, `1.1` → 4, `1.1.1` → 5; sheet name → level 2; capped at 6).
- PDF: font size relative to the page's median font size (PyMuPDF `fitz` text blocks). Tables via `page.find_tables()`, images via `page.get_images()`. Document title from `doc.metadata['title']` is prepended as h1. No OCR — scanned PDFs yield little text.
- PowerPoint: one level-2 heading per slide (`Slide N: <title>`) under the document title (level 1); a slide without a title placeholder takes its first text shape in the top third as title. Reading order by recursive XY-cut over shapes with content: columns first, then rows, so a timeline reads label → description per column; groups are ordered inside their own box. Footers are dropped: footer / slide-number / date placeholders, and short text (≤ 40 chars) in the bottom 15% that is the slide number or repeats on at least half the slides. Body/content placeholders and explicit `buChar`/`buAutoNum` paragraphs → `list` (nested levels indented); other text → `paragraph`; tables → `table`; charts → `table` (categories × series); pictures → `image` (alt text as caption); speaker notes → italic `Notes:` paragraph.

**Invariants (don't break):**
- 1 heading = 1 section. `sections[i].end_block < heading_positions[i+1]` (no overlap).
- Word: hyperlinks rendered inline as `[text](url)`. Merged table cells deduped by `id(cell._tc)`. Cell content escapes `|` → `\|` and `\n` → space.
- Word: `core_properties.title` preferred over filename when present.
- Word code detection: paragraph style containing `Code`, a monospace font, or ≥2 distinct `AL_CODE_PATTERNS` hits.
- Excel: `wb.properties.title` / `.modified` preferred over filename / mtime when present. pywin32 + Excel COM degrade gracefully if missing.
- Excel sheet-internal types (`kv-table`, `text`, `mixed`, `diagram`) are mapped to canonical types by `to_canonical_ir`:
  - `kv-table` → `table` with synthetic `[Key, Value]` headers
  - `text` → `paragraph` (lines joined with indent)
  - `mixed` → split into multiple canonical blocks
  - `diagram` → dropped (real images already inserted by merge_assets)
- Excel cells: values as Excel displays them (number format: `15%`, `$1,234.50`, `00123`, `1,234,567`, fixed decimals; `TRUE`/`FALSE`; dates `YYYY-MM-DD`, times `HH:MM[:SS]`). A formula saved without a value (written by a script) shows its formula text `=A1+B1` with a warning. Hyperlinks become `text (url)`, cell comments `[Comment: ...]`. Rich-text runs keep their spaces; whole-cell strikethrough in `remove` mode counts as an empty cell (so a struck heading disappears too).
- Excel layout: a blank row ends a table (unless the gap rows carry borders); tables side by side are split only when 2+ fully blank columns separate them and no row pairs a lone cell on one side with data on the other. Numbered rows (`1.`, `1.1`, numbers stored as numbers) in a consecutive run or under a table row stay data, not headings. A 2-column key-value table renders with an empty header row; a first or last row with nothing on the right is text, not a pair. Hidden sheets, rows and columns (including hidden column ranges) are skipped in both Markdown and IR (a hidden sheet keeps only its heading, `metadata.hidden = true`). A cell holding only an image file name (e.g. `IMG_0001.JPG`) is treated as an image placeholder and dropped.
- Excel Markdown: a table is always followed by a blank line; text rows are one paragraph with hard line breaks (relative indentation kept, never a 4-space code block); text outside tables is escaped so `# x`, `- x`, `1. x`, `---`, `<tag>` stay literal; headings are escaped. IR cells are raw text (no Markdown escapes, newlines kept).
- PDF: `doc.metadata['title']` preferred over filename; modDate/creationDate preferred over file mtime. Image dir uses `sanitize_stem()` (filesystem-safe) so PDFs with `&` / spaces / brackets work cross-platform.
- PowerPoint: `core_properties.title` / `.modified` preferred over filename / mtime, except generator defaults (`PptxGenJS Presentation`, `PowerPoint Presentation`, `Presentation1`, `Untitled…`) which fall back to the filename; shapes are matched by XML element, not `shape_id` (generators write duplicate ids); image dir uses `sanitize_stem()`. Pictures keep their original format (`.wmf` / `.emf` may not display in every Markdown viewer). List items carry nesting as leading spaces (2 per level), which `render_word.render_list` turns into indented Markdown. Legacy `.ppt` is not supported.

## Tuning heuristics (corpus profile)

Parsing heuristics live in `tools/corpus_profile.py`. Override any of them without editing code by pointing `DOCS_TO_MD_PROFILE` at a JSON file with the same key names (regex lists are compiled automatically; missing keys keep defaults):

```json
{
  "DOC_TYPE_KEYWORDS": [["SPEC", "SPEC"], ["Design", "Design"]],
  "DEFAULT_TAGS": ["my-docs"],
  "AL_CODE_PATTERNS": ["\\bdef\\s+\\w+\\(", "\\breturn\\b"]
}
```

Keys: `DOC_TYPE_KEYWORDS`, `DEFAULT_TAGS`, `AL_CODE_PATTERNS`, `CODE_LANGUAGE_HINTS`, `MONOSPACE_FONTS`, `SECTION_NUMBER_PATTERN`, `SUBSECTION_NUMBER_PATTERN`, `LIST_MARKER_PATTERN`, `LABEL_CELL_PATTERN`, `IMAGE_FILENAME_PATTERN`.

## Output

```
outputs/
├── FILE.md                 ← Markdown (always)
├── FILE.ir.json            ← Canonical IR (only with --ir or --parse-only)
├── images/{stem}/          ← Word, PDF & PowerPoint images
└── shapes/{stem}/          ← Excel shape captures (only with --shapes, if successful)
    ├── shapes_metadata.json
    └── *.png
```

## Standalone tools (debug)

```bash
# Parse only, dump IR JSON to stdout
python "<skill-dir>/tools/parse_word.py" "FILE.docx"
python "<skill-dir>/tools/parse_excel.py" "FILE.xlsx"
python "<skill-dir>/tools/parse_pdf.py" "FILE.pdf" --images-dir out/images
python "<skill-dir>/tools/parse_pptx.py" "FILE.pptx" --images-dir out/images

# Render existing IR JSON to MD on stdout
python "<skill-dir>/tools/render_word.py" "FILE.ir.json"   # works for PDF / PowerPoint IR too
python "<skill-dir>/tools/render_excel.py" "FILE.ir.json"  # needs the nested (non-slim) Excel IR

# Extract Excel shapes only (Windows + pywin32 + Excel)
python "<skill-dir>/tools/extract_shapes.py" "FILE.xlsx"
```

## File map

| File | Role |
|---|---|
| `tools/docs_to_md.py` | CLI entry, dispatches by extension |
| `tools/parse_word.py` | `.docx` → IR (canonical, flat) |
| `tools/parse_excel.py` | `.xlsx` → IR (nested sheets[]) |
| `tools/parse_pdf.py` | `.pdf` → IR (canonical, flat) via PyMuPDF (`fitz`) |
| `tools/parse_pptx.py` | `.pptx` → IR (canonical, flat) via python-pptx |
| `tools/render_word.py` | Canonical IR → Markdown (reused for PDF and PowerPoint) |
| `tools/render_excel.py` | Excel IR → Markdown (handles cell artifacts, kv-tables, etc.) |
| `tools/to_canonical_ir.py` | Excel: nested → flat canonical IR for disk |
| `tools/extract_shapes.py` | Windows COM Excel shape capture |
| `tools/merge_assets.py` | Inject captured shapes into Excel IR |
| `tools/corpus_profile.py` | Tunable heuristics + `DOCS_TO_MD_PROFILE` JSON overrides |
| `tools/log.py` | Logging utility (Excel side) |
| `tests/` | pytest smoke tests on synthetic documents |
| `build/docs-to-md.spec` | PyInstaller spec for a portable Windows build |
