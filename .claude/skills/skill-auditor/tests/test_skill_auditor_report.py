"""audit_report.py: merge, validation (evidence, independence, coverage), gate and rendering."""
import json
import shutil
import subprocess

from auditor_helpers import audit_run, ev, load, run_script, write_json

report = load("audit_report")


def merged(out, crit):
    return report.merge(out, crit)


def test_valid_audit_run_reports_open_findings(tmp_path):
    out, crit, _ = audit_run(tmp_path)
    data = merged(out, crit)
    assert data["errors"] == [] and data["pending"] == []
    finals = {k: r["final"] for k, r in data["results"].items()}
    assert finals == {"SD-01@SK1": "OK", "SD-02@SK1": "NG", "WF-01@W1.1": "OK", "WF-01@W1.2": "NG", "WF-02@W1": "NA"}
    assert data["results"]["WF-02@W1"]["auto"] == "tier"
    assert data["results"]["SD-02@SK1"]["auto"] == "lint"
    assert data["gate"]["result"] == "FAIL"
    proc = run_script("audit_report", out, "--criteria", crit)
    assert proc.returncode == 0, proc.stdout
    text = (out / "report.md").read_text(encoding="utf-8")
    assert "**FAIL**" in text and "F01" in text and "| W1.2 Write the greeting | NG |" in text
    assert run_script("audit_report", out, "--criteria", crit, "--require-pass").returncode == 3


def test_fabricated_quote_is_rejected(tmp_path):
    out, crit, _ = audit_run(tmp_path)
    part = json.loads((out / "parts" / "audit-L1.json").read_text(encoding="utf-8"))
    part["results"][0]["evidence"] = [ev(3, "Use when the user asks for anything at all.")]
    write_json(out / "parts" / "audit-L1.json", part)
    data = merged(out, crit)
    assert any("quote not found" in e for e in data["errors"])
    assert data["gate"]["result"] == "INVALID"
    assert run_script("audit_report", out, "--criteria", crit).returncode == 1


def test_quote_far_from_its_line_is_rejected_and_ellipsis_is_accepted(tmp_path):
    out, crit, _ = audit_run(tmp_path)
    part = json.loads((out / "parts" / "audit-L1.json").read_text(encoding="utf-8"))
    part["results"][0]["evidence"] = [ev(15, "Use when the user asks for a greeting.")]
    write_json(out / "parts" / "audit-L1.json", part)
    assert any("not near line 15" in e for e in merged(out, crit)["errors"])
    part["results"][0]["evidence"] = [ev(3, "Writes a greeting file. ... asks for a greeting.")]
    write_json(out / "parts" / "audit-L1.json", part)
    assert merged(out, crit)["errors"] == []


def test_auditor_cannot_verify_itself(tmp_path):
    out, crit, _ = audit_run(tmp_path)
    part = json.loads((out / "parts" / "verify-L1.json").read_text(encoding="utf-8"))
    part["agent"] = "auditor-L1"
    write_json(out / "parts" / "verify-L1.json", part)
    assert any("review must be independent" in e for e in merged(out, crit)["errors"])


def test_missing_pair_and_unverified_result_block_the_gate(tmp_path):
    out, crit, _ = audit_run(tmp_path)
    part = json.loads((out / "parts" / "audit-L2.json").read_text(encoding="utf-8"))
    part["results"] = part["results"][:1]
    write_json(out / "parts" / "audit-L2.json", part)
    vpart = json.loads((out / "parts" / "verify-L2.json").read_text(encoding="utf-8"))
    vpart["confirmed"] = ["WF-01@W1.1"]
    write_json(out / "parts" / "verify-L2.json", vpart)
    rec = json.loads((out / "parts" / "recommend.json").read_text(encoding="utf-8"))
    rec["findings"] = rec["findings"][1:]
    write_json(out / "parts" / "recommend.json", rec)
    data = merged(out, crit)
    assert data["errors"] == []
    assert any("WF-01@W1.2" in p for p in data["pending"])
    assert data["gate"]["result"] == "INCOMPLETE"


def test_ng_without_a_finding_is_an_error(tmp_path):
    out, crit, _ = audit_run(tmp_path)
    rec = json.loads((out / "parts" / "recommend.json").read_text(encoding="utf-8"))
    rec["findings"] = rec["findings"][1:]
    write_json(out / "parts" / "recommend.json", rec)
    assert any("WF-01@W1.2 is covered by no finding" in e for e in merged(out, crit)["errors"])


