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

import re

_LIST_ITEM_RE = re.compile(r'^([-*+]|\d{1,9}[.)])(\s|$)')
_THEMATIC_RE = re.compile(r'^\s*([-*_=])(\s*\1){2,}\s*$')


def _clean_cell(value):
    """Plain cell text: `_x000D_` (Excel CR) becomes a newline, outer space trimmed."""
    s = '' if value is None else str(value)
    return s.replace('_x000D_', '\n').strip()


def _escape_inline(s):
    """Escape characters that would start Markdown formatting or raw HTML."""
    s = s.replace('\\', '\\\\')
    for ch in '`*_<|':
        s = s.replace(ch, '\\' + ch)
    if re.search(r'\]\s*[(\[:]', s):  # only link-like brackets need escaping
        s = s.replace('[', '\\[').replace(']', '\\]')
    return s


def _escape_cell(value):
    """Table cell: inline escapes, newlines become <br>."""
    s = _escape_inline(_clean_cell(value))
    if s.startswith(('#', '>')):
        s = '\\' + s
    return s.replace('\n', '<br>')


def _escape_line(line):
    """One line of text outside a table: also neutralise block markers at its start."""
    s = _escape_inline(line.strip())
    if _THEMATIC_RE.match(s) or s.startswith(('#', '>', '=', '-', '+', '~~~')):
        return '\\' + s
    m = re.match(r'^(\d{1,9})([.)])(\s|$)', s)
    if m:
        return m.group(1) + '\\' + s[len(m.group(1)):]
    return s


def _escape_heading(text):
    return _escape_inline(text.replace('\n', ' ').strip())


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
        norm_rows.append([_escape_cell(c) for c in padded[:n]])

    norm_headers = [_escape_cell(h) for h in headers]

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
    Render a 'kv-table' block as a 2-col MD table. Every row is a pair, so the
    header row Markdown requires is left empty.
    """
    rows = block.get('rows', [])
    if not rows:
        return ''

    lines = ['|  |  |', '| --- | --- |']
    for row in rows:
        padded = list(row) + [''] * max(0, 2 - len(row))
        lines.append('| '
                     + ' | '.join(_escape_cell(c) for c in padded[:2])
                     + ' |')

    return '\n'.join(lines)


def _render_code(block):
    """Render a 'code' block as fenced code block."""
    content = block.get('content', '')
    longest = max((len(m) for m in re.findall(r'`+', content)), default=0)
    fence = '`' * max(3, longest + 1)
    return f'{fence}\n{content}\n{fence}'


def _render_list(block):
    """Render a 'list' block: one item per line (hard line breaks). Markdown
    markers (-, *, 1.) are kept as list syntax; other markers (・, ①, A)) stay
    as written."""
    out = []
    for item in block.get('items', []):
        for n, part in enumerate(_clean_cell(item).split('\n')):
            m = _LIST_ITEM_RE.match(part.strip()) if n == 0 else None
            if m:
                out.append(m.group(1) + ' ' + _escape_inline(part.strip()[m.end():].strip()))
            elif part.strip():
                out.append(('  ' if n else '') + _escape_line(part))
    return '  \n'.join(out)


def _render_text(block):
    """Render a 'text' block: one paragraph, one line per row, joined by hard
    line breaks. Indentation is relative to the block's least indented row;
    the first line is never indented 4+ spaces (that would make a code block).
    """
    lines_data = block.get('lines', [])
    if not lines_data:
        return ''
    base = min(line.get('indent', 0) for line in lines_data)
    output = []
    for line in lines_data:
        prefix = '  ' * (line.get('indent', 0) - base)
        for part in _clean_cell(line.get('content', '')).split('\n'):
            if part.strip():
                output.append(prefix + _escape_line(part))
    if output:
        output[0] = output[0].lstrip()
    return '  \n'.join(output)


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
    return '\n\n'.join(parts)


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
            parts.append(f'{hashes} {_escape_heading(title)}')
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
                parts.append(f'{sub_hashes} {_escape_heading(sub_title)}')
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

    Raises:
        ValueError: `ir` is the flat canonical IR, which has no sheets[].
    """
    if 'sheets' not in ir:
        raise ValueError('flat IR (written by --ir): use render_word.py, '
                         'or pass the output of parse_excel.py')
    source = ir.get('source', 'document')
    # Strip extension for title
    title = source
    if title.endswith('.xlsx'):
        title = title[:-5]

    md = []
    md.append(f'# {_escape_heading(title)}')
    md.append('')

    for sheet in ir.get('sheets', []):
        sheet_name = sheet.get('name', 'Sheet')
        md.append(f'## {_escape_heading(sheet_name)}')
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

    try:
        md = render_ir(ir)
    except ValueError as e:
        print(e, file=sys.stderr)
        sys.exit(1)
    # stdout = rendered MD content (pipeable). Logs go to stderr.
    print(md)
