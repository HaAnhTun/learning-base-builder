#!/usr/bin/env python3
"""
Corpus profile — heuristics that are tuned to a specific document
family. Edit this file (or pass overrides via the env var
`DOCS_TO_MD_PROFILE=/path/to/your_profile.json`) to retarget the
parser at a different document corpus without touching the parsing
code.

The defaults target technical-spec documents (FRD/TDD/FDD naming,
AL / Business Central code samples, mixed-language prose with
fullwidth CJK numbering). Override any key to retarget.

The values consumed here are:

  parse_word.py / parse_pdf.py:
    - DOC_TYPE_KEYWORDS        → metadata.type inference
    - DEFAULT_TAGS             → metadata.tags
    - AL_CODE_PATTERNS         → code-block detection regex set
    - CODE_LANGUAGE_HINTS      → language guessing
    - MONOSPACE_FONTS          → code via font

  parse_excel.py:
    - SECTION_NUMBER_PATTERN   → "1." / "1.1" / "２．"
    - SUBSECTION_NUMBER_PATTERN
    - LIST_MARKER_PATTERN
    - LABEL_CELL_PATTERN
    - IMAGE_FILENAME_PATTERN

Overriding from JSON: pass a flat dict with the same key names. Lists
of regex strings are auto-compiled. Missing keys keep the default.
"""

from __future__ import annotations

import json
import os
import re
from typing import Any, Dict, List, Pattern, Tuple


# ──────────────────────────────────────────────────────────────────────
# Default profile
# ──────────────────────────────────────────────────────────────────────

# Substring → doc_type. First match wins. Case-sensitive on purpose
# (file naming convention).
DOC_TYPE_KEYWORDS_DEFAULT: List[Tuple[str, str]] = [
    ("TDD", "TDD"),
    ("FRD", "FRD"),
    ("FDD", "FDD"),
]

# Tags written to metadata.tags for Word / PDF documents.
DEFAULT_TAGS_DEFAULT: List[str] = ["technical-doc"]

# Code-block detection regex (Word). Default set targets AL (Business
# Central) source; replace via AL_CODE_PATTERNS for other languages.
# Detection requires >=2 distinct hits to mark prose as code; a single
# keyword is never enough.
AL_CODE_PATTERNS_DEFAULT: List[str] = [
    r"\[EventSubscriber",
    r"procedure\s+\w+",
    r"local\s+procedure",
    r"begin\s*$",
    r"end\s*;",
    r"if\s+\w+\s+then\s+begin",
    r'tabledata\s+"',
    r'table\s+"',
    r'codeunit\s+"',
    r'page\s+"',
    r'report\s+"',
    r"permissionset\s+\d+",
    r"var\s*$",
    r"exit\(",
    r"Result\s*:=",
    r"FieldNo\s*:=",
]

# Language detect heuristics for fenced code blocks.
# {needle: language}. First-match wins.
CODE_LANGUAGE_HINTS_DEFAULT: List[Tuple[str, str]] = [
    ("def ", "python"),
    ("class ", "python"),
    ("import ", "python"),
    ("function", "javascript"),
    ("const ", "javascript"),
    ("let ", "javascript"),
    ("public class", "csharp"),
    ("private", "csharp"),
    ("<?php", "php"),
    ("<html", "html"),
    ("<div", "html"),
    ("SELECT ", "sql"),
    ("FROM ", "sql"),
    ("curl", "bash"),
    ("wget", "bash"),
]

MONOSPACE_FONTS_DEFAULT: List[str] = [
    "consolas", "courier new", "monaco", "monospace",
]

# Excel section header — top-level (e.g. "1.", "２．", "12.").
# Must match a whole leading "<digits><dot/fullwidth-dot>" with no digit
# right after the dot (so "1.1" is rejected here and falls through to
# the sub-section pattern).
SECTION_NUMBER_PATTERN_DEFAULT: List[str] = [
    r"^[１-９０-９]+[．.](?!\d)",
    r"^\d+[．.](?!\d)",
]

# Excel sub-section header (e.g. "1.1 Foo", "2.3.4 Bar").
SUBSECTION_NUMBER_PATTERN_DEFAULT: List[str] = [
    r"^\d+\.\d",
    r"^[１-９０-９]+[．]\d",
]

