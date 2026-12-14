"""Shared fixtures for the skill-auditor tests: a tiny skill, a tiny catalogue, and module loading."""
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"

SKILL_MD = """---
name: mini-skill
description: Writes a greeting file. Use when the user asks for a greeting.
---
# mini-skill

## Steps

1. Read `references/names.md` and pick one name.
   Done when one name is chosen.
2. Write `greeting.txt` in the work folder with the chosen name.
3. Append the run to `references/run-<date>.md`.

More detail: [guide](references/missing.md) and `.claude/skills/mini-skill/references/names.md`.
Formatting comes from `.claude/skills/other-skill/SKILL.md`.
"""

CATALOGUE = """# Test catalogue

## SD Level 1 - Skill Design

### SD-01 Description states the trigger
- Scope: skill
- Required from: T1
- Criteria: CE
- Mechanical: no

### SD-02 Packaging is clean
- Scope: skill
- Required from: T1
- Criteria: CE
- Mechanical: lint: references, reachability

## WF Level 2 - Workflow Design

### WF-01 Step has a checkable done-when
- Scope: step
- Required from: T1
- Criteria: CG
- Mechanical: no

### WF-02 Progress is checkpointed at phase ends
- Scope: workflow
- Required from: T2
- Criteria: PS
- Mechanical: no
"""


def load(name):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def make_skill(root: Path, folder="mini-skill") -> Path:
    skill = root / folder
    (skill / "references").mkdir(parents=True)
    (skill / "SKILL.md").write_text(SKILL_MD, encoding="utf-8")
    (skill / "references" / "names.md").write_text("# Names\n\nAlice\nBob\n", encoding="utf-8")
    (skill / "references" / "orphan.md").write_text("# Nobody links here\n", encoding="utf-8")
    return skill


def run_script(name, *args):
    return subprocess.run([sys.executable, str(SCRIPTS / f"{name}.py"), *map(str, args)],
                          capture_output=True, text=True, encoding="utf-8")


def write_json(path: Path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=1), encoding="utf-8")


def ev(line, quote, path="SKILL.md"):
    return {"path": path, "line": line, "quote": quote}