def test_overturned_result_needs_an_independent_judge(tmp_path):
    out, crit, _ = audit_run(tmp_path)
    vpart = json.loads((out / "parts" / "verify-L2.json").read_text(encoding="utf-8"))
    vpart["confirmed"] = ["WF-01@W1.2"]
    vpart["overturned"] = [{"pair": "WF-01@W1.1", "verdict": "NG", "reason": "the criterion is not checkable",
                            "evidence": [ev(10, "Done when one name is chosen.")]}]
    write_json(out / "parts" / "verify-L2.json", vpart)
    data = merged(out, crit)
    assert any("dispute WF-01@W1.1" in p for p in data["pending"])
    write_json(out / "parts" / "judge-1.json", {"role": "judge", "agent": "verifier-L2", "rulings": [
        {"pair": "WF-01@W1.1", "verdict": "OK", "reason": "a chosen name is observable",
         "evidence": [ev(10, "Done when one name is chosen.")]}]})
    assert any("already audited or verified" in e for e in merged(out, crit)["errors"])
    write_json(out / "parts" / "judge-1.json", {"role": "judge", "agent": "judge-1", "rulings": [
        {"pair": "WF-01@W1.1", "verdict": "OK", "reason": "a chosen name is observable",
         "evidence": [ev(10, "Done when one name is chosen.")]}]})
    data = merged(out, crit)
    assert data["errors"] == [] and data["results"]["WF-01@W1.1"]["final"] == "OK"


def fix_mode_run(tmp_path, fixed_rel="fixed/mini-skill"):
    out, crit, skill = audit_run(tmp_path, mode="fix")
    fixed = tmp_path / fixed_rel
    shutil.copytree(skill, fixed)
    text = (fixed / "SKILL.md").read_text(encoding="utf-8")
    text = text.replace("with the chosen name.\n", "with the chosen name.\n   Done when greeting.txt holds the name.\n")
    (fixed / "SKILL.md").write_text(text, encoding="utf-8")
    run = json.loads((out / "run.json").read_text(encoding="utf-8"))
    run["fixed"] = str(fixed)
    write_json(out / "run.json", run)
    write_json(out / "parts" / "approval.json", {"role": "approval", "by": "user", "how": "AskUserQuestion",
                                                 "approved": ["F01"], "rejected": [{"id": "F02", "reason": "later"}]})
    write_json(out / "parts" / "fix-1.json", {"role": "fixer", "agent": "fixer-1", "status": "ok", "changes": [
        {"finding": "F01", "path": "SKILL.md", "summary": "added a done-when to step 2"}]})
    assert run_script("skill_lint", fixed, "--out", out / "parts" / "inventory-after.json").returncode == 0
    diff = subprocess.run(["git", "diff", "--no-index", str(skill), str(fixed)], capture_output=True, text=True, encoding="utf-8")
    (out / "fix.diff").write_text(diff.stdout, encoding="utf-8")
    write_json(out / "parts" / "reaudit-1.json", {"role": "reauditor", "agent": "reauditor-1", "status": "ok", "checks": [
        {"finding": "F01", "verdict": "OK", "reason": "step 2 now ends on a checkable condition",
         "evidence": [ev(12, "Done when greeting.txt holds the name.")]}]})
    write_json(out / "parts" / "regression.json", {"role": "regression", "agent": "regression-1", "status": "ok",
                                                   "verdict": "OK", "notes": "one added line, mapped to F01",
                                                   "hunks": [{"path": "SKILL.md", "finding": "F01"}]})
    write_json(out / "parts" / "walkthrough.json", {"role": "walkthrough", "agent": "walkthrough-1", "status": "ok",
                                                    "verdict": "OK", "scenario": "greet Alice", "breaks": [],
                                                    "trace": [{"unit": "W1.1"}, {"unit": "W1.2"}]})
    return out, crit


def test_fix_mode_passes_when_every_approved_finding_is_rechecked(tmp_path):
    out, crit = fix_mode_run(tmp_path)
    data = merged(out, crit)
    assert data["errors"] == [] and data["pending"] == [], (data["errors"], data["pending"])
    assert data["gate"]["result"] == "PASS"
    assert run_script("audit_report", out, "--criteria", crit, "--require-pass").returncode == 0
    text = (out / "report.md").read_text(encoding="utf-8")
    assert "NG→OK" in text and "rejected" in text


