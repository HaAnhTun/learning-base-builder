#!/usr/bin/env python3

import sys
import io
from pathlib import Path

_TOOLS_DIR = Path(__file__).parent
if str(_TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(_TOOLS_DIR))

from log import get_logger

log = get_logger("render_excel")


# ─────────────────────────────────────────────────────────────────────────────
# Block renderers
# ─────────────────────────────────────────────────────────────────────────────

def _clean_cell(value):
    """
    Strip Excel-leak artifacts from a single cell:
      - `_x000D_` and its escaped variant `\\_x000D\\_` → `<br>` (Excel CR)
      - Literal `00:00:00` → empty (Excel default time on blank cells)
      - Trim outer whitespace
    """
    s = '' if value is None else str(value)
    if not s:
        return ''
    s = s.replace('\\_x000D\\_', '<br>').replace('_x000D_', '<br>')
    s = s.strip()
    if s == '00:00:00':
        return ''
    return s


def _drop_empty_columns(headers, rows):
    """
    Drop columns where every cell (header + every data row) is empty.
    Excel UsedRange often produces wide rows with mostly-empty columns from
    merged-cell layouts; pruning makes the rendered table actually readable.
    """
    n = len(headers)
    if n == 0:
        return headers, rows

    # Pad rows up to header width before deciding emptiness
    norm_rows = []
    for row in rows:
        padded = list(row) + [''] * max(0, n - len(row))
        norm_rows.append([_clean_cell(c) for c in padded[:n]])

    norm_headers = [_clean_cell(h) for h in headers]

    keep = []
    for c in range(n):
        if norm_headers[c]:
            keep.append(c)
            continue
        if any(row[c] for row in norm_rows):
            keep.append(c)

    if len(keep) == n:
        return norm_headers, norm_rows

    return ([norm_headers[c] for c in keep],
            [[row[c] for c in keep] for row in norm_rows])


def _render_table(block):
    """Render a 'table' block as MD table. First row = headers."""
    headers = block.get('headers', [])
    rows = block.get('rows', [])

    if not headers:
        return ''

    headers, rows = _drop_empty_columns(headers, rows)
    if not headers:
        return ''

    n_headers = len(headers)
    lines = []
    lines.append('| ' + ' | '.join(headers) + ' |')
    sep = ' | '.join(['---'] * n_headers)
    lines.append(f'| {sep} |')
    for row in rows:
        lines.append('| ' + ' | '.join(row) + ' |')

    return '\n'.join(lines)


def _render_kv_table(block):
    """
    Render a 'kv-table' block as a 2-col MD table.
    First row acts as header (with --- separator), subsequent rows are data.
    """
    rows = block.get('rows', [])
    if not rows:
        return ''

    lines = []
    first = rows[0]
    padded_first = list(first) + [''] * max(0, 2 - len(first))
    lines.append('| '
                 + ' | '.join(_clean_cell(c) for c in padded_first[:2])
                 + ' |')
    lines.append('| --- | --- |')
    for row in rows[1:]:
        padded = list(row) + [''] * max(0, 2 - len(row))
        lines.append('| '
                     + ' | '.join(_clean_cell(c) for c in padded[:2])
                     + ' |')

    return '\n'.join(lines)


def _render_code(block):
    """Render a 'code' block as fenced code block."""
    content = block.get('content', '')
    return '```\n' + content + '\n```'


def _render_list(block):
    """Render a 'list' block — items preserved as-is."""
    items = block.get('items', [])
    return '\n'.join(items)


def _render_text(block):
    """Render a 'text' block with indentation."""
    lines_data = block.get('lines', [])
    output = []
    for line in lines_data:
        indent = line.get('indent', 0)
        content = line.get('content', '')
        prefix = '  ' * indent
        # Preserve embedded newlines with correct indentation
        content = content.replace('\n', '\n' + prefix)
        output.append(f'{prefix}{content}')
    return '\n'.join(output)


_DIAGRAM_PLACEHOLDER = '> *[Excel: section contains diagrams/images/shapes - not auto-convertible]*'


def _render_image(block):
    """Render an inline image block (inserted by merge_assets)."""
    path = block.get('path', '').replace(' ', '%20')
    alt = block.get('alt', '')
    return f'![{alt}]({path})'


