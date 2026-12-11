#!/usr/bin/env python3
"""
extract_shapes.py -- Region-based shape extraction from Excel.

Core idea: detect rectangular REGIONS that contain shapes and capture each
region as a single screenshot. Regions are detected by finding gaps in text
content where shapes/images exist -- matching the real-world principle that
diagrams are designed to fit on one printed page.

Region detection strategy (priority order):
1. Page breaks -- Excel's own page boundaries
2. Text-gap detection -- gaps in text content that contain shapes
3. Page estimation -- split by ~A4 page height for interleaved content
4. Gap clustering -- spatial gap fallback

Capture strategy (per region, tried in order):
1. Range.CopyPicture with known row range -- precise cell range capture
2. Range.CopyPicture with shape anchors -- bounding box from shapes
3. ShapeRange.Group -> CopyPicture -> Ungroup -- shapes only
4. Individual composite with PIL -- last resort
"""

import sys
import re
import json
import argparse
import time
from pathlib import Path

_TOOLS_DIR = Path(__file__).parent
if str(_TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(_TOOLS_DIR))

from log import get_logger

log = get_logger("extract_shapes")


POINTS_PER_ROW = 15      # ~15 Excel points per row
MIN_TEXT_GAP_ROWS = 3    # minimum row gap to consider as diagram region
PAGE_HEIGHT_PT = 750     # ~A4 page height in points (~50 rows)
TINY_REGION_ROWS = 5     # row ranges <= this are merged into neighbor
TINY_REGION_SHAPES = 2   # regions with <= this many shapes eligible to merge
# vertical gap (points) that splits shapes into sub-clusters within a band
SUB_CLUSTER_GAP_PT = 100
# shapes taller than this are not considered tiny annotation markers
MAX_ANNOTATION_HEIGHT = 50
# sub-clusters with more shapes than this are never merged back
MAX_ANNOTATION_SHAPES = 3


# ---------------------------------------------------------------------------
# Workbook helpers
# ---------------------------------------------------------------------------

def _open_workbook(excel, xlsx_path):
    """Open workbook via short (8.3) path to avoid COM Unicode issues."""
    try:
        import win32api
        open_path = win32api.GetShortPathName(str(xlsx_path))
    except Exception:
        open_path = str(xlsx_path)
    wb = excel.Workbooks.Open(open_path)
    if wb is None:
        raise RuntimeError(
            f"Excel returned None for Workbooks.Open().\n"
            f"  Path: {xlsx_path}"
        )
    return wb


def _all_shapes(ws):
    """Get all shapes on a worksheet as a list. No filtering."""
    shapes = []
    for i in range(1, ws.Shapes.Count + 1):
        try:
            shapes.append(ws.Shapes.Item(i))
        except Exception:
            continue
    return shapes


# ---------------------------------------------------------------------------
# Content scanning
# ---------------------------------------------------------------------------

def _get_text_rows(ws):
    """
    Get row numbers that have non-empty text content.
    Uses bulk COM read (UsedRange.Value) for speed -- one COM call for all data.
    """
    try:
        used = ws.UsedRange
        if used is None:
            return []

        start_row = used.Row
        values = used.Value

        if values is None:
            return []
        if not isinstance(values, tuple):
            # Single cell
            if values is not None and str(values).strip():
                return [start_row]
            return []

        text_rows = []
        for i, row in enumerate(values):
            if not isinstance(row, tuple):
                row = (row,)
            if any(v is not None and str(v).strip() for v in row):
                text_rows.append(start_row + i)
        return text_rows
    except Exception:
        return []


def _get_used_col_range(ws):
    """Get (min_col, max_col) from UsedRange."""
    try:
        used = ws.UsedRange
        return used.Column, used.Column + used.Columns.Count - 1
    except Exception:
        return 1, 20


# ---------------------------------------------------------------------------
# Region detection
# ---------------------------------------------------------------------------

