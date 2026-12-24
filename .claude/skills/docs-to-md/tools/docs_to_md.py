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
import contextlib
import glob
import hashlib
import html
import json
import logging
import os
import re
import sys
import threading
import uuid
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, List, Optional, Sequence

# Allow running as a script from inside tools/.
sys.path.insert(0, str(Path(__file__).parent))

# Lazy imports per file type — avoid loading openpyxl when only Word is in
# the batch and vice-versa.


SUPPORTED_EXTS = {".docx", ".xlsx", ".pdf", ".pptx"}
# Recognised but not supported: reported instead of silently dropped.
LEGACY_EXTS = {".doc", ".docm", ".xls", ".xlsm", ".xlsb", ".ppt", ".pptm"}
_OLE_MAGIC = bytes.fromhex("D0CF11E0A1B11AE1")
# Last line of every FILE.md: which source made it, and a digest of its text.
_MARKER_RE = re.compile(
    r'^<!-- docs-to-md source="[^"\n]*" id=([0-9a-f]{12}) text=([0-9a-f]{12}) -->\s*\Z', re.M)


@dataclass
class ConversionResult:
    source: Path
    out_path: Path
    status: str  # "converted", "skipped", "failed"
    message: str = ""
    block_count: int = 0
    asset_count: int = 0  # images for Word, shapes for Excel
    warnings: List[str] = field(default_factory=list)  # content not read or left out


def _is_lock_file(path: Path) -> bool:
    """Office writes ~$name.xlsx next to a document that is open: never a real input."""
    return path.name.startswith("~$")


def _unsupported_reason(path: Path) -> str:
    ext = path.suffix.lower()
    if ext in LEGACY_EXTS:
        return (f"{ext} is not supported; save it as "
                f"{ {'.d': '.docx', '.x': '.xlsx', '.p': '.pptx'}[ext[:2]] } first")
    return f"unsupported file type ({ext or 'no extension'})"


def collect_inputs(patterns: Sequence[str]) -> tuple[List[Path], List[str], List[str]]:
    """Resolve files / directories / globs.

    Returns (sources, problems, warnings). A problem (missing file, unsupported
    explicit file, glob matching nothing usable) makes the run exit 1; a warning
    (legacy files inside a directory) does not.
    """
    seen: dict[Path, None] = {}
    problems: List[str] = []
    warnings: List[str] = []
    for pattern in patterns:
        p = Path(pattern)
        if p.is_dir():
            legacy = []
            for m in sorted(p.rglob("*")):
                if not m.is_file() or _is_lock_file(m):
                    continue
                if m.suffix.lower() in SUPPORTED_EXTS:
                    seen.setdefault(m.resolve(), None)
                elif m.suffix.lower() in LEGACY_EXTS:
                    legacy.append(m.relative_to(p).as_posix())
            if legacy:
                warnings.append(f"{pattern}: not supported, skipped: {', '.join(legacy)}")
            continue
        if p.is_file():
            # An existing path is taken literally, even with [ ] in its name.
            matches = [p]
        elif any(ch in pattern for ch in "*?["):
            matches = [Path(m) for m in sorted(glob.glob(pattern, recursive=True))]
            matches = [m for m in matches if m.is_file()]
        else:
            problems.append(f"{pattern}: file not found")
            continue
        usable = [m for m in matches
                  if m.suffix.lower() in SUPPORTED_EXTS and not _is_lock_file(m)]
        if not usable:
            if not matches:
                problems.append(f"{pattern}: no file matched")
            elif all(_is_lock_file(m) for m in matches):
                problems.append(f"{pattern}: Office lock file of an open document, skipped")
            else:
                problems.append(f"{pattern}: {_unsupported_reason(matches[0])}")
        for m in usable:
            seen.setdefault(m.resolve(), None)
    return list(seen.keys()), problems, warnings


def expand_inputs(patterns: Sequence[str]) -> List[Path]:
    """Resolve files / directories / globs into unique supported document paths."""
    return collect_inputs(patterns)[0]


def _source_id(src: Path) -> str:
    """Digest of the full source path, so the path itself stays out of the outputs."""
    return hashlib.sha256(os.fsencode(os.path.normcase(src.resolve()))).hexdigest()[:12]


