#!/usr/bin/env python3

import sys
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path

_TOOLS_DIR = Path(__file__).parent
if str(_TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(_TOOLS_DIR))

from log import get_logger
from corpus_profile import PROFILE

log = get_logger("parse_excel")

# Will be imported lazily after openpyxl is confirmed available
_get_column_letter = None

# Rich text support (openpyxl >= 3.1)
try:
    from openpyxl.cell.rich_text import CellRichText as _CellRichText
    from openpyxl.cell.rich_text import TextBlock as _TextBlock
except ImportError:
    _CellRichText = None
    _TextBlock = None

# Sheets with more rows than this threshold run in "large sheet" mode:
# code-block detection is disabled (too expensive per-cell).
_LARGE_SHEET_THRESHOLD = 10_000

# Patterns that indicate code/JSON content (corpus-agnostic — JSON / code
# fences are universal enough to keep inline rather than profile).
_CODE_LINE_RE = re.compile(
    r'^[{\[\]}"\'`@]|^\s{2,}\S|^(curl|import|from|return|class|def|function)\b'
)

# Corpus-tunable patterns sourced from corpus_profile.PROFILE.
# Edit corpus_profile.py (or set DOCS_TO_MD_PROFILE=...json) to retarget.
_LABEL_CELL_RE = PROFILE.label_cell_re
_LIST_MARKER_RE = PROFILE.list_marker_re
_IMG_FILENAME_RE = PROFILE.image_filename_re


# ─────────────────────────────────────────────────────────────────────────────
# Cell formatting helpers
# ─────────────────────────────────────────────────────────────────────────────

def has_strikethrough(cell):
    """Check if a cell has whole-cell strikethrough formatting."""
    if cell.font and getattr(cell.font, 'strike', False):
        return True
    return False


def _escape_for_table(s):
    """Escape characters that break Markdown table/formatting."""
    s = s.replace('|', '\\|')
    s = s.replace('`', '\\`')
    s = s.replace('*', '\\*')
    s = s.replace('_', '\\_')
    s = s.replace('<', '\\<')
    if s.startswith('['):
        s = '\\' + s
    if s.startswith('#'):
        s = '\\' + s
    if s.startswith('>'):
        s = '\\' + s
    s = s.replace('\n', '<br>')
    return s


def _format_rich_text(value, cell, for_table, strikethrough='preserve'):
    """Format CellRichText with per-run strikethrough (openpyxl 3.1+).

    Per-run strike logic:
      - run.font.strike = True  → struck (explicit)
      - run.font.strike = False → not struck (explicit)
      - run.font.strike = None, or run.font = None → inherit cell-level strike
    Plain string items (no run object): always fall back to cell-level strike.

    Test matrix (3 layers × 3 modes = 9 combinations) — verify
    manually whenever the strikethrough logic is touched:
        layer            × mode='preserve' | mode='remove' | mode='ignore'
        ───────────────────────────────────────────────────────────────
        cell strike=T    | wrap ~~text~~   | empty string  | plain text
        run strike=T     | wrap ~~text~~   | empty string  | plain text
        run strike=None  | inherit cell    | inherit cell  | inherit cell
        run strike=False | plain text      | plain text    | plain text
        plain str item   | inherit cell    | inherit cell  | inherit cell
    `inherit cell` means: re-apply the cell-level decision recursively.
    The trickiest case is `run strike=None` because openpyxl uses None
    to mean "not explicitly set" — caller MUST treat that as inheritance,
    not as False. Same is true at `run.font is None`.
    """
    cell_strike = bool(cell.font and getattr(cell.font, 'strike', False))
    parts = []
    for item in value:
        if _TextBlock and isinstance(item, _TextBlock):
            text = str(item.text)
            # Resolve run-level strike; None = not explicitly set → inherit cell level
            run_strike = None
            if item.font is not None:
                run_strike = getattr(item.font, 'strike', None)
            struck = run_strike if run_strike is not None else cell_strike

            if struck and text.strip():
                if strikethrough == 'preserve':
                    text = f'~~{text}~~'
                elif strikethrough == 'remove':
                    text = ''
                elif strikethrough == 'ignore':
                    pass

            if for_table:
                text = _escape_for_table(text)

            parts.append(text)
        else:
            # Plain string item: no run-level font, fall back to cell-level
            text = str(item).strip()

            if for_table:
                text = _escape_for_table(text)

            if cell_strike and text.strip():
                if strikethrough == 'preserve':
                    parts.append(f'~~{text}~~')
                elif strikethrough == 'remove':
                    parts.append('')
                elif strikethrough == 'ignore':
                    parts.append(text)
            else:
                parts.append(text)

    return ''.join(parts).strip()


