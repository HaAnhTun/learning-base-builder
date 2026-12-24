#!/usr/bin/env python3
"""Parse PowerPoint (.pptx) to canonical IR (same schema as parse_word).

Pipeline:
    .pptx → python-pptx → per slide: title + shapes in reading order
          → flat IR blocks[] → render_word.render_ir

Per slide:
  - `heading` level 2: "Slide N: <title>" (doc title is the level-1 heading)
  - text frames: bulleted paragraphs → `list`, others → `paragraph`
  - tables → `table` (first row = headers)
  - charts → `table` (categories x series values)
  - pictures → `image` (written to images_dir when given)
  - speaker notes → `paragraph` prefixed "Notes:"
Reading order: recursive XY-cut over shapes that carry content, splitting
into columns first, then into rows (a timeline reads label → description
per column); groups are ordered inside their own box. A slide without a
title placeholder takes its first top-third text shape as title. Footers
are dropped: footer / slide-number / date placeholders, and short text in
the bottom band that is the slide number or repeats on half the slides.
Generator default titles ("PptxGenJS Presentation"…) fall back to the
filename. Legacy .ppt is not supported.
"""

from __future__ import annotations

import re
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path
from collections import Counter
from typing import Any, Dict, List, Optional, Set, Tuple

try:
    from pptx import Presentation
    from pptx.enum.shapes import MSO_SHAPE_TYPE, PP_PLACEHOLDER
except ImportError as e:
    raise ImportError("python-pptx not installed. Run: pip install python-pptx") from e

_TOOLS_DIR = Path(__file__).parent
if str(_TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(_TOOLS_DIR))

from corpus_profile import PROFILE  # noqa: E402
from parse_pdf import _build_hierarchy  # noqa: E402

_VERSION_RE = re.compile(r"v(\d+\.\d+)")
_A_NS = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
_BULLET_PLACEHOLDERS = {PP_PLACEHOLDER.BODY, PP_PLACEHOLDER.OBJECT}
_FOOTER_PLACEHOLDERS = {PP_PLACEHOLDER.FOOTER, PP_PLACEHOLDER.SLIDE_NUMBER, PP_PLACEHOLDER.DATE}
# Titles that presentation generators write by default; not a real title.
_GENERATOR_TITLE_RE = re.compile(
    r"^(pptxgenjs presentation|powerpoint presentation|presentation\d*|untitled.*)$",
    re.IGNORECASE,
)
_FOOTER_BAND = 0.85     # bottom 15% of the slide height
_FOOTER_MAX_CHARS = 40
_TITLE_BAND = 1 / 3     # an inferred title must start in the top third
_TITLE_MAX_CHARS = 150


def _build_metadata(prs, pptx_path: Path) -> Dict[str, Any]:
    """Mirror parse_word's metadata schema for downstream parity."""
    filename = pptx_path.stem
    m = _VERSION_RE.search(filename)
    props = prs.core_properties
    title = (props.title or "").strip()
    if not title or _GENERATOR_TITLE_RE.match(title):
        title = filename.replace("_", " ")
    modified = props.modified or props.created
    date_iso = (
        modified.isoformat() if modified
        else datetime.fromtimestamp(pptx_path.stat().st_mtime, tz=timezone.utc).isoformat()
    )
    return {
        "title": title,
        "type": PROFILE.infer_doc_type(filename, default="PowerPoint"),
        "version": m.group(1) if m else "",
        "date": date_iso,
        "project": "",
        "domain": [],
        "tags": PROFILE.tags() + ["pptx"],
    }


Box = Tuple[int, int, int, int]  # left, top, right, bottom (EMU)


def _has_content(shp) -> bool:
    if shp.shape_type == MSO_SHAPE_TYPE.GROUP:
        return any(_has_content(c) for c in shp.shapes)
    if getattr(shp, "has_table", False) and shp.has_table:
        return True
    if getattr(shp, "has_chart", False) and shp.has_chart:
        return True
    if hasattr(shp, "image"):
        return True
    return shp.has_text_frame and bool(shp.text_frame.text.strip())