def _text_digest(md: str) -> str:
    """Digest of the Markdown; line endings, a BOM and outer blank lines do not count."""
    md = md.replace("\r\n", "\n").replace("\r", "\n").lstrip("\ufeff").strip("\n")
    return hashlib.sha256(md.encode("utf-8")).hexdigest()[:12]


def _with_marker(md: str, src: Path) -> str:
    # Characters that would end the line, the comment or the UTF-8 write.
    name = re.sub(r"[\x00-\x1f\x7f\x85\u2028\u2029\ud800-\udfff]", "?", src.name)
    name = html.escape(name).replace("--", "&#45;&#45;")
    body = md.rstrip("\n")
    return (f"{body}\n\n" if body else "") + (
        f'<!-- docs-to-md source="{name}" id={_source_id(src)} text={_text_digest(md)} -->\n')


def _with_source_id(ir: dict, src: Path) -> dict:
    return {"source_id": _source_id(src), **ir}


def _stem_is_free(src: Path, md_path: Path, ir_path: Path, *,
                  save_ir: bool, parse_only: bool, skip_existing: bool) -> bool:
    """True when the files of this name are missing, or were made from src and
    no edited FILE.md would be overwritten."""
    sid = _source_id(src)
    try:
        if ir_path.exists():
            ir = json.loads(ir_path.read_text(encoding="utf-8-sig"))
            if ir.get("source_id") != sid:
                return False
        if not md_path.exists():
            return True
        text = md_path.read_text(encoding="utf-8-sig")
    except (OSError, ValueError, AttributeError):  # unreadable or not ours
        return False
    m = _MARKER_RE.search(text)
    if not m or m[1] != sid:
        return False
    if parse_only or m[2] == _text_digest(text[:m.start()]):
        return True
    # Edited: only safe when --skip-existing will not write it.
    return skip_existing and _up_to_date(src, _targets(md_path, ir_path, save_ir, parse_only))


def _base_stem(src: Path) -> str:
    # Windows drops the final dots of a folder name: images/a./ would be images/a/.
    return src.stem.strip().rstrip(". ") or src.stem


def output_stems(sources: Sequence[Path], outputs_dir: Path, *,
                 save_ir: bool, parse_only: bool, skip_existing: bool) -> dict:
    """Output file stem per source; a stem already taken (case-insensitive,
    e.g. a\\same.xlsx + b\\same.xlsx or report.docx + report.xlsx) or used by an
    existing file that must be kept gets ' (2)', ' (3)'."""
    taken: set = set()
    stems = {}
    for src in sources:
        base = _base_stem(src)
        stem, n = base, 1
        while stem.lower() in taken or not _stem_is_free(
                src, outputs_dir / f"{stem}.md", outputs_dir / f"{stem}.ir.json",
                save_ir=save_ir, parse_only=parse_only, skip_existing=skip_existing):
            n += 1
            stem = f"{base} ({n})"
        taken.add(stem.lower())
        stems[src] = stem
    return stems


