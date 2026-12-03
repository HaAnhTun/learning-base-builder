#!/usr/bin/env python3
"""
merge_assets.py — Attach shape/image assets inline in IR blocks.

Assets are inserted as {'type': 'image', ...} blocks at the correct row
position within section['blocks'], interleaved with text/table blocks.
render_excel renders them inline as image links.

Matching strategy:
    - row known: row_start <= asset_row < next_section.row_start
    - fallback: nearest section by row distance
    - row unknown: ordinal fill (empty sections first, then first section)
"""

import sys
import json
import argparse
from pathlib import Path

_TOOLS_DIR = Path(__file__).parent
if str(_TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(_TOOLS_DIR))

from log import get_logger

log = get_logger("merge_assets")

POINTS_PER_ROW = 15


# ─────────────────────────────────────────────────────────────────────────────
# Section matching
# ─────────────────────────────────────────────────────────────────────────────

def _build_section_ranges(sections):
    """
    Pre-compute (row_start, next_row_start, section) tuples once per sheet.
    Pass the result to _find_section / _get_section_end to avoid rebuilding
    on every asset (was O(assets × sections); now O(sections + assets)).
    """
    ranges = []
    valid = [(s.get('row_start'), s) for s in sections if s.get('row_start') is not None]
    for i, (rs, sec) in enumerate(valid):
        row_end = valid[i + 1][0] if i + 1 < len(valid) else float('inf')
        ranges.append((rs, row_end, sec))
    return ranges


def _find_section(sections, row, ranges):
    for rs, row_end, sec in ranges:
        if rs <= row < row_end:
            return sec
    if ranges:
        return min(ranges, key=lambda r: abs(r[0] - row))[2]
    return sections[0] if sections else None


def _get_section_end(section, ranges):
    """Return the row_start of the next section, or None."""
    for i, (rs, row_end, sec) in enumerate(ranges):
        if sec is section:
            return row_end if row_end != float('inf') else None
    return None


def _find_best_container(section, row, row_bot):
    """
    If the section has subsections and the image's page band (row..row_bot)
    covers a subsection's content, place the image in that subsection.
    Returns the section itself when no subsection qualifies.
    """
    subsections = section.get('subsections', [])
    if not subsections:
        return section

    boundary = row_bot if row_bot is not None else row

    # All subsections whose row_start falls within the image's page band
    eligible = [s for s in subsections
                if s.get('row_start') is not None and s['row_start'] <= boundary]
    if eligible:
        # Use the deepest (last) eligible subsection
        return max(eligible, key=lambda s: s['row_start'])

    return section


# ─────────────────────────────────────────────────────────────────────────────
# Inline block insertion
# ─────────────────────────────────────────────────────────────────────────────

def _insert_image_block(section, image_block):
    """
    Insert an image block at the correct row position in section['blocks'].
    - Removes any 'diagram' marker blocks (real images replace them).
    - Uses row_bot (bottom of page band) as boundary: insert before first
      block whose row_start > row_bot, so the image appears after all text
      content that belongs to its page band.
    - Falls back to row (top) if row_bot is unavailable.
    """
    # Remove diagram marker — actual images replace it
    section['blocks'] = [b for b in section.get('blocks', [])
                         if b.get('type') != 'diagram']
    blocks = section['blocks']

    row_bot = image_block.get('row_bot')
    img_row = image_block.get('row') or 0
    boundary = row_bot if row_bot is not None else img_row

    # Find insertion point: before first block with row_start > boundary
    insert_idx = len(blocks)
    for i, blk in enumerate(blocks):
        blk_row = blk.get('row_start')
        if blk_row is not None and blk_row > boundary:
            insert_idx = i
            break

    blocks.insert(insert_idx, image_block)


def _has_image_blocks(section):
    return any(b.get('type') == 'image' for b in section.get('blocks', []))


def _assign_ordinal(sections, assets_without_row):
    """Assign row-unknown assets: empty sections first, then first section."""
    empty_sections = [s for s in sections if not _has_image_blocks(s)]
    for i, asset in enumerate(assets_without_row):
        target = empty_sections[i] if i < len(empty_sections) else sections[0]
        asset['alt'] = target.get('title', '')
        _insert_image_block(target, asset)


# ─────────────────────────────────────────────────────────────────────────────
# Public API
# ─────────────────────────────────────────────────────────────────────────────