def _box(shp) -> Box:
    left, top = shp.left or 0, shp.top or 0
    height = shp.height or 0
    if getattr(shp, "has_table", False) and shp.has_table:
        # Generators often store a frame shorter than the rows it holds.
        height = max(height, sum(r.height or 0 for r in shp.table.rows))
    return (left, top, left + (shp.width or 0), top + height)


def _split(items: List[Tuple[Box, Any]], lo: int, hi: int) -> List[List[Tuple[Box, Any]]]:
    """Split where the projection on one axis has a gap (lo/hi: box indices)."""
    items = sorted(items, key=lambda it: it[0][lo])
    groups = [[items[0]]]
    edge = items[0][0][hi]
    for it in items[1:]:
        if it[0][lo] >= edge:
            groups.append([it])
        else:
            groups[-1].append(it)
        edge = max(edge, it[0][hi])
    return groups


def _xy_cut(items: List[Tuple[Box, Any]]) -> List[Tuple[Box, Any]]:
    """Recursive XY-cut: columns first, then rows, else top-left order."""
    if len(items) <= 1:
        return items
    columns = _split(items, 0, 2)
    if len(columns) > 1:
        return [it for g in columns for it in _xy_cut(g)]
    rows = _split(items, 1, 3)
    if len(rows) > 1:
        # Adjacent multi-column rows that still split into columns together
        # form one block (label row + description row of a timeline).
        merged = [rows[0]]
        for row in rows[1:]:
            prev = merged[-1]
            if (len(_split(prev, 0, 2)) > 1 and len(_split(row, 0, 2)) > 1
                    and len(_split(prev + row, 0, 2)) > 1):
                merged[-1] = prev + row
            else:
                merged.append(row)
        # Never a single group here: had every row merged, the column split
        # above would already have succeeded.
        return [it for g in merged for it in _xy_cut(g)]
    return sorted(items, key=lambda it: (it[0][1], it[0][0]))


def _reading_order(shapes) -> List[Any]:
    """Shapes with content in reading order; groups are ordered inside their own box."""
    items = [(_box(s), s) for s in shapes if _has_content(s)]
    out: List[Any] = []
    for _, shp in _xy_cut(items):
        if shp.shape_type == MSO_SHAPE_TYPE.GROUP:
            out.extend(_reading_order(shp.shapes))
        else:
            out.append(shp)
    return out


def _bottom_text(shp, slide_height: int) -> Optional[str]:
    """Short text of a top-level shape in the footer band, else None."""
    if not shp.has_text_frame or (shp.top or 0) < slide_height * _FOOTER_BAND:
        return None
    text = " ".join(shp.text_frame.text.split())
    return text if 0 < len(text) <= _FOOTER_MAX_CHARS else None


def _repeated_footers(prs) -> Set[str]:
    """Bottom-band texts that repeat on at least half the slides (and twice)."""
    counts: Counter = Counter()
    for slide in prs.slides:
        counts.update({t for t in (_bottom_text(s, prs.slide_height) for s in slide.shapes) if t})
    n = len(prs.slides)
    return {t for t, c in counts.items() if c >= 2 and c * 2 >= n}


def _is_footer(shp, slide_num: int, slide_height: int, footers: Set[str]) -> bool:
    if shp.is_placeholder and shp.placeholder_format.type in _FOOTER_PLACEHOLDERS:
        return True
    text = _bottom_text(shp, slide_height)
    return text is not None and (text == str(slide_num) or text in footers)


def _inferred_title(shp, slide_height: int) -> str:
    """Text of a shape usable as the slide title, else ''."""
    parent = shp._element.getparent()
    in_group = parent is None or not parent.tag.endswith("}spTree")  # coords are group-local
    if in_group or not shp.has_text_frame:
        return ""
    if getattr(shp, "has_table", False) and shp.has_table:
        return ""
    if (shp.top or 0) > slide_height * _TITLE_BAND:
        return ""
    paras = [t for t in (" ".join(p.text.split()) for p in shp.text_frame.paragraphs) if t]
    title = " ".join(paras)
    return title if 0 < len(paras) <= 2 and len(title) <= _TITLE_MAX_CHARS else ""