def format_cell_for_table(cell, strikethrough='preserve'):
    """Format a cell value for table output."""
    if cell is None:
        return ''
    value = cell.value
    if value is None:
        return ''

    if _CellRichText and isinstance(value, _CellRichText):
        return _format_rich_text(value, cell, for_table=True, strikethrough=strikethrough)

    s = str(value).strip()
    if not s:
        return ''

    s = _escape_for_table(s)
    if re.match(r'^\d{4}-\d{2}-\d{2} 00:00:00$', s):
        s = s[:-9]

    if has_strikethrough(cell):
        if strikethrough == 'preserve':
            return f'~~{s}~~'
        elif strikethrough == 'remove':
            return ''  # Completely remove strikethrough content
        elif strikethrough == 'ignore':
            return s  # Treat as normal text

    return s


def format_cell_for_text(cell, strikethrough='preserve'):
    """Format a cell value for plain text output."""
    if cell is None:
        return ''
    value = cell.value
    if value is None:
        return ''

    if _CellRichText and isinstance(value, _CellRichText):
        return _format_rich_text(value, cell, for_table=False, strikethrough=strikethrough)

    s = str(value).strip()
    if not s:
        return ''

    if re.match(r'^\d{4}-\d{2}-\d{2} 00:00:00$', s):
        s = s[:-9]

    if has_strikethrough(cell):
        if strikethrough == 'preserve':
            return f'~~{s}~~'
        elif strikethrough == 'remove':
            return ''  # Completely remove strikethrough content
        elif strikethrough == 'ignore':
            return s  # Treat as normal text

    return s


# ─────────────────────────────────────────────────────────────────────────────
# Header detection
# ─────────────────────────────────────────────────────────────────────────────

def is_section_header(row_values):
    """
    Detect top-level section header rows.
    Returns: (is_header, header_text)
    """
    if not row_values:
        return False, None

    candidate_idx = None
    candidate_text = None
    for i in range(min(2, len(row_values))):
        v = row_values[i]
        if v is not None and str(v).strip():
            candidate_idx = i
            candidate_text = str(v).strip()
            break

    if candidate_text is None:
        return False, None

    if not any(p.match(candidate_text) for p in PROFILE.section_number_re):
        return False, None

    non_empty = sum(1 for v in row_values if v is not None and str(v).strip())
    if non_empty > 2:
        return False, None

    header_parts = [candidate_text]
    next_idx = candidate_idx + 1
    while next_idx < len(row_values):
        v = row_values[next_idx]
        if v is not None and str(v).strip():
            header_parts.append(str(v).strip())
            break
        next_idx += 1

    return True, ' '.join(header_parts)


def is_sub_section_header(row_values):
    """
    Detect sub-section header rows like "2.1 Request URL", "3.2.1 Validate".
    Returns: (is_sub_header, header_text)
    """
    if not row_values:
        return False, None

    candidate_idx = None
    candidate_text = None
    for i in range(min(3, len(row_values))):
        v = row_values[i]
        if v is not None and str(v).strip():
            candidate_idx = i
            candidate_text = str(v).strip()
            break

    if candidate_text is None:
        return False, None

    if not any(p.match(candidate_text) for p in PROFILE.subsection_number_re):
        return False, None

    non_empty = sum(1 for v in row_values if v is not None and str(v).strip())
    if non_empty > 2:
        return False, None

    header_parts = [candidate_text]
    next_idx = candidate_idx + 1
    while next_idx < len(row_values):
        v = row_values[next_idx]
        if v is not None and str(v).strip():
            header_parts.append(str(v).strip())
            break
        next_idx += 1

    return True, ' '.join(header_parts)


# ─────────────────────────────────────────────────────────────────────────────
# Merge cell & border helpers
# ─────────────────────────────────────────────────────────────────────────────

def _get_hfill_positions(ws):
    """
    Return set of (row, col) that are non-top-left cells of merged ranges.
    These positions are structurally part of a table even though their value is None.
    Covers both horizontal and vertical merges (any non-origin cell).
    """
    hfill = set()
    try:
        for mr in ws.merged_cells.ranges:
            for r in range(mr.min_row, mr.max_row + 1):
                for c in range(mr.min_col + 1, mr.max_col + 1):
                    hfill.add((r, c))          # horizontal fill
            for r in range(mr.min_row + 1, mr.max_row + 1):
                hfill.add((r, mr.min_col))    # vertical fill (first col)
    except Exception:
        pass
    return hfill


def _get_bordered_rows(ws):
    """
    Return set of row numbers that have at least one cell with a border style.
    Used by split_by_gaps to avoid splitting inside a bordered table region.
    """
    bordered = set()
    try:
        for row_cells in ws.iter_rows():
            for cell in row_cells:
                b = cell.border
                if b and any(
                    getattr(b, side, None) and getattr(b, side).border_style
                    for side in ('left', 'right', 'top', 'bottom')
                ):
                    bordered.add(cell.row)
                    break
    except Exception:
        pass
    return bordered


