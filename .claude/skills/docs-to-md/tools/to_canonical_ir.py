#!/usr/bin/env python3
"""
to_canonical_ir.py — Add the canonical flat layer to the nested Excel IR.

parse_excel emits a rich nested IR (sheets[].sections[].subsections[].blocks[])
because Excel design docs have meaningful per-sheet / per-screen structure.
The canonical on-disk schema (shared with Word / PDF) is flat:

    {
      "document_id": "...",
      "source": "...",
      "metadata": {...},
      "hierarchy": {"sections": [{"level", "title", "start_block", "end_block"}]},
      "blocks": [{"type", "content", ...}],   # flat list, indexed by start_block
      "entities": [],
      "semantic_structure": {"sections": [], "relationships": [], "dependencies": []}
    }

This module ENRICHES the existing nested IR in place — it does NOT replace
sheets[]. Both shapes coexist:

    ir["sheets"]                 ← render_excel / merge_assets read this
    ir["blocks"]                 ← canonical consumers read this
    ir["hierarchy"]["sections"]  ← canonical consumers read this

Block-type mapping (Excel-internal → canonical):
    heading, paragraph, code, list, table  →  unchanged
    image        →  image (path, alt become image_path, caption)
    kv-table     →  table (synthetic headers ["Key","Value"])
    text         →  paragraph (lines joined with indent)
    mixed        →  split into multiple paragraph/code/etc. blocks
    diagram      →  dropped (marker only; real images already inserted by merge_assets)
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List


_CANONICAL_BLOCK_TYPES = {
    "heading", "paragraph", "code", "list", "table", "image",
}


def to_canonical(
    ir: Dict[str, Any],
    xlsx_path,
    *,
    slim: bool = False,
) -> Dict[str, Any]:
    """
    Enrich `ir` in place with the flat canonical fields.

    When `slim=True`, returns a NEW dict that contains only the canonical
    fields (no `sheets[]`, no `_meta`) — suitable for writing to disk.
    Saves ~50% size by dropping the duplicated rich layer. The original
    `ir` is left unchanged in slim mode so the in-memory pipeline
    (render_excel, merge_assets) keeps reading `sheets[]`.

    When `slim=False` (default), enriches `ir` in place and returns it.
    """
    path = Path(xlsx_path)

    if "document_id" not in ir:
        ir["document_id"] = str(uuid.uuid4())

    if "metadata" not in ir:
        try:
            mtime = datetime.fromtimestamp(
                path.stat().st_mtime, tz=timezone.utc
            ).isoformat()
        except Exception:
            mtime = ""
        ir["metadata"] = {
            "title": path.stem,
            "type": "Excel-Design",
            "version": "",
            "source": ir.get("source", path.name),
            "date": mtime,
            "project": "",
            "domain": [],
            "tags": ["excel", "design"],
        }

    flat_blocks: List[Dict[str, Any]] = []

    for sheet in ir.get("sheets", []):
        sheet_name = sheet.get("name", "")
        sheet_meta = {"sheet": sheet_name}

        # Each sheet becomes a top-level (level=2) heading in the flat view
        # so text searches that mention the sheet name find the right region.
        flat_blocks.append({
            "type": "heading",
            "level": 2,
            "content": sheet_name,
            "metadata": dict(sheet_meta),
        })

        # Hidden sheets are skipped in the Markdown too: keep only the heading.
        if not sheet.get("visible", True):
            flat_blocks[-1]["metadata"]["hidden"] = True
            continue

        # Preamble blocks (before any section)
        for blk in sheet.get("preamble_blocks", []):
            for canonical in _to_canonical_blocks(blk, sheet_meta):
                flat_blocks.append(canonical)

        # Sections + subsections
        for section in sheet.get("sections", []):
            sec_title = section.get("title", "")
            sec_level = section.get("level", 3)

            flat_blocks.append({
                "type": "heading",
                "level": sec_level,
                "content": sec_title,
                "metadata": dict(sheet_meta),
            })

            for blk in section.get("blocks", []):
                for canonical in _to_canonical_blocks(blk, sheet_meta):
                    flat_blocks.append(canonical)

            for subsec in section.get("subsections", []):
                sub_title = subsec.get("title", "")
                sub_level = subsec.get("level", 4)
                sub_meta = dict(sheet_meta)
                sub_meta["parent_section"] = sec_title

                flat_blocks.append({
                    "type": "heading",
                    "level": sub_level,
                    "content": sub_title,
                    "metadata": sub_meta,
                })
                for blk in subsec.get("blocks", []):
                    for canonical in _to_canonical_blocks(blk, sub_meta):
                        flat_blocks.append(canonical)

    # Derive sections from heading positions: 1 heading = 1 section, end is
    # next_heading - 1 (or last block). Same invariant as the Word / PDF IR:
    # section[i].end_block < heading_positions[i+1].
    sections_flat = _sections_from_headings(flat_blocks)

    if slim:
        # Build a fresh dict with ONLY canonical fields. Drop sheets[]
        # (huge duplicate of content) and per-sheet _meta. Strip empty
        # metadata: {} from every block. Result is what gets saved to
        # disk — typically ~50% smaller than full IR.
        return {
            "document_id": ir["document_id"],
            "source": ir.get("source", path.name),
            "metadata": ir["metadata"],
            "hierarchy": {"sections": sections_flat},
            "blocks": [_strip_empty_metadata(b) for b in flat_blocks],
            "entities": ir.get("entities", []),
            "semantic_structure": ir.get("semantic_structure") or {
                "sections": [],
                "relationships": [],
                "dependencies": [],
            },
        }

    # Non-slim: enrich the existing ir in place so callers that hold a
    # reference get both the rich sheets[] and the new flat layer.
    ir["blocks"] = flat_blocks
    ir["hierarchy"] = {"sections": sections_flat}
    ir.setdefault("entities", [])
    ir.setdefault("semantic_structure", {
        "sections": [],
        "relationships": [],
        "dependencies": [],
    })

    return ir


def _sections_from_headings(
    blocks: List[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """1 heading = 1 section. Section ends just before the next heading.

    Same rule as the Word / PDF IR, so all formats produce sections
    that never overlap with subsequent headings.
    """
    heading_indices = [
        i for i, b in enumerate(blocks) if b.get("type") == "heading"
    ]
    if not heading_indices:
        return []
    last = len(blocks) - 1
    out: List[Dict[str, Any]] = []
    for idx, h_pos in enumerate(heading_indices):
        end = (
            heading_indices[idx + 1] - 1
            if idx + 1 < len(heading_indices)
            else last
        )
        out.append({
            "level": blocks[h_pos].get("level", 2),
            "title": blocks[h_pos].get("content", ""),
            "start_block": h_pos,
            "end_block": end,
        })
    return out


def _strip_empty_metadata(block: Dict[str, Any]) -> Dict[str, Any]:
    """Drop `metadata: {}` to save bytes; keep populated metadata as-is."""
    if not block.get("metadata"):
        out = {k: v for k, v in block.items() if k != "metadata"}
        return out
    return block


def _to_canonical_blocks(
    block: Dict[str, Any],
    parent_meta: Dict[str, Any],
) -> List[Dict[str, Any]]:
    """
    Map one Excel IR block to one or more canonical blocks.
    Returns [] for blocks that should be dropped (e.g. diagram markers).
    """
    btype = block.get("type")

    if btype in _CANONICAL_BLOCK_TYPES:
        return [_normalize_canonical(block, parent_meta)]

    if btype == "kv-table":
        rows = block.get("rows", [])
        content_lines = [" | ".join(r) for r in rows]
        return [{
            "type": "table",
            "headers": ["Key", "Value"],
            "rows": rows,
            "content": "\n".join(content_lines),
            "metadata": {**parent_meta, "original_type": "kv-table"},
        }]

    if btype == "text":
        lines = block.get("lines", [])
        rendered = "\n".join(
            ("  " * line.get("indent", 0)) + str(line.get("content", ""))
            for line in lines
        )
        return [{
            "type": "paragraph",
            "content": rendered,
            "metadata": {**parent_meta, "original_type": "text"},
        }]

    if btype == "mixed":
        # Each segment becomes a separate canonical block, preserving order.
        segments = block.get("segments", [])
        out: List[Dict[str, Any]] = []
        for seg in segments:
            out.extend(_to_canonical_blocks(seg, parent_meta))
        return out

    if btype == "diagram":
        # Marker block. Real images were already inserted by merge_assets
        # at the right row position. Drop the marker.
        return []

    # Unknown type — preserve as paragraph so nothing is silently lost.
    fallback_content = block.get("content")
    if fallback_content is None:
        fallback_content = str(block)
    return [{
        "type": "paragraph",
        "content": str(fallback_content),
        "metadata": {**parent_meta, "original_type": str(btype)},
    }]


def _normalize_canonical(
    block: Dict[str, Any],
    parent_meta: Dict[str, Any],
) -> Dict[str, Any]:
    """Ensure a canonical block has `content` + `metadata` populated."""
    out = dict(block)
    md = dict(out.get("metadata") or {})
    for k, v in parent_meta.items():
        md.setdefault(k, v)
    out["metadata"] = md

    if out.get("type") == "image":
        out["image_path"] = out.pop("path", "")
        out["caption"] = out.pop("alt", "")

    if "content" not in out or out["content"] is None:
        btype = out.get("type")
        if btype == "table":
            headers = out.get("headers", [])
            rows = out.get("rows", [])
            lines = []
            if headers:
                lines.append(" | ".join(headers))
            for row in rows:
                lines.append(" | ".join(str(c) for c in row))
            out["content"] = "\n".join(lines)
        elif btype == "list":
            out["content"] = "\n".join(out.get("items", []))
        elif btype == "image":
            out["content"] = out["caption"] or out["image_path"]
        else:
            out["content"] = ""
    else:
        out["content"] = str(out["content"])

    return out


if __name__ == "__main__":
    import json
    import sys

    if len(sys.argv) < 2:
        print("Usage: python to_canonical_ir.py <ir.json>", file=sys.stderr)
        sys.exit(1)

    ir_path = Path(sys.argv[1])
    ir = json.loads(ir_path.read_text(encoding="utf-8"))
    to_canonical(ir, ir.get("source", ir_path.stem))

    out_path = ir_path.with_suffix(".canonical.ir.json")
    out_path.write_text(
        json.dumps(ir, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(f"Canonical IR -> {out_path}")
    print(f"  blocks: {len(ir.get('blocks', []))}")
    print(f"  sections: {len(ir.get('hierarchy', {}).get('sections', []))}")