def _paragraph_text(p) -> str:
    """Paragraph text with hyperlinks rendered inline as [text](url)."""
    if not any(r.hyperlink.address for r in p.runs):
        return " ".join(p.text.replace("\v", " ").split())
    parts = []
    for r in p.runs:
        url = r.hyperlink.address
        parts.append(f"[{r.text}]({url})" if url and r.text.strip() else r.text)
    return " ".join("".join(parts).split())


def _bullet_kind(p, inherits_bullets: bool) -> Optional[str]:
    """'ordered' / 'bullet' / None, from explicit pPr or placeholder defaults."""
    pPr = p._p.pPr
    if pPr is not None:
        if pPr.find(f"{_A_NS}buNone") is not None:
            return None
        if pPr.find(f"{_A_NS}buAutoNum") is not None:
            return "ordered"
        if pPr.find(f"{_A_NS}buChar") is not None:
            return "bullet"
    return "bullet" if inherits_bullets else None


def _text_frame_blocks(shape) -> List[Dict[str, Any]]:
    inherits = (
        shape.is_placeholder
        and shape.placeholder_format.type in _BULLET_PLACEHOLDERS
    )
    blocks: List[Dict[str, Any]] = []
    for p in shape.text_frame.paragraphs:
        text = _paragraph_text(p)
        if not text:
            continue
        kind = _bullet_kind(p, inherits)
        if kind is None:
            blocks.append({"type": "paragraph", "content": text})
            continue
        item = "  " * p.level + text if p.level else text
        last = blocks[-1] if blocks else None
        if last and last["type"] == "list" and last["ordered"] == (kind == "ordered"):
            last["items"].append(item)
        else:
            blocks.append({"type": "list", "items": [item], "ordered": kind == "ordered"})
    return blocks


def _table_block(table) -> Optional[Dict[str, Any]]:
    data = [[cell.text.strip() for cell in row.cells] for row in table.rows]
    if not data or not any(data[0]):
        return None
    return {"type": "table", "headers": data[0], "rows": data[1:]}


def _fmt_value(v) -> str:
    if v is None:
        return ""
    return f"{v:g}" if isinstance(v, float) else str(v)


def _chart_blocks(chart) -> List[Dict[str, Any]]:
    blocks: List[Dict[str, Any]] = []
    if chart.has_title and chart.chart_title.has_text_frame:
        title = chart.chart_title.text_frame.text.strip()
        if title:
            blocks.append({"type": "paragraph", "content": f"Chart: {title}"})
    for plot in chart.plots:
        categories = [str(c) for c in plot.categories]
        series = list(plot.series)
        if not categories or not series:
            continue
        values = [list(s.values) for s in series]
        rows = [
            [cat] + [_fmt_value(vals[i]) if i < len(vals) else "" for vals in values]
            for i, cat in enumerate(categories)
        ]
        blocks.append({
            "type": "table",
            "headers": ["Category"] + [s.name or "" for s in series],
            "rows": rows,
        })
    return blocks


def _picture_block(
    shape, slide_num: int, idx: int, images_dir: Path,
) -> Optional[Dict[str, Any]]:
    try:
        image = shape.image
    except (AttributeError, ValueError):  # empty picture placeholder
        return None
    images_dir.mkdir(parents=True, exist_ok=True)
    img_path = images_dir / f"slide{slide_num}_img{idx}.{image.ext}"
    img_path.write_bytes(image.blob)
    return {
        "type": "image",
        # Relative to the output folder, so Markdown links resolve from there.
        "image_path": img_path.relative_to(images_dir.parent.parent).as_posix(),
        "caption": shape._element._nvXxPr.cNvPr.get("descr", "").strip(),  # alt text
    }