# ─────────────────────────────────────────────────────────────────────────────
# Column / row analysis helpers
# ─────────────────────────────────────────────────────────────────────────────

def find_active_columns(rows, extra_cols=None):
    """
    Find column indices that have at least one non-empty value.
    extra_cols: additional column indices to include (from merge fill positions).
    """
    if not rows:
        return []
    active = set(extra_cols or [])
    for row in rows:
        for i, v in enumerate(row):
            if v is not None and str(v).strip():
                active.add(i)
    return sorted(active)


def _count_non_empty(row_data, active_cols):
    """Count non-empty cells in a row for the given active columns."""
    return sum(
        1 for c in active_cols
        if c < len(row_data) and row_data[c] is not None and str(row_data[c]).strip()
    )


def _is_label_row(rows, active_cols):
    """Return True if the block's first active cell looks like a list label."""
    if not rows:
        return False
    _, row_data = rows[0]
    for col in active_cols:
        if col < len(row_data) and row_data[col] is not None:
            v = str(row_data[col]).strip()
            if v:
                return bool(_LABEL_CELL_RE.match(v))
    return False


# ─────────────────────────────────────────────────────────────────────────────
# Gap splitting and content-type splitting
# ─────────────────────────────────────────────────────────────────────────────

def split_by_gaps(rows_with_nums, min_gap=2, bordered_rows=None):
    """
    Split list of (row_num, row_data) into blocks by row number gaps.
    If gap between consecutive content rows > min_gap, start a new block.

    bordered_rows: set of row numbers with border formatting. Gap rows that are
    mostly bordered are treated as empty-but-inside-table rows → no split.
    """
    if not rows_with_nums:
        return []

    blocks = []
    current = [rows_with_nums[0]]

    for i in range(1, len(rows_with_nums)):
        prev_num = rows_with_nums[i - 1][0]
        curr_num = rows_with_nums[i][0]
        gap = curr_num - prev_num

        if gap > min_gap:
            # Check if gap rows are inside a bordered table (empty rows with borders)
            if bordered_rows:
                gap_row_nums = range(prev_num + 1, curr_num)
                total_gap = len(list(gap_row_nums))
                bordered_in_gap = sum(1 for r in gap_row_nums if r in bordered_rows)
                if total_gap > 0 and bordered_in_gap / total_gap >= 0.5:
                    # Majority of gap rows have borders → keep in same block
                    current.append(rows_with_nums[i])
                    continue
            blocks.append(current)
            current = []
        current.append(rows_with_nums[i])

    if current:
        blocks.append(current)

    return blocks


def split_by_content_type(block, active_cols):
    """
    Within a mixed block, split consecutive rows by content type:
    - 'text': row has data in <=1 active column
    - 'table': row has data in >1 active columns
    Returns list of ('text'|'table', rows_with_nums) tuples.
    """
    result = []
    current_type = None
    current_rows = []

    for row_num, row_data in block:
        values_in_active = sum(
            1 for c in active_cols
            if c < len(row_data)
            and row_data[c] is not None
            and str(row_data[c]).strip()
        )
        row_type = 'text' if values_in_active <= 1 else 'table'

        if row_type != current_type:
            if current_rows:
                result.append((current_type, current_rows))
            current_type = row_type
            current_rows = []
        current_rows.append((row_num, row_data))

    if current_rows:
        result.append((current_type, current_rows))

    return result


# ─────────────────────────────────────────────────────────────────────────────
# Block type detection
# ─────────────────────────────────────────────────────────────────────────────

def _looks_like_code(rows, active_cols):
    """Check if a text-block looks like code/JSON/curl. Requires >=2 rows, >=50% code-like."""
    if len(rows) < 2:
        return False
    code_count = 0
    total = 0
    for _, row_data in rows:
        for col in active_cols:
            if col < len(row_data) and row_data[col] is not None:
                text = str(row_data[col]).strip()
                if text:
                    total += 1
                    code_chars = ('{', '}', '[', ']')
                    if _CODE_LINE_RE.match(text) or text in code_chars:
                        code_count += 1
                    break
    return total >= 2 and code_count / total >= 0.5


def _looks_like_list(rows, active_cols):
    """Check if a text-block looks like a list. Requires >=70% rows start with list markers."""
    if not rows:
        return False
    total = 0
    list_count = 0
    for _, row_data in rows:
        for col in active_cols:
            if col < len(row_data) and row_data[col] is not None:
                text = str(row_data[col]).strip()
                if text:
                    total += 1
                    if _LIST_MARKER_RE.match(text):
                        list_count += 1
                    break
    return total >= 1 and list_count / total >= 0.7