def test_fixer_cannot_reaudit_its_own_fix(tmp_path):
    out, crit = fix_mode_run(tmp_path)
    part = json.loads((out / "parts" / "reaudit-1.json").read_text(encoding="utf-8"))
    part["agent"] = "fixer-1"
    write_json(out / "parts" / "reaudit-1.json", part)
    assert any("also fixed it" in e for e in merged(out, crit)["errors"])


def test_unapproved_change_and_failed_walkthrough_fail_the_gate(tmp_path):
    out, crit = fix_mode_run(tmp_path)
    write_json(out / "parts" / "fix-2.json", {"role": "fixer", "agent": "fixer-2", "changes": [
        {"finding": "F02", "path": "SKILL.md", "summary": "not approved"}]})
    assert any("not an approved finding" in e for e in merged(out, crit)["errors"])
    (out / "parts" / "fix-2.json").unlink()
    write_json(out / "parts" / "walkthrough.json", {"role": "walkthrough", "agent": "walkthrough-1", "status": "ok", "verdict": "NG",
                                                    "scenario": "greet Alice", "breaks": [{"unit": "W1.2", "problem": "x"}]})
    data = merged(out, crit)
    assert data["errors"] == [] and data["gate"]["result"] == "FAIL"


def test_no_write_leaves_outputs_alone_and_script_filled_pairs_win(tmp_path):
    out, crit, _ = audit_run(tmp_path)
    part = json.loads((out / "parts" / "audit-L1.json").read_text(encoding="utf-8"))
    part["results"].append({"item": "SD-02", "unit": "SK1", "verdict": "OK", "reason": "looks fine",
                            "evidence": [ev(3, "Use when the user asks for a greeting.")]})
    write_json(out / "parts" / "audit-L1.json", part)
    data = merged(out, crit)
    assert data["results"]["SD-02@SK1"]["final"] == "NG" and data["results"]["SD-02@SK1"]["auto"] == "lint"
    assert any("filled by the script" in w for w in data["warnings"])
    proc = run_script("audit_report", out, "--criteria", crit, "--no-write")
    assert proc.returncode == 0, proc.stdout
    assert not (out / "findings.json").exists() and not (out / "report.md").exists()


def test_partial_part_blocks_gate_and_target_change_is_caught(tmp_path):
    out, crit, skill = audit_run(tmp_path)
    part = json.loads((out / "parts" / "audit-L1.json").read_text(encoding="utf-8"))
    part["status"] = "partial"
    part["limits"] = ["could not read references/"]
    write_json(out / "parts" / "audit-L1.json", part)
    data = merged(out, crit)
    assert data["gate"]["result"] == "INCOMPLETE"
    assert any(p.startswith("[step 4] audit-L1.json: status 'partial'") for p in data["pending"])
    (skill / "references" / "names.md").write_text("# Names\n\nCarol\n", encoding="utf-8")
    assert any("target changed" in e for e in merged(out, crit)["errors"])


def test_units_verifier_coverage_and_tier_dispute(tmp_path):
    out, crit, _ = audit_run(tmp_path)
    up = json.loads((out / "parts" / "units.json").read_text(encoding="utf-8"))
    full = list(up["units"])
    up["units"] = [u for u in full if u["id"] != "FL3"]
    write_json(out / "parts" / "units.json", up)
    assert any("coverage: references/orphan.md has no file unit" in e for e in merged(out, crit)["errors"])
    up["units"] = full
    write_json(out / "parts" / "units.json", up)
    vu = json.loads((out / "parts" / "verify-units.json").read_text(encoding="utf-8"))
    vu["reference_files"][1].pop("evidence")
    write_json(out / "parts" / "verify-units.json", vu)
    assert any("reference file references/orphan.md: no evidence" in e for e in merged(out, crit)["errors"])
    vu["reference_files"][1]["evidence"] = [ev(1, "# Nobody links here", "references/orphan.md")]
    vu["tier"] = {"outcome": "overturned", "value": "T2", "reason": "deliverable for others",
                  "evidence": [ev(11, "Write `greeting.txt` in the work folder")]}
    write_json(out / "parts" / "verify-units.json", vu)
    data = merged(out, crit)
    assert any("tier dispute" in p for p in data["pending"])
    tier_judge = {"role": "judge", "agent": "judge-1", "status": "ok",
                  "tier_ruling": {"value": "T2", "reason": "the greeting is sent to others"}}
    write_json(out / "parts" / "judge-tier.json", tier_judge)
    assert "[step 3] judge-tier.json tier_ruling: no evidence" in merged(out, crit)["errors"]
    tier_judge["tier_ruling"]["evidence"] = [ev(11, "Write `greeting.txt` in the work folder")]
    write_json(out / "parts" / "judge-tier.json", tier_judge)
    data = merged(out, crit)
    assert not any("tier dispute" in p for p in data["pending"])
    assert "WF-02@W1" in {k for k, r in data["results"].items() if r.get("auto") != "tier"} or data["pending"]


