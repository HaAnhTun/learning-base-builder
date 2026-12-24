#!/usr/bin/env python3

import sys
import re
import uuid
from decimal import Decimal, ROUND_HALF_UP
from datetime import datetime, timezone
from pathlib import Path

_TOOLS_DIR = Path(__file__).parent
if str(_TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(_TOOLS_DIR))

from log import get_logger
from corpus_profile import PROFILE

log = get_logger("parse_excel")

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


def _apply_strike(text, struck, strikethrough):
    """Apply the strikethrough mode to one run; spaces stay outside the ~~ markers."""
    if not struck or not text.strip():
        return text
    if strikethrough == 'remove':
        return ''
    if strikethrough == 'preserve':
        core = text.strip()
        lead = text[:len(text) - len(text.lstrip())]
        trail = text[len(text.rstrip()):]
        return f'{lead}~~{core}~~{trail}'
    return text  # 'ignore'


def _format_rich_text(value, cell, strikethrough='preserve'):
    """Format CellRichText with per-run strikethrough (openpyxl 3.1+).

    Per-run strike logic:
      - run.font.strike = True  → struck (explicit)
      - run.font.strike = False → not struck (explicit)
      - run.font.strike = None, or run.font = None → inherit cell-level strike
    Plain string items (no run object): always fall back to cell-level strike.
    Runs are joined as-is: their own spaces separate the words.
    """
    cell_strike = bool(cell.font and getattr(cell.font, 'strike', False))
    parts = []
    for item in value:
        if _TextBlock and isinstance(item, _TextBlock):
            run_strike = None
            if item.font is not None:
                run_strike = getattr(item.font, 'strike', None)
            struck = run_strike if run_strike is not None else cell_strike
            parts.append(_apply_strike(str(item.text), struck, strikethrough))
        else:
            parts.append(_apply_strike(str(item), cell_strike, strikethrough))
    return re.sub(r'[ \t]{2,}', ' ', ''.join(parts)).strip()


# ── Number formats: show values the way Excel displays them ──────────────────

_FMT_LITERAL_RE = re.compile(r'"([^"]*)"|\\(.)|\[\$([^\]-]*)[^\]]*\]|\[[^\]]*\]|_.|\*.')
_FMT_NUMBER_RE = re.compile(r'[0#?][0#?,.]*(?:E[+-][0#]+)?')


def _fmt_literals(fragment):
    """Literal text of a format fragment: quoted strings, escaped chars, [$€-x] symbols."""
    def repl(m):
        if m.group(1) is not None:
            return m.group(1)
        if m.group(2) is not None:
            return m.group(2)
        if m.group(3) is not None:
            return m.group(3)
        return ''  # [Red], [>=100], _x padding, *x fill
    return _FMT_LITERAL_RE.sub(repl, fragment)


def _general_number(v):
    if isinstance(v, float):
        if v.is_integer() and abs(v) < 1e15:
            return str(int(v))
        return format(v, '.15g').replace('e+', 'E+').replace('e-', 'E-')
    return str(v)