def _is_kv_table(rows, active_cols):
    """
    Check if block qualifies as a KV-table:
    - Exactly 2 active columns
    - >= 2 rows
    - ALL rows have non-empty left-column value
    - Average left-column value length <= 60 chars
    """
    if len(active_cols) != 2:
        return False
    if len(rows) < 2:
        return False

    left_col = active_cols[0]
    total_len = 0
    for _, row_data in rows:
        if left_col >= len(row_data):
            return False
        v = row_data[left_col]
        if v is None or not str(v).strip():
            return False
        total_len += len(str(v).strip())

    avg_len = total_len / len(rows)
    return avg_len <= 60


# ─────────────────────────────────────────────────────────────────────────────
# Block builders — convert raw rows + ws into IR block dicts
# ─────────────────────────────────────────────────────────────────────────────

def _build_table_block(rows, active_cols, cell_map, strikethrough='preserve'):
    """Build a 'table' IR block with first row as headers."""
    if not rows or not active_cols:
        return None
    headers = []
    row_num, _ = rows[0]
    for col in active_cols:
        cell = cell_map.get((row_num, col + 1))
        headers.append(format_cell_for_table(cell, strikethrough))

    data_rows = []
    for rn, _ in rows[1:]:
        row_vals = []
        for col in active_cols:
            cell = cell_map.get((rn, col + 1))
            row_vals.append(format_cell_for_table(cell, strikethrough))
        data_rows.append(row_vals)

    return {"type": "table", "headers": headers, "rows": data_rows}


def _build_kv_table_block(rows, active_cols, cell_map, strikethrough='preserve'):
    """Build a 'kv-table' IR block (all rows are key-value pairs)."""
    if not rows or not active_cols:
        return None
    kv_rows = []
    for rn, _ in rows:
        row_vals = []
        for col in active_cols:
            cell = cell_map.get((rn, col + 1))
            row_vals.append(format_cell_for_table(cell, strikethrough))
        kv_rows.append(row_vals)
    return {"type": "kv-table", "rows": kv_rows}


def _build_code_block(rows, active_cols, cell_map, strikethrough='preserve'):
    """Build a 'code' IR block."""
    lines = []
    for row_num, _ in rows:
        for col in active_cols:
            cell = cell_map.get((row_num, col + 1))
            text = format_cell_for_text(cell, strikethrough)
            if text:
                lines.append(text)
                break
    if not lines:
        return None
    return {"type": "code", "content": '\n'.join(lines)}


def _build_list_block(rows, active_cols, cell_map, strikethrough='preserve'):
    """Build a 'list' IR block."""
    items = []
    for row_num, _ in rows:
        for col in active_cols:
            cell = cell_map.get((row_num, col + 1))
            text = format_cell_for_text(cell, strikethrough)
            if text:
                items.append(text)
                break
    if not items:
        return None
    return {"type": "list", "items": items}


def _build_text_block(rows, active_cols, cell_map, strikethrough='preserve'):
    """Build a 'text' IR block with indent info."""
    lines = []
    for row_num, _ in rows:
        parts = []
        first_col_idx = None
        for col_idx, col in enumerate(active_cols):
            cell = cell_map.get((row_num, col + 1))
            text = format_cell_for_text(cell, strikethrough)
            if text:
                if first_col_idx is None:
                    first_col_idx = col_idx
                parts.append(text)
        if parts:
            indent = first_col_idx or 0
            combined = ' '.join(parts)
            lines.append({"indent": indent, "content": combined})
    if not lines:
        return None
    return {"type": "text", "lines": lines}


def _classify_text_segment(rows, active_cols, cell_map, large_sheet, strikethrough='preserve'):
    """Sub-classify a text segment into code/list/text block."""
    if not large_sheet and _looks_like_code(rows, active_cols):
        return _build_code_block(rows, active_cols, cell_map, strikethrough)
    if _looks_like_list(rows, active_cols):
        return _build_list_block(rows, active_cols, cell_map, strikethrough)
    return _build_text_block(rows, active_cols, cell_map, strikethrough)


def _classify_table_segment(rows, active_cols, cell_map, strikethrough='preserve'):
    """Sub-classify a table segment into kv-table or regular table."""
    row_data_list = [rd for _, rd in rows]
    seg_active = find_active_columns(row_data_list)
    if not seg_active:
        return None
    if _is_kv_table(rows, seg_active):
        return _build_kv_table_block(rows, seg_active, cell_map, strikethrough)
    return _build_table_block(rows, seg_active, cell_map, strikethrough)


def _hfill_extra_cols(block, h_fill):
    """Return extra column indices from horizontal merge fill for a block."""
    if not h_fill:
        return None
    extra = set()
    for row_num, _ in block:
        for (r, c) in h_fill:
            if r == row_num:
                extra.add(c - 1)  # convert 1-based col to 0-based index
    return extra or None


