"""flow_load.py: load figures, risk levels, diagram; and its wiring into audit_report.py."""
import json

import pytest

from auditor_helpers import CATALOGUE, audit_run, ev, load, run_script, write_json

flow_load = load("flow_load")
report = load("audit_report")

FILES = {"SKILL.md": 100, "a.md": 300, "big.md": 600, "huge.md": 2500}
WF13 = """
### WF-13 The step's load fits one context
- Scope: step
- Required from: T1
- Criteria: CE
- Mechanical: no
"""


def units(n=3, outputs=0):
    u = {"SK1": {"id": "SK1", "kind": "skill", "path": "SKILL.md"},
         "W1": {"id": "W1", "kind": "workflow", "parent": "SK1", "title": "Steps"},
         "AG1": {"id": "AG1", "kind": "agent", "parent": "SK1"}}
    for i in range(1, n + 1):
        u[f"W1.{i}"] = {"id": f"W1.{i}", "kind": "step", "parent": "W1", "title": f"Step {i}",
                        "path": "SKILL.md", "card": {"outputs": [{}] * outputs}}
    return u


def step(i, **kw):
    return dict({"unit": f"W1.{i}", "context": "main", "reads": [], "runtime_inputs": [], "rules": None,
                 "repeats": None, "fresh": None, "next": []}, **kw)


def read(path, lines=None, **kw):
    return dict({"path": path, "lines": lines, "evidence": []}, **kw)


def build(*steps, **kw):
    return flow_load.build({"steps": list(steps)}, units(len(steps), **kw), FILES, lambda *a: None)


def kinds(s):
    return {(r["kind"], r["level"]) for r in s["risks"]}


def test_a_file_read_twice_counts_once_in_the_context():
    flow, errors = build(step(1, reads=[read("a.md", [1, 200])]), step(2, reads=[read("a.md", [101, 300])]))
    assert errors == []
    one, two = flow["steps"]
    assert (one["lines"], one["total"]) == (200, 300)  # SKILL.md is loaded from the start
    assert (two["lines"], two["total"]) == (200, 400)


def test_whole_large_read_is_high_and_a_slice_is_not():
    flow, _ = build(step(1, reads=[read("big.md")]), step(2, reads=[read("big.md", [1, 50])]))
    assert flow["steps"][0]["level"] == "high" and ("read", "high") in kinds(flow["steps"][0])
    assert flow["steps"][1]["level"] == "low"


def test_accumulation_is_reported_once_and_a_fresh_context_resets_it():
    flow, _ = build(step(1, reads=[read("huge.md", [1, 1000])]), step(2, reads=[read("a.md", [1, 10])]),
                    step(3, reads=[read("a.md", [1, 20])], fresh=[{}]))
    assert ("context", "medium") in kinds(flow["steps"][0])
    assert "context" not in {k for k, _ in kinds(flow["steps"][1])}
    assert flow["steps"][2]["total"] == 120


def test_a_subagent_read_does_not_fill_the_main_context():
    flow, _ = build(step(1, context="AG1", reads=[read("huge.md", [1, 200]), read("a.md", [1, 50], context="main")]),
                    step(2, reads=[read("a.md", [51, 60])]))
    assert flow["steps"][0]["lines"] == 200 and flow["steps"][1]["total"] == 160
    flow, _ = build(step(1, context="AG1", reads=[read("huge.md", [1, 1000], context="main")]))
    assert ("context", "medium") in kinds(flow["steps"][0])


@pytest.mark.parametrize("count,level", [(20, "low"), (21, "medium"), (40, "medium"), (41, "high")])
def test_rules_applied_in_one_pass(count, level):
    flow, _ = build(step(1, rules={"count": count, "evidence": []}))
    assert flow["steps"][0]["level"] == level


def test_two_medium_risks_make_a_step_high():
    rep = {"over": "events", "count": None, "independent": True, "parallel": False, "evidence": []}
    unbounded = [{"name": "input", "bounded": False, "evidence": []}]
    flow, _ = build(step(1, repeats=rep), step(2, repeats=rep, runtime_inputs=unbounded),
                    step(3, repeats=dict(rep, parallel=True)), step(4, repeats=dict(rep, count=3)))
    assert [s["level"] for s in flow["steps"]] == ["medium", "high", "low", "low"]


def test_many_outputs_is_a_medium_risk():
    flow, _ = build(step(1), outputs=4)
    assert kinds(flow["steps"][0]) == {("outputs", "medium")}


