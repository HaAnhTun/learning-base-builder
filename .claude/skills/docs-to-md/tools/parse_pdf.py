#!/usr/bin/env python3
"""Parse PDF document to canonical IR (same schema as parse_word).

Basic PDF parser using **PyMuPDF (fitz) only** — no pymupdf4llm, no torch,
no onnxruntime, no transformers. Extracts text, tables, and images
straightforwardly. Suitable for text-heavy PDFs (reports, specs, contracts).

Not suitable for:
  - Infographic / heavily-vector PDFs where text is embedded in images
  - Scanned PDFs (no OCR)
  - PDFs needing ML-powered layout reconstruction

Pipeline:
    .pdf → fitz.open() → per-page text + tables + images → flat IR blocks[]

The IR matches parse_word.py's schema so render_word.render_ir consumes
both transparently and downstream consumers can treat PDF and Word
documents identically.
"""

from __future__ import annotations

import re
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

try:
    import pymupdf as fitz  # PyMuPDF (the bare `fitz` alias is deprecated)
except ImportError as e:
    raise ImportError("PyMuPDF not installed. Run: pip install pymupdf") from e

_TOOLS_DIR = Path(__file__).parent
if str(_TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(_TOOLS_DIR))

from corpus_profile import PROFILE  # noqa: E402

_VERSION_RE = re.compile(r"v(\d+\.\d+)")


# ─────────────────────────────────────────────────────────────────────────────
# Metadata
# ─────────────────────────────────────────────────────────────────────────────

def _parse_pdf_date(raw: str) -> Optional[str]:
    """Convert PDF metadata date 'D:YYYYMMDDHHmmSS+ZZ' to ISO string."""
    if not raw or not raw.startswith("D:"):
        return None
    try:
        y = int(raw[2:6])
        mo = int(raw[6:8])
        d = int(raw[8:10])
        hh = int(raw[10:12]) if len(raw) >= 12 else 0
        mm = int(raw[12:14]) if len(raw) >= 14 else 0
        ss = int(raw[14:16]) if len(raw) >= 16 else 0
        return datetime(y, mo, d, hh, mm, ss).isoformat()
    except (ValueError, IndexError):
        return None


def _build_metadata(doc, pdf_path: Path) -> Dict[str, Any]:
    """Mirror parse_word's metadata schema for downstream parity."""
    filename = pdf_path.stem
    doc_type = PROFILE.infer_doc_type(filename, default="PDF")
    tags = PROFILE.tags() + ["pdf"]

    m = _VERSION_RE.search(filename)
    version = m.group(1) if m else ""

    meta = doc.metadata or {}
    title = (meta.get("title") or "").strip() or filename.replace("_", " ")

    date_iso = (
        _parse_pdf_date(meta.get("modDate", ""))
        or _parse_pdf_date(meta.get("creationDate", ""))
        or datetime.fromtimestamp(pdf_path.stat().st_mtime, tz=timezone.utc).isoformat()
    )

    return {
        "title": title,
        "type": doc_type,
        "version": version,
        "date": date_iso,
        "project": "",
        "domain": [],
        "tags": tags,
    }


# ─────────────────────────────────────────────────────────────────────────────
# Page extraction — text blocks
# ─────────────────────────────────────────────────────────────────────────────