def _build_block(
    block, cell_map, large_sheet, strikethrough='preserve', h_fill=None
):
    """
    Classify and build an IR block dict from a gap-separated block of rows.
    Priority order:
    1. Empty block → diagram
    2. KV-table — checked first (2 active cols, all left-col non-empty, avg key ≤ 60)
    3. Pure text block → code/list/text
    4. Pure table block → table
    5. Mixed block → mixed

    h_fill: set of (row, col) 1-based positions that are non-top-left merge
    fill cells. These are included as extra active columns so headers that
    span multiple columns don't cause column-count mismatches.
    """
    row_data_list = [rd for _, rd in block]
    extra_cols = _hfill_extra_cols(block, h_fill)
    active = find_active_columns(row_data_list, extra_cols=extra_cols)

    if not active:
        return None

    # Count row types
    text_rows = []
    table_rows = []
    for row_num, row_data in block:
        n = _count_non_empty(row_data, active)
        if n <= 1:
            text_rows.append((row_num, row_data))
        else:
            table_rows.append((row_num, row_data))

    # 1. Empty block (no text, no table rows but active cols exist — shouldn't happen after active check)
    if not text_rows and not table_rows:
        return {"type": "diagram"}

    # 2. KV-table — priority before pure-text and pure-table.
    # Safe to check here: pure-text blocks cannot have 2 active cols (proof: if active_cols
    # has 2 elements, at least one row must have ≥2 non-empty cells → it's a table row,
    # so the block is not pure-text). Therefore kv-table check will never misclassify
    # a true pure-text block.
    if _is_kv_table(block, active):
        return _build_kv_table_block(block, active, cell_map, strikethrough)

    # 3. Pure text block (ALL rows are text rows)
    if not table_rows:
        return _classify_text_segment(block, active, cell_map, large_sheet, strikethrough)

    # 4. Pure table block (ALL rows are table rows)
    if not text_rows:
        return _build_table_block(block, active, cell_map, strikethrough)

    # 5. Mixed block
    sub_blocks = split_by_content_type(block, active)

    segments = []
    review_note = 'text+table interleaved'
    start_idx = 0
    shared_header = None

    _first_seg_rows = sub_blocks[0][1] if sub_blocks else []
    _first_row_data = _first_seg_rows[0][1] if _first_seg_rows else []
    n_tables = sum(1 for t, _ in sub_blocks[1:] if t == 'table')

    if (sub_blocks and sub_blocks[0][0] == 'table'
            and len(_first_seg_rows) == 1
            and _count_non_empty(_first_row_data, active) >= 2
            and not _is_label_row(_first_seg_rows, active)
            and n_tables >= 1):
        # Valid shared-header
        shared_header = _first_seg_rows
        start_idx = 1
        review_note = f'shared-header: header row shared across {n_tables} table(s) — verify correct header for each table'
    elif (sub_blocks and sub_blocks[0][0] == 'table'
          and len(_first_seg_rows) == 1
          and n_tables == 0):
        # Invalid shared header
        review_note = 'invalid-shared-header: single-row table segment with no subsequent tables — rendered as standalone table, verify structure'

    for seg_type, seg_rows in sub_blocks[start_idx:]:
        if seg_type == 'text':
            seg_block = _classify_text_segment(seg_rows, active, cell_map, large_sheet, strikethrough)
            if seg_block:
                segments.append(seg_block)
        else:
            # table segment — prepend shared header if available
            effective = (shared_header + seg_rows) if shared_header else seg_rows
            seg_block = _classify_table_segment(effective, active, cell_map, strikethrough)
            if seg_block:
                segments.append(seg_block)

    if not segments:
        return None

    return {
        "type": "mixed",
        "review_note": review_note,
        "segments": segments
    }


# ─────────────────────────────────────────────────────────────────────────────
# Section splitting
# ─────────────────────────────────────────────────────────────────────────────

def _split_by_sub_headers(rows_with_nums):
    """
    Split rows into sub-sections at sub-section header rows.
    Returns list of (sub_header_text_or_None, sub_rows) pairs.
    """
    result = []
    current_sub_header = None
    current_rows = []

    for row_num, row_data in rows_with_nums:
        is_sub, sub_text = is_sub_section_header(row_data)
        if is_sub:
            if current_rows or current_sub_header is not None:
                result.append((current_sub_header, current_rows))
            current_sub_header = sub_text
            current_rows = []
        else:
            current_rows.append((row_num, row_data))

    if current_rows or current_sub_header is not None:
        result.append((current_sub_header, current_rows))

    return result


# ─────────────────────────────────────────────────────────────────────────────
# Sheet → IR
# ─────────────────────────────────────────────────────────────────────────────