def merge_assets(ir, shapes, images):
    """
    Insert shapes and images as inline image blocks in IR sections.

    Args:
        ir:     IR dict (from parse_excel)
        shapes: [{"sheet", "path", "top", "left"}]  top in points
        images: [{"sheet", "path", "row"}]           row is 0-based Excel row or None
    """
    shapes_by_sheet = {}
    for s in shapes:
        shapes_by_sheet.setdefault(s['sheet'], []).append(s)

    images_by_sheet = {}
    for img in images:
        images_by_sheet.setdefault(img['sheet'], []).append(img)

    for sheet_ir in ir.get('sheets', []):
        sheet_name = sheet_ir.get('name', '')
        sheet_shapes = shapes_by_sheet.get(sheet_name, [])
        sheet_images = images_by_sheet.get(sheet_name, [])

        if not sheet_shapes and not sheet_images:
            continue

        sections = sheet_ir.get('sections', [])
        if not sections:
            log.warning('[%s] no sections — assets skipped', sheet_name)
            continue

        # Build section ranges once per sheet — reused for every asset.
        section_ranges = _build_section_ranges(sections)

        ordinal_queue = []
        asset_counts = {}  # section title → count

        # ── Shapes: top (points) → row ────────────────────────────────────
        for shape in sorted(sheet_shapes, key=lambda s: s['top']):
            row = shape['top'] / POINTS_PER_ROW
            row_bot = shape.get('row_bot')
            section = _find_section(sections, row, section_ranges)
            # If < 30% of the image's row span falls within the matched
            # section, the page break fell before a section boundary —
            # rematch using the midpoint so the image lands in the section
            # that contains the majority of its content.
            if section is not None and row_bot and row_bot > row:
                sec_end = _get_section_end(section, section_ranges)
                if sec_end is not None and sec_end < row_bot:
                    sec_start = section.get('row_start') or row
                    overlap = min(sec_end, row_bot) - max(row, sec_start)
                    total = row_bot - row
                    if total > 0 and overlap / total < 0.3:
                        mid = (row + row_bot) / 2
                        section = _find_section(sections, mid, section_ranges) or section
            if section is not None:
                container = _find_best_container(section, row, row_bot)
                title = container.get('title', '')
                image_block = {
                    'type': 'image',
                    'path': shape['path'],
                    'row': row,
                    'row_bot': row_bot,
                    'alt': title,
                }
                _insert_image_block(container, image_block)
                # Clear diagram markers from parent section and all
                # subsections covered by this image's page band so no
                # stale placeholder appears alongside the real image.
                boundary = row_bot if row_bot is not None else row
                section['blocks'] = [
                    b for b in section.get('blocks', [])
                    if b.get('type') != 'diagram'
                ]
                for subsec in section.get('subsections', []):
                    rs = subsec.get('row_start')
                    # Also clean unpositioned subsections (row_start=None)
                    # — they are placeholder-only and real images cover them
                    if rs is None or rs <= boundary:
                        subsec['blocks'] = [
                            b for b in subsec.get('blocks', [])
                            if b.get('type') != 'diagram'
                        ]
                asset_counts[title] = asset_counts.get(title, 0) + 1
            else:
                ordinal_queue.append(
                    {'type': 'image', 'path': shape['path'], 'row': None, 'alt': ''}
                )

        # ── Images: row from anchor (0-based Excel row) ───────────────────
        for img in sheet_images:
            raw_row = img.get('row')
            if raw_row is not None:
                row = float(raw_row)
                section = _find_section(sections, row, section_ranges)
                if section is not None:
                    title = section.get('title', '')
                    image_block = {
                        'type': 'image',
                        'path': img['path'],
                        'row': row,
                        'alt': title,
                    }
                    _insert_image_block(section, image_block)
                    asset_counts[title] = asset_counts.get(title, 0) + 1
                else:
                    ordinal_queue.append(
                        {'type': 'image', 'path': img['path'], 'row': None, 'alt': ''}
                    )
            else:
                ordinal_queue.append(
                    {'type': 'image', 'path': img['path'], 'row': None, 'alt': ''}
                )

        # ── Ordinal fallback ──────────────────────────────────────────────
        if ordinal_queue:
            _assign_ordinal(sections, ordinal_queue)

        # ── Summary ───────────────────────────────────────────────────────
        for title, count in asset_counts.items():
            log.info('[%s] "%s" ← %d asset(s)', sheet_name, title, count)


# ─────────────────────────────────────────────────────────────────────────────
# Standalone CLI (debug)
# ─────────────────────────────────────────────────────────────────────────────

def main():
    from log import setup as setup_logging

    parser = argparse.ArgumentParser(
        description='Merge shape/image assets inline into IR blocks'
    )
    parser.add_argument('ir', help='IR JSON file (.ir.json)')
    parser.add_argument('--shapes', metavar='JSON',
                        help='shapes_metadata.json path')
    parser.add_argument('--images', metavar='JSON',
                        help='images_metadata.json path')
    parser.add_argument('-v', '--verbose', action='count', default=0,
                        help='Verbosity: -v (INFO), -vv (DEBUG). Default: silent.')
    args = parser.parse_args()
    setup_logging(args.verbose)

    ir_path = Path(args.ir).resolve()
    if not ir_path.exists():
        log.error('IR file not found: %s', ir_path)
        sys.exit(1)

    stem = ir_path.stem.replace('.ir', '').strip()

    shapes_path = (Path(args.shapes).resolve() if args.shapes else
                   ir_path.parent.parent / 'shapes' / stem / 'shapes_metadata.json')
    images_path = (Path(args.images).resolve() if args.images else
                   ir_path.parent.parent / 'images' / stem / 'images_metadata.json')

    shapes = (json.loads(shapes_path.read_text(encoding='utf-8'))
              if shapes_path.exists() else [])
    images = (json.loads(images_path.read_text(encoding='utf-8'))
              if images_path.exists() else [])

    if not shapes and not images:
        log.warning('no assets found')
        sys.exit(0)

    ir = json.loads(ir_path.read_text(encoding='utf-8'))
    merge_assets(ir, shapes, images)
    ir_path.write_text(json.dumps(ir, ensure_ascii=False, indent=2), encoding='utf-8')
    log.info('IR updated → %s', ir_path.name)


if __name__ == '__main__':
    main()
