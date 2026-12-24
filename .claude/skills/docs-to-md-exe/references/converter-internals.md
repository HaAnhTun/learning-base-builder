# docs-to-md-exe: converter internals

Reference for `SKILL.md`. `<skill-dir>` is the folder that contains `SKILL.md`. Python names below (`parse_word`, `to_canonical_ir`, ...) belong to the source in docs-to-md, which is compiled into the exe.

Contents:
- [Canonical IR schema (on disk)](#canonical-ir-schema-on-disk)
- [Tuning heuristics (corpus profile)](#tuning-heuristics-corpus-profile)
- [File map](#file-map)

## Canonical IR schema (on disk)

All four formats produce the same disk schema:

```json
{
  "document_id": "uuid",
  "source_id": "12 hex digits",
  "source": "FILE.docx | FILE.xlsx | FILE.pdf | FILE.pptx",
  "metadata": {"title", "type", "version", "date", "project", "domain": [], "tags": [...]},
  "hierarchy": {"sections": [{"level", "title", "start_block", "end_block"}]},
  "blocks": [...],
  "entities": [...],
  "semantic_structure": {...}
}
```

**`source_id`** (added by the converter): SHA-256 prefix of the full source path, the same value as `id=` in the last line of `FILE.md`; `text=` there is a SHA-256 prefix of the Markdown above that line. The next run compares them to decide whether it may replace the files. Edits to a `.ir.json` are not detected.

**Block types**: `heading` (level), `paragraph` (formatting), `table` (headers + rows), `list` (items + ordered), `code` (language), `image` (image_path + caption; the path is relative to the output folder, for Excel shape captures absolute).

**Metadata:** every format writes `title`, `type`, `version`, `date`, `project`, `domain`, `tags`; Excel additionally writes `source` (file name).
- `type`: from filename keywords (`TDD` / `FRD` / `FDD` by default, case-sensitive), else `Unknown` (Word) / `Excel-Design` (Excel) / `PDF` (PDF) / `PowerPoint` (PowerPoint). These four values mean that no type was found in the filename.
- `version`: `vX.Y` in the filename, else empty.
- `tags`: `["technical-doc"]` (Word), `["technical-doc", "pdf"]` (PDF), `["technical-doc", "pptx"]` (PowerPoint), `["excel", "design"]` (Excel).
- `project` / `domain`: kept for schema compatibility, always empty.
- Document properties win over the file name and file time. If title or date matters for the task and the two differ, give the user both values.

**Heading levels:**
- Word: from style (Heading 1 → 1, Heading 2 → 2, Title → 1, Subtitle → 2).
- Excel: numbering depth (`1.` → 3, `1.1` → 4, `1.1.1` → 5; sheet name → level 2; capped at 6).
- PDF: font size relative to the page's median font size (PyMuPDF `fitz` text blocks). Tables via `page.find_tables()`, images via `page.get_images()`. Document title from `doc.metadata['title']` is prepended as h1. No OCR — scanned PDFs yield little text.
- PowerPoint: one level-2 heading per slide (`Slide N: <title>`) under the document title (level 1); a slide without a title placeholder takes its first text shape in the top third as title. Reading order by recursive XY-cut over shapes with content: columns first, then rows, so a timeline reads label → description per column; groups are ordered inside their own box. Footers are dropped: footer / slide-number / date placeholders, and short text (≤ 40 chars) in the bottom 15% that is the slide number or repeats on at least half the slides. Body/content placeholders and explicit `buChar`/`buAutoNum` paragraphs → `list` (nested levels indented); other text → `paragraph`; tables → `table`; charts → `table` (categories × series); pictures → `image` (alt text as caption); speaker notes → italic `Notes:` paragraph.

**Invariants (don't break):** `python -m pytest` in docs-to-md has at least one test for each bullet below, but not for every value or combination in it: read the bullets that your change touches as well. A new invariant comes with a test.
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
- Excel cells: values as Excel displays them (number format: `15%`, `$1,234.50`, `00123`, `1,234,567`, fixed decimals; `TRUE`/`FALSE`; dates `YYYY-MM-DD`, times `HH:MM[:SS]`). A formula saved without a value (written by a script) shows its formula text `=A1+B1` with a warning. Hyperlinks become `text (url)`, cell comments `[Comment: ...]`. Rich-text runs keep their spaces; whole-cell strikethrough in `remove` mode counts as an empty cell (so a struck heading disappears too, and a fully struck row is left out).
- Excel layout: a blank row ends a table (unless the gap rows carry borders); hidden and fully struck rows are left out and do not end a table; tables side by side are split only when 2+ fully blank columns separate them and no row pairs a lone cell on one side with data on the other. Numbered rows (`1.`, `1.1`, numbers stored as numbers) in a consecutive run or under a table row stay data, not headings. A 2-column key-value table renders with an empty header row; a first or last row with nothing on the right is text, not a pair. Hidden sheets, rows and columns (including hidden column ranges) are skipped in both Markdown and IR (a hidden sheet keeps only its heading, `metadata.hidden = true`). A cell holding only an image file name (e.g. `IMG_0001.JPG`) and alone in its row is treated as an image placeholder and dropped; beside other cells the name stays as text.
- Excel Markdown: a table is always followed by a blank line; text rows are one paragraph with hard line breaks (relative indentation kept, never a 4-space code block); text outside tables is escaped so `# x`, `- x`, `1. x`, `---`, `<tag>` stay literal; headings are escaped. IR cells are raw text (no Markdown escapes, newlines kept).
- PDF: `doc.metadata['title']` preferred over filename; modDate/creationDate preferred over file mtime. The image folder has the same name as the `.md`; links are percent-encoded, so names with `&` / spaces / brackets work. In all formats, final dots of a file name are left out of the output name, because Windows drops them from folder names.
- PowerPoint: `core_properties.title` / `.modified` preferred over filename / mtime, except generator defaults (`PptxGenJS Presentation`, `PowerPoint Presentation`, `Presentation1`, `Untitled…`) which fall back to the filename; shapes are matched by XML element, not `shape_id` (generators write duplicate ids); the image folder has the same name as the `.md`; links are percent-encoded. Pictures keep their original format (`.wmf` / `.emf` may not display in every Markdown viewer). List items carry nesting as leading spaces (2 per level), which `render_word.render_list` turns into indented Markdown. Legacy `.ppt` is not supported.

## Tuning heuristics (corpus profile)

Parsing heuristics live in `tools/corpus_profile.py` of docs-to-md. Override any of them without editing code by pointing `DOCS_TO_MD_PROFILE` at a JSON file with the same key names (regex lists are compiled automatically; missing keys keep defaults):

```powershell
$env:DOCS_TO_MD_PROFILE = "my.profile.json"
& "<skill-dir>\docs-to-md.exe" "docs"
```

```json
{
  "DOC_TYPE_KEYWORDS": [["SPEC", "SPEC"], ["Design", "Design"]],
  "DEFAULT_TAGS": ["my-docs"],
  "AL_CODE_PATTERNS": ["\\bdef\\s+\\w+\\(", "\\breturn\\b"]
}
```

Keys: `DOC_TYPE_KEYWORDS`, `DEFAULT_TAGS`, `AL_CODE_PATTERNS` (Word code detection; defaults target AL / Business Central), `CODE_LANGUAGE_HINTS`, `MONOSPACE_FONTS`, `SECTION_NUMBER_PATTERN`, `SUBSECTION_NUMBER_PATTERN`, `LIST_MARKER_PATTERN`, `LABEL_CELL_PATTERN`, `IMAGE_FILENAME_PATTERN`.

Value forms: `DOC_TYPE_KEYWORDS` and `CODE_LANGUAGE_HINTS` are lists of `[text, label]` pairs. `DEFAULT_TAGS`, `MONOSPACE_FONTS` (lower case), `AL_CODE_PATTERNS`, `SECTION_NUMBER_PATTERN` and `SUBSECTION_NUMBER_PATTERN` are lists of strings, also for one value. `LIST_MARKER_PATTERN`, `LABEL_CELL_PATTERN` and `IMAGE_FILENAME_PATTERN` are one regex string.

If the file is missing or not valid JSON, the run prints `Failed to load ... using defaults`, converts with the defaults and still exits 0: correct the path or the file and convert again.

## File map

| File | Role |
|---|---|
| `docs-to-md.exe` | PyInstaller bootloader; runs the bundled Python runtime |
| `_internal/` | Bundled Python 3.13 runtime + libraries (python-docx, openpyxl, PyMuPDF, python-pptx, Pillow, pywin32) |
| `README.txt` | End-user instructions (copy folder → run EXE), build info |
| `LICENSE` | MIT license for docs-to-md code |
| `THIRD_PARTY_NOTICES.txt` | Licenses of bundled third-party components |
| `SKILL.md` | AI operating guide |
| `references/converter-internals.md` | This file: IR schema, detection rules, profile |