_NUMBER_PREFIX_RE = re.compile(r'^([\d.]+)')


def _level_from_section_number(title: str, base: int = 3) -> int:
    """Return heading level reflecting numbering depth.

    `1.` / `1` → base. `1.1` → base+1. `1.1.1` → base+2. Capped at 9
    so it stays a valid HTML/MD heading. Falls back to `base` for any
    non-numeric title.
    """
    m = _NUMBER_PREFIX_RE.match(title.strip())
    if not m:
        return base
    num_part = m.group(1).rstrip('.')
    if not num_part:
        return base
    depth = num_part.count('.') + 1  # "1" → 1, "1.2" → 2, "1.2.3" → 3
    return min(base + depth - 1, 9)


def _parse_sheet(ws, debug=False, strikethrough='preserve', has_drawings=None):
    """Parse one sheet into an IR sheet dict."""
    large_sheet = ws.max_row > _LARGE_SHEET_THRESHOLD
    if large_sheet:
        log.debug('large sheet (%d rows) — code block detection disabled', ws.max_row)

    # Pre-compute merge & border info for improved table detection
    h_fill = _get_hfill_positions(ws)
    bordered_rows = _get_bordered_rows(ws)
    log.debug('h_fill positions: %d, bordered rows: %d', len(h_fill), len(bordered_rows))

    # Precompute hidden columns once (set of 1-based column indices).
    hidden_cols = set()
    for c in range(1, ws.max_column + 1):
        col_letter = _get_column_letter(c)
        cd = ws.column_dimensions.get(col_letter)
        if cd and getattr(cd, 'hidden', False):
            hidden_cols.add(c)

    # Main scan via iter_rows() — orders of magnitude faster than per-cell
    # ws.cell(r, c) on large sheets (e.g. sheets with tens of thousands of rows, where ws.cell
    # is O(ms) per call due to internal validation overhead). cell_map gives
    # downstream builders O(1) cell lookup by (row, col) without re-entering
    # ws.cell at all.
    cell_map = {}
    all_entries = []
    for row_cells in ws.iter_rows():
        if not row_cells:
            continue
        r = row_cells[0].row
        # Skip hidden rows
        rd = ws.row_dimensions.get(r)
        if rd and getattr(rd, 'hidden', False):
            continue

        row_data = []
        for cell in row_cells:
            c = cell.column
            if c in hidden_cols:
                row_data.append(None)
                continue
            cell_map[(r, c)] = cell
            val = cell.value
            # Filter standalone image filename placeholders (e.g. "IMG_0001.JPG").
            # These are text labels in cells marking where images should appear;
            # the actual images are captured as shapes by extract_shapes (--shapes).
            if val is not None and _IMG_FILENAME_RE.match(str(val).strip()):
                val = None
            row_data.append(val)

        has_content = any(v is not None and str(v).strip() for v in row_data)
        is_hdr, hdr_text = is_section_header(row_data)

        if has_content or is_hdr:
            all_entries.append((r, row_data, is_hdr, hdr_text))

    # Split into sections by main section headers
    raw_sections = []
    current_header = None
    current_header_row = None
    current_rows = []

    for row_num, row_data, is_hdr, hdr_text in all_entries:
        if is_hdr:
            log.debug('section header row %d: %r', row_num, hdr_text)
            if current_rows or current_header is not None:
                raw_sections.append((current_header, current_header_row, current_rows))
            current_header = hdr_text
            current_header_row = row_num
            current_rows = []
        else:
            current_rows.append((row_num, row_data))

    if current_rows or current_header is not None:
        raw_sections.append((current_header, current_header_row, current_rows))

    # Build preamble_blocks (rows before first section header)
    preamble_blocks = []
    sections = []

    for i, (header, header_row, rows_with_nums) in enumerate(raw_sections):
        if header is None and i == 0:
            # Preamble — rows before any section header
            if rows_with_nums:
                blocks = split_by_gaps(
                    rows_with_nums, min_gap=2,
                    bordered_rows=bordered_rows
                )
                for block in blocks:
                    b = _build_block(
                        block, cell_map, large_sheet,
                        strikethrough, h_fill=h_fill
                    )
                    if b:
                        b['row_start'] = block[0][0]
                        preamble_blocks.append(b)
            continue

        # Regular section — row_start: first data row if available, else
        # the header row itself. Heading level reflects numbering depth so
        # `1.` = 3, `1.1` = 4, `1.1.1` = 5 (parity with Word's heading 1-9).
        section_dict = {
            "level": _level_from_section_number(header or '', base=3),
            "title": header or '',
            "row_start": rows_with_nums[0][0] if rows_with_nums else header_row,
            "blocks": [],
            "subsections": []
        }

        if not rows_with_nums:
            # Empty section — likely contains diagrams
            if header:
                section_dict["blocks"].append({"type": "diagram"})
        else:
            sub_sections = _split_by_sub_headers(rows_with_nums)

            for sub_header, sub_rows in sub_sections:
                if sub_header:
                    rn = sub_rows[0][0] if sub_rows else '?'
                    log.debug('sub-section header row %s: %r', rn, sub_header)
                    subsec = {
                        "level": _level_from_section_number(sub_header, base=3),
                        "title": sub_header,
                        "row_start": sub_rows[0][0] if sub_rows else None,
                        "blocks": []
                    }
                    if sub_rows:
                        blocks = split_by_gaps(
                            sub_rows, min_gap=2,
                            bordered_rows=bordered_rows
                        )
                        for block in blocks:
                            b = _build_block(
                                block, cell_map, large_sheet,
                                strikethrough, h_fill=h_fill
                            )
                            if b:
                                b['row_start'] = block[0][0]
                                subsec["blocks"].append(b)
                    else:
                        # Empty sub-section — likely contains diagrams/shapes
                        subsec["blocks"].append({"type": "diagram"})
                    section_dict["subsections"].append(subsec)
                else:
                    # Rows before any sub-section in this section
                    if sub_rows:
                        blocks = split_by_gaps(
                            sub_rows, min_gap=2,
                            bordered_rows=bordered_rows
                        )
                        for block in blocks:
                            b = _build_block(
                                block, cell_map, large_sheet,
                                strikethrough, h_fill=h_fill
                            )
                            if b:
                                b['row_start'] = block[0][0]
                                section_dict["blocks"].append(b)

        sections.append(section_dict)

    # has_drawings is passed in from _detect_drawings_per_sheet() (zip-level check).
    # Falls back to openpyxl _drawing attribute if not provided.
    if has_drawings is None:
        has_drawings = getattr(ws, '_drawing', None) is not None

    # Fix diagram blocks: only keep type=diagram if sheet actually has drawings.
    # Empty sections without drawings → no block (not a diagram).
    def _fix_diagram_blocks(blocks):
        if has_drawings:
            return blocks
        return [b for b in blocks if b.get('type') != 'diagram']

    preamble_blocks = _fix_diagram_blocks(preamble_blocks)
    for sec in sections:
        sec['blocks'] = _fix_diagram_blocks(sec.get('blocks', []))
        for subsec in sec.get('subsections', []):
            subsec['blocks'] = _fix_diagram_blocks(subsec.get('blocks', []))

    # Assign stable block IDs for debug cross-referencing
    sheet_short = re.sub(r'[^\w]', '_', ws.title)[:10]
    for blk_idx, b in enumerate(preamble_blocks):
        b['id'] = f'{sheet_short}-pre-b{blk_idx}'
    for sec_idx, sec in enumerate(sections):
        for blk_idx, b in enumerate(sec.get('blocks', [])):
            b['id'] = f'{sheet_short}-s{sec_idx}-b{blk_idx}'
        for ss_idx, subsec in enumerate(sec.get('subsections', [])):
            for blk_idx, b in enumerate(subsec.get('blocks', [])):
                b['id'] = f'{sheet_short}-s{sec_idx}-ss{ss_idx}-b{blk_idx}'

    return {
        "name": ws.title,
        "visible": ws.sheet_state == 'visible',
        "has_drawings": has_drawings,
        "sections": sections,
        "preamble_blocks": preamble_blocks
    }