def test_fixer_may_decline_with_a_reason(tmp_path):
    out, crit = fix_mode_run(tmp_path)
    write_json(out / "parts" / "fix-1.json", {"role": "fixer", "agent": "fixer-1", "status": "ok", "changes": [],
                                              "not_applied": [{"finding": "F01", "reason": "the step is generated"}]})
    data = merged(out, crit)
    assert data["gate"]["result"] in ("FAIL", "INVALID")
    assert not any("has no change" in e for e in data["errors"])


def test_user_can_accept_a_partial_part(tmp_path):
    out, crit, _ = audit_run(tmp_path)
    part = json.loads((out / "parts" / "audit-L1.json").read_text(encoding="utf-8"))
    part["status"] = "partial"
    write_json(out / "parts" / "audit-L1.json", part)
    assert merged(out, crit)["gate"]["result"] == "INCOMPLETE"
    write_json(out / "parts" / "approval.json", {"role": "approval", "by": "user", "how": "asked after 2 redos",
                                                 "accepted_limits": ["audit-L1.json: references not readable"]})
    data = merged(out, crit)
    assert data["errors"] == [] and data["gate"]["result"] == "FAIL"


def test_fix_mode_waits_for_approval_and_audits_wait_for_the_walkthrough(tmp_path):
    out, crit, _ = audit_run(tmp_path, mode="fix")
    data = merged(out, crit)
    assert "[step 7] parts/approval.json (the user's approval of findings)" in data["pending"]
    assert data["gate"]["result"] == "INCOMPLETE"
    (out / "parts" / "audit-walk.json").unlink()
    (out / "parts" / "verify-walk.json").unlink()
    assert "[step 4] parts/audit-walk.json (walkthrough on the original)" in merged(out, crit)["pending"]


def test_absence_and_refutation_claims_need_evidence(tmp_path):
    out, crit, _ = audit_run(tmp_path)
    vu = json.loads((out / "parts" / "verify-units.json").read_text(encoding="utf-8"))
    vu["tier"].pop("evidence")
    write_json(out / "parts" / "verify-units.json", vu)
    assert any("verify-units.json tier: no evidence" in e for e in merged(out, crit)["errors"])
    out, crit, _ = audit_run(tmp_path / "na")
    part = json.loads((out / "parts" / "audit-L1.json").read_text(encoding="utf-8"))
    part["results"][0].update(verdict="NA", reason="no trigger needed", evidence=[])
    write_json(out / "parts" / "audit-L1.json", part)
    assert any("audit-L1.json SD-01@SK1: no evidence" in e for e in merged(out, crit)["errors"])
    out, crit, _ = audit_run(tmp_path / "overturn")
    vpart = json.loads((out / "parts" / "verify-L2.json").read_text(encoding="utf-8"))
    vpart["confirmed"] = ["WF-01@W1.1"]
    vpart["overturned"] = [{"pair": "WF-01@W1.2", "verdict": "NA", "reason": "not a step"}]
    vpart["extras"] = [{"id": "X-L2-01", "outcome": "refuted", "reason": "the log is wanted"}]
    write_json(out / "parts" / "verify-L2.json", vpart)
    errors = merged(out, crit)["errors"]
    assert any("overturned WF-01@W1.2: no evidence" in e for e in errors)
    assert any("verify-L2.json extra X-L2-01: no evidence" in e for e in errors)
    write_json(out / "parts" / "judge-1.json", {"role": "judge", "agent": "judge-1", "status": "ok", "rulings": [
        {"pair": "WF-01@W1.2", "verdict": "NA", "reason": "not a step"}], "extra_rulings": [
        {"id": "X-L2-01", "outcome": "confirmed", "reason": "line 12 writes into references/"}]})
    errors = merged(out, crit)["errors"]
    assert any("judge-1.json extra ruling X-L2-01: no evidence" in e for e in errors)
    assert any("judge-1.json ruling WF-01@W1.2: no evidence" in e for e in errors)


def test_regression_checker_must_not_be_a_reauditor(tmp_path):
    out, crit = fix_mode_run(tmp_path)
    part = json.loads((out / "parts" / "regression.json").read_text(encoding="utf-8"))
    part["agent"] = "reauditor-1"
    write_json(out / "parts" / "regression.json", part)
    assert "[step 9] regression.json: written by a reauditor; the check must be independent" in merged(out, crit)["errors"]


