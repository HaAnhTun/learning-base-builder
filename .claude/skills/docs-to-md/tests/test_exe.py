"""Test of a built exe: same Markdown as tools/docs_to_md.py for one file per format.

Skipped unless the environment variable DOCS_TO_MD_EXE names the exe. Run it with the
Python that built the exe, so that both sides use the same library versions.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from conftest import TOOLS

EXE = os.environ.get("DOCS_TO_MD_EXE")


@pytest.mark.skipif(not EXE, reason="DOCS_TO_MD_EXE is not set")
def test_exe_writes_the_same_markdown(samples: Path, tmp_path: Path) -> None:
    commands = {
        "exe": [str(Path(EXE).resolve())],
        "source": [sys.executable, str(TOOLS / "docs_to_md.py")],
    }
    texts = {}
    for name, command in commands.items():
        out = tmp_path / name
        r = subprocess.run([*command, str(samples), "-o", str(out)],
                           capture_output=True, text=True, encoding="utf-8")
        assert r.returncode == 0, f"{name}: {r.stderr}"
        texts[name] = {p.name: p.read_text(encoding="utf-8") for p in out.glob("*.md")}
    assert len(texts["source"]) == 4  # one per format
    assert texts["exe"] == texts["source"]