# ─────────────────────────────────────────────────────────────────────────────
# Public API
# ─────────────────────────────────────────────────────────────────────────────

def _detect_drawings_per_sheet(file_path):
    """
    Check xlsx zip for drawing relationships per sheet.
    Returns dict: sheet_index (1-based str) -> bool (has drawings/images).

    More reliable than openpyxl ws._drawing which can be None even when
    sheets have embedded images referenced through drawing relationships.
    """
    import zipfile
    import xml.etree.ElementTree as ET

    result = {}
    try:
        with zipfile.ZipFile(file_path) as z:
            # Iterate namelist directly — no set/sort needed; rels XMLs are
            # tiny so the cost is in opening the zip, not in scanning entries.
            for rels_file in z.namelist():
                if not (rels_file.startswith('xl/worksheets/_rels/')
                        and rels_file.endswith('.rels')):
                    continue
                idx = (rels_file
                       .replace('xl/worksheets/_rels/sheet', '')
                       .replace('.xml.rels', ''))
                rels_xml = ET.fromstring(z.read(rels_file))
                has_drawing = any(
                    'drawing' in (rel.get('Type', '').lower())
                    or 'image' in (rel.get('Type', '').lower())
                    for rel in rels_xml
                )
                result[idx] = has_drawing
    except Exception:
        pass  # fallback to openpyxl detection
    return result


