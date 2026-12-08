#!/usr/bin/env python3
"""
Unified entry: .docx + .xlsx + .pdf + .pptx → IR JSON + Markdown.

Dispatches per file extension to the appropriate parser/renderer:
  .docx → parse_word + render_word
  .xlsx → parse_excel (+ optional shape extraction + merge_assets)
          + render_excel + to_canonical_ir (slim canonical IR on disk)
  .pdf  → parse_pdf + render_word (canonical IR is shared with Word)
  .pptx → parse_pptx + render_word (canonical IR is shared with Word)

Supports mixed inputs (files / dirs / globs), parallel conversion for
Word / PDF / PowerPoint, and incremental skip on output mtime.
"""

from __future__ import annotations

import argparse
import concurrent.futures as cf
import json
import os
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, List, Optional, Sequence

# Allow running as a script from inside tools/.
sys.path.insert(0, str(Path(__file__).parent))

# Lazy imports per file type — avoid loading openpyxl when only Word is in
# the batch and vice-versa.


SUPPORTED_EXTS = {".docx", ".xlsx", ".pdf", ".pptx"}


@dataclass
class ConversionResult:
    source: Path
    out_path: Path
    status: str  # "converted", "skipped", "failed"
    message: str = ""
    block_count: int = 0
    asset_count: int = 0  # images for Word, shapes for Excel


def expand_inputs(patterns: Sequence[str]) -> List[Path]:
    """Resolve files / directories / globs into unique supported document paths."""
    seen: dict[Path, None] = {}
    for pattern in patterns:
        p = Path(pattern)
        if any(ch in pattern for ch in "*?["):
            for m in Path(".").glob(pattern):
                if m.is_file() and m.suffix.lower() in SUPPORTED_EXTS:
                    seen.setdefault(m.resolve(), None)
        elif p.is_dir():
            for ext in SUPPORTED_EXTS:
                for m in p.rglob(f"*{ext}"):
                    if m.is_file():
                        seen.setdefault(m.resolve(), None)
        elif p.is_file() and p.suffix.lower() in SUPPORTED_EXTS:
            seen.setdefault(p.resolve(), None)
    return list(seen.keys())


def needs_rebuild(source: Path, output: Path) -> bool:
    if not output.exists():
        return True
    return source.stat().st_mtime > output.stat().st_mtime


def convert_word(
    src: Path, outputs_dir: Path, *,
    no_images: bool, save_ir: bool, parse_only: bool,
    skip_existing: bool, debug: bool,
) -> ConversionResult:
    from parse_word import parse_word
    from render_word import render_ir as render_word_ir

    stem = src.stem
    ir_path = outputs_dir / f"{stem}.ir.json"
    md_path = outputs_dir / f"{stem}.md"
    target = ir_path if parse_only else md_path
    if skip_existing and not needs_rebuild(src, target):
        return ConversionResult(src, md_path, "skipped", "up-to-date")

    try:
        outputs_dir.mkdir(parents=True, exist_ok=True)
        images_dir = None if no_images else outputs_dir / "images" / stem
        ir = parse_word(src, images_dir=images_dir, debug=debug)
        n_imgs = sum(1 for b in ir.get("blocks", []) if b.get("type") == "image")

        if save_ir or parse_only:
            with open(ir_path, "w", encoding="utf-8") as f:
                json.dump(ir, f, ensure_ascii=False, indent=2)

        if parse_only:
            return ConversionResult(
                src, ir_path, "converted", f"IR -> {ir_path}",
                len(ir.get("blocks", [])), n_imgs,
            )

        md = render_word_ir(ir)
        md_path.write_text(md, encoding="utf-8")
        return ConversionResult(
            src, md_path, "converted", f"MD -> {md_path}",
            len(ir.get("blocks", [])), n_imgs,
        )
    except Exception as e:
        return ConversionResult(src, md_path, "failed", str(e))


def convert_excel(
    src: Path, outputs_dir: Path, *,
    capture_shapes: bool, save_ir: bool, parse_only: bool,
    skip_existing: bool, strikethrough: str,
) -> ConversionResult:
    from parse_excel import parse_excel
    from render_excel import render_ir as render_excel_ir
    from to_canonical_ir import to_canonical

    stem = src.stem.strip()
    ir_path = outputs_dir / f"{stem}.ir.json"
    md_path = outputs_dir / f"{stem}.md"
    target = ir_path if parse_only else md_path
    if skip_existing and not needs_rebuild(src, target):
        return ConversionResult(src, md_path, "skipped", "up-to-date")

    try:
        outputs_dir.mkdir(parents=True, exist_ok=True)
        ir = parse_excel(str(src), debug=False, strikethrough=strikethrough)

        # Opt-in shape capture (Windows + pywin32 + Excel COM).
        n_shapes = 0
        if capture_shapes:
            try:
                from extract_shapes import extract_shapes
                from merge_assets import merge_assets
                shapes = extract_shapes(str(src), outputs_dir)
                if shapes:
                    merge_assets(ir, shapes, [])
                    n_shapes = len(shapes)
            except Exception as e:
                print(
                    f"[warn] shape extraction skipped for {src.name}: {e}",
                    file=sys.stderr,
                )

        if save_ir or parse_only:
            slim = to_canonical(ir, src, slim=True)
            ir_path.write_text(
                json.dumps(slim, ensure_ascii=False, separators=(",", ":")),
                encoding="utf-8",
            )

        if parse_only:
            return ConversionResult(
                src, ir_path, "converted", f"IR -> {ir_path}",
                len(ir.get("blocks") or []), n_shapes,
            )

        md = render_excel_ir(ir)
        md_path.write_text(md, encoding="utf-8")
        return ConversionResult(
            src, md_path, "converted", f"MD -> {md_path}",
            sum(len(s.get("sections", [])) for s in ir.get("sheets", [])),
            n_shapes,
        )
    except Exception as e:
        return ConversionResult(src, md_path, "failed", str(e))


