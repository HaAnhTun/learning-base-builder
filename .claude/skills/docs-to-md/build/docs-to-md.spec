# -*- mode: python ; coding: utf-8 -*-
# PyInstaller spec for a portable onedir build of docs-to-md.
#
# From the folder that contains SKILL.md, with the python of a new virtual
# environment (steps: "Change the converter: steps" in SKILL.md):
#   python -m pip install -r build/requirements-build.txt
#   pyinstaller build/docs-to-md.spec --noconfirm --clean --workpath build/work --distpath dist
#
# Output: dist/docs-to-md/docs-to-md.exe (+ _internal/). Not committed.

from pathlib import Path

from PyInstaller.utils.hooks import collect_all, collect_submodules

ROOT = Path(SPECPATH).parent
TOOLS = ROOT / "tools"

# docs_to_md.py imports its parsers lazily inside functions, so static
# analysis cannot see them.
hiddenimports = [
    "parse_word", "render_word", "parse_excel", "render_excel", "parse_pdf",
    "parse_pptx",
    "extract_shapes", "merge_assets", "to_canonical_ir", "log",
    "corpus_profile",
    "win32com.client",
]
hiddenimports += collect_submodules("openpyxl")
hiddenimports += collect_submodules("docx")
hiddenimports += collect_submodules("PIL")

datas, binaries = [], []
# python-pptx ships XML templates it loads at runtime; its .py files are not
# needed as data, the modules are compiled into the exe.
_d, _b, _h = collect_all("pptx", include_py_files=False)
datas += _d
binaries += _b
hiddenimports += _h
_d, _b, _h = collect_all("pymupdf")
datas += _d
binaries += _b
hiddenimports += _h

excludes = [
    "pymupdf4llm", "torch", "transformers", "safetensors", "tokenizers",
    "hf_xet", "pyarrow", "scipy", "sklearn", "onnxruntime", "pandas",
    "matplotlib",
]

a = Analysis(
    [str(TOOLS / "docs_to_md.py")],
    pathex=[str(TOOLS)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    excludes=excludes,
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="docs-to-md",
    console=True,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    name="docs-to-md",
)
