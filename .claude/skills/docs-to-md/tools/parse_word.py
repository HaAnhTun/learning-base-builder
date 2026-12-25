#!/usr/bin/env python3
"""
Parse Word document to Intermediate Representation (IR).

The IR is rendered to Markdown by render_word.py and can also be written
to disk (--ir) for any downstream consumer (search index, chunker, ...).

Block types emitted: heading, paragraph, code, table, list, image.
section_with_table is intentionally NOT produced — headings and tables
are emitted as independent blocks.

Images are extracted inline at the position they appear in the document
(scanning <a:blip r:embed="rId..."/> inside each paragraph/table and
resolving via doc.part.related_parts), so MD renders images at the right
spot rather than appending all of them at the end.
"""

from __future__ import annotations

import json
import os
import re
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

try:
    from docx import Document
    from docx.oxml.ns import qn
except ImportError as e:
    raise ImportError(
        "python-docx not installed. Run: pip install python-docx"
    ) from e

# Tunable heuristics live in corpus_profile.py — edit there (or set
# DOCS_TO_MD_PROFILE=path/to/overrides.json) to retarget at a new
# document family without changing this file.
_TOOLS_DIR = Path(__file__).parent
if str(_TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(_TOOLS_DIR))

from corpus_profile import PROFILE  # noqa: E402


# Pre-compiled regexes (hot path) — sourced from PROFILE.
_AL_PATTERNS = PROFILE.al_code_patterns
_MONOSPACE_FONTS = PROFILE.monospace_fonts
# Entity-extraction patterns stay corpus-agnostic on purpose: they only
# fire on already-classified `code` / `table` blocks, so an unrelated
# corpus simply produces no entities (no false positives).
_AL_TABLE_RE = re.compile(r'table\s+"([^"]+)"', re.IGNORECASE)
_AL_PAGE_RE = re.compile(r'page\s+"([^"]+)"', re.IGNORECASE)
_AL_CODEUNIT_RE = re.compile(r'codeunit\s+"([^"]+)"', re.IGNORECASE)
_NUMBERED_RE = re.compile(r"^\d+\.")
_VERSION_RE = re.compile(r"v(\d+\.\d+)")
_BULLET_CHARS = {"•", "-", "*", "○", "●"}


def extract_document_metadata(doc, docx_path: Path) -> Dict[str, Any]:
    """Extract document metadata.

    Prefers `doc.core_properties.title` over filename when available.
    doc_type + tags come from the active corpus profile (see
    corpus_profile.py). `project` / `domain` are kept in the schema for
    compatibility but always empty.
    """
    filename = docx_path.stem
    doc_type = PROFILE.infer_doc_type(filename, default="Unknown")

    version_match = _VERSION_RE.search(filename)
    version = version_match.group(1) if version_match else ""

    tags = PROFILE.tags()

    title = filename.replace("_", " ")
    try:
        core_title = doc.core_properties.title
        if core_title and core_title.strip():
            title = core_title.strip()
    except Exception:
        pass

    # Prefer document's own modified time; fall back to file mtime.
    try:
        core_modified = doc.core_properties.modified
        if core_modified:
            date_iso = core_modified.isoformat()
        else:
            raise ValueError
    except Exception:
        date_iso = datetime.fromtimestamp(
            docx_path.stat().st_mtime, tz=timezone.utc
        ).isoformat()

    return {
        "title": title,
        "type": doc_type,
        "version": version,
        "date": date_iso,
        "project": "",
        "domain": [],
        "tags": tags,
    }