def _cluster_shapes_vertically(shapes, gap_pt=SUB_CLUSTER_GAP_PT):
    """
    Split shapes into vertical sub-clusters based on large gaps.

    Shapes are sorted by Top. A new cluster starts whenever the gap between
    the bottom of the last shape in the current cluster and the top of the
    next shape exceeds gap_pt.

    Returns list of shape-lists (each list is one sub-cluster).
    """
    if not shapes:
        return []
    # Pre-filter: skip shapes where Top/Height COM access fails
    valid = []
    for sh in shapes:
        try:
            _ = sh.Top
            _ = sh.Height
            valid.append(sh)
        except Exception:
            continue
    if not valid:
        return []
    sorted_shapes = sorted(valid, key=lambda s: s.Top)
    clusters = [[sorted_shapes[0]]]
    for sh in sorted_shapes[1:]:
        last = clusters[-1][-1]
        try:
            gap = sh.Top - (last.Top + last.Height)
        except Exception:
            gap = 0
        if gap > gap_pt:
            clusters.append([sh])
        else:
            clusters[-1].append(sh)
    return clusters


def _merge_back_tiny_annotations(sub_clusters):
    """
    Merge tiny annotation sub-clusters back into their predecessor.

    A sub-cluster is a 'tiny annotation' if:
      - it has <= MAX_ANNOTATION_SHAPES shapes, AND
      - all shapes have Height <= MAX_ANNOTATION_HEIGHT (small markers)

    Such clusters (e.g. a single circled number ①) are artefacts of
    sub-clustering and belong with the preceding content group.
    Large callout boxes (tall shapes) are kept as separate clusters.

    Returns a new list of merged sub-clusters.
    """
    if len(sub_clusters) < 2:
        return sub_clusters

    result = [list(sub_clusters[0])]
    for sc in sub_clusters[1:]:
        is_tiny = len(sc) <= MAX_ANNOTATION_SHAPES
        if is_tiny:
            try:
                is_tiny = all(
                    sh.Height <= MAX_ANNOTATION_HEIGHT for sh in sc
                )
            except Exception:
                is_tiny = False
        if is_tiny:
            result[-1].extend(sc)
        else:
            result.append(list(sc))
    return result


def _regions_from_page_breaks(ws, shapes):
    """
    Bucket shapes into horizontal page break bands.
    Within each band, shapes are further split into vertical sub-clusters
    when there is a gap > SUB_CLUSTER_GAP_PT between them, preventing
    unrelated shapes from being merged into the same capture.

    Returns list of (shapes_list, label, top_pt, row_range_or_None).
    """
    try:
        pb_rows = sorted([pb.Location.Row for pb in ws.HPageBreaks])
    except Exception:
        return []
    if not pb_rows:
        return []

    # Row edges: [1, pb1, pb2, ..., max_row]
    try:
        max_row = ws.UsedRange.Row + ws.UsedRange.Rows.Count - 1
    except Exception:
        max_row = pb_rows[-1] + 50

    row_edges = [1] + pb_rows + [max_row + 1]
    bands = []
    for i in range(len(row_edges) - 1):
        r_top = row_edges[i]
        r_bot = row_edges[i + 1] - 1
        try:
            pt_top = ws.Rows(r_top).Top
            pt_bot = ws.Rows(r_bot).Top + ws.Rows(r_bot).Height
        except Exception:
            pt_top = (r_top - 1) * POINTS_PER_ROW
            pt_bot = r_bot * POINTS_PER_ROW
        bands.append((pt_top, pt_bot, r_top, r_bot))

    buckets = [[] for _ in bands]
    for sh in shapes:
        try:
            cy = sh.Top + sh.Height / 2
        except Exception:
            continue
        matched = False
        for idx, (t, b, _, _) in enumerate(bands):
            if t <= cy < b:
                buckets[idx].append(sh)
                matched = True
                break
        if not matched:
            # Shape outside all bands — assign to nearest (first or last)
            if cy < bands[0][0]:
                buckets[0].append(sh)
            else:
                buckets[-1].append(sh)

    result = []
    for idx, bucket in enumerate(buckets):
        if not bucket:
            continue
        _, _, r_top, r_bot = bands[idx]
        # Sub-cluster within the band to avoid whitespace gaps from
        # shapes belonging to different logical groups.
        # Then merge back tiny annotation markers (circled numbers etc.)
        # that were split off but belong with the preceding content.
        sub_clusters = _cluster_shapes_vertically(bucket)
        sub_clusters = _merge_back_tiny_annotations(sub_clusters)
        for sc in sub_clusters:
            top = min(sh.Top for sh in sc)
            result.append((sc, f'page_{idx + 1}', top, (r_top, r_bot)))
    return result