def format_number(v, fmt):
    """Render an int/float with an Excel number format (common cases)."""
    section = (fmt or 'General').split(';')[0]
    if section in ('General', '@', '') or not re.search(r'[0#?]', _fmt_literals(section)):
        pct = '%' in _fmt_literals(section)
        return _general_number(v * 100) + '%' if pct else _general_number(v)
    # Locate the number placeholder outside literals.
    masked = _FMT_LITERAL_RE.sub(lambda m: '\0' * len(m.group(0)), section)
    m = _FMT_NUMBER_RE.search(masked)
    if not m:
        return _general_number(v)
    spec = m.group(0)
    if '/' in section[m.end():m.end() + 3]:
        return _general_number(v)  # fraction formats (# ?/?): plain number
    before = _fmt_literals(section[:m.start()])
    after = _fmt_literals(section[m.end():])
    pct = '%' in before + after
    if pct:
        v = v * 100
    if 'E' in spec:
        mant = spec.split('E')[0]
        dec = len(mant.split('.')[1]) if '.' in mant else 0
        core = format(abs(v), f'.{dec}E')
        mant_s, exp_s = core.split('E')
        core = f'{mant_s}E{exp_s[0]}{int(exp_s[1:]):02d}'
    else:
        int_part, _, frac_part = spec.partition('.')
        thousands = ',' in int_part
        scale = len(int_part) - len(int_part.rstrip(','))  # trailing commas divide by 1000
        if scale:
            v = v / (1000 ** scale)
        min_dec = frac_part.count('0')
        max_dec = sum(frac_part.count(ch) for ch in '0#?')
        # Excel rounds half away from zero (2.5 -> 3); repr() avoids binary noise.
        d = Decimal(repr(abs(v))) if isinstance(v, float) else Decimal(abs(v))
        d = d.quantize(Decimal(1).scaleb(-max_dec), rounding=ROUND_HALF_UP)
        core = format(d, f'{"," if thousands else ""}.{max_dec}f')
        if max_dec > min_dec and '.' in core:
            whole, frac = core.split('.')
            frac = frac.rstrip('0').ljust(min_dec, '0')
            core = whole + ('.' + frac if frac else '')
        zeros = int_part.replace(',', '').count('0')
        whole, dot, frac = core.partition('.')
        if len(whole.replace(',', '')) < zeros:
            whole = whole.replace(',', '').zfill(zeros)
        if whole == '0' and zeros == 0 and frac:
            whole = ''
        core = whole + dot + frac
    sign = '-' if v < 0 and core.strip('0.,E+-') else ''
    return f'{sign}{before}{core}{after}'.strip()


def _format_temporal(v, fmt):
    import datetime as _dt
    f = (fmt or '').lower()
    f_plain = re.sub(r'"[^"]*"|\[[^\]]*\]', '', f)
    with_seconds = 's' in f_plain
    if isinstance(v, _dt.datetime):
        has_time = ('h' in f_plain or with_seconds) or v.time() != _dt.time(0)
        if not has_time:
            return v.strftime('%Y-%m-%d')
        return v.strftime('%Y-%m-%d %H:%M:%S' if with_seconds or v.second else '%Y-%m-%d %H:%M')
    if isinstance(v, _dt.date):
        return v.strftime('%Y-%m-%d')
    if isinstance(v, _dt.time):
        return v.strftime('%H:%M:%S' if with_seconds or v.second else '%H:%M')
    return str(v)  # timedelta


def cell_value_text(value, number_format='General'):
    """Plain text of a non-rich cell value, as Excel would display it."""
    import datetime as _dt
    if value is None:
        return ''
    if isinstance(value, bool):
        return 'TRUE' if value else 'FALSE'
    if isinstance(value, (int, float)):
        return format_number(value, number_format)
    if isinstance(value, (_dt.datetime, _dt.date, _dt.time, _dt.timedelta)):
        return _format_temporal(value, number_format)
    return str(value)


def _cell_extras(cell, text):
    """Hyperlink target and comment text, appended so they are not lost."""
    extras = ''
    link = getattr(cell, 'hyperlink', None)
    if link is not None:
        target = link.target or (f'#{link.location}' if link.location else '')
        if target and target not in text:
            extras += f' ({target})'
    comment = getattr(cell, 'comment', None)
    if comment is not None and comment.text and comment.text.strip():
        extras += ' [Comment: ' + re.sub(r'\s+', ' ', comment.text).strip() + ']'
    return extras


def format_cell(cell, strikethrough='preserve'):
    """Plain (un-escaped) text of a cell; Markdown escaping happens in render_excel."""
    if cell is None:
        return ''
    value = cell.value
    if value is None:
        return ''

    if _CellRichText and isinstance(value, _CellRichText):
        s = _format_rich_text(value, cell, strikethrough=strikethrough)
    else:
        s = cell_value_text(value, getattr(cell, 'number_format', 'General')).strip()
        s = _apply_strike(s, has_strikethrough(cell), strikethrough)
    s = s.replace('_x000D_', '\n').replace('\r\n', '\n').replace('\r', '\n').strip()
    if not s:
        return ''
    return s + _cell_extras(cell, s)


# Old names kept: both now return plain text.
def format_cell_for_table(cell, strikethrough='preserve'):
    return format_cell(cell, strikethrough)


