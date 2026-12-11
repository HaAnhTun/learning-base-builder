---
name: docs-to-md-exe
description: "DEFAULT document-to-Markdown converter on Windows: turns Word (.docx), Excel (.xlsx), PDF (.pdf) and PowerPoint (.pptx) files or whole folders into Markdown (optionally canonical IR JSON) with a bundled portable exe, no Python or pip needed. Keeps headings, tables, lists, code blocks, images, slide speaker notes and chart data; optional Excel shape capture (needs Excel). TRIGGER when the user wants a document converted, extracted or ingested as Markdown/text/JSON, e.g. \"convert to markdown\", \"docx/word to md\", \"xlsx/excel to md\", \"pdf to md\", \"pptx/powerpoint/slides to md\", \"extract text from this pdf/deck\", \"prepare docs for NotebookLM/RAG/LLM\", \"chuyển sang markdown\", \"convert sang md\", \"chuyển file word/excel/pdf/powerpoint sang md\", \"マークダウンに変換\". SKIP: non-Windows hosts, or the user asks for the Python version or to change/test the converter code (use docs-to-md); creating or editing Office/PDF files (use the docx/xlsx/pptx/pdf skills)."
---

# docs-to-md-exe — AI Operating Guide

Converts `.docx` + `.xlsx` + `.pdf` + `.pptx` → IR JSON → Markdown through a **bundled Windows executable** (`docs-to-md.exe` + `_internal/`). It auto-dispatches per file extension, and all four formats share one canonical IR schema on disk.

**Paths:** commands below are relative to this skill's directory, written as `<skill-dir>` (the folder containing this `SKILL.md`). Substitute the real path, e.g. `& "<skill-dir>\docs-to-md.exe" ...` in PowerShell.

## Setup

**Nothing to install.** The Python runtime and all libraries are bundled inside `_internal/`. The whole skill folder must be present.

**Optional:** Excel `--shapes` (shape/diagram capture via Windows COM) needs **Microsoft Excel** installed on the host. Without Excel, `--shapes` falls back to text-only with a warning. No crash.

Windows x64 only.

## Usage

```powershell
# Single Word file → outputs\FILE.md (+ images extracted inline)
& "<skill-dir>\docs-to-md.exe" "FILE.docx"

# Single Excel file → outputs\FILE.md (text-only by default)
& "<skill-dir>\docs-to-md.exe" "FILE.xlsx"

# Single PDF file → outputs\FILE.md (+ images extracted)
& "<skill-dir>\docs-to-md.exe" "FILE.pdf"

# Single PowerPoint file → outputs\FILE.md (+ images extracted)
& "<skill-dir>\docs-to-md.exe" "FILE.pptx"

# Batch / mixed types / glob / directory (Word/PDF/PowerPoint run in parallel)
& "<skill-dir>\docs-to-md.exe" "*.docx" "*.xlsx" "*.pdf" "*.pptx" -j 4

# Also save canonical IR JSON, incremental
& "<skill-dir>\docs-to-md.exe" "docs\" --ir --skip-existing

# Inspect structure without rendering
& "<skill-dir>\docs-to-md.exe" "FILE.docx" --verify

# Excel: opt-in shape/diagram capture (needs Excel installed)
& "<skill-dir>\docs-to-md.exe" "FILE.xlsx" --shapes
```

Output goes to `.\outputs\` relative to the current working directory unless `-o` is given.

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
| `--shapes` | .xlsx | off | Opt-in Excel shape capture (needs Excel installed on host) |
| `--strikethrough` | .xlsx | `remove` | `preserve` (`~~text~~`) / `remove` / `ignore` for struck-through text |

Exit code: `0` on success, `1` if any file failed, any explicit input is missing or unsupported (`.doc`/`.xls`/`.xlsm`/`.ppt` get a "save it as ..." message), or nothing matched; `2` for invalid arguments (argparse). Inputs: an existing path is taken literally (names with `[ ]` work); globs may be absolute; Office lock files `~$name.*` are skipped; legacy files inside a directory are skipped with a warning. Inputs that would write the same output name (e.g. `a/same.xlsx` + `b/same.xlsx`, or `report.docx` + `report.xlsx`) get `same.md`, `same (2).md`, with a warning. Empty, password-protected and non-zip files fail with a plain message. Outputs are UTF-8 with LF line endings. `--skip-existing` skips a file only when every requested output (`.md`, and `.ir.json` with `--ir`) is newer than the source. `--verify` errors are one `[fail]` line (exit 1); `--debug` also turns on debug logging (Excel parser included).

## Output

```
outputs/
├── FILE.md                 ← Markdown (always)
├── FILE.ir.json            ← Canonical IR (only with --ir or --parse-only)
├── images/{stem}/          ← Word, PDF & PowerPoint images
└── shapes/{stem}/          ← Excel shape captures (only with --shapes + Excel)
    ├── shapes_metadata.json
    └── *.png
