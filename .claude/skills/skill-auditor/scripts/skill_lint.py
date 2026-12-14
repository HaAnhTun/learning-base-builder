#!/usr/bin/env python3
"""Inventory and mechanical checks for a Claude Code skill or a folder of skills.

Usage:
    python skill_lint.py <target-dir> --out <inventory.json>

Writes a JSON inventory: every file with bytes, lines and sha256, a snapshot hash of the
whole target, each Markdown file's heading outline, the skills found, and five mechanical
checks with file:line evidence (frontmatter, references, reachability, portability, secrets).
Hints for the auditors ride along (runtime writes into the skill folder, long files without a
table of contents, descriptions without a trigger phrase, files that are not UTF-8).
A failed check is a finding, not a crash: exit 0 whenever the scan ran, 2 on bad usage.
Secret values are never written out: a hit records the file, the line and the pattern name.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import urllib.parse
from pathlib import Path

try:
    import yaml  # PyYAML, optional: a simple key: value parser is the fallback
except ImportError:  # pragma: no cover
    yaml = None

SKIP_DIRS = {".git", "__pycache__", "node_modules", ".pytest_cache", ".venv", "venv", ".mypy_cache"}
TEXT_SUFFIXES = {".md", ".txt", ".py", ".js", ".mjs", ".ts", ".json", ".yaml", ".yml", ".toml",
                 ".sh", ".ps1", ".bat", ".cmd", ".csv", ".tsv", ".html", ".xml", ".ini", ".cfg"}
REF_SUFFIXES = "md|py|js|mjs|ts|json|ya?ml|toml|sh|ps1|txt|csv|html|xml"
HUMAN_DOCS = re.compile(r"^(readme|license|licence|changelog|notice)([._-].*)?$", re.I)
LINK_RE = re.compile(r"\[[^\]\n]*\]\(\s*<?([^)\s>]+)>?(?:\s+\"[^\"]*\")?\s*\)")
CODE_RE = re.compile(r"`([^`\n]+)`")
REF_TOKEN_RE = re.compile(r"^[^\s`'\"|()]+\.(?:%s)$" % REF_SUFFIXES, re.I)
FENCE_TOKEN_RE = re.compile(r"(?<![\w/.-])((?:\.{1,2}/)?[\w.-]+(?:/[\w.-]+)+\.(?:%s))\b" % REF_SUFFIXES, re.I)
PLACEHOLDER_RE = re.compile(r"[<>{}*?\[\]]|\$|YYYY|\bxx\b|xx[._-]|[A-Z]{2}xx", re.I)
ABS_PATH_RE = re.compile(r"(?<![\w/\\])(?:[A-Za-z]:[\\/][^\s`'\")\]|]*|/(?:Users|home)/[^\s`'\")\]|]+)")
HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
FENCE_RE = re.compile(r"^\s*(```|~~~)")
TOC_RE = re.compile(r"^\s*(?:#+\s*)?(?:contents|table of contents|mục lục|目次)\b", re.I | re.M)
TRIGGER_RE = re.compile(r"use when|when the user|trigger|dùng khi|khi user|khi người dùng|使用", re.I)
WRITE_RE = re.compile(r"\b(?:create|write|append|update|save|log|overwrite|record|edit)\b"
                      r"|tạo|ghi|cập nhật|thêm|lưu|sửa|作成|更新|追記|保存|書き込", re.I)
NAME_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
SECRET_PATTERNS = [
    ("aws-access-key", re.compile(r"AKIA[0-9A-Z]{16}")),
    ("github-token", re.compile(r"gh[pousr]_[A-Za-z0-9]{36,}")),
    ("api-key", re.compile(r"\bsk-[A-Za-z0-9_-]{20,}")),
    ("slack-token", re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}")),
    ("private-key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("assignment", re.compile(r"(?i)\b(?:password|passwd|secret|token|api[_-]?key)\b\s*[:=]\s*['\"]?[A-Za-z0-9_\-./+]{12,}")),
]
LONG_SKILL_LINES = 500
TOC_LINES = 100


def read_text(path: Path) -> tuple[str, bool]:
    raw = path.read_bytes()
    try:
        return raw.decode("utf-8-sig"), True
    except UnicodeDecodeError:
        return raw.decode("utf-8", errors="replace"), False


def count_lines(text: str) -> int:
    return text.count("\n") + (1 if text and not text.endswith("\n") else 0)


def parse_frontmatter(text: str):
    """Return (data, error, end_line). data is a dict or None."""
    m = re.match(r"---\r?\n(.*?)\r?\n---\r?\n", text, re.S)
    if not m:
        return None, "no frontmatter block (--- ... ---) at the top of the file", 0
    block = m.group(1)
    end_line = block.count("\n") + 3
    if yaml is not None:
        try:
            data = yaml.safe_load(block)
        except yaml.YAMLError as exc:
            return None, f"frontmatter is not valid YAML: {str(exc).splitlines()[0]}", end_line
    else:  # pragma: no cover
        data = {}
        for line in block.splitlines():
            if ":" in line and not line.startswith((" ", "\t")):
                key, _, value = line.partition(":")
                data[key.strip()] = value.strip().strip("'\"")
    if not isinstance(data, dict):
        return None, "frontmatter is not a key: value mapping", end_line
    return data, None, end_line


def iter_refs(text: str):
    """Yield (line_no, ref) for every link target and path-like code token in Markdown text."""
    in_fence = False
    for no, line in enumerate(text.splitlines(), 1):
        if FENCE_RE.match(line):
            in_fence = not in_fence
            continue
        if in_fence:
            for m in FENCE_TOKEN_RE.finditer(line):
                yield no, m.group(1)
            continue
        for m in LINK_RE.finditer(line):
            yield no, m.group(1)
        for m in CODE_RE.finditer(line):
            token = m.group(1).strip()
            for part in token.split():
                part = part.strip("'\",;:")
                if REF_TOKEN_RE.match(part):
                    yield no, part


INSTALL_PATH_RE = re.compile(r"^(?:\./)?\.(?:claude|kiro|agents)/skills/([^/]+)/(.+)$")


def classify_ref(ref: str, src: Path, skill_root: Path, root: Path, by_name: dict, own_skills: dict):
    """Return (kind, resolved_rel_or_None, note).

    kind: skip | ok | template | absolute | install_path | cross_skill | broken | unresolved | external.
    install_path: the skill's own file reached through `.claude/skills/<name>/...`, which resolves only
    when the skill is installed there and the session runs from that project root.
    """
    target = ref.split("#")[0].split("?")[0]
    target = urllib.parse.unquote(target).replace("\\", "/")
    if not target or re.match(r"^[a-z][a-z0-9+.-]*:", target, re.I) and not re.match(r"^[A-Za-z]:/", target):
        return "skip", None, ""
    if ABS_PATH_RE.match(target) or target.startswith(("~", "/")):
        return "absolute", None, ""
    if PLACEHOLDER_RE.search(target):
        return "template", None, ""
    m = INSTALL_PATH_RE.match(target)
    if m:
        name, rest = m.group(1), m.group(2)
        if name in own_skills:
            cand = own_skills[name] / rest
            if cand.is_file():
                return ("install_path", cand.relative_to(root).as_posix(),
                        f"own file reached through the install path; resolves only when installed at .claude/skills/{name}")
            return "broken", None, "no such file in the skill"
        return "cross_skill", None, f"file of another skill ({name})"
    for base in (src.parent, skill_root, root):
        cand = (base / target).resolve()
        if cand.is_file() and (cand == root or root in cand.parents):
            return "ok", cand.relative_to(root).as_posix(), ""
    name = target.rsplit("/", 1)[-1].lower()
    hits = by_name.get(name, [])
    if "/" not in target:
        if hits:
            return "ok", hits[0], "matched by file name"
        return "unresolved", None, "no file with this name in the target"
    first = target.split("/")[0]
    if first in (".", "..") or (skill_root / first).exists() or (src.parent / first).exists():
        note = f"a file with this name exists at {hits[0]}" if hits else "no such file"
        return "broken", None, note
    if hits:
        return "broken", None, f"path does not exist; a file with this name exists at {hits[0]}"
    return "external", None, "outside the target (runtime or work-folder path?)"


def skill_root_of(path: Path, skill_dirs: list[Path], root: Path) -> Path:
    for d in sorted(skill_dirs, key=lambda p: len(p.parts), reverse=True):
        if d == path or d in path.parents:
            return d
    return root


def lint(root: Path) -> dict:
    root = root.resolve()
    # sort by the posix string: Path ordering is case-insensitive on Windows, and the snapshot must not depend on the OS
    files = sorted((p for p in root.rglob("*") if p.is_file() and not (set(p.relative_to(root).parts[:-1]) & SKIP_DIRS)),
                   key=lambda p: p.relative_to(root).as_posix())
    texts: dict[Path, str] = {}
    entries, not_utf8 = [], []
    for p in files:
        rel = p.relative_to(root).as_posix()
        raw = p.read_bytes()
        entry = {"path": rel, "bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest(),
                 "text": p.suffix.lower() in TEXT_SUFFIXES}
        if entry["text"]:
            text, ok = read_text(p)
            texts[p] = text
            entry["lines"] = count_lines(text)
            if not ok:
                not_utf8.append(rel)
            if p.suffix.lower() == ".md":
                outline, in_fence = [], False
                for no, line in enumerate(text.splitlines(), 1):
                    if FENCE_RE.match(line):
                        in_fence = not in_fence
                    elif not in_fence and (m := HEADING_RE.match(line)):
                        outline.append({"line": no, "level": len(m.group(1)), "text": m.group(2)})
                entry["outline"] = outline
        entries.append(entry)
    snapshot = hashlib.sha256("\n".join(f"{e['path']}\t{e['sha256']}" for e in entries).encode()).hexdigest()

    skill_files = [p for p in files if p.name == "SKILL.md"]
    skill_dirs = [p.parent for p in skill_files]
    by_name: dict[str, list[str]] = {}
    for p in files:
        by_name.setdefault(p.name.lower(), []).append(p.relative_to(root).as_posix())

    # frontmatter
    skills, fm_problems, hints_desc = [], [], []
    for p in skill_files:
        rel = p.relative_to(root).as_posix()
        data, err, _ = parse_frontmatter(texts.get(p, ""))
        info = {"path": rel, "folder": p.parent.name, "lines": count_lines(texts.get(p, ""))}
        if err:
            fm_problems.append({"path": rel, "line": 1, "message": err})
        else:
            name, desc = data.get("name"), data.get("description")
            info.update({"name": name, "description_chars": len(desc) if isinstance(desc, str) else 0,
                         "keys": sorted(map(str, data))})
            if not name:
                fm_problems.append({"path": rel, "line": 1, "message": "frontmatter has no name"})
            else:
                if str(name) != p.parent.name:
                    fm_problems.append({"path": rel, "line": 1, "message": f"name '{name}' differs from folder '{p.parent.name}'"})
                if not NAME_RE.match(str(name)) or len(str(name)) > 64:
                    fm_problems.append({"path": rel, "line": 1, "message": f"name '{name}' is not lowercase-hyphen or longer than 64"})
            if not isinstance(desc, str) or not desc.strip():
                fm_problems.append({"path": rel, "line": 1, "message": "frontmatter has no description"})
            elif len(desc) > 1024:
                fm_problems.append({"path": rel, "line": 1, "message": f"description is {len(desc)} characters (limit 1024)"})
            elif not TRIGGER_RE.search(desc):
                hints_desc.append({"path": rel, "line": 1, "message": "description names no trigger condition (use when / dùng khi ...)"})
        skills.append(info)
    if not skill_files:
        fm_problems.append({"path": ".", "line": 0, "message": "no SKILL.md found in the target"})

    # references, reachability, portability, secrets, runtime-write hints
    own_skills = {d.name: d for d in skill_dirs}
    broken, unresolved, external, cross_skill, edges = [], [], [], [], {}
    portability, install_paths, secrets, runtime_writes = [], [], [], []
    for p, text in texts.items():
        rel = p.relative_to(root).as_posix()
        sroot = skill_root_of(p, skill_dirs, root)
        targets = edges.setdefault(rel, set())
        if p.suffix.lower() == ".md":
            for no, ref in iter_refs(text):
                kind, resolved, note = classify_ref(ref, p, sroot, root, by_name, own_skills)
                item = {"path": rel, "line": no, "ref": ref}
                if note:
                    item["note"] = note
                if kind in ("ok", "install_path"):
                    targets.add(resolved)
                if kind == "install_path":
                    install_paths.append(item)
                elif kind == "broken":
                    broken.append(item)
                elif kind == "unresolved":
                    unresolved.append(item)
                elif kind == "external":
                    external.append(item)
                elif kind == "cross_skill":
                    cross_skill.append(item)
        lower = text.lower()
        for name, hits in by_name.items():  # loose mentions by file name also count as edges
            if len(name) > 6 and name in lower:
                targets.update(h for h in hits if h != rel)
        for no, line in enumerate(text.splitlines(), 1):
            for m in ABS_PATH_RE.finditer(line):
                portability.append({"path": rel, "line": no, "match": m.group(0)[:160]})
            for pname, rx in SECRET_PATTERNS:
                if rx.search(line):
                    secrets.append({"path": rel, "line": no, "pattern": pname})
            if p.suffix.lower() == ".md" and WRITE_RE.search(line):
                # a write verb next to a path inside the skill that is not a bundled file
                # (a placeholder name or a file that does not exist yet) = runtime data in the skill folder
                for _, ref in iter_refs(line):
                    norm = ref.replace("\\", "/")
                    im = INSTALL_PATH_RE.match(norm)
                    if im and im.group(1) in own_skills:
                        norm = im.group(2)
                    head = norm.split("/")[0]
                    if head and "/" in norm and (sroot / head).is_dir() and (
                            PLACEHOLDER_RE.search(norm) or not (sroot / norm).exists()):
                        runtime_writes.append({"path": rel, "line": no, "ref": ref, "text": line.strip()[:200]})
                        break

    seen, todo = set(), [p.relative_to(root).as_posix() for p in skill_files]
    while todo:
        cur = todo.pop()
        if cur in seen:
            continue
        seen.add(cur)
        todo.extend(edges.get(cur, ()))
    # only instruction documents must be reachable; code, tests and config are reached by imports and tools
    unreachable = [e["path"] for e in entries
                   if e["path"].endswith(".md") and e["path"] not in seen
                   and not HUMAN_DOCS.match(e["path"].rsplit("/", 1)[-1])]

    large = []
    for e in entries:
        if not e.get("lines"):
            continue
        name = e["path"].rsplit("/", 1)[-1]
        if name == "SKILL.md" and e["lines"] > LONG_SKILL_LINES:
            large.append({"path": e["path"], "lines": e["lines"], "message": f"SKILL.md over {LONG_SKILL_LINES} lines"})
        elif e["path"].endswith(".md") and e["lines"] > TOC_LINES and not TOC_RE.search(texts[root / e["path"]][:3000]):
            large.append({"path": e["path"], "lines": e["lines"], "message": f"over {TOC_LINES} lines and no table of contents near the top"})

    def status(*lists):
        return "ok" if not any(lists) else "problem"

    return {
        "tool": "skill_lint", "version": 1, "target": str(root), "snapshot": snapshot,
        "totals": {"files": len(entries), "text_files": len(texts),
                   "lines": sum(e.get("lines", 0) for e in entries), "bytes": sum(e["bytes"] for e in entries)},
        "skills": skills,
        "files": entries,
        "checks": {
            "frontmatter": {"status": status(fm_problems), "problems": fm_problems},
            "references": {"status": status(broken), "broken": broken, "unresolved": unresolved,
                           "external": external, "cross_skill": cross_skill},
            "reachability": {"status": status(unreachable), "unreachable": unreachable},
            "portability": {"status": status(portability, install_paths), "hits": portability,
                            "install_paths": install_paths},
            "secrets": {"status": status(secrets), "hits": secrets},
        },
        "hints": {"runtime_writes": runtime_writes, "large_files": large,
                  "description_triggers": hints_desc, "not_utf8": not_utf8},
    }


def main(argv=None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description="Inventory and mechanical checks for a skill folder.")
    ap.add_argument("target", help="skill folder (or a folder of skills)")
    ap.add_argument("--out", required=True, help="where to write the inventory JSON")
    args = ap.parse_args(argv)
    root = Path(args.target)
    if root.is_file() and root.name == "SKILL.md":
        root = root.parent
    if not root.is_dir():
        print(f"error: {args.target} is not a folder", file=sys.stderr)
        return 2
    result = lint(root)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    c, t = result["checks"], result["totals"]
    print(f"skill_lint: {t['files']} files, {t['lines']} lines, snapshot {result['snapshot'][:12]}")
    print(f"  frontmatter {c['frontmatter']['status']} ({len(c['frontmatter']['problems'])})"
          f" | references broken {len(c['references']['broken'])}, unresolved {len(c['references']['unresolved'])},"
          f" external {len(c['references']['external'])}, cross-skill {len(c['references']['cross_skill'])}"
          f" | unreachable {len(c['reachability']['unreachable'])}"
          f" | portability {len(c['portability']['hits'])} abs + {len(c['portability']['install_paths'])} install-path"
          f" | secrets {len(c['secrets']['hits'])}")
    h = result["hints"]
    print(f"  hints: runtime_writes {len(h['runtime_writes'])}, large_files {len(h['large_files'])},"
          f" description_triggers {len(h['description_triggers'])}, not_utf8 {len(h['not_utf8'])}")
    print(f"  written: {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