def convert_pdf(src: Path, outputs_dir: Path, **kw) -> ConversionResult:
    from parse_pdf import parse_pdf
    return _convert_flat(src, outputs_dir, parse_pdf, **kw)


def convert_pptx(src: Path, outputs_dir: Path, **kw) -> ConversionResult:
    from parse_pptx import parse_pptx
    return _convert_flat(src, outputs_dir, parse_pptx, **kw)


def _convert_flat(
    src: Path, outputs_dir: Path, parse_fn, *,
    no_images: bool, save_ir: bool, parse_only: bool,
    skip_existing: bool, debug: bool,
) -> ConversionResult:
    """PDF / PowerPoint: parser emits canonical IR, rendered by render_word."""
    from parse_pdf import sanitize_stem
    from render_word import render_ir  # IR is canonical → reuse

    stem = src.stem
    ir_path = outputs_dir / f"{stem}.ir.json"
    md_path = outputs_dir / f"{stem}.md"
    target = ir_path if parse_only else md_path
    if skip_existing and not needs_rebuild(src, target):
        return ConversionResult(src, md_path, "skipped", "up-to-date")

    try:
        outputs_dir.mkdir(parents=True, exist_ok=True)
        # Use a filesystem-safe stem for the images dir so files whose
        # names contain spaces / `&` / brackets produce portable paths.
        images_dir = (
            None if no_images
            else outputs_dir / "images" / sanitize_stem(stem)
        )
        ir = parse_fn(src, images_dir=images_dir, debug=debug)
        n_imgs = sum(1 for b in ir.get("blocks", []) if b.get("type") == "image")

        if save_ir or parse_only:
            with open(ir_path, "w", encoding="utf-8") as f:
                json.dump(ir, f, ensure_ascii=False, indent=2)

        if parse_only:
            return ConversionResult(
                src, ir_path, "converted", f"IR -> {ir_path}",
                len(ir.get("blocks", [])), n_imgs,
            )

        md = render_ir(ir)
        md_path.write_text(md, encoding="utf-8")
        return ConversionResult(
            src, md_path, "converted", f"MD -> {md_path}",
            len(ir.get("blocks", [])), n_imgs,
        )
    except Exception as e:
        return ConversionResult(src, md_path, "failed", str(e))


def convert_one(src: Path, outputs_dir: Path, opts: dict) -> ConversionResult:
    ext = src.suffix.lower()
    if ext == ".docx":
        return convert_word(
            src, outputs_dir,
            no_images=opts["no_images"],
            save_ir=opts["save_ir"],
            parse_only=opts["parse_only"],
            skip_existing=opts["skip_existing"],
            debug=opts["debug"],
        )
    if ext == ".xlsx":
        return convert_excel(
            src, outputs_dir,
            capture_shapes=opts["capture_shapes"],
            save_ir=opts["save_ir"],
            parse_only=opts["parse_only"],
            skip_existing=opts["skip_existing"],
            strikethrough=opts["strikethrough"],
        )
    if ext in (".pdf", ".pptx"):
        convert = convert_pdf if ext == ".pdf" else convert_pptx
        return convert(
            src, outputs_dir,
            no_images=opts["no_images"],
            save_ir=opts["save_ir"],
            parse_only=opts["parse_only"],
            skip_existing=opts["skip_existing"],
            debug=opts["debug"],
        )
    return ConversionResult(src, src, "failed", f"unsupported ext: {ext}")


def run_batch(
    sources: Iterable[Path], outputs_dir: Path, opts: dict, workers: int,
) -> List[ConversionResult]:
    sources = list(sources)
    if not sources:
        return []
    workers = max(1, min(workers, len(sources)))
    if workers == 1 or len(sources) == 1:
        return [convert_one(s, outputs_dir, opts) for s in sources]

    results: List[ConversionResult] = []
    with cf.ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {
            pool.submit(convert_one, s, outputs_dir, opts): s for s in sources
        }
        for fut in cf.as_completed(futures):
            results.append(fut.result())
    return results