def _write_text(path: Path, text: str) -> None:
    """UTF-8 with LF line endings on every OS. Written beside the target, then
    renamed: a stopped run leaves the old file whole and no half-written one."""
    tmp = path.with_name(f".docs-to-md-{uuid.uuid4().hex[:8]}.tmp")
    try:
        with open(tmp, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        os.replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def needs_rebuild(source: Path, output: Path) -> bool:
    if not output.exists():
        return True
    return source.stat().st_mtime > output.stat().st_mtime


def _up_to_date(source: Path, outputs: Sequence[Path]) -> bool:
    return all(not needs_rebuild(source, o) for o in outputs)


def _targets(md_path: Path, ir_path: Path, save_ir: bool, parse_only: bool) -> List[Path]:
    if parse_only:
        return [ir_path]
    return [md_path, ir_path] if save_ir else [md_path]


def precheck(src: Path) -> Optional[str]:
    """Plain-language reason a file cannot be opened, or None."""
    try:
        size = src.stat().st_size
    except OSError as e:
        return str(e)
    if size == 0:
        return "empty file (0 bytes)"
    if src.suffix.lower() == ".pdf":
        return None
    try:
        with open(src, "rb") as f:
            head = f.read(8)
    except OSError as e:
        return str(e)
    if head == _OLE_MAGIC:
        return ("password-protected (encrypted) or old binary Office file; "
                f"remove the password or save it again as {src.suffix.lower()}")
    if not zipfile.is_zipfile(src):
        return (f"damaged {src.suffix.lower()} file (not a readable zip package); "
                "get a new copy")
    return None


def convert_word(
    src: Path, outputs_dir: Path, *,
    no_images: bool, save_ir: bool, parse_only: bool,
    skip_existing: bool, debug: bool, stem: Optional[str] = None,
) -> ConversionResult:
    from parse_word import parse_word
    from render_word import render_ir as render_word_ir

    stem = stem or src.stem
    ir_path = outputs_dir / f"{stem}.ir.json"
    md_path = outputs_dir / f"{stem}.md"
    if skip_existing and _up_to_date(src, _targets(md_path, ir_path, save_ir, parse_only)):
        return ConversionResult(src, md_path, "skipped", "up-to-date")

    try:
        outputs_dir.mkdir(parents=True, exist_ok=True)
        images_dir = None if no_images else outputs_dir / "images" / stem
        ir = parse_word(src, images_dir=images_dir, debug=debug)
        warnings = ir.pop("_warnings", [])
        n_imgs = sum(1 for b in ir.get("blocks", []) if b.get("type") == "image")

        if save_ir or parse_only:
            _write_text(ir_path, json.dumps(_with_source_id(ir, src),
                                            ensure_ascii=False, indent=2))

        if parse_only:
            return ConversionResult(
                src, ir_path, "converted", f"IR -> {ir_path}",
                len(ir.get("blocks", [])), n_imgs, warnings,
            )

        md = render_word_ir(ir)
        _write_text(md_path, _with_marker(md, src))
        return ConversionResult(
            src, md_path, "converted", f"MD -> {md_path}",
            len(ir.get("blocks", [])), n_imgs, warnings,
        )
    except Exception as e:
        return ConversionResult(src, md_path, "failed", str(e))


@contextlib.contextmanager
def _collect_log_warnings(into: List[str], *names: str):
    """Add the warnings these loggers get from the current thread to `into`."""
    thread = threading.get_ident()

    class Collector(logging.Handler):
        def emit(self, record):
            if record.thread == thread:
                into.append(record.getMessage().strip())

    handler = Collector(logging.WARNING)
    loggers = [logging.getLogger(n) for n in names]
    for lg in loggers:
        lg.addHandler(handler)
    try:
        yield
    finally:
        for lg in loggers:
            lg.removeHandler(handler)


def convert_excel(
    src: Path, outputs_dir: Path, *,
    capture_shapes: bool, save_ir: bool, parse_only: bool,
    skip_existing: bool, strikethrough: str, debug: bool = False,
    stem: Optional[str] = None,
) -> ConversionResult:
    from parse_excel import parse_excel
    from render_excel import render_ir as render_excel_ir
    from to_canonical_ir import to_canonical

    stem = stem or src.stem.strip()
    ir_path = outputs_dir / f"{stem}.ir.json"
    md_path = outputs_dir / f"{stem}.md"
    if skip_existing and _up_to_date(src, _targets(md_path, ir_path, save_ir, parse_only)):
        return ConversionResult(src, md_path, "skipped", "up-to-date")

    warnings: List[str] = []
    try:
        outputs_dir.mkdir(parents=True, exist_ok=True)
        ir = parse_excel(str(src), debug=debug, strikethrough=strikethrough)
        warnings += ir.pop("_warnings", [])

        # Opt-in shape capture (Windows + pywin32 + Excel COM).
        n_shapes = 0
        if capture_shapes:
            try:
                from extract_shapes import extract_shapes
                from merge_assets import merge_assets
                with _collect_log_warnings(warnings, "extract_shapes", "merge_assets"):
                    shapes = extract_shapes(str(src), outputs_dir, stem=stem)
                    if shapes:
                        merge_assets(ir, shapes, [])
                        n_shapes = len(shapes)
            except Exception as e:
                warnings.append(f"shape extraction skipped: {e}")

        slim = to_canonical(ir, src, slim=True)
        n_blocks = len(slim["blocks"])
        if save_ir or parse_only:
            _write_text(ir_path, json.dumps(_with_source_id(slim, src),
                                            ensure_ascii=False, separators=(",", ":")))

        if parse_only:
            return ConversionResult(
                src, ir_path, "converted", f"IR -> {ir_path}", n_blocks, n_shapes,
                warnings,
            )

        md = render_excel_ir(ir)
        _write_text(md_path, _with_marker(md, src))
        return ConversionResult(
            src, md_path, "converted", f"MD -> {md_path}", n_blocks, n_shapes,
            warnings,
        )
    except Exception as e:
        return ConversionResult(src, md_path, "failed", str(e), warnings=warnings)


def convert_pdf(src: Path, outputs_dir: Path, **kw) -> ConversionResult:
    from parse_pdf import parse_pdf
    return _convert_flat(src, outputs_dir, parse_pdf, **kw)


def convert_pptx(src: Path, outputs_dir: Path, **kw) -> ConversionResult:
    from parse_pptx import parse_pptx
    return _convert_flat(src, outputs_dir, parse_pptx, **kw)


def _convert_flat(
    src: Path, outputs_dir: Path, parse_fn, *,
    no_images: bool, save_ir: bool, parse_only: bool,
    skip_existing: bool, debug: bool, stem: Optional[str] = None,
) -> ConversionResult:
    """PDF / PowerPoint: parser emits canonical IR, rendered by render_word."""
    from render_word import render_ir  # IR is canonical → reuse

    stem = stem or src.stem
    ir_path = outputs_dir / f"{stem}.ir.json"
    md_path = outputs_dir / f"{stem}.md"
    if skip_existing and _up_to_date(src, _targets(md_path, ir_path, save_ir, parse_only)):
        return ConversionResult(src, md_path, "skipped", "up-to-date")

    try:
        outputs_dir.mkdir(parents=True, exist_ok=True)
        images_dir = None if no_images else outputs_dir / "images" / stem
        ir = parse_fn(src, images_dir=images_dir, debug=debug)
        warnings = ir.pop("_warnings", [])
        n_imgs = sum(1 for b in ir.get("blocks", []) if b.get("type") == "image")

        if save_ir or parse_only:
            _write_text(ir_path, json.dumps(_with_source_id(ir, src),
                                            ensure_ascii=False, indent=2))

        if parse_only:
            return ConversionResult(
                src, ir_path, "converted", f"IR -> {ir_path}",
                len(ir.get("blocks", [])), n_imgs, warnings,
            )

        md = render_ir(ir)
        _write_text(md_path, _with_marker(md, src))
        return ConversionResult(
            src, md_path, "converted", f"MD -> {md_path}",
            len(ir.get("blocks", [])), n_imgs, warnings,
        )
    except Exception as e:
        return ConversionResult(src, md_path, "failed", str(e))


def convert_one(src: Path, outputs_dir: Path, opts: dict) -> ConversionResult:
    ext = src.suffix.lower()
    stem = (opts.get("stems") or {}).get(src)
    problem = precheck(src)
    if problem:
        return ConversionResult(src, src, "failed", problem)
    if ext == ".docx":
        return convert_word(
            src, outputs_dir,
            no_images=opts["no_images"],
            save_ir=opts["save_ir"],
            parse_only=opts["parse_only"],
            skip_existing=opts["skip_existing"],
            debug=opts["debug"],
            stem=stem,
        )
    if ext == ".xlsx":
        return convert_excel(
            src, outputs_dir,
            capture_shapes=opts["capture_shapes"],
            save_ir=opts["save_ir"],
            parse_only=opts["parse_only"],
            skip_existing=opts["skip_existing"],
            strikethrough=opts["strikethrough"],
            debug=opts["debug"],
            stem=stem,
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
            stem=stem,
        )
    return ConversionResult(src, src, "failed", f"unsupported ext: {ext}")


def run_batch(
    sources: Iterable[Path], outputs_dir: Path, opts: dict, workers: int,
) -> List[ConversionResult]:
    """Word / PDF / PowerPoint run in a thread pool; Excel runs one file at a
    time in the calling thread (shape capture drives Excel through COM and the
    clipboard, which parallel runs would mix up)."""
    sources = list(sources)
    excel = [s for s in sources if s.suffix.lower() == ".xlsx"]
    others = [s for s in sources if s.suffix.lower() != ".xlsx"]
    workers = max(1, min(workers, len(others) or 1))
    done: dict = {}

    if workers == 1 or len(others) <= 1:
        for s in others:
            done[s] = convert_one(s, outputs_dir, opts)
        for s in excel:
            done[s] = convert_one(s, outputs_dir, opts)
    else:
        with cf.ThreadPoolExecutor(max_workers=workers) as pool:
            futures = {pool.submit(convert_one, s, outputs_dir, opts): s for s in others}
            for s in excel:
                done[s] = convert_one(s, outputs_dir, opts)
            for fut in cf.as_completed(futures):
                done[futures[fut]] = fut.result()
    return [done[s] for s in sources]


def print_summary(results: List[ConversionResult], rejected: int = 0, warned: int = 0) -> int:
    """rejected / warned: [fail] and [warn] lines already printed for this run."""
    converted = [r for r in results if r.status == "converted"]
    skipped = [r for r in results if r.status == "skipped"]
    failed = [r for r in results if r.status == "failed"]

    def print_warnings(r: ConversionResult) -> None:
        if r.warnings:
            sys.stdout.flush()  # keep them after the file's own line in a shared log
        for w in r.warnings:
            print(f"[warn] {r.source.name}: {w}", file=sys.stderr)

    for r in converted:
        extra = f" blocks={r.block_count}" if r.block_count else ""
        if r.asset_count:
            extra += f" assets={r.asset_count}"
        print(f"[ok]   {r.source.name}: {r.message}{extra}")
        print_warnings(r)
    for r in skipped:
        print(f"[skip] {r.source.name} ({r.message})")
    for r in failed:
        print(f"[fail] {r.source.name}: {r.message}", file=sys.stderr)
        print_warnings(r)

    print(
        f"\nDone. converted={len(converted)} "
        f"skipped={len(skipped)} failed={len(failed) + rejected} "
        f"warnings={sum(len(r.warnings) for r in results) + warned}"
    )
    return 1 if failed or rejected else 0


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
    if args.debug:
        from log import setup as setup_logging
        setup_logging(2)
    sources, problems, warnings = collect_inputs(args.inputs)
    for w in warnings:
        print(f"[warn] {w}", file=sys.stderr)
    for prob in problems:
        print(f"[fail] {prob}", file=sys.stderr)
    if not sources:
        print("No supported files matched (.docx / .xlsx / .pdf / .pptx).", file=sys.stderr)
        return 1

    if args.verify:
        return _verify(sources[0], args)

    print(
        f"Converting {len(sources)} file(s) -> {args.output}",
        file=sys.stderr,
    )
    stems = output_stems(sources, args.output, save_ir=args.ir, parse_only=args.parse_only,
                         skip_existing=args.skip_existing)
    warned = len(warnings)
    for src, stem in stems.items():
        if stem != _base_stem(src):
            name = f"{stem}.ir.json" if args.parse_only else f"{stem}.md"
            print(f"[warn] {src}: output named {name} (another input or an existing file "
                  "has that name; it was kept)", file=sys.stderr)
            warned += 1
    opts = {
        "stems": stems,
        "no_images": args.no_images,
        "capture_shapes": args.shapes,
        "save_ir": args.ir,
        "parse_only": args.parse_only,
        "skip_existing": args.skip_existing,
        "debug": args.debug,
        "strikethrough": args.strikethrough,
    }
    results = run_batch(sources, args.output, opts, args.workers)
    return print_summary(results, rejected=len(problems), warned=warned)


def _verify(src: Path, args) -> int:
    """--verify: print the IR structure of one input; errors are one line, exit 1."""
    problem = precheck(src)
    if problem:
        print(f"[fail] {src.name}: {problem}", file=sys.stderr)
        return 1
    ext = src.suffix.lower()
    try:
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
            from to_canonical_ir import to_canonical
            ir = to_canonical(parse_excel(str(src), debug=args.debug,
                                          strikethrough=args.strikethrough), src)
    except Exception as e:
        print(f"[fail] {src.name}: {e}", file=sys.stderr)
        return 1
    _print_structure(ir)
    return 0


def _print_structure(ir: dict) -> None:
    """Compact structure dump for --verify."""
    blocks = ir.get("blocks") or []
    print(f"Source: {ir.get('source', '?')}")
    print(f"Total blocks: {len(blocks)}")
    print(f"Sections: {len(ir.get('hierarchy', {}).get('sections', []))}")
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