def _slide_blocks(
    slide, slide_num: int, images_dir: Optional[Path],
    slide_height: int, footers: Set[str],
) -> List[Dict[str, Any]]:
    # Shapes are matched by XML element, never by shape_id: generators such
    # as PptxGenJS write duplicate ids (a page number and a table, say).
    kept = [s for s in slide.shapes if not _is_footer(s, slide_num, slide_height, footers)]
    ordered = _reading_order(kept)

    title_shape = slide.shapes.title
    title = " ".join(title_shape.text.split()) if title_shape is not None else ""
    if title_shape is None and ordered:
        title = _inferred_title(ordered[0], slide_height)
        if title:
            title_shape = ordered[0]
    heading = f"Slide {slide_num}: {title}" if title else f"Slide {slide_num}"
    blocks: List[Dict[str, Any]] = [{"type": "heading", "level": 2, "content": heading}]

    n_img = 0
    for shp in ordered:
        if title_shape is not None and shp._element is title_shape._element:
            continue
        if getattr(shp, "has_table", False) and shp.has_table:
            tb = _table_block(shp.table)
            if tb:
                blocks.append(tb)
        elif getattr(shp, "has_chart", False) and shp.has_chart:
            blocks.extend(_chart_blocks(shp.chart))
        elif hasattr(shp, "image"):
            if images_dir is not None:
                img = _picture_block(shp, slide_num, n_img, images_dir)
                if img:
                    blocks.append(img)
                    n_img += 1
        elif shp.has_text_frame:
            blocks.extend(_text_frame_blocks(shp))

    if slide.has_notes_slide:
        notes = " ".join(slide.notes_slide.notes_text_frame.text.split())
        if notes:
            blocks.append({"type": "paragraph", "content": f"Notes: {notes}",
                           "formatting": {"italic": True}})
    return blocks


def parse_pptx(
    pptx_path: Path,
    *,
    images_dir: Optional[Path] = None,
    debug: bool = False,
) -> Dict[str, Any]:
    """Parse a .pptx into canonical IR.

    Args:
        pptx_path: Path to .pptx file.
        images_dir: If provided, pictures are written here and emitted as
                    `image` blocks. If None, pictures are skipped.
        debug: Emit parse stats to stderr.
    """
    pptx_path = Path(pptx_path)
    prs = Presentation(str(pptx_path))
    metadata = _build_metadata(prs, pptx_path)

    blocks: List[Dict[str, Any]] = [
        {"type": "heading", "level": 1, "content": metadata["title"]}
    ]
    footers = _repeated_footers(prs)
    for n, slide in enumerate(prs.slides, start=1):
        blocks.extend(_slide_blocks(slide, n, images_dir, prs.slide_height, footers))

    ir: Dict[str, Any] = {
        "document_id": str(uuid.uuid4()),
        "source": str(pptx_path),
        "metadata": metadata,
        "hierarchy": {"sections": _build_hierarchy(blocks)},
        "entities": [],
        "blocks": blocks,
        "semantic_structure": {
            "sections": [], "relationships": [], "dependencies": [],
        },
    }

    if debug:
        counts = {t: sum(1 for b in blocks if b["type"] == t)
                  for t in ("heading", "table", "list", "image")}
        print(
            f"[parse_pptx] {pptx_path.name}: slides={len(prs.slides)} "
            f"blocks={len(blocks)} " + " ".join(f"{k}s={v}" for k, v in counts.items()),
            file=sys.stderr,
        )
    return ir


if __name__ == "__main__":
    import argparse
    import io
    import json

    if hasattr(sys.stdout, "buffer"):
        sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

    parser = argparse.ArgumentParser(description="Parse PowerPoint to IR JSON")
    parser.add_argument("file", help="PowerPoint file path (.pptx)")
    parser.add_argument(
        "--images-dir", type=Path, default=None,
        help="Write extracted pictures here (omit to skip).",
    )
    parser.add_argument("--debug", action="store_true")
    args = parser.parse_args()

    if not Path(args.file).exists():
        print(f"File not found: {args.file}", file=sys.stderr)
        sys.exit(1)

    ir = parse_pptx(Path(args.file), images_dir=args.images_dir, debug=args.debug)
    print(json.dumps(ir, ensure_ascii=False, indent=2))