def _render_block(block, sheet_name=''):
    """Dispatch to the appropriate block renderer."""
    btype = block.get('type', '')

    if btype == 'table':
        return _render_table(block)
    elif btype == 'kv-table':
        return _render_kv_table(block)
    elif btype == 'code':
        return _render_code(block)
    elif btype == 'list':
        return _render_list(block)
    elif btype == 'text':
        return _render_text(block)
    elif btype == 'image':
        return _render_image(block)
    elif btype == 'diagram':
        return ''  # marker only — placeholder rendered at section level
    elif btype == 'mixed':
        return _render_mixed(block, sheet_name)
    else:
        return ''


def _render_mixed(block, sheet_name=''):
    """Render a 'mixed' block — just render each segment in order."""
    segments = block.get('segments', [])
    parts = []
    for seg in segments:
        rendered = _render_block(seg, sheet_name)
        if rendered:
            parts.append(rendered)
    return '\n'.join(parts)


# ─────────────────────────────────────────────────────────────────────────────
# Section / sheet rendering
# ─────────────────────────────────────────────────────────────────────────────

def _render_blocks(blocks, parts, sheet_name=''):
    """Render a list of blocks into parts list."""
    for block in blocks:
        rendered = _render_block(block, sheet_name)
        if rendered:
            parts.append(rendered)
            parts.append('')


def _render_sheet(sheet_ir, sheet_name=''):
    """Render a single sheet IR dict into Markdown lines."""
    parts = []

    if not sheet_ir.get('visible', True):
        parts.append('> *[Hidden sheet - skipped]*')
        parts.append('')
        return parts

    # Preamble blocks (before any section header)
    preamble = sheet_ir.get('preamble_blocks', [])
    _render_blocks(preamble, parts, sheet_name)

    for section in sheet_ir.get('sections', []):
        level = section.get('level', 3)
        title = section.get('title', '')
        hashes = '#' * level

        if title:
            parts.append(f'{hashes} {title}')
            parts.append('')

        # Blocks (image blocks interleaved at correct row positions)
        _render_blocks(section.get('blocks', []), parts, sheet_name)

        # Placeholder: diagram marker remains only when shapes were not extracted
        if any(b.get('type') == 'diagram' for b in section.get('blocks', [])):
            parts.append(_DIAGRAM_PLACEHOLDER)
            parts.append('')

        # Sub-sections
        for subsec in section.get('subsections', []):
            sub_level = subsec.get('level', 4)
            sub_title = subsec.get('title', '')
            sub_hashes = '#' * sub_level

            if sub_title:
                parts.append(f'{sub_hashes} {sub_title}')
                parts.append('')

            _render_blocks(subsec.get('blocks', []), parts, sheet_name)

            if any(b.get('type') == 'diagram' for b in subsec.get('blocks', [])):
                parts.append(_DIAGRAM_PLACEHOLDER)
                parts.append('')

    return parts


# ─────────────────────────────────────────────────────────────────────────────
# Public API
# ─────────────────────────────────────────────────────────────────────────────

def render_ir(ir):
    """
    Convert IR dict to Markdown string.

    Args:
        ir: IR dict from parse_excel()

    Returns:
        Markdown string
    """
    source = ir.get('source', 'document')
    # Strip extension for title
    title = source
    if title.endswith('.xlsx'):
        title = title[:-5]

    md = []
    md.append(f'# {title}')
    md.append('')

    for sheet in ir.get('sheets', []):
        sheet_name = sheet.get('name', 'Sheet')
        md.append(f'## {sheet_name}')
        md.append('')

        sheet_parts = _render_sheet(sheet, sheet_name)
        md.extend(sheet_parts)

        md.append('---')
        md.append('')

    return '\n'.join(md)


# ─────────────────────────────────────────────────────────────────────────────
# Standalone CLI
# ─────────────────────────────────────────────────────────────────────────────

if __name__ == '__main__':
    import json
    import argparse
    from log import setup as setup_logging

    if hasattr(sys.stdout, 'buffer'):
        sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')

    parser = argparse.ArgumentParser(description='Render IR JSON to Markdown')
    parser.add_argument('file', help='IR JSON file path (.ir.json)')
    parser.add_argument('-v', '--verbose', action='count', default=0,
                        help='Verbosity: -v (INFO), -vv (DEBUG). Default: silent.')
    args = parser.parse_args()
    setup_logging(args.verbose)

    if not Path(args.file).exists():
        log.error('File not found: %s', args.file)
        sys.exit(1)

    with open(args.file, encoding='utf-8') as f:
        ir = json.load(f)

    # stdout = rendered MD content (pipeable). Logs go to stderr.
    print(render_ir(ir))