def test_wrong_map_entries_are_errors():
    _, errors = build(step(1, reads=[read("gone.md"), read("a.md", [1, 999])], context="AG9", next=[{"to": "W9.1"}]),
                      step(1), step(7))
    text = "\n".join(errors)
    for part in ("gone.md", "[1, 999]", "AG9", "W9.1", "duplicate step W1.1", "unknown step 'W1.7'",
                 "W1.2 has no entry"):
        assert part in text, part
    assert all(e.startswith("flow.json") for e in errors)
    _, errors = build(step(1, rules={"count": "many"}, repeats={"over": "x"}))
    assert len(errors) == 2


def test_diagram_survives_loops_and_special_characters():
    u = units(2)
    u["W1.1"]["title"] = 'Read "x" [a|b] <y>'
    flow, errors = flow_load.build({"steps": [step(1, reads=[read("big.md")], next=[{"to": "W1.2"}]),
                                              step(2, next=[{"to": "W1.1", "when": "check fails"}])]},
                                   u, FILES, lambda *a: None)
    text = "\n".join(flow_load.render(flow, "vi"))
    assert errors == [] and "```mermaid" in text
    assert "W1_1 --> W1_2" in text and 'W1_2 -->|"check fails"| W1_1' in text
    node = next(l for l in text.splitlines() if l.strip().startswith('W1_1["'))
    assert node.count('"') == 2 and "<y>" not in node and node.endswith(":::high")
    assert "600" in node


def flow_run(tmp_path):
    out, crit, skill = audit_run(tmp_path)
    crit.write_text(CATALOGUE + WF13, encoding="utf-8")
    q = [ev(9, "Read `references/names.md` and pick one name.")]
    base = {"context": "main", "runtime_inputs": [], "rules": None, "repeats": None, "fresh": None}
    write_json(out / "parts" / "flow.json", {"role": "flow-mapper", "agent": "flow-1", "status": "ok", "limits": [], "steps": [
        dict(base, unit="W1.1", reads=[{"path": "references/names.md", "lines": None, "evidence": q}], next=[{"to": "W1.2"}]),
        dict(base, unit="W1.2", reads=[], next=[])]})
    part = json.loads((out / "parts" / "audit-L2.json").read_text(encoding="utf-8"))
    part["results"] += [{"item": "WF-13", "unit": u, "verdict": "OK", "reason": "low load", "evidence": q} for u in ("W1.1", "W1.2")]
    write_json(out / "parts" / "audit-L2.json", part)
    vpart = json.loads((out / "parts" / "verify-L2.json").read_text(encoding="utf-8"))
    vpart["confirmed"] += ["WF-13@W1.1", "WF-13@W1.2"]
    write_json(out / "parts" / "verify-L2.json", vpart)
    return out, crit


def test_run_writes_flow_md_and_the_report_section(tmp_path):
    out, crit = flow_run(tmp_path)
    proc = run_script("audit_report", out, "--criteria", crit)
    assert proc.returncode == 0 and "PENDING" not in proc.stdout, proc.stdout
    assert "```mermaid" in (out / "flow.md").read_text(encoding="utf-8")
    text = (out / "report.md").read_text(encoding="utf-8")
    assert text.index("## 2.") < text.index("```mermaid") < text.index("## 3.")


def test_missing_flow_is_pending_only_when_the_checklist_has_wf13(tmp_path):
    out, crit = flow_run(tmp_path)
    (out / "parts" / "flow.json").unlink()
    assert "[step 3] parts/flow.json (flow mapper)" in report.merge(out, crit)["pending"]
    out, crit, _ = audit_run(tmp_path / "old")
    assert report.merge(out, crit)["pending"] == []


def test_flow_evidence_and_independence_are_checked(tmp_path):
    out, crit = flow_run(tmp_path)
    part = json.loads((out / "parts" / "flow.json").read_text(encoding="utf-8"))
    part["agent"] = "auditor-L2"
    part["steps"][0]["reads"][0]["evidence"] = [ev(9, "Read every file in the whole world.")]
    write_json(out / "parts" / "flow.json", part)
    errors = report.merge(out, crit)["errors"]
    assert any(e.startswith("[step 3] flow.json W1.1") and "quote not found" in e for e in errors)
    assert any(e.startswith("[step 4]") and "wrote the flow map" in e for e in errors)
