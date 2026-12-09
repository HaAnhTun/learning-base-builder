"""Tests for scripts/link_skills.py (links from .claude/skills/<skill> to ~/.claude/skills)."""
import importlib.util
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "link_skills.py"
spec = importlib.util.spec_from_file_location("link_skills", SCRIPT)
ls = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ls)


def make_skill(source, name):
    folder = source / name
    folder.mkdir(parents=True)
    (folder / "SKILL.md").write_text(f"---\nname: {name}\ndescription: x\n---\n", encoding="utf-8")
    return folder


@pytest.fixture
def source(tmp_path):
    src = tmp_path / "skills"
    make_skill(src, "alpha")
    make_skill(src, "beta")
    (src / "notes").mkdir()  # no SKILL.md: not a skill
    return src


def test_discover_finds_skill_folders_only(source):
    assert set(ls.discover(source)) == {"alpha", "beta"}


def test_link_is_live_and_idempotent(source, tmp_path):
    target = tmp_path / "target"
    folder = ls.discover(source)["alpha"]
    assert ls.link_one("alpha", folder, target).startswith("linked")
    assert (target / "alpha" / "SKILL.md").is_file()
    (folder / "extra.txt").write_text("new")
    assert (target / "alpha" / "extra.txt").read_text() == "new"  # a link, not a copy
    assert ls.link_one("alpha", folder, target).startswith("ok")


def test_real_folder_is_kept_unless_replace(source, tmp_path):
    target, backup = tmp_path / "target", tmp_path / "backup"
    (target / "alpha").mkdir(parents=True)
    (target / "alpha" / "old.txt").write_text("old")
    folder = ls.discover(source)["alpha"]
    assert ls.link_one("alpha", folder, target, backup_dir=backup).startswith("SKIP")
    assert (target / "alpha" / "old.txt").is_file()

    assert ls.link_one("alpha", folder, target, replace=True, backup_dir=backup).startswith("linked")
    assert ls.points_to(target / "alpha", folder)
    assert [p.name for p in backup.iterdir()][0].startswith("alpha-")
    assert (next(backup.iterdir()) / "old.txt").read_text() == "old"
