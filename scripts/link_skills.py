#!/usr/bin/env python3
"""Link skills of this repo (.claude/skills/<skill>/) into ~/.claude/skills/ so every session sees them (stdlib only).

A link is a junction on Windows (no admin rights needed), a symlink elsewhere. Editing the skill in this repo is
live everywhere; nothing is copied.

Usage:
  python scripts/link_skills.py NAME [NAME..]   link the named skills into ~/.claude/skills/
  python scripts/link_skills.py --status        show every skill and whether it is linked at user level
Options:
  --replace   a real folder (an old copy) at the link place is moved to ~/.claude/skills-backup/ first;
              without it such a folder is left alone and reported
"""
import argparse
import os
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SOURCE = REPO / ".claude" / "skills"
USER_TARGET = Path.home() / ".claude" / "skills"
BACKUP_DIR = Path.home() / ".claude" / "skills-backup"


def discover(source=SOURCE):
    """{skill name: folder} for every <source>/<name>/SKILL.md."""
    return {p.parent.name: p.parent for p in sorted(source.glob("*/SKILL.md"))}


def is_link(path):
    return path.is_symlink() or (hasattr(os.path, "isjunction") and os.path.isjunction(path))


def points_to(link, folder):
    return is_link(link) and Path(os.path.realpath(link)) == folder.resolve()


def _remove_link(link):
    if os.name == "nt":
        os.rmdir(link)  # removes the junction itself, never the folder it points to
    else:
        link.unlink()


def _make_link(link, folder):
    if os.name == "nt":
        proc = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(folder)], capture_output=True, text=True)
        if proc.returncode != 0:
            raise OSError(proc.stderr.strip() or proc.stdout.strip())
    else:
        link.symlink_to(folder, target_is_directory=True)


def link_one(name, folder, target, replace=False, backup_dir=BACKUP_DIR):
    """Make target/name point to folder. Returns a one-line report."""
    target.mkdir(parents=True, exist_ok=True)
    link = target / name
    if points_to(link, folder):
        return f"ok      {link}"
    if is_link(link):
        _remove_link(link)
    elif link.exists():
        if not replace:
            return f"SKIP    {link} is a real folder (an old copy?); rerun with --replace to back it up and link"
        backup_dir.mkdir(parents=True, exist_ok=True)
        moved = backup_dir / f"{name}-{datetime.now():%Y%m%d-%H%M%S}"
        shutil.move(str(link), str(moved))
        _make_link(link, folder)
        return f"linked  {link} (old folder moved to {moved})"
    _make_link(link, folder)
    return f"linked  {link}"


def status(skills):
    lines = []
    for name, folder in skills.items():
        user = USER_TARGET / name
        state = "user" if points_to(user, folder) else "user: OLD COPY" if user.exists() else "-"
        lines.append(f"{name:30} {state}")
    return lines


def main(argv=None):
    parser = argparse.ArgumentParser(description="Link skills of this repo into ~/.claude/skills.")
    parser.add_argument("names", nargs="*", metavar="NAME", help="skills to link into ~/.claude/skills")
    parser.add_argument("--status", action="store_true", help="show which skills are linked at user level")
    parser.add_argument("--replace", action="store_true", help="back up and replace a real folder in the way")
    args = parser.parse_args(argv)

    skills = discover()
    if args.status or not args.names:
        print("\n".join(status(skills)))
        return 0
    unknown = [n for n in args.names if n not in skills]
    if unknown:
        print(f"Unknown skill(s): {', '.join(unknown)}. Known: {', '.join(skills)}", file=sys.stderr)
        return 1
    reports = [link_one(n, skills[n], USER_TARGET, args.replace) for n in args.names]
    print("\n".join(reports))
    return 1 if any(r.startswith("SKIP") for r in reports) else 0


if __name__ == "__main__":
    sys.exit(main())