# Cell content that looks like a list item.
LIST_MARKER_PATTERN_DEFAULT: str = (
    r"^\d+[.．]\s"       # 1. 2.
    r"|^[A-Z][.)]\s"    # A) B)
    r"|^[①-⑳]"         # circled numbers
    r"|^・"             # Japanese bullet
    r"|^[-*]\s"         # - / * bullet
)

# Label-cell pattern (for "list label rows" like "A)" / "①" alone).
LABEL_CELL_PATTERN_DEFAULT: str = (
    r"^[A-Za-zＡ-Ｚａ-ｚ][.）)]\s*$"
    r"|^[①-⑩⑪-⑳]\s*$"
)

# Cells whose value is a bare image filename (not real data) — used to
# null out spreadsheet placeholders that mark where an image *should*
# render but contain no actual content.
IMAGE_FILENAME_PATTERN_DEFAULT: str = (
    r"^[\w\-.]+\.(jpe?g|png|bmp|gif|tiff?|webp)$"
)


# ──────────────────────────────────────────────────────────────────────
# Profile loader
# ──────────────────────────────────────────────────────────────────────

class CorpusProfile:
    """Holds the active profile values. Read once at module import.
    All consumers import the module-level `PROFILE` instance.
    """

    def __init__(self, overrides: Dict[str, Any] | None = None):
        ov = overrides or {}

        self.doc_type_keywords: List[Tuple[str, str]] = ov.get(
            "DOC_TYPE_KEYWORDS", DOC_TYPE_KEYWORDS_DEFAULT
        )
        self.default_tags: List[str] = ov.get(
            "DEFAULT_TAGS", DEFAULT_TAGS_DEFAULT
        )
        self.code_language_hints: List[Tuple[str, str]] = ov.get(
            "CODE_LANGUAGE_HINTS", CODE_LANGUAGE_HINTS_DEFAULT
        )
        self.monospace_fonts: set = set(
            ov.get("MONOSPACE_FONTS", MONOSPACE_FONTS_DEFAULT)
        )

        # Compiled regex.
        self.al_code_patterns: List[Pattern] = [
            re.compile(p, re.IGNORECASE)
            for p in ov.get("AL_CODE_PATTERNS", AL_CODE_PATTERNS_DEFAULT)
        ]
        self.section_number_re: List[Pattern] = [
            re.compile(p)
            for p in ov.get(
                "SECTION_NUMBER_PATTERN", SECTION_NUMBER_PATTERN_DEFAULT
            )
        ]
        self.subsection_number_re: List[Pattern] = [
            re.compile(p)
            for p in ov.get(
                "SUBSECTION_NUMBER_PATTERN",
                SUBSECTION_NUMBER_PATTERN_DEFAULT,
            )
        ]
        self.list_marker_re: Pattern = re.compile(
            ov.get("LIST_MARKER_PATTERN", LIST_MARKER_PATTERN_DEFAULT)
        )
        self.label_cell_re: Pattern = re.compile(
            ov.get("LABEL_CELL_PATTERN", LABEL_CELL_PATTERN_DEFAULT)
        )
        self.image_filename_re: Pattern = re.compile(
            ov.get(
                "IMAGE_FILENAME_PATTERN", IMAGE_FILENAME_PATTERN_DEFAULT
            ),
            re.IGNORECASE,
        )

    # Convenience helpers used by the parsers ---------------------------

    def infer_doc_type(self, filename: str, default: str) -> str:
        for needle, doc_type in self.doc_type_keywords:
            if needle in filename:
                return doc_type
        return default

    def tags(self) -> List[str]:
        return list(self.default_tags)

    def detect_code_language(self, text: str) -> str:
        for needle, lang in self.code_language_hints:
            if needle in text:
                return lang
        return ""


def _load_overrides() -> Dict[str, Any]:
    """Load JSON overrides if `DOCS_TO_MD_PROFILE=<path>` is set."""
    path = os.environ.get("DOCS_TO_MD_PROFILE")
    if not path:
        return {}
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception as e:
        import sys
        print(
            f"[corpus_profile] Failed to load {path}: {e} — using defaults",
            file=sys.stderr,
        )
        return {}


PROFILE = CorpusProfile(_load_overrides())