def _extract_page_blocks(page) -> List[Dict[str, Any]]:
    """Extract text blocks from a page using fitz's native block API.

    Each block is a paragraph or heading-like text run. We detect headings
    by font size relative to the page's median font size.
    """
    blocks: List[Dict[str, Any]] = []
    page_dict = page.get_text("dict")
    if not page_dict or "blocks" not in page_dict:
        return blocks

    # Collect font sizes to pick a heading threshold per page
    font_sizes: List[float] = []
    for blk in page_dict["blocks"]:
        if blk.get("type") != 0:  # text block
            continue
        for line in blk.get("lines", []):
            for span in line.get("spans", []):
                if span.get("text", "").strip():
                    font_sizes.append(span.get("size", 0))

    if not font_sizes:
        return blocks

    median_size = sorted(font_sizes)[len(font_sizes) // 2]
    heading_threshold = median_size * 1.2

    for blk in page_dict["blocks"]:
        if blk.get("type") != 0:
            continue
        # Reassemble text + dominant font size for this block
        block_text_parts: List[str] = []
        block_sizes: List[float] = []
        for line in blk.get("lines", []):
            line_text_parts: List[str] = []
            for span in line.get("spans", []):
                t = span.get("text", "")
                if t:
                    line_text_parts.append(t)
                    block_sizes.append(span.get("size", 0))
            if line_text_parts:
                block_text_parts.append("".join(line_text_parts))

        text = "\n".join(block_text_parts).strip()
        if not text:
            continue

        dominant_size = max(block_sizes) if block_sizes else median_size

        # Heading detection: single short line, >20% bigger than median
        is_heading = (
            dominant_size > heading_threshold
            and "\n" not in text
            and len(text) < 200
        )

        if is_heading:
            # Heading level: larger = level 1, smaller = level 2/3
            ratio = dominant_size / median_size
            if ratio > 1.8:
                level = 1
            elif ratio > 1.4:
                level = 2
            else:
                level = 3
            blocks.append({"type": "heading", "level": level, "content": text})
        else:
            # Collapse internal newlines to spaces for paragraph
            paragraph_text = " ".join(text.split())
            if paragraph_text:
                blocks.append({"type": "paragraph", "content": paragraph_text})

    return blocks


# ─────────────────────────────────────────────────────────────────────────────
# Page extraction — tables
# ─────────────────────────────────────────────────────────────────────────────

def _extract_page_tables(page) -> List[Dict[str, Any]]:
    """Extract tables via fitz's built-in find_tables() (geometric detection)."""
    tables: List[Dict[str, Any]] = []
    try:
        tabs = page.find_tables()
    except Exception:
        return tables

    for tab in tabs:
        try:
            data = tab.extract()
        except Exception:
            continue
        if not data or len(data) < 1:
            continue

        # Treat first row as headers if it looks header-like, else synthesize
        headers = [str(c or "").strip() for c in data[0]]
        if not any(headers):
            continue

        rows: List[List[str]] = []
        for row in data[1:]:
            rows.append([str(c or "").strip() for c in row])

        tables.append({"type": "table", "headers": headers, "rows": rows})
    return tables


# ─────────────────────────────────────────────────────────────────────────────
# Page extraction — images
# ─────────────────────────────────────────────────────────────────────────────

def _extract_page_images(
    page,
    page_num: int,
    images_dir: Path,
    warnings: List[str],
) -> List[Dict[str, Any]]:
    """Extract raster images from the page; save as PNG. Failures go to `warnings`."""
    blocks: List[Dict[str, Any]] = []
    images_dir.mkdir(parents=True, exist_ok=True)

    try:
        img_list = page.get_images(full=True)
    except Exception:
        warnings.append(f"page {page_num + 1}: images could not be extracted")
        return blocks

    for idx, img in enumerate(img_list):
        xref = img[0]
        try:
            pix = fitz.Pixmap(page.parent, xref)
            # Convert CMYK / alpha to RGB before saving as PNG
            if pix.colorspace and pix.colorspace.n >= 4:
                pix = fitz.Pixmap(fitz.csRGB, pix)
            img_name = f"page{page_num + 1}_img{idx}.png"
            img_path = images_dir / img_name
            pix.save(str(img_path))
            pix = None  # free
            blocks.append({
                "type": "image",
                # Relative to the output folder, so Markdown links resolve from there.
                "image_path": img_path.relative_to(images_dir.parent.parent).as_posix(),
                "caption": "",
            })
        except Exception:
            warnings.append(f"page {page_num + 1}: image {idx + 1} could not be extracted")
            continue

    return blocks


def _no_text_warning(pages: List[int], n_pages: int) -> str:
    one = len(pages) == 1
    shown = ", ".join(str(p) for p in pages[:10]) + (", ..." if len(pages) > 10 else "")
    return (f"{len(pages)} of {n_pages} pages {'has' if one else 'have'} no extractable text "
            f"({'page' if one else 'pages'} {shown}; blank or scanned, no OCR)")


# ─────────────────────────────────────────────────────────────────────────────
# Hierarchy
# ─────────────────────────────────────────────────────────────────────────────

def _build_hierarchy(blocks: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Build `hierarchy.sections[]` so end_block invariants match parse_word."""
    sections: List[Dict[str, Any]] = []
    n = len(blocks)
    for idx, b in enumerate(blocks):
        if b.get("type") != "heading":
            continue
        level = b.get("level", 1)
        end = idx
        for j in range(idx + 1, n):
            if blocks[j].get("type") == "heading":
                break
            end = j
        sections.append({
            "level": level,
            "title": b.get("content", ""),
            "start_block": idx,
            "end_block": end,
        })
    return sections


# ─────────────────────────────────────────────────────────────────────────────
# Public API
# ─────────────────────────────────────────────────────────────────────────────

def parse_pdf(
    pdf_path: Path,
    *,
    images_dir: Optional[Path] = None,
    debug: bool = False,
) -> Dict[str, Any]:
    """Parse a PDF into canonical IR via plain PyMuPDF.

    Args:
        pdf_path: Path to .pdf file.
        images_dir: If provided, raster images are written here and emitted
                    as `image` blocks. If None, images are skipped.
        debug: Emit parse stats to stderr.

    Returns:
        IR dict — identical shape to parse_word's output. `_warnings` lists
        what could not be read.
    """
    pdf_path = Path(pdf_path)
    doc = fitz.open(str(pdf_path))
    # Close in finally: an open handle keeps the PDF locked on Windows.
    try:
        if doc.needs_pass:
            raise ValueError("password-protected PDF; remove the password and convert again")
        metadata = _build_metadata(doc, pdf_path)
        n_pages = doc.page_count

        blocks: List[Dict[str, Any]] = []
        warnings: List[str] = []
        no_text: List[int] = []  # page numbers

        # Prepend doc-title heading (level 1) if metadata has one
        pdf_title = metadata["title"]
        if pdf_title:
            blocks.append({"type": "heading", "level": 1, "content": pdf_title})

        for page_num in range(n_pages):
            page = doc.load_page(page_num)

            # Tables first (extract before text so text-block geometry knows about them)
            table_blocks = _extract_page_tables(page)
            text_blocks = _extract_page_blocks(page)
            if not text_blocks:
                no_text.append(page_num + 1)

            # Merge: tables interleaved at end of page (simple — fitz doesn't give us
            # block ordering between tables and text spans without extra work).
            blocks.extend(text_blocks)
            blocks.extend(table_blocks)

            # Images last per page
            if images_dir is not None:
                blocks.extend(_extract_page_images(page, page_num, images_dir, warnings))

        if no_text:
            warnings.insert(0, _no_text_warning(no_text, n_pages))
    finally:
        doc.close()

    ir: Dict[str, Any] = {
        "document_id": str(uuid.uuid4()),
        "source": str(pdf_path),
        "metadata": metadata,
        "hierarchy": {"sections": _build_hierarchy(blocks)},
        "entities": [],
        "blocks": blocks,
        "semantic_structure": {
            "sections": [], "relationships": [], "dependencies": [],
        },
        "_warnings": warnings,
    }

    if debug:
        n_headings = sum(1 for b in blocks if b.get("type") == "heading")
        n_tables = sum(1 for b in blocks if b.get("type") == "table")
        n_images = sum(1 for b in blocks if b.get("type") == "image")
        print(
            f"[parse_pdf] {pdf_path.name}: pages={n_pages} "
            f"blocks={len(blocks)} headings={n_headings} "
            f"tables={n_tables} images={n_images}",
            file=sys.stderr,
        )

    return ir


# ─────────────────────────────────────────────────────────────────────────────
# Standalone CLI
# ─────────────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    import argparse
    import io
    import json

    if hasattr(sys.stdout, "buffer"):
        sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

    parser = argparse.ArgumentParser(description="Parse PDF to IR JSON")
    parser.add_argument("file", help="PDF file path (.pdf)")
    parser.add_argument(
        "--images-dir", type=Path, default=None,
        help="Write extracted images here (omit to skip image extraction).",
    )
    parser.add_argument("--debug", action="store_true")
    args = parser.parse_args()

    if not Path(args.file).exists():
        print(f"File not found: {args.file}", file=sys.stderr)
        sys.exit(1)

    ir = parse_pdf(
        Path(args.file),
        images_dir=args.images_dir,
        debug=args.debug,
    )
    print(json.dumps(ir, ensure_ascii=False, indent=2))