def _regions_from_text_gaps(ws, shapes, min_gap=MIN_TEXT_GAP_ROWS):
    """
    Detect diagram regions in gaps between text content.

    When text ends at row X and resumes at row Y with a gap of >= min_gap rows,
    AND shapes exist in that gap, capture the region from X to Y.

    Shapes not in any text gap are collected and split by page estimation.

    Returns list of (shapes_list, label, top_pt, row_range_or_None).
    """
    text_rows = _get_text_rows(ws)
    if not text_rows or not shapes:
        return []

    regions = []
    assigned = set()  # shape ids already assigned to a region

    for i in range(len(text_rows) - 1):
        gap_start_row = text_rows[i]
        gap_end_row = text_rows[i + 1]
        gap_size = gap_end_row - gap_start_row

        if gap_size < min_gap:
            continue

        # Convert row range to points for shape matching
        gap_top_pt = gap_start_row * POINTS_PER_ROW
        gap_bot_pt = gap_end_row * POINTS_PER_ROW

        gap_shapes = []
        for sh in shapes:
            if id(sh) in assigned:
                continue
            try:
                center_y = sh.Top + sh.Height / 2
                if gap_top_pt <= center_y <= gap_bot_pt:
                    gap_shapes.append(sh)
                    assigned.add(id(sh))
            except Exception:
                continue

        if gap_shapes:
            top = min(sh.Top for sh in gap_shapes)
            row_range = (max(1, gap_start_row), gap_end_row)
            regions.append((gap_shapes, f'gap_r{gap_start_row}', top, row_range))

    # Remaining shapes not in any text gap -> split by page estimate
    remaining = [sh for sh in shapes if id(sh) not in assigned]
    if remaining:
        page_regions = _regions_by_page_estimate(remaining)
        regions.extend(page_regions)

    regions.sort(key=lambda x: x[2])
    return regions


def _regions_by_page_estimate(shapes, page_height=PAGE_HEIGHT_PT):
    """
    Split shapes into approximately page-sized groups (~A4 height).
    Used when shapes are interleaved with text (no clean gaps).

    Returns list of (shapes_list, label, top_pt, None).
    """
    if not shapes:
        return []

    sorted_shapes = sorted(shapes, key=lambda sh: sh.Top)

    pages = []
    current_page = [sorted_shapes[0]]
    page_top = sorted_shapes[0].Top

    for sh in sorted_shapes[1:]:
        if sh.Top - page_top > page_height:
            top = min(s.Top for s in current_page)
            pages.append((list(current_page), f'page_{len(pages) + 1}', top, None))
            current_page = [sh]
            page_top = sh.Top
        else:
            current_page.append(sh)

    if current_page:
        top = min(s.Top for s in current_page)
        pages.append((list(current_page), f'page_{len(pages) + 1}', top, None))

    return pages



def _merge_tiny_regions(regions):
    """
    Merge tiny orphan regions (few shapes, small row range) into their
    nearest neighbor. Handles page breaks that split a logical flow.
    """
    if len(regions) < 2:
        return regions

    def is_tiny(reg):
        _shapes, _label, _top, row_range = reg
        if row_range is None:
            return False
        r_top, r_bot = row_range
        return (
            len(_shapes) <= TINY_REGION_SHAPES
            and (r_bot - r_top) <= TINY_REGION_ROWS
        )

    # Sort by top position for adjacency
    regions = sorted(regions, key=lambda r: r[2])
    merged = [regions[0]]

    for cur in regions[1:]:
        prev = merged[-1]
        if is_tiny(cur) or is_tiny(prev):
            # Merge into previous: combine shapes, extend row range, keep top
            p_shapes, p_label, p_top, p_range = prev
            c_shapes, _, _, c_range = cur
            combined_shapes = p_shapes + c_shapes
            if p_range and c_range:
                new_range = (min(p_range[0], c_range[0]),
                             max(p_range[1], c_range[1]))
            else:
                new_range = p_range or c_range
            merged[-1] = (combined_shapes, p_label, p_top, new_range)
        else:
            merged.append(cur)

    return merged