def print_summary(results: List[ConversionResult]) -> int:
    converted = [r for r in results if r.status == "converted"]
    skipped = [r for r in results if r.status == "skipped"]
    failed = [r for r in results if r.status == "failed"]

    for r in converted:
        extra = f" blocks={r.block_count}" if r.block_count else ""
        if r.asset_count:
            extra += f" assets={r.asset_count}"
        print(f"[ok]   {r.source.name}: {r.message}{extra}")
    for r in skipped:
        print(f"[skip] {r.source.name} ({r.message})")
    for r in failed:
        print(f"[fail] {r.source.name}: {r.message}", file=sys.stderr)

    print(
        f"\nDone. converted={len(converted)} "
        f"skipped={len(skipped)} failed={len(failed)}"
    )
    return 1 if failed else 0


def main(argv: Optional[Sequence[str]] = None) -> int:
    # Windows console: force UTF-8 so non-ASCII filenames don't crash the
    # summary print.
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass

    parser = argparse.ArgumentParser(
        description="Convert Word / Excel / PDF / PowerPoint documents to Markdown via IR pipeline."
    )
    parser.add_argument(
        "inputs", nargs="+",
        help="One or more .docx / .xlsx / .pdf / .pptx files, directories, or glob patterns.",
    )
    parser.add_argument(
        "--output", "-o", type=Path, default=Path("outputs"),
        help="Output directory (default: outputs/).",
    )
    parser.add_argument("--ir", action="store_true",
                        help="Save IR JSON alongside Markdown.")
    parser.add_argument("--parse-only", action="store_true",
                        help="Only parse to IR; skip Markdown render.")
    parser.add_argument("--verify", action="store_true",
                        help="Print IR structure skeleton for first input and exit.")
    parser.add_argument("--no-images", action="store_true",
                        help="(.docx/.pdf/.pptx) Skip image extraction.")
    parser.add_argument(
        "--shapes", action="store_true",
        help="(.xlsx) Opt-in: capture shapes/diagrams via Windows COM "
             "(pywin32 + Excel). Off by default (text-only).",
    )
    parser.add_argument(
        "--strikethrough", choices=["preserve", "remove", "ignore"],
        default="remove",
        help="(.xlsx) How to handle strikethrough text (default: remove).",
    )
    parser.add_argument("--skip-existing", action="store_true",
                        help="Skip outputs newer than their source (incremental).")
    parser.add_argument("--debug", action="store_true",
                        help="Print parse details to stderr.")
    parser.add_argument(
        "--workers", "-j", type=int, default=min(4, os.cpu_count() or 1),
        help="Parallel workers for .docx / .pdf / .pptx (Excel always sequential).",
    )

    args = parser.parse_args(argv)
    sources = expand_inputs(args.inputs)
    if not sources:
        print("No supported files matched (.docx / .xlsx / .pdf / .pptx).", file=sys.stderr)
        return 1

    if args.verify:
        src = sources[0]
        ext = src.suffix.lower()
        if ext == ".docx":
            from parse_word import parse_word
            ir = parse_word(src, debug=args.debug)
        elif ext == ".pdf":
            from parse_pdf import parse_pdf
            ir = parse_pdf(src, debug=args.debug)
        elif ext == ".pptx":
            from parse_pptx import parse_pptx
            ir = parse_pptx(src, debug=args.debug)
        else:
            from parse_excel import parse_excel
            ir = parse_excel(str(src), debug=args.debug,
                             strikethrough=args.strikethrough)
        _print_structure(ir)
        return 0

    print(
        f"Converting {len(sources)} file(s) -> {args.output}",
        file=sys.stderr,
    )
    opts = {
        "no_images": args.no_images,
        "capture_shapes": args.shapes,
        "save_ir": args.ir,
        "parse_only": args.parse_only,
        "skip_existing": args.skip_existing,
        "debug": args.debug,
        "strikethrough": args.strikethrough,
    }
    results = run_batch(sources, args.output, opts, args.workers)
    return print_summary(results)


def _print_structure(ir: dict) -> None:
    """Compact structure dump for --verify."""
    blocks = ir.get("blocks") or []
    print(f"Source: {ir.get('source', '?')}")
    print(f"Total blocks: {len(blocks)}")
    print(f"Sections: {len(ir.get('hierarchy', {}).get('sections', []))}")
    if not blocks and "sheets" in ir:
        print(f"Sheets: {len(ir['sheets'])}")
        for s in ir["sheets"]:
            n_sec = len(s.get("sections", []))
            print(f"  {s.get('name','?')}: {n_sec} sections")
        return
    for i, b in enumerate(blocks):
        t = b.get("type", "?")
        extra = ""
        if t == "heading":
            extra = f" (Level {b.get('level','?')})"
        elif t == "table":
            extra = f" ({len(b.get('rows', []))} rows)"
        elif t == "list":
            extra = f" ({len(b.get('items', []))} items)"
        elif t == "image":
            extra = f" ({b.get('image_path','no path')})"
        print(f"  [{i}] {t}{extra}")


if __name__ == "__main__":
    sys.exit(main())