def audit_run(tmp: Path, mode="audit"):
    """A complete, valid audit-mode run of mini-skill; returns (out_dir, criteria_path, skill_dir)."""
    skill = make_skill(tmp / "target")
    out = tmp / "out"
    crit = tmp / "criteria.md"
    crit.write_text(CATALOGUE, encoding="utf-8")
    write_json(out / "run.json", {"target": str(skill), "fixed": None, "mode": mode, "lang": "vi", "date": "2026-12-11"})
    assert run_script("skill_lint", skill, "--out", out / "parts" / "inventory.json").returncode == 0
    write_json(out / "parts" / "units.json", {
        "role": "analyzer", "agent": "analyzer-1", "status": "ok",
        "tier": {"value": "T1", "reason": "three short steps, one small input",
                 "evidence": [ev(9, "Read `references/names.md` and pick one name.")]},
        "units": [
            {"id": "SK1", "kind": "skill", "title": "mini-skill", "path": "SKILL.md", "line": 1},
            {"id": "FL1", "kind": "file", "title": "SKILL.md", "path": "SKILL.md", "line": 1, "parent": "SK1"},
            {"id": "FL2", "kind": "file", "title": "names", "path": "references/names.md", "line": 1, "parent": "SK1"},
            {"id": "FL3", "kind": "file", "title": "orphan", "path": "references/orphan.md", "line": 1, "parent": "SK1"},
            {"id": "W1", "kind": "workflow", "title": "Steps", "path": "SKILL.md", "line": 7, "parent": "SK1"},
            {"id": "W1.1", "kind": "step", "title": "Pick a name", "path": "SKILL.md", "line": 9, "parent": "W1",
             "card": {"goal": {"line": 9, "quote": "and pick one name."},
                      "done_when": {"line": 10, "quote": "Done when one name is chosen."}}},
            {"id": "W1.2", "kind": "step", "title": "Write the greeting", "path": "SKILL.md", "line": 11, "parent": "W1",
             "card": {"goal": {"line": 11, "quote": "Write `greeting.txt` in the work folder"}, "done_when": None}},
        ],
    })
    write_json(out / "parts" / "verify-units.json", {
        "role": "units-verifier", "agent": "units-verifier-1", "status": "ok", "limits": [],
        "tier": {"outcome": "confirmed", "reason": "three short steps",
                 "evidence": [ev(9, "Read `references/names.md` and pick one name.")]}, "missing_units": [],
        "reference_files": [{"path": "references/names.md", "reason": "data list",
                             "evidence": [ev(1, "# Names Alice Bob", "references/names.md")]},
                            {"path": "references/orphan.md", "reason": "no procedure",
                             "evidence": [ev(1, "# Nobody links here", "references/orphan.md")]}]})
    write_json(out / "parts" / "audit-L1.json", {
        "role": "auditor", "agent": "auditor-L1", "status": "ok",
        "results": [{"item": "SD-01", "unit": "SK1", "verdict": "OK", "reason": "description says when to use it",
                     "evidence": [ev(3, "Use when the user asks for a greeting.")]}],
        "extras": [],
    })
    write_json(out / "parts" / "audit-L2.json", {
        "role": "auditor", "agent": "auditor-L2", "status": "ok",
        "results": [
            {"item": "WF-01", "unit": "W1.1", "verdict": "OK", "reason": "has a done-when",
             "evidence": [ev(10, "Done when one name is chosen.")]},
            {"item": "WF-01", "unit": "W1.2", "verdict": "NG", "reason": "no completion criterion",
             "evidence": [ev(11, "Write `greeting.txt` in the work folder with the chosen name.")]},
        ],
        "extras": [{"title": "Run log written inside the skill folder", "reason": "step 3 appends to references/",
                    "evidence": [ev(12, "Append the run to `references/run-<date>.md`.")]}],
    })
    write_json(out / "parts" / "audit-walk.json", {
        "role": "auditor", "agent": "walkthrough-0", "status": "ok", "scenario": "greet Alice",
        "results": [], "extras": []})
    write_json(out / "parts" / "verify-walk.json", {
        "role": "verifier", "agent": "verifier-walk", "audit_part": "audit-walk.json", "status": "ok",
        "confirmed": [], "overturned": [], "extras": []})
    write_json(out / "parts" / "verify-L1.json", {
        "role": "verifier", "agent": "verifier-L1", "audit_part": "audit-L1.json", "status": "ok",
        "confirmed": ["SD-01@SK1"], "overturned": [], "extras": []})
    write_json(out / "parts" / "verify-L2.json", {
        "role": "verifier", "agent": "verifier-L2", "audit_part": "audit-L2.json", "status": "ok",
        "confirmed": ["WF-01@W1.1", "WF-01@W1.2"], "overturned": [],
        "extras": [{"id": "X-L2-01", "outcome": "confirmed", "reason": "line 12 writes into references/"}]})
    write_json(out / "parts" / "recommend.json", {
        "role": "recommender", "agent": "recommender-1", "status": "ok",
        "findings": [
            {"id": "F01", "title": "Step 2 has no done-when", "pairs": ["WF-01@W1.2"], "extras": [],
             "problem": "the agent cannot tell when step 2 is finished", "cause": "the step names no exit condition",
             "priority": "P2", "solution": "add 'Done when greeting.txt exists and contains the name.'",
             "files": ["SKILL.md"]},
            {"id": "F02", "title": "Packaging problems", "pairs": ["SD-02@SK1"], "extras": ["X-L2-01"],
             "problem": "a broken link, an orphan file and a run log inside the skill",
             "cause": "paths were never checked", "priority": "P3",
             "solution": "fix the link, link or delete orphan.md, write the log to the work folder",
             "files": ["SKILL.md", "references/orphan.md"]},
        ]})
    return out, crit, skill