def detect_regions(ws, shapes):
    """
    Detect shape regions on a sheet. Tries in priority order:
    1. Page breaks (Excel's own boundaries)
    2. Text-gap detection (gaps in text content with shapes)
    3. Page estimation (split by ~A4 height)
    4. Single region (fallback)

    Returns (regions, mode_label).
    Each region = (shapes_list, label, top_pt, row_range_or_None).
    """
    # 1. Page breaks
    regions = _regions_from_page_breaks(ws, shapes)
    if regions:
        return _merge_tiny_regions(regions), 'page-breaks'

    # 2. Text-gap detection (includes page estimation for remaining shapes)
    regions = _regions_from_text_gaps(ws, shapes)
    if regions:
        return _merge_tiny_regions(regions), 'text-gaps'

    # 3. Pure page estimation
    regions = _regions_by_page_estimate(shapes)
    if len(regions) > 1:
        return regions, 'page-estimate'

    # 4. Single region
    if shapes:
        top = min(sh.Top for sh in shapes)
        return [(shapes, 'all', top, None)], 'single'
    return [], 'none'


# ---------------------------------------------------------------------------
# Capture methods
# ---------------------------------------------------------------------------

def _copy_and_grab(copy_fn, attempts=3):
    """
    Run copy_fn() to push an image onto the Windows clipboard, then read
    it via PIL. Retries the WHOLE copy+grab cycle when the clipboard read
    returns a non-image — that means another process (user pressing Ctrl+C,
    antivirus, DLP) clobbered the clipboard between CopyPicture and read.

    Excel's CopyPicture is short — re-doing it is cheap. We can't lock the
    clipboard across CopyPicture (Excel itself opens/closes it internally),
    so the only robust strategy is "retry until we read what we wrote".

    Returns a PIL.Image.Image, or None if every attempt failed.
    """
    from PIL import ImageGrab, Image
    last_err = None
    for attempt in range(attempts):
        try:
            copy_fn()
            time.sleep(0.1 * (attempt + 1))  # progressive settle
            img = ImageGrab.grabclipboard()
            # grabclipboard() returns: Image (success), list[str] (file paths
            # — user copied files), or None (text/empty/non-image).
            if isinstance(img, Image.Image):
                return img
        except Exception as e:
            last_err = e
        time.sleep(0.15 * (attempt + 1))
    if last_err is not None:
        log.debug('clipboard capture failed after %d attempts: %s',
                  attempts, last_err)
    return None


def _capture_via_row_range(ws, start_row, end_row, out_file):
    """
    Capture a specific row range as PNG using Range.CopyPicture.
    Most precise method -- used when text-gap detection provides exact rows.
    Captures cells + overlaying shapes in the range.
    """
    try:
        min_col, max_col = _get_used_col_range(ws)
        rng = ws.Range(
            ws.Cells(start_row, min_col),
            ws.Cells(end_row, max_col)
        )
        # xlScreen=1, xlBitmap=2
        img = _copy_and_grab(lambda: rng.CopyPicture(Appearance=1, Format=2))
        if img is not None:
            img.save(str(out_file), 'PNG')
            return True
    except Exception as e:
        log.debug('[row-range] %s', e)
    return False


def _capture_via_shape_range(ws, shapes, out_file):
    """
    Capture using Range.CopyPicture with bounding box from shape anchors.
    """
    try:
        rows = []
        cols = []
        for sh in shapes:
            try:
                rows.append(sh.TopLeftCell.Row)
                rows.append(sh.BottomRightCell.Row)
                cols.append(sh.TopLeftCell.Column)
                cols.append(sh.BottomRightCell.Column)
            except Exception:
                try:
                    rows.append(max(1, int(sh.Top / POINTS_PER_ROW)))
                    rows.append(max(1, int((sh.Top + sh.Height) / POINTS_PER_ROW)))
                except Exception:
                    continue

        if not rows:
            return False

        min_row = max(1, min(rows) - 1)
        max_row = max(rows) + 1
        min_col = max(1, min(cols)) if cols else 1
        max_col = (max(cols) + 1) if cols else 20

        rng = ws.Range(ws.Cells(min_row, min_col), ws.Cells(max_row, max_col))
        img = _copy_and_grab(lambda: rng.CopyPicture(Appearance=1, Format=2))
        if img is not None:
            img.save(str(out_file), 'PNG')
            return True
    except Exception as e:
        log.debug('[shape-range] %s', e)
    return False