def parse_word(
    docx_path: Path,
    *,
    images_dir: Optional[Path] = None,
    debug: bool = False,
) -> Dict[str, Any]:
    """
    Parse a Word document and convert to IR.

    If `images_dir` is provided, inline images are written into it and
    emitted as `image` blocks at their original document position. If
    `images_dir` is None, images are skipped entirely (what --no-images
    does).
    """
    doc = Document(str(docx_path))
    metadata = extract_document_metadata(doc, docx_path)

    ir: Dict[str, Any] = {
        "document_id": str(uuid.uuid4()),
        "source": str(docx_path),
        "metadata": metadata,
        "hierarchy": {"sections": []},
        "entities": [],
        "blocks": [],
        "semantic_structure": {
            "sections": [],
            "relationships": [],
            "dependencies": [],
        },
        "_warnings": [],
    }

    if images_dir is not None:
        images_dir.mkdir(parents=True, exist_ok=True)

    # Pre-build element -> object lookup once. O(N) instead of O(N^2).
    para_by_elem = {p._element: p for p in doc.paragraphs}
    table_by_elem = {t._element: t for t in doc.tables}

    body_elements = doc.element.body
    temp_blocks: List[Dict[str, Any]] = []
    skipped = 0
    current_section: Optional[Dict[str, Any]] = None

    image_counter = [0]  # mutable holder so helpers can increment

    def append_block(block: Dict[str, Any]) -> None:
        nonlocal current_section
        block_index = len(temp_blocks)
        if block.get("type") == "heading":
            if current_section is not None:
                current_section["end_block"] = block_index - 1
            current_section = {
                "level": block.get("level", 1),
                "title": block.get("content", ""),
                "start_block": block_index,
                "end_block": block_index,
            }
            ir["hierarchy"]["sections"].append(current_section)
        elif current_section is not None:
            current_section["end_block"] = block_index
        ir["entities"].extend(extract_entities(block))
        temp_blocks.append(block)

    for i, elem in enumerate(body_elements):
        block: Optional[Dict[str, Any]] = None
        inline_images: List[Dict[str, Any]] = []

        if elem.tag.endswith("p"):
            para = para_by_elem.get(elem)
            if para is None:
                continue
            block = parse_paragraph(para, doc=doc)
            if images_dir is not None:
                inline_images = _extract_blips(
                    para._element, doc, images_dir, image_counter, ir["_warnings"]
                )
            if block is None and not inline_images:
                skipped += 1
                if debug and para.text.strip():
                    style = para.style.name if para.style else "None"
                    print(
                        f"[DEBUG] Skipped non-empty para {i}: "
                        f"'{para.text[:100]}' style={style}",
                        file=sys.stderr,
                    )
                continue
        elif elem.tag.endswith("tbl"):
            table = table_by_elem.get(elem)
            if table is None:
                continue
            block = parse_table(table)
            if images_dir is not None:
                inline_images = _extract_blips(
                    table._element, doc, images_dir, image_counter, ir["_warnings"]
                )
            if block is None and not inline_images:
                continue
        else:
            continue

        if block is not None:
            append_block(block)
        for img_block in inline_images:
            append_block(img_block)

    # Close the final section to the last block, if we never saw a closer.
    if current_section is not None and temp_blocks:
        last_idx = len(temp_blocks) - 1
        if current_section.get("end_block") is None or current_section["end_block"] < last_idx:
            current_section["end_block"] = last_idx

    if debug:
        print(
            f"Total elements: {len(body_elements)}, "
            f"Parsed: {len(temp_blocks)}, Skipped: {skipped}, "
            f"Images: {image_counter[0]}",
            file=sys.stderr,
        )

    merged_blocks = merge_consecutive_lists(temp_blocks)
    merged_blocks = merge_consecutive_code_blocks(merged_blocks)

    # Re-index hierarchy.sections after merging (list/code merges shift indices).
    if merged_blocks != temp_blocks:
        _reindex_sections(ir, merged_blocks)

    ir["blocks"].extend(merged_blocks)

    if debug:
        print(f"Parsed {len(ir['blocks'])} blocks from document", file=sys.stderr)

    return ir


def _extract_blips(
    element,
    doc,
    images_dir: Path,
    image_counter: List[int],
    warnings: List[str],
) -> List[Dict[str, Any]]:
    """Emit one image block per <a:blip> descendant of `element`. Failures go to `warnings`."""
    blocks: List[Dict[str, Any]] = []
    blip_tag = qn("a:blip")
    embed_attr = qn("r:embed")

    for blip in element.iter(blip_tag):
        rId = blip.get(embed_attr)
        if not rId:
            continue
        try:
            image_part = doc.part.related_parts[rId]
        except KeyError:
            image_counter[0] += 1
            warnings.append(f"image {image_counter[0]} could not be extracted")
            continue

        partname = str(image_part.partname)
        ext = os.path.splitext(partname)[1] or ".png"
        idx = image_counter[0]
        image_counter[0] += 1

        out_path = images_dir / f"image_{idx:03d}{ext}"
        try:
            out_path.write_bytes(image_part.blob)
        except Exception as e:
            warnings.append(f"image {idx + 1} could not be written: {e}")
            continue

        # Path is relative to outputs/ so MD links resolve from there.
        rel_path = str(out_path.relative_to(images_dir.parent.parent)).replace(os.sep, "/")
        original = os.path.basename(partname)
        blocks.append(
            {
                "type": "image",
                "content": original,
                "image_path": rel_path,
                "caption": original,
                "metadata": {},
            }
        )
    return blocks


def _reindex_sections(ir: Dict[str, Any], merged_blocks: List[Dict[str, Any]]) -> None:
    """Recompute section start/end block indices after list/code merging."""
    sections = ir["hierarchy"]["sections"]
    if not sections:
        return

    heading_positions: List[int] = [
        i for i, b in enumerate(merged_blocks) if b.get("type") == "heading"
    ]
    if len(heading_positions) != len(sections):
        # Mismatch (shouldn't happen — headings aren't merged), bail safely.
        return

    last = len(merged_blocks) - 1
    for idx, sec in enumerate(sections):
        sec["start_block"] = heading_positions[idx]
        sec["end_block"] = (
            heading_positions[idx + 1] - 1
            if idx + 1 < len(heading_positions)
            else last
        )