def format_cell_for_text(cell, strikethrough='preserve'):
    return format_cell(cell, strikethrough)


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

    # A number cell (version 1.1, a count) or an image file name (1.png) is data,
    # never a heading.
    if (candidate_text is None or isinstance(row_values[candidate_idx], (int, float))
            or _IMG_FILENAME_RE.match(candidate_text)):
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

    # A number cell (version 1.1, a count) or an image file name (1.png) is data,
    # never a heading.
    if (candidate_text is None or isinstance(row_values[candidate_idx], (int, float))
            or _IMG_FILENAME_RE.match(candidate_text)):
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

def split_by_gaps(rows_with_nums, min_gap=2, bordered_rows=None,
                  hidden_rows=frozenset(), struck_rows=frozenset()):
    """
    Split list of (row_num, row_data) into blocks by row number gaps.
    If gap between consecutive content rows > min_gap, start a new block.

    bordered_rows: set of row numbers with border formatting. Gap rows that are
    mostly bordered are treated as empty-but-inside-table rows → no split.
    hidden_rows, struck_rows: hidden and fully struck row numbers. They do not
    count toward the length of a gap. The border check looks at hidden rows like
    at blank ones, but not at struck rows: those held content, they are no gap.
    """
    if not rows_with_nums:
        return []

    blocks = []
    current = [rows_with_nums[0]]

    for i in range(1, len(rows_with_nums)):
        prev_num = rows_with_nums[i - 1][0]
        curr_num = rows_with_nums[i][0]
        gap_row_nums = [r for r in range(prev_num + 1, curr_num) if r not in struck_rows]
        gap = sum(1 for r in gap_row_nums if r not in hidden_rows) + 1

        if gap > min_gap:
            # Check if gap rows are inside a bordered table (empty rows with borders)
            if bordered_rows:
                total_gap = len(gap_row_nums)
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