```

## Canonical IR schema (on disk)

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
- `type`: from filename keywords (`TDD` / `FRD` / `FDD`, case-sensitive), else `Unknown` (Word) / `Excel-Design` (Excel) / `PDF` (PDF) / `PowerPoint` (PowerPoint).
- `version`: `vX.Y` in the filename, else `1.0`.
- `tags`: `["technical-doc"]` (Word), `["technical-doc", "pdf"]` (PDF), `["technical-doc", "pptx"]` (PowerPoint), `["excel", "design"]` (Excel).
- `project` / `domain`: kept for schema compatibility, always empty.

**Heading levels:**
- Word: from style (Heading 1 → 1, Heading 2 → 2, Title → 1, Subtitle → 2).
- Excel: numbering depth (`1.` → 3, `1.1` → 4, `1.1.1` → 5; sheet name → level 2; capped at 6).
- PDF: font size relative to the page's median font size. Tables via PyMuPDF `find_tables()`. Document title from PDF metadata is prepended as h1. No OCR — scanned PDFs yield little text.
- PowerPoint: one level-2 heading per slide (`Slide N: <title>`) under the document title (level 1); a slide without a title placeholder takes its first text shape in the top third as title. Reading order by recursive XY-cut over shapes with content: columns first, then rows, so a timeline reads label → description per column; groups are ordered inside their own box. Footers are dropped: footer / slide-number / date placeholders, and short text (≤ 40 chars) in the bottom 15% that is the slide number or repeats on at least half the slides. Body/content placeholders and explicit `buChar`/`buAutoNum` paragraphs → `list` (nested levels indented); other text → `paragraph`; tables → `table`; charts → `table` (categories × series); pictures → `image` (alt text as caption); speaker notes → italic `Notes:` paragraph.

**Invariants:**
- 1 heading = 1 section. `sections[i].end_block < heading_positions[i+1]` (no overlap).
- Word: hyperlinks rendered inline as `[text](url)`; table cell content escapes `|` → `\|` and `\n` → space; `core_properties.title` preferred over filename.
- Excel: `wb.properties.title` / `.modified` preferred over filename / mtime. Sheet-internal types are mapped to canonical blocks (`kv-table` → `table` with `[Key, Value]` headers, `text` → `paragraph`, `mixed` → split, `diagram` → dropped).
- Excel cells: values as Excel displays them (number format: `15%`, `$1,234.50`, `00123`, `1,234,567`, fixed decimals; `TRUE`/`FALSE`; dates `YYYY-MM-DD`, times `HH:MM[:SS]`). A formula saved without a value (written by a script) shows its formula text `=A1+B1` with a warning. Hyperlinks become `text (url)`, cell comments `[Comment: ...]`. Rich-text runs keep their spaces; whole-cell strikethrough in `remove` mode counts as an empty cell (so a struck heading disappears too).
- Excel layout: a blank row ends a table (unless the gap rows carry borders); tables side by side are split only when 2+ fully blank columns separate them and no row pairs a lone cell on one side with data on the other. Numbered rows (`1.`, `1.1`, numbers stored as numbers) in a consecutive run or under a table row stay data, not headings. A 2-column key-value table renders with an empty header row; a first or last row with nothing on the right is text, not a pair. Hidden sheets, rows and columns (including hidden column ranges) are skipped in both Markdown and IR (a hidden sheet keeps only its heading, `metadata.hidden = true`). A cell holding only an image file name (e.g. `IMG_0001.JPG`) is treated as an image placeholder and dropped.
- Excel Markdown: a table is always followed by a blank line; text rows are one paragraph with hard line breaks (relative indentation kept, never a 4-space code block); text outside tables is escaped so `# x`, `- x`, `1. x`, `---`, `<tag>` stay literal; headings are escaped. IR cells are raw text (no Markdown escapes, newlines kept).
- PDF: metadata title preferred over filename; modDate/creationDate preferred over file mtime; image dir names are filesystem-safe.
- PowerPoint: `core_properties.title` / `.modified` preferred over filename / mtime, except generator defaults (`PptxGenJS Presentation`, `PowerPoint Presentation`, `Presentation1`, `Untitled…`) which fall back to the filename; shapes are matched by XML element, not `shape_id` (generators write duplicate ids); image dir names are filesystem-safe. Pictures keep their original format (`.wmf` / `.emf` may not display in every Markdown viewer).

## Tuning heuristics

Set `DOCS_TO_MD_PROFILE` to a JSON file to override parsing heuristics without rebuilding (missing keys keep defaults):

```powershell
$env:DOCS_TO_MD_PROFILE = "my.profile.json"
& "<skill-dir>\docs-to-md.exe" "docs\"
```

```json
{
  "DOC_TYPE_KEYWORDS": [["SPEC", "SPEC"]],
  "DEFAULT_TAGS": ["my-docs"],
  "AL_CODE_PATTERNS": ["\\bdef\\s+\\w+\\(", "\\breturn\\b"]
}
```

Keys: `DOC_TYPE_KEYWORDS`, `DEFAULT_TAGS`, `AL_CODE_PATTERNS` (Word code detection; defaults target AL / Business Central), `CODE_LANGUAGE_HINTS`, `MONOSPACE_FONTS`, `SECTION_NUMBER_PATTERN`, `SUBSECTION_NUMBER_PATTERN`, `LIST_MARKER_PATTERN`, `LABEL_CELL_PATTERN`, `IMAGE_FILENAME_PATTERN`.

## Caveats

- Windows x64 only. Won't run on macOS / Linux.
- `_internal/` must stay next to `docs-to-md.exe`; the EXE will not run without it.
- First launch may be slow while Windows Defender scans the binary.
- `--shapes` needs the Microsoft Excel app (COM automation).
- `.doc` / `.xls` / `.ppt` legacy formats are not supported.

## File map

| File | Role |
|---|---|
| `docs-to-md.exe` | PyInstaller bootloader; runs the bundled Python runtime |
| `_internal/` | Bundled Python 3.13 runtime + libraries (python-docx, openpyxl, PyMuPDF, python-pptx, Pillow, pywin32) |
| `README.txt` | End-user instructions (copy folder → run EXE), build info |
| `LICENSE` | MIT license for docs-to-md code |
| `THIRD_PARTY_NOTICES.txt` | Licenses of bundled third-party components |
| `SKILL.md` | This file — AI operating guide |