def merge_consecutive_lists(blocks: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Merge consecutive list blocks of the same kind."""
    merged: List[Dict[str, Any]] = []
    current: Optional[Dict[str, Any]] = None

    for block in blocks:
        if block.get("type") != "list":
            if current is not None:
                merged.append(current)
                current = None
            merged.append(block)
            continue

        if current is None:
            current = _new_list_run(block)
        elif current["ordered"] != block["ordered"]:
            merged.append(current)
            current = _new_list_run(block)
        else:
            current["items"].extend(block["items"])
            current["content"] = "\n".join(current["items"])

    if current is not None:
        merged.append(current)
    return merged


def _new_list_run(block: Dict[str, Any]) -> Dict[str, Any]:
    items = list(block["items"])
    return {
        "type": "list",
        "items": items,
        "ordered": block["ordered"],
        "content": "\n".join(items),
        "metadata": {},
    }


def merge_consecutive_code_blocks(blocks: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Merge consecutive code blocks into a single code block."""
    merged: List[Dict[str, Any]] = []
    current: Optional[Dict[str, Any]] = None

    for block in blocks:
        if block.get("type") != "code":
            if current is not None:
                merged.append(current)
                current = None
            merged.append(block)
            continue

        if current is None:
            current = {
                "type": "code",
                "content": block["content"],
                "language": block.get("language", ""),
                "metadata": {},
            }
        else:
            current["content"] += "\n" + block["content"]

    if current is not None:
        merged.append(current)
    return merged


def extract_entities(block: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Extract named entities (AL tables/pages/codeunits) from a block."""
    entities: List[Dict[str, Any]] = []
    block_type = block.get("type")
    content = block.get("content", "")

    if block_type == "code":
        for match in _AL_TABLE_RE.findall(content):
            entities.append(
                {"type": "table", "name": match, "context": "AL table definition"}
            )
        for match in _AL_PAGE_RE.findall(content):
            entities.append(
                {"type": "page", "name": match, "context": "AL page definition"}
            )
        for match in _AL_CODEUNIT_RE.findall(content):
            entities.append(
                {"type": "codeunit", "name": match, "context": "AL codeunit definition"}
            )
    elif block_type == "table":
        headers = block.get("headers", [])
        if "Field Name" in headers:
            for row in block.get("rows", []):
                if row:
                    entities.append(
                        {"type": "field", "name": row[0], "context": "Field definition"}
                    )

    return entities


def parse_paragraph(para, doc=None) -> Optional[Dict[str, Any]]:
    """Parse a Word paragraph into an IR block.

    `doc` is the parent Document used to resolve hyperlink relationship IDs.
    """
    if not para.text.strip():
        return None

    style_name = para.style.name if para.style else "Normal"
    text = _para_text_with_links(para, doc) if doc is not None else para.text
    text = text.strip()

    # Heading 1..9 from style.
    if style_name.startswith("Heading"):
        last = style_name.split()[-1]
        level = int(last) if last.isdigit() else 1
        return {
            "type": "heading", "level": level,
            "content": text, "metadata": {},
        }
    # Title / Subtitle styles map to level 1 / 2.
    if style_name == "Title":
        return {
            "type": "heading", "level": 1,
            "content": text, "metadata": {},
        }
    if style_name in ("Subtitle", "Subtitle Char"):
        return {
            "type": "heading", "level": 2,
            "content": text, "metadata": {},
        }

    if is_code_block(para):
        return {
            "type": "code",
            "content": para.text,
            "language": detect_code_language(para.text),
            "metadata": {},
        }

    if is_list_item(para):
        items = [text]
        return {
            "type": "list",
            "items": items,
            "ordered": is_numbered_list(para),
            "content": "\n".join(items),
            "metadata": {},
        }

    return {
        "type": "paragraph",
        "content": text,
        "formatting": extract_formatting(para),
        "metadata": {},
    }


def _para_text_with_links(para, doc) -> str:
    """Render paragraph text inline; replace hyperlink visible text with
    `[text](url)` Markdown so URLs survive into IR + downstream MD.
    """
    text = para.text
    try:
        for hl in para._element.iter(qn("w:hyperlink")):
            rId = hl.get(qn("r:id"))
            if not rId:
                continue
            try:
                url = doc.part.rels[rId].target_ref
            except KeyError:
                continue
            link_text = "".join(
                t.text or "" for t in hl.iter(qn("w:t"))
            )
            if link_text and link_text in text:
                text = text.replace(
                    link_text, f"[{link_text}]({url})", 1
                )
    except Exception:
        # Hyperlink walk is best-effort; fall back to plain text.
        pass
    return text


def parse_table(table) -> Optional[Dict[str, Any]]:
    """Parse a Word table into an IR block.

    Horizontal-merged cells share the same `<w:tc>` element, which python-docx
    surfaces as duplicate Cell objects in `row.cells`. Dedup by the underlying
    `_tc` element id so a 3-cell merge of "Header" stays a single column.
    Vertical merges already render empty in non-leading rows, so no special
    handling needed there.

    Cell text is escaped (`|` and newline) to keep the flat `content` view
    safe to embed into Markdown tables / downstream text.
    """
    if not table.rows:
        return None

    def _row_cells(row):
        seen: set = set()
        out: List[str] = []
        for cell in row.cells:
            cid = id(cell._tc)
            if cid in seen:
                continue
            seen.add(cid)
            out.append(cell.text.strip())
        return out

    def _esc(s: str) -> str:
        return s.replace("|", "\\|").replace("\n", " ").replace("\r", " ")

    rows: List[List[str]] = [_row_cells(row) for row in table.rows]
    # Pad short rows (e.g. horizontally-merged section-header rows) to the
    # widest row's column count. Markdown tables can't express colspan, so
    # we keep the leading cell's text and append empty cells.
    width = max((len(r) for r in rows), default=0)
    rows = [r + [""] * (width - len(r)) for r in rows]
    headers = rows[0] if rows else []
    data_rows = rows[1:] if len(rows) > 1 else []

    # `content` is a flat readable form for downstream consumers, alongside the
    # structured headers/rows used by render_word.
    content_lines: List[str] = []
    if headers:
        content_lines.append(" | ".join(_esc(h) for h in headers))
    for row in data_rows:
        content_lines.append(" | ".join(_esc(c) for c in row))

    return {
        "type": "table",
        "headers": headers,
        "rows": data_rows,
        "content": "\n".join(content_lines),
        "metadata": {},
    }


def is_code_block(para) -> bool:
    """Check if a paragraph should be treated as code.

    Detection layers (any one is sufficient):
      1. Paragraph style name contains 'Code' — strongest signal.
      2. Any monospace run font (consolas, courier new, ...).
      3. >=2 distinct AL_CODE_PATTERNS hits in the text (see
         corpus_profile.py; defaults target AL / Business Central).

    Why >=2: a single keyword like 'procedure' or 'var' in normal prose
    is enough to mis-mark prose as code. Two distinct code signals are a
    strong indicator of real source. Keeps recall on real code (it
    almost always has multiple tokens) while killing the prose false
    positives.
    """
    if para.style and "Code" in para.style.name:
        return True

    if para.runs:
        for run in para.runs:
            if run.font and run.font.name and run.font.name.lower() in _MONOSPACE_FONTS:
                return True

    text = para.text.strip()
    if not text:
        return False

    al_hits = sum(1 for pattern in _AL_PATTERNS if pattern.search(text))
    return al_hits >= 2


def detect_code_language(text: str) -> str:
    """Best-effort detection of code language (delegates to PROFILE)."""
    return PROFILE.detect_code_language(text)


def is_list_item(para) -> bool:
    """Check if a paragraph is a list item."""
    if para.style and "List" in para.style.name:
        return True

    text = para.text.strip()
    if not text:
        return False
    if text[0] in _BULLET_CHARS:
        return True
    if _NUMBERED_RE.match(text):
        return True
    return False


def is_numbered_list(para) -> bool:
    if para.style and "Number" in para.style.name:
        return True
    return bool(_NUMBERED_RE.match(para.text.strip()))


def extract_formatting(para) -> Dict[str, bool]:
    formatting = {
        "bold": False,
        "italic": False,
        "underline": False,
        "strikethrough": False,
    }
    for run in para.runs:
        if run.bold:
            formatting["bold"] = True
        if run.italic:
            formatting["italic"] = True
        if run.underline:
            formatting["underline"] = True
        if run.font.strike:
            formatting["strikethrough"] = True
    return formatting


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python parse_word.py <file.docx>", file=sys.stderr)
        sys.exit(1)

    docx_path = Path(sys.argv[1])
    # Standalone debug invocation: dump images next to the IR JSON.
    images_dir = docx_path.parent / "outputs" / "images" / docx_path.stem
    ir = parse_word(docx_path, images_dir=images_dir, debug=True)

    output_file = docx_path.parent / f"{docx_path.stem}.ir.json"
    with open(output_file, "w", encoding="utf-8") as f:
        json.dump(ir, f, ensure_ascii=False, indent=2)

    print(f"IR saved to {output_file}")
