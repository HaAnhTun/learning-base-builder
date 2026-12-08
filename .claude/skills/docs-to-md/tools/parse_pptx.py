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
Shapes are ordered top-to-bottom, then left-to-right; groups are flattened.
Legacy .ppt is not supported.
"""

from __future__ import annotations

import re
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

try:
    from pptx import Presentation
    from pptx.enum.shapes import MSO_SHAPE_TYPE, PP_PLACEHOLDER
except ImportError as e:
    raise ImportError("python-pptx not installed. Run: pip install python-pptx") from e

_TOOLS_DIR = Path(__file__).parent
if str(_TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(_TOOLS_DIR))

from corpus_profile import PROFILE  # noqa: E402
from parse_pdf import _build_hierarchy, sanitize_stem  # noqa: E402

_VERSION_RE = re.compile(r"v(\d+\.\d+)")
_A_NS = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
_BULLET_PLACEHOLDERS = {PP_PLACEHOLDER.BODY, PP_PLACEHOLDER.OBJECT}


def _build_metadata(prs, pptx_path: Path) -> Dict[str, Any]:
    """Mirror parse_word's metadata schema for downstream parity."""
    filename = pptx_path.stem
    m = _VERSION_RE.search(filename)
    props = prs.core_properties
    title = (props.title or "").strip() or filename.replace("_", " ")
    modified = props.modified or props.created
    date_iso = (
        modified.isoformat() if modified
        else datetime.fromtimestamp(pptx_path.stat().st_mtime, tz=timezone.utc).isoformat()
    )
    return {
        "title": title,
        "type": PROFILE.infer_doc_type(filename, default="PowerPoint"),
        "version": m.group(1) if m else "1.0",
        "date": date_iso,
        "project": "",
        "domain": [],
        "tags": PROFILE.tags() + ["pptx"],
    }


def _reading_order(shapes) -> List[Any]:
    """Flatten groups and sort top-to-bottom, then left-to-right."""
    flat: List[Any] = []
    for shp in shapes:
        if shp.shape_type == MSO_SHAPE_TYPE.GROUP:
            flat.extend(_reading_order(shp.shapes))
        else:
            flat.append(shp)
    return sorted(flat, key=lambda s: (s.top or 0, s.left or 0))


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
    shape, slide_num: int, idx: int, images_dir: Path, stem: str,
) -> Optional[Dict[str, Any]]:
    try:
        image = shape.image
    except (AttributeError, ValueError):  # empty picture placeholder
        return None
    images_dir.mkdir(parents=True, exist_ok=True)
    name = f"slide{slide_num}_img{idx}.{image.ext}"
    (images_dir / name).write_bytes(image.blob)
    return {
        "type": "image",
        "image_path": f"images/{stem}/{name}",
        "caption": shape._element._nvXxPr.cNvPr.get("descr", "").strip(),  # alt text
    }


def _slide_blocks(
    slide, slide_num: int, images_dir: Optional[Path], stem: str,
) -> List[Dict[str, Any]]:
    title_shape = slide.shapes.title
    title = " ".join(title_shape.text.split()) if title_shape is not None else ""
    heading = f"Slide {slide_num}: {title}" if title else f"Slide {slide_num}"
    blocks: List[Dict[str, Any]] = [{"type": "heading", "level": 2, "content": heading}]

    n_img = 0
    for shp in _reading_order(slide.shapes):
        if title_shape is not None and shp.shape_id == title_shape.shape_id:
            continue
        if getattr(shp, "has_table", False) and shp.has_table:
            tb = _table_block(shp.table)
            if tb:
                blocks.append(tb)
        elif getattr(shp, "has_chart", False) and shp.has_chart:
            blocks.extend(_chart_blocks(shp.chart))
        elif hasattr(shp, "image"):
            if images_dir is not None:
                img = _picture_block(shp, slide_num, n_img, images_dir, stem)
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
    stem = sanitize_stem(pptx_path.stem)

    blocks: List[Dict[str, Any]] = [
        {"type": "heading", "level": 1, "content": metadata["title"]}
    ]
    for n, slide in enumerate(prs.slides, start=1):
        blocks.extend(_slide_blocks(slide, n, images_dir, stem))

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
