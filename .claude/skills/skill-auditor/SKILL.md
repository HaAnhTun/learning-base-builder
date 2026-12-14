---
name: skill-auditor
description: Use when the user asks to audit, review, validate or grade a Claude Code skill, skill set, workflow guide or agent prompt set against the CCAR-F practice of the agent-workflow skills and wants an OK/NG/NA checklist report, or wants the findings of such an audit fixed and re-verified ("audit skill", "review workflow", "kiểm tra skill đạt chuẩn", "chấm skill", "NG NA report"). Not for writing a new skill or editing a skill without an audit.
argument-hint: "<skill-folder> [audit|fix] [out=<dir>]"
---

# skill-auditor

You orchestrate; scripts merge, validate and gate; fresh subagents analyze, audit, verify, recommend, fix and re-check. Auditors read the checklist (`references/criteria.md`); you need only its four groups: SD Level 1 skill design, WF Level 2 workflow design, AO Level 3 agent orchestration, QV quality control and verification. Each item is tagged with the CCAR-F criteria it serves (CI CE PS RT DP EV IR CG) and the rule of the four agent-workflow skills it applies, and is applied to every unit of its kind: each skill, file, workflow, step and delegation point of the target.

Ground rules, each checked by `scripts/audit_report.py`:
- Evidence: every OK or NG verdict cites a verbatim quote (path, line, text) or a command with its output; an NA names its absent precondition; a quote not found within 3 lines of its line invalidates the run.
- Independence: the agent that writes a verdict, the unit list, a fix or a check never verifies it; agent names prove it.
- Proportionality: the tier (T1-T3, from the task's demands, confirmed by a second agent) makes items above it NA; structure the tier does not need is a finding like missing structure.
- Approval: nothing is fixed before the user approves findings; fixes always go to a copy, the original stays untouched.
- One run folder `{OUT}`: `run.json`, the pinned `criteria.md`, `parts/`, `findings.json`, `report.md`. A reset resumes from it.

## Input, output, boundary

- Input: `<target>`, a skill folder or a folder of skills (required). Mode: `audit` (default, report only) or `fix` (report, approval, fix in a copy, re-verify). `out=<dir>` (default `output/skill-auditor/<target-name>-<YYYYMMDD>/` under the working folder).
- Output in `{OUT}`: `report.md` (Vietnamese when the user writes Vietnamese, else English), `findings.json`, `parts/*.json`; in fix mode also `fixed/<target-name>/` and `fix.diff`.
- Out of scope: writing a new skill, running the target on real data, judging its domain content beyond its own stated rules and their consistency.
- Needs: Python 3.9+ (PyYAML optional), git (for the diff), a subagent tool (Agent, or Workflow when the user runs workflows). Without a subagent tool, stop after step 2 and tell the user the audit needs subagents for independent review.

## Steps

Every step ends by running `python ${CLAUDE_SKILL_DIR}/scripts/audit_report.py {OUT}` (the report command). Its ERROR and PENDING lines start with the step that owns them, `[step N]`; resume at the lowest step named.

Redo rule for any ERROR or `status` other than ok that names a part: move that part to `{OUT}/parts/superseded/`, dispatch the same role under a new agent name with the ERROR lines added to its brief, at most 2 times per part; then stop and give the user the ERROR lines. Never edit a part file by hand.

### 1. Set up or resume the run

1. If `{OUT}/run.json` exists, run the report command. No `[step 1]` ERROR: resume at the lowest step its lines name (no line left: go to step 10). A `[step 1]` ERROR saying the target changed: start a new run folder (suffix `-2`, `-3`).
2. New run: write `{OUT}/run.json` as `{"target": "<absolute path>", "fixed": null, "mode": "audit|fix", "lang": "vi|en", "date": "YYYY-MM-DD"}` and copy `${CLAUDE_SKILL_DIR}/references/criteria.md` to `{OUT}/criteria.md` (the run keeps this checklist version even if the skill changes later).

Done when `run.json` and `{OUT}/criteria.md` exist.

### 2. Inventory (script)

Run `python ${CLAUDE_SKILL_DIR}/scripts/skill_lint.py <target> --out {OUT}/parts/inventory.json`. Read only its printed summary; subagents read the JSON (files, line counts, heading outlines, mechanical checks, hints).

Done when `inventory.json` exists. Exit code 2 means the target path is wrong: ask the user.

### 3. Units and tier (analyzer, then units verifier)

Open [references/roles.md](references/roles.md) before every dispatch in steps 3-9: it holds the brief skeleton, each role's contract and the stop conditions. Dispatch the analyzer; then the units verifier (another name). Missing units: redo the analyzer with them. An overturned tier: dispatch a judge for the tier alone.

Done when the report command prints no `[step 3]` line.

### 4. Audit (auditors and a walkthrough, in parallel)

Plan from `units.json`: one auditor each for SD (the file-scope items SD-03 and SD-04 split over several auditors by file when the target has more than about 1,500 lines), AO and QV; one per workflow for WF, where a workflow over 25 steps is split by step range and the auditor of its first range also takes the workflow-level items; when the tier is T1 and the inventory has under 300 lines, one auditor takes everything. Add one walkthrough on the original (step 4 variant: its breaks become extras in `audit-walk.json`). Dispatch all at once; each writes its own part, so none collide.

Done when the report command prints no `[step 4]` line.

### 5. Verify (one verifier per audit part, then the judge)

Dispatch one verifier per audit part, all at once, each under a name that is not its auditor's. When `[step 5]` lines name disputes, dispatch one judge for all of them (pairs and extras in their own slots).

Done when the report command prints no `[step 5]` line.

### 6. Recommend and report

Dispatch the recommender. Done when the report command exits 0 with no `[step 6]` line and a gate of PASS or FAIL. Audit mode: go to step 10. Fix mode: go to step 7.

### 7. Approval gate

Show the user the gate, the counts and the findings (P1 first, one line each: id, title, solution), then ask with AskUserQuestion which to apply: all; P1 and P2; P1 only; a list they give. A request that already named what to fix ("audit and fix everything") counts as the answer; record it as such. In a run that cannot ask the user and has no such request, stop after the report.

Write `{OUT}/parts/approval.json`: `{"role": "approval", "by": "user", "how": "<question and answer>", "approved": ["F01", ...], "rejected": [{"id": "F05", "reason": "..."}]}`. Accepting a role's limits also goes here, as `"accepted_limits": ["<part>: <limit>"]`. Done when the report command prints no `[step 7]` line.

### 8. Optimize (fixers on a copy)

1. Copy the target to `{OUT}/fixed/<target-name>/` and set `"fixed"` in `run.json` to that path.
2. Each finding has exactly one fixer, who edits every file the finding touches, so its parts stay consistent. Findings that share a file go to the same fixer; when that group is large (more than about 10 findings), split it into batches of whole findings and run the batches one after another, never in parallel by file. Groups with disjoint files run at once; a group that creates a file another group points to runs first.
3. Write the diff: `git diff --no-index <target> {OUT}/fixed/<target-name> > {OUT}/fix.diff` (exit code 1 only means the folders differ).
4. Run `python ${CLAUDE_SKILL_DIR}/scripts/skill_lint.py {OUT}/fixed/<target-name> --out {OUT}/parts/inventory-after.json`.

Done when the report command prints no `[step 8]` line.

### 9. Quality verification

1. If `fix.diff` touches a script or the target has tests, run them in the fixed copy (its test command, or each changed script with `--help`) and keep the command and output for the regression checker.
2. Dispatch at once, each under a name no fixer used: reauditors (about ten findings each, `round` 1 first), one regression checker (give it `fix.diff`, the PRESERVATION lines and the step 9.1 output), one walkthrough on the copy (the scenario of step 4).
3. Run `python ${CLAUDE_SKILL_DIR}/scripts/audit_report.py {OUT} --require-pass`.

- Exit 0: go to step 10.
- Exit 3: a finding whose re-audit is NG goes back to step 8 under its own id, with the reauditor's reason in the fixer's brief. Regression entries and walkthrough breaks go to the recommender, which appends new findings citing them (`repairs`, `qa`); those that repair an approved finding are approved under the step 7 answer, any other goes to the user. Run step 8 for both (new fixer names; move the round's reaudit, regression and walkthrough parts to `parts/superseded/`), then this step with the next `round` for every approved finding, the ones already OK included: a later fix can break an earlier one. After 2 rounds, stop and give the user the open items.

Done when the gate is PASS, or the round cap is hit and the user has the open items.

### 10. Deliver

Reply in the user's language: the gate; OK/NG/NA counts by level and by criterion; the tier and the recommended architecture; the P1 and P2 findings; in fix mode what changed, what was rejected or not applied; the paths of `report.md`, `findings.json` and, in fix mode, the fixed copy and `fix.diff`. Say the original is untouched and that copying the fixed folder over it is the user's call.

Done when the user has the gate and the paths.

## Common mistakes

- Deciding a verdict yourself from memory of the target: verdicts come from the role parts, checked by the script.
- Silencing an ERROR by editing a part: redo the role; the ERROR is the evidence the role failed.
- Letting a producer re-check its own work: every check runs under a new agent name.
- Splitting one finding's fix across parallel fixers by file: each fixer makes the shared rule its own way and the regression check finds new contradictions.
