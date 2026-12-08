# docs-to-md

Convert **Word (.docx)**, **Excel (.xlsx)**, **PDF (.pdf)** and **PowerPoint (.pptx)** documents to Markdown through one intermediate representation (IR). Optionally write the IR as JSON so other tools (search indexes, chunkers, LLM pipelines) can consume all four formats with the same schema.

Works as a **Claude Code skill**, a **command-line tool**, or a **portable Windows EXE**.

[Tiếng Việt](README.vi.md)

## Features

- Headings, paragraphs, tables, bullet/numbered lists, code blocks, hyperlinks.
- Inline images for Word, PDF and PowerPoint, written to `images/<stem>/` at their original position.
- Excel: section detection from numbering (`1.`, `1.1`, fullwidth `１．`), key/value tables, rich-text strikethrough handling, hidden rows/columns skipped.
- PowerPoint: one section per slide, nested bullets, tables, chart data as tables, speaker notes.
- Excel shapes/diagrams captured as images (opt-in, Windows + Microsoft Excel).
- Batch conversion of files, folders and globs; parallel workers; incremental `--skip-existing`.
- Tunable heuristics via a JSON profile, with no code changes.

## Install

Requires Python 3.9+.

### As a Claude Code skill

Clone into a skills folder (personal or per-project):

```bash
# personal (all projects)
git clone <repo-url> ~/.claude/skills/docs-to-md
# or per-project
git clone <repo-url> .claude/skills/docs-to-md

pip install -r ~/.claude/skills/docs-to-md/requirements.txt
```

Claude picks the skill up automatically. Ask e.g. *"convert docs/spec.docx to markdown"*.

### As a CLI

```bash
git clone <repo-url> docs-to-md
pip install -e ./docs-to-md            # core
pip install -e "./docs-to-md[shapes]"  # + Excel shape capture (Windows)

docs-to-md --help
```

Without installing, `python tools/docs_to_md.py ...` works the same.

## Usage

```bash
docs-to-md report.docx                       # → outputs/report.md
docs-to-md design.xlsx --shapes              # Excel + diagrams (Windows + Excel)
docs-to-md manual.pdf -o out/                # custom output dir
docs-to-md docs/ "*.pdf" -j 4 --ir           # batch, parallel, also write IR JSON
docs-to-md docs/ --skip-existing             # only re-convert changed files
docs-to-md spec.docx --verify                # print structure, no output
```

| Flag | Default | Description |
|---|---|---|
| `-o, --output` | `outputs` | Output directory |
| `--ir` | off | Also write `FILE.ir.json` |
| `--parse-only` | off | Write IR only, skip Markdown |
| `--verify` | off | Print structure of the first input and exit |
| `--skip-existing` | off | Skip files whose output is newer than the source |
| `-j, --workers` | `min(4, CPU)` | Parallel workers for Word/PDF/PowerPoint |
| `--no-images` | off | Skip image extraction (Word/PDF/PowerPoint) |
| `--shapes` | off | Capture Excel shapes via COM (Windows + Excel) |
| `--strikethrough` | `remove` | Excel struck-through text: `preserve` / `remove` / `ignore` |
| `--debug` | off | Verbose parse details on stderr |

### Output layout

```
outputs/
├── FILE.md
├── FILE.ir.json          (with --ir / --parse-only)
├── images/<stem>/        (Word / PDF / PowerPoint images)
└── shapes/<stem>/        (Excel shapes, with --shapes)
```

## IR schema

```json
{
  "document_id": "uuid",
  "source": "FILE.docx",
  "metadata": {"title": "", "type": "", "version": "", "date": "", "project": "", "domain": [], "tags": []},
  "hierarchy": {"sections": [{"level": 1, "title": "", "start_block": 0, "end_block": 5}]},
  "blocks": [{"type": "heading|paragraph|table|list|code|image", "...": "..."}],
  "entities": [],
  "semantic_structure": {}
}
```

One heading starts one section; sections never overlap the next heading. See [SKILL.md](SKILL.md) for the full set of rules per format.

## Customising heuristics

Defaults live in `tools/corpus_profile.py`. To retarget without editing code, set `DOCS_TO_MD_PROFILE` to a JSON file that overrides any key:

```json
{
  "DOC_TYPE_KEYWORDS": [["SPEC", "SPEC"]],
  "DEFAULT_TAGS": ["my-docs"],
  "AL_CODE_PATTERNS": ["\\bdef\\s+\\w+\\(", "\\breturn\\b"]
}
```

```bash
DOCS_TO_MD_PROFILE=my.profile.json docs-to-md docs/
```

The default code-detection patterns target AL (Business Central). Replace `AL_CODE_PATTERNS` for other languages. `*.profile.json` is git-ignored so project-specific profiles stay out of the repo.

## Portable Windows EXE

```powershell
pip install -e ".[build,shapes]"
pyinstaller build/docs-to-md.spec --noconfirm --clean --workpath build/work --distpath dist
# → dist/docs-to-md/docs-to-md.exe  (+ _internal/, ~90 MB)
```

Copy the whole `dist/docs-to-md/` folder; it needs no Python on the target machine.

## Development

```bash
pip install -e ".[test]"
pytest
```

Tests generate their own `.docx` / `.xlsx` / `.pdf` / `.pptx` fixtures; no real documents are stored in the repo.

## Limitations

- PDF: no OCR (scanned PDFs yield little text); complex multi-column layouts may be read in block order.
- Excel shape capture needs Windows, `pywin32` and an installed Microsoft Excel.
- PowerPoint: reading order is geometric (columns, then rows), so unusual layouts may still read out of order; repeated footers and page numbers are dropped; SmartArt and plain drawn shapes without text are skipped; `.wmf` / `.emf` pictures are kept as-is and may not display in every Markdown viewer.
- `.doc` / `.xls` / `.ppt` (legacy binary formats) are not supported; save them as `.docx` / `.xlsx` / `.pptx` first.

## License

[MIT](LICENSE)