def test_verifier_errors_naming_an_audit_part_belong_to_step_5():
    for msg in ("verify-SD.json: verifier v1 is the auditor of audit-SD.json; review must be independent",
                "verify-SD.json: confirmed SD-03@FL2 is not a result of audit-SD.json",
                "verify-SD.json: audit_part 'audit-X.json' is not an audit part"):
        assert report.step_tag(msg).startswith("[step 5] "), msg
    assert report.step_tag("verify-units.json: written by the analyzer").startswith("[step 3] ")


def test_redo_cap_is_counted_from_superseded_copies(tmp_path):
    out, crit, _ = audit_run(tmp_path)
    sup = out / "parts" / "superseded"
    sup.mkdir()
    for n in (1, 2):
        shutil.copy(out / "parts" / "audit-L1.json", sup / f"audit-L1.{n}.json")
    assert not any("redo cap" in e for e in merged(out, crit)["errors"])
    shutil.copy(out / "parts" / "audit-L1.json", sup / "audit-L1.3.json")
    assert any(e.startswith("[step 4] audit-L1.json: redo cap reached") for e in merged(out, crit)["errors"])


def test_quote_must_be_15_to_200_characters(tmp_path):
    out, crit, _ = audit_run(tmp_path)
    part = json.loads((out / "parts" / "audit-L1.json").read_text(encoding="utf-8"))
    for quote in ("Use when the", "Writes ... file.", "x" * 201):
        part["results"][0]["evidence"] = [ev(3, quote)]
        write_json(out / "parts" / "audit-L1.json", part)
        assert any("quote must be 15-200 characters" in e for e in merged(out, crit)["errors"]), quote


def test_one_fixer_per_finding_per_round(tmp_path):
    out, crit = fix_mode_run(tmp_path)
    fix2 = {"role": "fixer", "agent": "fixer-2", "status": "ok", "changes": [
        {"finding": "F01", "path": "SKILL.md", "summary": "added a done-when to step 2 again"}]}
    write_json(out / "parts" / "fix-2.json", fix2)
    assert "[step 8] fix-2.json: F01 is also changed by fix-1.json in round 1; each finding has one fixer" in merged(out, crit)["errors"]
    write_json(out / "parts" / "fix-2.json", dict(fix2, round=2))
    assert not any("each finding has one fixer" in e for e in merged(out, crit)["errors"])


def test_step_4_walkthrough_records_its_scenario(tmp_path):
    out, crit, _ = audit_run(tmp_path)
    part = json.loads((out / "parts" / "audit-walk.json").read_text(encoding="utf-8"))
    part.pop("scenario")
    write_json(out / "parts" / "audit-walk.json", part)
    assert "[step 4] audit-walk.json: needs the scenario it followed; step 9 reuses it" in merged(out, crit)["errors"]


def test_diff_paths_map_to_the_target_when_the_run_folder_holds_its_name(tmp_path):
    fixed_rel = "output/mini-skill/mini-skill-20261211/fixed/mini-skill"
    out, crit = fix_mode_run(tmp_path, fixed_rel)
    (tmp_path / fixed_rel / "references" / "added.md").write_text("# Added by a fix\n", encoding="utf-8")
    diff = subprocess.run(["git", "diff", "--no-index", "target/mini-skill", fixed_rel],
                          capture_output=True, text=True, encoding="utf-8", cwd=tmp_path)
    assert "--- /dev/null" in diff.stdout
    (out / "fix.diff").write_text(diff.stdout, encoding="utf-8")
    part = json.loads((out / "parts" / "regression.json").read_text(encoding="utf-8"))
    part["hunks"].append({"path": "references/added.md", "finding": "F01"})
    write_json(out / "parts" / "regression.json", part)
    assert merged(out, crit)["errors"] == []
    part["hunks"].pop()
    write_json(out / "parts" / "regression.json", part)
    assert merged(out, crit)["errors"] == ["[step 9] regression.json: changed file references/added.md is neither mapped"
                                           " to an approved finding in hunks nor listed in unmapped_changes"]