_VERSION_RE = re.compile(r"v(\d+\.\d+)")


def _build_excel_metadata(file_path, wb):
    """Build canonical metadata dict for Excel IR (parity with parse_word).

    Title/date prefer `wb.properties` over filesystem fallback.
    `project` / `domain` are kept in the schema for compatibility but
    always empty. Excel additionally carries `source` (file name).
    """
    path = Path(file_path)
    filename = path.stem

    # Default for spreadsheet docs is "Excel-Design"; profile keywords
    # (TDD/FRD/FDD by default) win when present in the filename.
    doc_type = PROFILE.infer_doc_type(filename, default="Excel-Design")

    version_match = _VERSION_RE.search(filename)
    version = version_match.group(1) if version_match else "1.0"

    tags = ["excel", "design"]

    title = filename.replace("_", " ")
    try:
        if wb.properties and wb.properties.title:
            title = wb.properties.title.strip() or title
    except Exception:
        pass

    try:
        if wb.properties and wb.properties.modified:
            date_iso = wb.properties.modified.isoformat()
        else:
            raise ValueError
    except Exception:
        try:
            date_iso = datetime.fromtimestamp(
                path.stat().st_mtime, tz=timezone.utc
            ).isoformat()
        except Exception:
            date_iso = ""

    return {
        "title": title,
        "type": doc_type,
        "version": version,
        "source": path.name,
        "date": date_iso,
        "project": "",
        "domain": [],
        "tags": tags,
    }


def parse_excel(file_path, debug=False, strikethrough='remove'):
    """
    Parse an Excel file into a nested IR dict (sheets[]).

    Returns:
        {
            "document_id": uuid,
            "source": "filename.xlsx",
            "metadata": {title, type, source, date, domain, tags},
            "sheets": [...],
            "entities": [],
            "semantic_structure": {...}
        }

    Note: top-level `blocks[]` and `hierarchy.sections[]` are added by
    `to_canonical_ir.to_canonical()` once the nested `sheets[]` is flattened.
    """
    global _get_column_letter
    try:
        import openpyxl
        from openpyxl.utils import get_column_letter as _get_column_letter
    except ImportError:
        log.error("openpyxl required. Install: pip install openpyxl")
        sys.exit(1)

    try:
        wb = openpyxl.load_workbook(file_path, data_only=True, rich_text=True)
    except TypeError:
        wb = openpyxl.load_workbook(file_path, data_only=True)

    drawings_map = _detect_drawings_per_sheet(file_path)

    ir = {
        "document_id": str(uuid.uuid4()),
        "source": Path(file_path).name,
        "metadata": _build_excel_metadata(file_path, wb),
        "sheets": [],
        "entities": [],
        "semantic_structure": {
            "sections": [], "relationships": [], "dependencies": [],
        },
    }

    for sheet_idx, sheet_name in enumerate(wb.sheetnames, 1):
        ws = wb[sheet_name]
        log.debug('processing sheet: %s (%d rows x %d cols)',
                  sheet_name, ws.max_row, ws.max_column)
        has_drawings = drawings_map.get(str(sheet_idx))
        sheet_ir = _parse_sheet(
            ws, debug=debug, strikethrough=strikethrough,
            has_drawings=has_drawings,
        )
        ir["sheets"].append(sheet_ir)

    return ir


# ─────────────────────────────────────────────────────────────────────────────
# Standalone CLI
# ─────────────────────────────────────────────────────────────────────────────

if __name__ == '__main__':
    import io
    import json
    import argparse
    from log import setup as setup_logging

    if hasattr(sys.stdout, 'buffer'):
        sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')

    parser = argparse.ArgumentParser(description='Parse Excel to IR JSON')
    parser.add_argument('file', help='Excel file path (.xlsx)')
    parser.add_argument('--debug', action='store_true',
                        help='Enable DEBUG-level logging to stderr (alias for -vv)')
    parser.add_argument(
        '--strikethrough', choices=['preserve', 'remove', 'ignore'],
        default='remove',
        help='How to handle strikethrough text: preserve (~~text~~), remove (delete, default), ignore (normal text)'
    )
    parser.add_argument('-v', '--verbose', action='count', default=0,
                        help='Verbosity: -v (INFO), -vv (DEBUG). Default: silent (WARNING+).')
    args = parser.parse_args()
    setup_logging(max(args.verbose, 2 if args.debug else 0))

    if not Path(args.file).exists():
        log.error('File not found: %s', args.file)
        sys.exit(1)

    ir = parse_excel(args.file, debug=args.debug, strikethrough=args.strikethrough)
    # stdout = content (IR JSON), stderr = logs. Pipe-safe.
    print(json.dumps(ir, ensure_ascii=False, indent=2))
