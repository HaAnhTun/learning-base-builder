"""skill_lint.py: inventory and mechanical checks on a tiny skill built in tmp_path."""
import json

from auditor_helpers import load, make_skill, run_script

lint = load("skill_lint").lint


def test_finds_each_mechanical_problem(tmp_path):
    skill = make_skill(tmp_path)
    inv = lint(skill)
    c = inv["checks"]
    assert c["frontmatter"]["status"] == "ok"
    assert [b["ref"] for b in c["references"]["broken"]] == ["references/missing.md"]
    assert [x["ref"] for x in c["references"]["cross_skill"]] == [".claude/skills/other-skill/SKILL.md"]
    assert [x["ref"] for x in c["portability"]["install_paths"]] == [".claude/skills/mini-skill/references/names.md"]
    assert c["reachability"]["unreachable"] == ["references/orphan.md"]
    assert [h["line"] for h in inv["hints"]["runtime_writes"]] == [12]
    assert [f["path"] for f in inv["files"]] == ["SKILL.md", "references/names.md", "references/orphan.md"]
    assert [h["text"] for h in inv["files"][0]["outline"]] == ["mini-skill", "Steps"]


def test_name_must_match_folder(tmp_path):
    skill = make_skill(tmp_path, folder="renamed")
    problems = lint(skill)["checks"]["frontmatter"]["problems"]
    assert any("differs from folder 'renamed'" in p["message"] for p in problems)


def test_secret_is_reported_without_its_value(tmp_path):
    skill = make_skill(tmp_path)
    value = "abcdefghijklmnop1234"
    (skill / "references" / "names.md").write_text(f"api_key = {value}\n", encoding="utf-8")
    inv = lint(skill)
    assert inv["checks"]["secrets"]["hits"] == [{"path": "references/names.md", "line": 1, "pattern": "assignment"}]
    assert value not in json.dumps(inv)


def test_snapshot_changes_with_content(tmp_path):
    skill = make_skill(tmp_path)
    before = lint(skill)["snapshot"]
    (skill / "references" / "names.md").write_text("# Names\n\nCarol\n", encoding="utf-8")
    assert lint(skill)["snapshot"] != before


def test_cli_writes_inventory(tmp_path):
    skill = make_skill(tmp_path)
    out = tmp_path / "inv" / "inventory.json"
    proc = run_script("skill_lint", skill, "--out", out)
    assert proc.returncode == 0, proc.stderr
    assert json.loads(out.read_text(encoding="utf-8"))["totals"]["files"] == 3
    assert run_script("skill_lint", tmp_path / "nope", "--out", out).returncode == 2