def _is_number(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _looks_styled(cell):
    if cell is None:
        return False
    font = getattr(cell, 'font', None)
    fill = getattr(cell, 'fill', None)
    return bool((font and font.b) or (fill is not None and fill.fill_type == 'solid'))


def _first_row_is_header(rows, active_cols, cell_map):
    """A 2-column block whose first row is a header: numbers below a text cell
    in the right column, or a bold/filled first row above plain rows."""
    right = active_cols[1]
    first = rows[0][1]
    if right < len(first) and not _is_number(first[right]) and any(
            right < len(rd) and _is_number(rd[right]) for _, rd in rows[1:]):
        return True
    if not cell_map:
        return False

    def styled(rn, rd):
        cells = [cell_map.get((rn, c + 1)) for c in active_cols
                 if c < len(rd) and rd[c] is not None and str(rd[c]).strip()]
        return bool(cells) and all(_looks_styled(c) for c in cells)

    return styled(*rows[0]) and not all(styled(rn, rd) for rn, rd in rows[1:])


def _is_kv_table(rows, active_cols, cell_map=None):
    """
    Check if block qualifies as a KV-table:
    - Exactly 2 active columns
    - >= 2 rows
    - ALL rows have non-empty left-column value
    - The first and last rows and at least half of the rows have a value on
      the right (a title or note row with nothing beside it is text, not a pair)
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

    right_col = active_cols[1]

    def has_right(row_data):
        return (right_col < len(row_data) and row_data[right_col] is not None
                and str(row_data[right_col]).strip() != '')

    if not (has_right(rows[0][1]) and has_right(rows[-1][1])):
        return False
    if sum(1 for _, rd in rows if has_right(rd)) * 2 < len(rows):
        return False
    if _first_row_is_header(rows, active_cols, cell_map):
        return False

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
    if _is_kv_table(rows, seg_active, cell_map):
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


# Side-by-side tables need at least this many fully blank columns between them;
# a single blank column is common inside one wide table (grid-style sheets).
_MIN_BLANK_COLS = 2


def _starts_new_table(sub_blocks, i, cell_map):
    """The table rows after text run i begin with a header: the same values as
    the first row of the table before it (the table's header repeated), or a
    bold/filled row above plain rows."""
    def values(rd):
        return [str(v).strip() for v in rd if v is not None and str(v).strip()]

    prev_rows, next_rows = sub_blocks[i - 1][1], sub_blocks[i + 1][1]
    if values(next_rows[0][1]) == values(prev_rows[0][1]):
        return True
    if not cell_map or len(next_rows) < 2:
        return False

    def styled(rn, rd):
        cells = [cell_map.get((rn, c + 1)) for c, v in enumerate(rd)
                 if v is not None and str(v).strip()]
        return bool(cells) and all(_looks_styled(c) for c in cells)

    return styled(*next_rows[0]) and not styled(*next_rows[1])


def _absorb_inner_text_rows(sub_blocks, max_rows=2, cell_map=None):
    """Short text runs (category rows such as 'Common', a row whose other cells
    are merged) sitting between table rows become rows of that table; leading
    titles and trailing notes stay text. The table rows after the text must use
    the columns of the table rows before it (a continuing table); otherwise the
    text is the caption of a new table and stays text."""
    def cols(rows):
        return set(find_active_columns([rd for _, rd in rows]))

    out = []
    for i, (kind, rows) in enumerate(sub_blocks):
        if (kind == 'text' and 0 < i < len(sub_blocks) - 1 and len(rows) <= max_rows
                and sub_blocks[i - 1][0] == 'table' and sub_blocks[i + 1][0] == 'table'):
            before, after = cols(sub_blocks[i - 1][1]), cols(sub_blocks[i + 1][1])
            if (after <= before and len(after) >= len(before) - 1
                    and not _starts_new_table(sub_blocks, i, cell_map)):
                kind = 'table'
        if out and kind == 'table' and out[-1][0] == 'table':
            out[-1] = ('table', out[-1][1] + rows)
        else:
            out.append((kind, rows))
    return out


def _column_groups(active):
    """Split sorted active column indices at runs of _MIN_BLANK_COLS+ blank columns."""
    groups = [[active[0]]]
    for c in active[1:]:
        if c - groups[-1][-1] > _MIN_BLANK_COLS:
            groups.append([])
        groups[-1].append(c)
    return groups


def _groups_independent(block, groups):
    """Column groups are separate tables only if no row pairs a lone cell in one
    group with data in another (like an ID on the left and its numbers on the
    right): such a row belongs to one wide table with a blank column inside."""
    for _, rd in block:
        counts = [sum(1 for c in g if c < len(rd) and rd[c] is not None and str(rd[c]).strip())
                  for g in groups]
        if any(n == 1 for n in counts) and sum(1 for n in counts if n) > 1:
            return False
    return True


def _build_block(
    block, cell_map, large_sheet, strikethrough='preserve', h_fill=None,
    split_columns=True,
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

    if split_columns:
        groups = _column_groups(active)
        if (len(groups) > 1 and len(block) >= 2 and all(len(g) >= 2 for g in groups)
                and _groups_independent(block, groups)):
            # Tables side by side, separated by fully blank columns: one block each.
            segments = []
            for g in groups:
                keep = set(g)
                part = [(rn, [v if i in keep else None for i, v in enumerate(rd)])
                        for rn, rd in block]
                part = [(rn, rd) for rn, rd in part
                        if any(v is not None and str(v).strip() for v in rd)]
                b = _build_block(part, cell_map, large_sheet, strikethrough,
                                 h_fill=h_fill, split_columns=False) if part else None
                if b:
                    segments.extend(b['segments'] if b.get('type') == 'mixed' else [b])
            if segments:
                return {"type": "mixed", "review_note": "side-by-side tables",
                        "segments": segments}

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
    if _is_kv_table(block, active, cell_map):
        return _build_kv_table_block(block, active, cell_map, strikethrough)

    # 3. Pure text block (ALL rows are text rows)
    if not table_rows:
        return _classify_text_segment(block, active, cell_map, large_sheet, strikethrough)

    # 4. Pure table block (ALL rows are table rows)
    if not text_rows:
        return _build_table_block(block, active, cell_map, strikethrough)

    # 5. Mixed block
    sub_blocks = _absorb_inner_text_rows(split_by_content_type(block, active), cell_map=cell_map)
    if len(sub_blocks) == 1:
        return _build_table_block(block, active, cell_map, strikethrough)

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

def _split_by_sub_headers(rows_with_nums, demoted=frozenset(), views=None):
    """
    Split rows into sub-sections at sub-section header rows.
    Returns list of (sub_header_text_or_None, sub_rows) pairs.
    """
    result = []
    current_sub_header = None
    current_rows = []

    for row_num, row_data in rows_with_nums:
        is_sub, sub_text = is_sub_section_header((views or {}).get(row_num, row_data))
        if is_sub and row_num not in demoted:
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

# A block ends at the first blank row (unless the gap rows carry table borders).
_MIN_GAP = 1


def _column_index(key):
    from openpyxl.utils import column_index_from_string
    try:
        return column_index_from_string(key)
    except ValueError:
        return 0


def _header_kind(row_data):
    """('sec'|'sub', column of the numbered cell) for a heading candidate, else None."""
    for kind, fn, span in (('sec', is_section_header, 2), ('sub', is_sub_section_header, 3)):
        if fn(row_data)[0]:
            col = next(i for i in range(min(span, len(row_data)))
                       if row_data[i] is not None and str(row_data[i]).strip())
            return kind, col
    return None


def _numbered_data_rows(entries, left_out=frozenset()):
    """Rows that look like numbered headings but are rows of a table or list.

    A heading candidate is data when the row directly above or below is a
    candidate of the same kind in the same column (a numbered run: 1., 2., 3.
    or 1.0, 1.1, 1.2), or when it has two cells right under a row of two or
    more cells (a table row). Rows in left_out (hidden, fully struck) are
    passed over when looking for the row above or below.
    """
    def neighbour(r, step):
        r += step
        while r in left_out:
            r += step
        return r

    by_row = {r: rd for r, rd, _, _ in entries}
    kinds = {r: _header_kind(rd) for r, rd in by_row.items()}
    demoted = set()
    for r, kind in kinds.items():
        if kind is None:
            continue
        prev = neighbour(r, -1)
        if kinds.get(prev) == kind or kinds.get(neighbour(r, 1)) == kind:
            demoted.add(r)
            continue
        above = by_row.get(prev)
        n_here = sum(1 for v in by_row[r] if v is not None and str(v).strip())
        if above is not None and n_here >= 2 and kinds.get(prev) is None and sum(
                1 for v in above if v is not None and str(v).strip()) >= 2:
            demoted.add(r)
    return demoted


def _level_from_section_number(title: str, base: int = 3) -> int:
    """Return heading level reflecting numbering depth.

    `1.` / `1` → base. `1.1` → base+1. `1.1.1` → base+2. Capped at 6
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
    return min(base + depth - 1, 6)


def _left_out_message(name, rows, cols, struck, image_names):
    counts = [(rows, 'hidden row(s)'), (cols, 'hidden column(s)'),
              (struck, 'struck-through cell(s)'), (image_names, 'image-name cell(s)')]
    parts = [f'{n} {what}' for n, what in counts if n]
    return f'sheet "{name}": left out {", ".join(parts)}' if parts else None


def _parse_sheet(ws, debug=False, strikethrough='preserve', has_drawings=None,
                 formula_ws=None, uncached=frozenset(), source_name='', warnings=None):
    """Parse one sheet into an IR sheet dict.

    formula_ws / uncached: the same sheet loaded with formulas and the
    coordinates of formula cells saved without a value; those cells show
    their formula text (`=A1+B1`) instead of an empty cell.
    warnings: list that gets one message when cells with a value are left out.
    """
    large_sheet = ws.max_row > _LARGE_SHEET_THRESHOLD
    if large_sheet:
        log.debug('large sheet (%d rows) — code block detection disabled', ws.max_row)

    # Pre-compute merge & border info for improved table detection
    h_fill = _get_hfill_positions(ws)
    bordered_rows = _get_bordered_rows(ws)
    log.debug('h_fill positions: %d, bordered rows: %d', len(h_fill), len(bordered_rows))

    # Precompute hidden columns once (set of 1-based column indices).
    # A dimension may cover a range of columns (min..max), e.g. a hidden group B:C.
    hidden_cols = set()
    for key, cd in ws.column_dimensions.items():
        if not getattr(cd, 'hidden', False):
            continue
        first = cd.min or _column_index(key)
        last = cd.max or first
        hidden_cols.update(range(first, last + 1))

    # Main scan via iter_rows() — orders of magnitude faster than per-cell
    # ws.cell(r, c) on large sheets (e.g. sheets with tens of thousands of rows, where ws.cell
    # is O(ms) per call due to internal validation overhead). cell_map gives
    # downstream builders O(1) cell lookup by (row, col) without re-entering
    # ws.cell at all.
    cell_map = {}
    all_entries = []
    struck = set()   # (row, index in row_data) of removed strikethrough cells
    views = {}       # row -> row values without removed cells
    hidden_rows, struck_rows = set(), set()  # left out: they do not end a table
    # Left out although they hold a value; reported in `warnings`.
    n_rows = n_struck = n_images = 0
    cols_with_value = set()

    def holds_value(cell):
        return (cell.value is not None and str(cell.value).strip() != ''
                or cell.coordinate in uncached)

    for row_cells in ws.iter_rows():
        if not row_cells:
            continue
        r = row_cells[0].row
        # Skip hidden rows
        rd = ws.row_dimensions.get(r)
        if rd and getattr(rd, 'hidden', False):
            hidden_rows.add(r)
            n_rows += any(holds_value(cell) for cell in row_cells)
            continue

        row_data = []
        for cell in row_cells:
            c = cell.column
            if c in hidden_cols:
                row_data.append(None)
                if c not in cols_with_value and holds_value(cell):
                    cols_with_value.add(c)
                continue
            cell_map[(r, c)] = cell
            val = cell.value
            if val is None and cell.coordinate in uncached and formula_ws is not None:
                f = formula_ws.cell(r, c).value
                if isinstance(f, str) and f.startswith('='):
                    log.warning('%s: %s!%s: formula without a saved value, shown as text',
                                source_name, ws.title, cell.coordinate)
                    cell.value = val = f
            # Whole-cell strikethrough removed: the cell renders empty but keeps
            # its place in the row; it never makes the row a heading.
            if strikethrough == 'remove' and val is not None:
                if _CellRichText and isinstance(val, _CellRichText):
                    kept = _format_rich_text(val, cell, 'remove')
                    if not kept:
                        struck.add((r, len(row_data)))
                    n_struck += kept != _format_rich_text(val, cell, 'ignore')
                elif has_strikethrough(cell):
                    struck.add((r, len(row_data)))
                    n_struck += bool(str(val).strip())
            row_data.append(val)

        # Filter standalone image filename placeholders (e.g. "IMG_0001.JPG" alone
        # in its row). These are text labels marking where images should appear;
        # the actual images are captured as shapes by extract_shapes (--shapes).
        filled = [i for i, v in enumerate(row_data) if v is not None and str(v).strip()]
        if (len(filled) == 1 and (r, filled[0]) not in struck
                and _IMG_FILENAME_RE.match(str(row_data[filled[0]]).strip())):
            row_data[filled[0]] = None
            filled = []
            n_images += 1

        view = [None if (r, i) in struck else v for i, v in enumerate(row_data)]
        views[r] = view
        has_content = any(v is not None and str(v).strip() for v in view)
        if filled and not has_content:
            struck_rows.add(r)
        is_hdr, hdr_text = is_section_header(view)

        if has_content or is_hdr:
            all_entries.append((r, row_data, is_hdr, hdr_text))

    message = _left_out_message(ws.title, n_rows, len(cols_with_value), n_struck, n_images)
    if ws.sheet_state != 'visible':  # skipped as a whole
        message = (f'hidden sheet "{ws.title}" left out'
                   if any(holds_value(cell) for row in ws.iter_rows() for cell in row) else None)
    if message and warnings is not None:
        warnings.append(message)

    demoted = _numbered_data_rows([(r, views[r], h, t) for r, _, h, t in all_entries],
                                  hidden_rows | struck_rows)
    all_entries = [
        (r, rd, is_hdr and r not in demoted, txt) for r, rd, is_hdr, txt in all_entries
    ]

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
                    rows_with_nums, min_gap=_MIN_GAP,
                    bordered_rows=bordered_rows,
                    hidden_rows=hidden_rows, struck_rows=struck_rows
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
            sub_sections = _split_by_sub_headers(rows_with_nums, demoted, views)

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
                            sub_rows, min_gap=_MIN_GAP,
                            bordered_rows=bordered_rows,
                            hidden_rows=hidden_rows, struck_rows=struck_rows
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
                            sub_rows, min_gap=_MIN_GAP,
                            bordered_rows=bordered_rows,
                            hidden_rows=hidden_rows, struck_rows=struck_rows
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

_CELL_RE = re.compile(r'<c\b([^>/]*)>(.*?)</c>', re.S)
_CELL_REF_RE = re.compile(r'\br="([A-Z]+[0-9]+)"')
_CELL_TYPE_RE = re.compile(r'\bt="(\w+)"')
_CELL_VALUE_RE = re.compile(r'<v>(.*?)</v>', re.S)


def _uncached_formula_cells(file_path):
    """{tab position (1-based str): {coordinates}} of formula cells saved without
    a value (e.g. written by a script). A formula whose cached result is an empty
    string is marked t="str" by Excel and is not listed."""
    import zipfile
    result = {}
    try:
        with zipfile.ZipFile(file_path) as z:
            for pos, part in enumerate(_sheet_files_in_order(z), 1):
                if not part.startswith('xl/worksheets/'):
                    continue
                xml = z.read(part).decode('utf-8', 'replace')
                if '<f' not in xml:
                    continue
                coords = set()
                for m in _CELL_RE.finditer(xml):
                    attrs, body = m.group(1), m.group(2)
                    if '<f' not in body:
                        continue
                    v = _CELL_VALUE_RE.search(body)
                    t = _CELL_TYPE_RE.search(attrs)
                    if (v is None or v.group(1) == '') and (t is None or t.group(1) == 'n'):
                        ref = _CELL_REF_RE.search(attrs)
                        if ref:
                            coords.add(ref.group(1))
                if coords:
                    result[str(pos)] = coords
    except Exception as e:
        log.debug('formula scan failed: %s', e)
    return result


def _sheet_files_in_order(z):
    """Worksheet part names (xl/worksheets/sheetN.xml) in workbook tab order."""
    import posixpath
    import xml.etree.ElementTree as ET
    ns_main = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'
    ns_rel = '{http://schemas.openxmlformats.org/officeDocument/2006/relationships}'
    rels = ET.fromstring(z.read('xl/_rels/workbook.xml.rels'))
    targets = {}
    for rel in rels:
        target = rel.get('Target', '')
        target = target.lstrip('/') if target.startswith('/') else posixpath.normpath('xl/' + target)
        targets[rel.get('Id')] = target
    wb_xml = ET.fromstring(z.read('xl/workbook.xml'))
    return [targets.get(sh.get(ns_rel + 'id'), '') for sh in wb_xml.iter(ns_main + 'sheet')]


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
            names = set(z.namelist())
            # Key by tab position: sheetN.xml numbering need not follow tab order.
            for pos, part in enumerate(_sheet_files_in_order(z), 1):
                folder, _, fname = part.rpartition('/')
                rels_file = f'{folder}/_rels/{fname}.rels'
                idx = str(pos)
                if rels_file not in names:
                    result[idx] = False
                    continue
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
    version = version_match.group(1) if version_match else ""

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
            "semantic_structure": {...},
            "_warnings": [what was left out, one message per sheet]
        }

    Note: top-level `blocks[]` and `hierarchy.sections[]` are added by
    `to_canonical_ir.to_canonical()` once the nested `sheets[]` is flattened.
    """
    try:
        import openpyxl
    except ImportError:
        log.error("openpyxl required. Install: pip install openpyxl")
        sys.exit(1)

    try:
        wb = openpyxl.load_workbook(file_path, data_only=True, rich_text=True)
    except TypeError:
        wb = openpyxl.load_workbook(file_path, data_only=True)

    drawings_map = _detect_drawings_per_sheet(file_path)
    uncached = _uncached_formula_cells(file_path)
    formula_wb = openpyxl.load_workbook(file_path, data_only=False) if uncached else None

    ir = {
        "document_id": str(uuid.uuid4()),
        "source": Path(file_path).name,
        "metadata": _build_excel_metadata(file_path, wb),
        "sheets": [],
        "entities": [],
        "semantic_structure": {
            "sections": [], "relationships": [], "dependencies": [],
        },
        "_warnings": [],
    }

    for sheet_idx, sheet_name in enumerate(wb.sheetnames, 1):
        ws = wb[sheet_name]
        log.debug('processing sheet: %s (%d rows x %d cols)',
                  sheet_name, ws.max_row, ws.max_column)
        has_drawings = drawings_map.get(str(sheet_idx))
        sheet_ir = _parse_sheet(
            ws, debug=debug, strikethrough=strikethrough,
            has_drawings=has_drawings,
            formula_ws=formula_wb[sheet_name] if str(sheet_idx) in uncached else None,
            uncached=uncached.get(str(sheet_idx), set()),
            source_name=Path(file_path).name,
            warnings=ir["_warnings"],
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