def _capture_via_group(ws, shapes, out_file):
    """
    Fallback: select all shapes -> Group -> CopyPicture -> Ungroup.
    Captures shapes only (no cell content).
    """
    temp_group = None
    try:
        names = []
        for sh in shapes:
            try:
                names.append(sh.Name)
            except Exception:
                continue
        if not names:
            return False

        if len(names) == 1:
            target = ws.Shapes.Item(names[0])
            img = _copy_and_grab(
                lambda: target.CopyPicture(Appearance=1, Format=2)
            )
        else:
            temp_group = ws.Shapes.Range(names).Group()
            img = _copy_and_grab(
                lambda: temp_group.CopyPicture(Appearance=1, Format=2)
            )

        if img is not None:
            img.save(str(out_file), 'PNG')
            if temp_group:
                temp_group.Ungroup()
                temp_group = None
            return True
    except Exception as e:
        log.debug('[group] %s', e)
    finally:
        if temp_group:
            try:
                temp_group.Ungroup()
            except Exception:
                pass
    return False


def _capture_via_composite(shapes, out_file):
    """
    Last resort: CopyPicture each shape individually, composite with PIL.
    """
    try:
        from PIL import Image
    except ImportError:
        return False

    tiles = []
    for sh in shapes:
        img = _copy_and_grab(lambda s=sh: s.CopyPicture(Appearance=1, Format=2))
        if img is not None:
            try:
                tiles.append((sh.Top, sh.Left, img))
            except Exception:
                continue

    if not tiles:
        return False

    try:
        min_top = min(t for t, l, _ in tiles)
        min_left = min(l for t, l, _ in tiles)
        max_bot = max(t + im.height for t, l, im in tiles)
        max_right = max(l + im.width for t, l, im in tiles)

        canvas_w = int(max_right - min_left)
        canvas_h = int(max_bot - min_top)
        if canvas_w <= 0 or canvas_h <= 0:
            return False

        canvas = Image.new('RGBA', (canvas_w, canvas_h), (255, 255, 255, 0))
        for top, left, img in tiles:
            x = int(left - min_left)
            y = int(top - min_top)
            canvas.paste(img.convert('RGBA'), (x, y))

        canvas.save(str(out_file), 'PNG')
        return True
    except Exception as e:
        log.debug('[composite] %s', e)
    return False


