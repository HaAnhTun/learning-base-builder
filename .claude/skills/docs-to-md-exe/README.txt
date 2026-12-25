docs-to-md — portable Windows CLI
==================================

Convert Word (.docx), Excel (.xlsx), PDF (.pdf), and PowerPoint (.pptx)
documents to Markdown.
No Python install required on this machine.

PDF support uses PyMuPDF: text, headings (by font size), tables and
embedded raster images. No OCR (scanned PDFs yield little text).
Images are extracted to images/{stem}/ next to the output MD.

PowerPoint support uses python-pptx: one section per slide, nested
bullets, tables, chart data (as tables), pictures and speaker notes.
Legacy .ppt is not supported (save as .pptx first).

USAGE
-----
Replace docs-to-md.exe with its full path as in step 2 of
DEPLOY ON A NEW MACHINE.

  docs-to-md.exe "FILE.docx"
  docs-to-md.exe "FILE.xlsx"
  docs-to-md.exe "FILE.pdf"
  docs-to-md.exe "FILE.pptx"
  docs-to-md.exe "*.docx" "*.xlsx" "*.pdf" "*.pptx" -j 4 --ir
  docs-to-md.exe "docs" --skip-existing    (folder, skip up-to-date files)
  docs-to-md.exe "FILE.xlsx" --shapes      (needs Excel installed; falls back to text-only otherwise)
  docs-to-md.exe "FILE.pdf" --no-images    (skip image extraction)
  docs-to-md.exe --help

OUTPUT (default: .\outputs\)
----------------------------
  outputs\FILE.md          Markdown (always, except with --parse-only)
  outputs\FILE.ir.json     Canonical IR (only with --ir or --parse-only)
  outputs\images\{stem}\   Word + PDF + PowerPoint extracted images
  outputs\shapes\{stem}\   Excel shapes (only with --shapes + Excel installed)

DEPLOY ON A NEW MACHINE
-----------------------
1. Copy the entire folder containing this README (docs-to-md.exe + _internal\).
   Check: "<folder>\docs-to-md.exe" --help prints the usage text (in
   PowerShell put & in front). <folder> is the full path of the copied
   folder. If it reports a missing DLL, "not a valid application" or "not
   compatible with the version of Windows", the copy is incomplete: copy
   the whole folder again (from a Git repository: after git lfs pull).
2. Go to the folder with your documents and convert one file:
     Command Prompt:  "<folder>\docs-to-md.exe" "FILE.docx"
     PowerShell:      & "<folder>\docs-to-md.exe" "FILE.docx"
   Done when the last line shows failed=0 and outputs\FILE.md contains the
   text of the document. A line that starts with [fail] names the file and
   the reason (exit code 1); the other files are still converted.

NOTES
-----
- The _internal\ folder MUST stay next to docs-to-md.exe. Do not delete it.
- --shapes for Excel needs Microsoft Excel installed on the target machine
  (pywin32 is bundled, but COM automation requires the actual Excel app).
  Without Excel, --shapes degrades gracefully to text-only.
- Parsing heuristics can be overridden with a JSON file via the
  DOCS_TO_MD_PROFILE environment variable (see
  references\converter-internals.md).
- If a run was stopped, run the same command again with --skip-existing:
  files that are up to date are skipped, the rest is converted. An
  existing FILE.md that was edited or made from another document is kept;
  if new text is written, it goes to FILE (2).md or the next free number.
- First launch may be slightly slow as Windows scans the binary.

BUILD INFO
----------
  docs-to-md 1.0.0, built 2026-12-24
  Windows x64, Python 3.13.2, PyInstaller 6.22.3
  PyMuPDF 1.28.2, python-docx 1.2.0, openpyxl 3.1.5, python-pptx 1.0.2,
  Pillow 13.0.0, pywin32 312

LICENSE
-------
docs-to-md code: MIT (see LICENSE).
Bundled third-party components keep their own licenses
(see THIRD_PARTY_NOTICES.txt).