def test_tier_judge_and_pair_judge_write_separate_parts(tmp_path):
    out, crit, _ = audit_run(tmp_path)
    vu = json.loads((out / "parts" / "verify-units.json").read_text(encoding="utf-8"))
    vu["tier"] = {"outcome": "overturned", "value": "T2", "reason": "deliverable for others",
                  "evidence": [ev(11, "Write `greeting.txt` in the work folder")]}
    write_json(out / "parts" / "verify-units.json", vu)
    write_json(out / "parts" / "judge-tier.json", {"role": "judge", "agent": "judge-1", "status": "ok", "tier_ruling": {
        "value": "T2", "reason": "the greeting is sent to others",
        "evidence": [ev(11, "Write `greeting.txt` in the work folder")]}})
    vpart = json.loads((out / "parts" / "verify-L2.json").read_text(encoding="utf-8"))
    vpart["confirmed"] = ["WF-01@W1.2"]
    vpart["overturned"] = [{"pair": "WF-01@W1.1", "verdict": "NG", "reason": "the criterion is not checkable",
                            "evidence": [ev(10, "Done when one name is chosen.")]}]
    write_json(out / "parts" / "verify-L2.json", vpart)
    write_json(out / "parts" / "judge-1.json", {"role": "judge", "agent": "judge-2", "status": "ok", "tier_ruling": None,
                                                "rulings": [{"pair": "WF-01@W1.1", "verdict": "OK",
                                                             "reason": "a chosen name is observable",
                                                             "evidence": [ev(10, "Done when one name is chosen.")]}]})
    data = merged(out, crit)
    assert not any("tier dispute" in p for p in data["pending"])
    assert data["tier_final"]["value"] == "T2"
    assert data["results"]["WF-01@W1.1"]["final"] == "OK"


def test_redo_cap_ignores_round_folders(tmp_path):
    out, crit, _ = audit_run(tmp_path)
    r1 = out / "parts" / "superseded" / "r1"
    r1.mkdir(parents=True)
    for n in (1, 2, 3):
        shutil.copy(out / "parts" / "audit-L1.json", r1 / f"audit-L1.{n}.json")
    assert not any("redo cap" in e for e in merged(out, crit)["errors"])


def test_diff_maps_a_deleted_file_when_the_target_is_a_bare_relative_name(tmp_path):
    fixed_rel = "output/mini-skill/mini-skill-20261211/fixed/mini-skill"
    out, crit = fix_mode_run(tmp_path, fixed_rel)
    (tmp_path / fixed_rel / "references" / "orphan.md").unlink()
    diff = subprocess.run(["git", "diff", "--no-index", "mini-skill", "../" + fixed_rel],
                          capture_output=True, text=True, encoding="utf-8", cwd=tmp_path / "target")
    assert "--- a/mini-skill/references/orphan.md" in diff.stdout and "+++ /dev/null" in diff.stdout
    (out / "fix.diff").write_text(diff.stdout, encoding="utf-8")
    assert merged(out, crit)["errors"] == ["[step 9] regression.json: changed file references/orphan.md is neither mapped"
                                           " to an approved finding in hunks nor listed in unmapped_changes"]


def test_diff_maps_c_quoted_backslash_headers_of_absolute_paths(tmp_path):
    # git C-quotes a header holding a backslash: the Windows absolute target path of step 8.3
    out, crit = fix_mode_run(tmp_path)
    run = json.loads((out / "run.json").read_text(encoding="utf-8"))

    def quoted(prefix, folder, rel):
        return '"' + prefix + (str(folder).replace("/", "\\") + "\\" + rel).replace("\\", "\\\\") + '"'

    target, fixed = run["target"], run["fixed"]
    (out / "fix.diff").write_text("\n".join([
        f"--- {quoted('a/', target, 'SKILL.md')}", f"+++ {quoted('b/', fixed, 'SKILL.md')}", "@@ -1 +1 @@",
        f"--- {quoted('a/', target, 'references/orphan.md'.replace('/', chr(92)))}", "+++ /dev/null", "@@ -1 +0,0 @@",
    ]) + "\n", encoding="utf-8")
    assert merged(out, crit)["errors"] == ["[step 9] regression.json: changed file references/orphan.md is neither mapped"
                                           " to an approved finding in hunks nor listed in unmapped_changes"]
    regression = json.loads((out / "parts" / "regression.json").read_text(encoding="utf-8"))
    regression["hunks"] = []
    write_json(out / "parts" / "regression.json", regression)
    assert [e for e in merged(out, crit)["errors"] if "neither mapped" in e] == [
        f"[step 9] regression.json: changed file {f} is neither mapped to an approved finding in hunks nor listed in unmapped_changes"
        for f in ("SKILL.md", "references/orphan.md")]