def capture_region(ws, shapes, out_file, row_range=None):
    """
    Capture a shape region as PNG. Tries methods in order:
    1. Shape group (shapes only — no cell text/grid)
    2. Individual composite (shapes only — PIL fallback)
    3. Row-range (cells + shapes — fallback when shapes-only fails)
    4. Shape-anchor range (cells + shapes — last resort)

    Returns method name on success, None on failure.
    """
    out_file = Path(out_file).resolve()

    # Prefer shapes-only capture so surrounding cell text is excluded
    if _capture_via_group(ws, shapes, out_file):
        return 'group'
    if _capture_via_composite(shapes, out_file):
        return 'composite'

    # Fallback: cell range capture (includes surrounding grid/text)
    if row_range:
        start_row, end_row = row_range
        if _capture_via_row_range(ws, start_row, end_row, out_file):
            return 'row-range'
    if _capture_via_shape_range(ws, shapes, out_file):
        return 'shape-range'
    return None


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def extract_shapes(xlsx_path, out_root=None, stem=None):
    """
    Region-based shape extraction from Excel via win32com.

    Detects diagram regions by finding gaps in text content where shapes exist,
    matching the real-world principle that diagrams fit on one printed page.

    Args:
        xlsx_path: path to .xlsx file
        out_root: output directory; images go to {out_root}/shapes/{stem}/.
                  Defaults to ./outputs.
        stem: output name (default: the file name without extension); the CLI
              passes a de-duplicated name when two inputs share a name.

    Returns:
        List of {"sheet": str, "path": str, "top": float, "left": float}.
        Returns [] if win32com unavailable or no shapes found.
    """
    try:
        import win32com.client as _win32
    except ImportError:
        log.warning('pywin32 not installed -- shapes skipped. Run: pip install pywin32')
        return []

    # COM must be initialized on the calling thread before DispatchEx.
    # Pipeline invocations run on a thread where this hasn't happened yet,
    # producing "CoInitialize has not been called". Safe to call repeatedly.
    _com_inited = False
    try:
        import pythoncom
        pythoncom.CoInitialize()
        _com_inited = True
    except Exception:
        pass

    xlsx_path = Path(xlsx_path).resolve()
    stem = stem or xlsx_path.stem.strip()
    out_base = Path(out_root or Path.cwd() / 'outputs') / 'shapes' / stem

    try:
        excel = _win32.DispatchEx('Excel.Application')
    except Exception as e:
        # Excel not installed, COM not registered, or running on non-Windows.
        log.warning('Excel COM unavailable -- shapes skipped (%s)', e)
        return []
    try:
        excel.Visible = False
        excel.DisplayAlerts = False
        excel.ScreenUpdating = False
    except Exception:
        pass

    results = []
    try:
        wb = _open_workbook(excel, xlsx_path)
        try:
            for ws in wb.Worksheets:
                if not ws.Visible or ws.Visible == 2:
                    continue

                shapes = _all_shapes(ws)
                if not shapes:
                    continue

                regions, mode = detect_regions(ws, shapes)

                if not regions:
                    continue

                log.info('%s: %d shapes -> %d region(s) [%s]',
                         ws.Name, len(shapes), len(regions), mode)

                out_dir = out_base
                out_dir.mkdir(parents=True, exist_ok=True)
                safe_sheet = re.sub(r'[\\/:*?"<>|]', '_', ws.Name) or 'Sheet'

                for idx, (region_shapes, label, top_pt, row_range) in enumerate(regions, 1):
                    approx_row = max(1, int(top_pt / POINTS_PER_ROW))
                    fname = f'{safe_sheet}_r{approx_row}_{idx:02d}.png'
                    out_file = out_dir / fname

                    method = capture_region(ws, region_shapes, out_file, row_range)

                    if method:
                        abs_path = str(out_file.resolve()).replace('\\', '/')
                        log.info('  %s (%d shapes) [%s]', fname, len(region_shapes), method)
                        results.append({
                            'sheet': ws.Name,
                            'path': abs_path,
                            'top': top_pt,
                            'left': min(sh.Left for sh in region_shapes),
                            'row_bot': (
                                row_range[1] if row_range else
                                int(max(sh.Top + sh.Height
                                        for sh in region_shapes)
                                    / POINTS_PER_ROW) + 1
                            ),
                        })
                    else:
                        log.warning('  %s: FAILED', fname)
        finally:
            wb.Close(SaveChanges=False)
    except Exception as e:
        log.warning('shape extraction failed: %s', e)
    finally:
        excel.Quit()
        if _com_inited:
            try:
                pythoncom.CoUninitialize()
            except Exception:
                pass

    # Save metadata
    if results:
        out_base.mkdir(parents=True, exist_ok=True)
        meta_file = out_base / 'shapes_metadata.json'
        meta_file.write_text(
            json.dumps(results, ensure_ascii=False, indent=2),
            encoding='utf-8'
        )
        log.info('metadata: %s', meta_file)

    return results


# ---------------------------------------------------------------------------
# Standalone CLI
# ---------------------------------------------------------------------------

def main():
    from log import setup as setup_logging

    parser = argparse.ArgumentParser(
        description='Region-based shape extraction from Excel via win32com'
    )
    parser.add_argument('file', help='Excel file (.xlsx)')
    parser.add_argument(
        '--sheet', metavar='NAME',
        help='Process only this sheet'
    )
    parser.add_argument('-v', '--verbose', action='count', default=0,
                        help='Verbosity: -v (INFO), -vv (DEBUG). Default: silent.')
    args = parser.parse_args()
    # Standalone CLI default = INFO so progress is visible without -v.
    setup_logging(max(args.verbose, 1))

    xlsx_path = Path(args.file).resolve()
    if not xlsx_path.exists():
        log.error('File not found: %s', args.file)
        sys.exit(1)

    log.info('processing: %s', xlsx_path.name)
    log.info('output:     %s/', out_base)

    results = extract_shapes(str(xlsx_path))
    log.info('done: %d image(s) exported', len(results))


if __name__ == '__main__':
    main()
