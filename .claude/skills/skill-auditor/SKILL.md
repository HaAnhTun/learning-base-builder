---
name: skill-auditor
description: Use when the user asks to audit, review, validate or grade a Claude Code skill, skill set, workflow guide or agent prompt set against the CCAR-F practice of the agent-workflow skills and wants an OK/NG/NA checklist report, or wants the findings of such an audit fixed and re-verified ("audit skill", "review workflow", "kiểm tra skill đạt chuẩn", "chấm skill", "NG NA report"). Not for writing a new skill or editing a skill without an audit.
argument-hint: "<skill-folder> [audit|fix] [out=<dir>]"
---

# skill-auditor

You orchestrate; scripts merge, validate and gate; fresh subagents analyze, audit, verify, recommend, fix and re-check. Auditors read the run's pinned checklist `{OUT}/criteria.md` (copied from `references/criteria.md`); you need only its four groups: SD Level 1 skill design, WF Level 2 workflow design, AO Level 3 agent orchestration, QV quality control and verification. Each item is tagged with the CCAR-F criteria it serves (CI CE PS RT DP EV IR CG) and the rule of the four agent-workflow skills it applies, and is applied to every unit of its kind: each skill, file, workflow, step and delegation point of the target.

Contents: ground rules · input, output, boundary · steps 1-10 · common mistakes · changing this skill.

Ground rules, checked by `scripts/audit_report.py`:
- Evidence: every OK or NG verdict cites a verbatim quote (path, line, text) or a command with its output; an NA names its absent precondition and cites evidence that it is absent (usually a command); a quote not found within 3 lines of its line is an ERROR: the part is redone.
- Independence: the agent that writes a verdict, the unit list, a fix or a check never verifies it; agent names prove it.
- Proportionality: the tier (T1-T3, from the task's demands, confirmed by a second agent) makes items above it NA; structure the tier does not need is a finding like missing structure.
- Approval: nothing is fixed before the user approves findings; fixes always go to a copy, the original stays untouched.
- One run folder `{OUT}`: `run.json`, the pinned `criteria.md`, `parts/`, `findings.json`, `report.md`. A reset resumes from it.

## Input, output, boundary

- Input: `<target>`, a skill folder or a folder of skills (required). When the user gave none, ask for it before step 1. Mode: `audit` (default, report only) or `fix` (report, approval, fix in a copy, re-verify). `out=<dir>` (default `output/skill-auditor/<target-name>-<YYYYMMDD>/` under the working folder).
- Output in `{OUT}`: `report.md` (Vietnamese when the user writes Vietnamese, else English), `findings.json`, `flow.md` (workflow diagram and load), `parts/*.json`; in fix mode also `fixed/<target-name>/` and `fix.diff`. `report.md` and parts never hold a secret value, only where it lives.
- Out of scope: writing a new skill, running the target on real data, judging its domain content beyond its own stated rules and their consistency.
- Needs: Python 3.9+ (PyYAML optional), git (for the diff), a subagent tool (Agent, or Workflow when the user runs workflows). Without a subagent tool, stop after step 2 and tell the user the audit needs subagents for independent review. Without Python 3.9+, stop before step 1 and tell the user; in fix mode without git, stop after step 7 and tell the user the diff and the regression check need it.

## Steps

Every step ends by running `python ${CLAUDE_SKILL_DIR}/scripts/audit_report.py {OUT}` (the report command). Its ERROR and PENDING lines start with the step that owns them, `[step N]`; resume at the lowest step named.

Redo rule for any ERROR or `status` other than ok that names a part: move that part to `{OUT}/parts/superseded/` as `<part>.<n>.json` (n = 1, 2; `<part>` is its file name without `.json`), dispatch the same role under a new agent name with the ERROR lines added to its brief, at most 2 times per part; then stop and give the user the ERROR lines. The redo writes the same file name; when `<part>.2.json` already exists, stop and give the user the ERROR lines. Never edit a part file by hand; no check can see a hand edit, so this rule rests on you. A part with status needs_decision: get the answer from the user or the run's rules, then redo the role with it in the brief. `run.json` and `approval.json` are yours, not a role's: on an ERROR naming one, rewrite it from the user's request or answer (ask again when the answer does not settle the ERROR); this is not a hand edit.

### 1. Set up or resume the run

1. If `{OUT}/run.json` exists, run the report command. No `[step 1]` ERROR: resume at the lowest step its lines name (no line left: go to step 10). A `[step 1]` ERROR saying the target changed: start a new run folder (suffix `-2`, `-3`).
2. New run: write `{OUT}/run.json` as `{"target": "<absolute path>", "fixed": null, "mode": "audit|fix", "lang": "vi|en", "date": "YYYY-MM-DD"}` and copy `${CLAUDE_SKILL_DIR}/references/criteria.md` to `{OUT}/criteria.md` (the run keeps this checklist version even if the skill changes later).

Done when `run.json` and `{OUT}/criteria.md` exist.

### 2. Inventory (script)

Run `python ${CLAUDE_SKILL_DIR}/scripts/skill_lint.py <target> --out {OUT}/parts/inventory.json`. Read only its printed summary; subagents read the JSON (files, line counts, heading outlines, mechanical checks, hints). When `inventory.json` shows more than one skill and more than about 5,000 lines, run one audit per skill (its own run folder) and tell the user.

Done when `inventory.json` exists. Exit code 2 means the target path is wrong: ask the user.

### 3. Units, tier and workflow diagram (analyzer, units verifier, then flow mapper)

Open [references/roles.md](references/roles.md) before every dispatch in steps 3-9: it holds the brief skeleton, each role's contract and the stop conditions. Dispatch the analyzer; then the units verifier (another name). Missing units: move `units.json` and `verify-units.json` to `parts/superseded/` as `units.<n>.json` and `verify-units.<n>.json`, redo the analyzer with them, then the units verifier under a new name; the pair counts as one redo under the redo rule. An overturned tier: dispatch a judge for the tier alone (part `judge-tier.json`).

When units and tier are settled, dispatch the flow mapper (part `flow.json`). The report command then writes `{OUT}/flow.md`: a diagram of each workflow, the predicted load of each step (lines read, context total, rules in one pass, repeats) and a suggested fix at each step with a medium or high risk. If the analyzer is redone later, redo the flow mapper too.

Done when the report command prints no `[step 3]` line.

### 4. Audit (auditors and a walkthrough, in parallel)

Plan from `units.json`: one auditor each for SD (the file-scope items SD-03 and SD-04 split over several auditors by file when the target has more than about 1,500 lines), AO and QV; one per workflow for WF, where a workflow over 25 steps is split by step range and the auditor of its first range also takes the workflow-level items; the WF auditors judge WF-13 from `{OUT}/flow.md`; when the tier is T1 and the inventory has under 300 lines, one auditor takes everything. Add one walkthrough on the original (step 4 variant: its breaks become extras in `audit-walk.json`). Each auditor writes its own part, so none collide. Up to four auditors: dispatch them all at once. More than four: dispatch one pilot first, the SD auditor that takes the skill-scope SD items, then the rest at once when the report command shows no ERROR naming its part. A PENDING line listing pairs: redo the auditor whose items and units include them under the redo rule, or dispatch one auditor for those pairs when none was assigned them.

Done when the report command prints no `[step 4]` line.

### 5. Verify (one verifier per audit part, then the judge)

Dispatch one verifier per audit part, all at once, each under a name that is not its auditor's. When `[step 5]` lines name disputes, dispatch one judge for all of them (pairs and extras in their own slots).

Done when the report command prints no `[step 5]` line.

### 6. Recommend and report

Dispatch the recommender. Done when the report command prints no `[step 6]` line (in fix mode its only open line is the `[step 7]` PENDING for approval.json). Audit mode: go to step 10. Fix mode: go to step 7.

### 7. Approval gate

Read sections 1 and 5 of `report.md` (gate and findings); show the gate, the counts and the findings (P1 first, one line each: id, title, solution), then ask with AskUserQuestion which to apply: all; P1 and P2; P1 only; a list they give. A request that already named what to fix ("audit and fix everything") counts as the answer; record it as such. In a run that cannot ask the user and has no such request, stop after the report.

Write `{OUT}/parts/approval.json`: `{"role": "approval", "by": "user", "how": "<question and answer>", "approved": ["F01", ...], "rejected": [{"id": "F05", "reason": "..."}]}`. Accepting a role's limits also goes here, as `"accepted_limits": ["<part>: <limit>"]`. Done when the report command prints no `[step 7]` line.

### 8. Optimize (fixers on a copy)

1. Only when `fixed` in `run.json` is null: Copy the target to `{OUT}/fixed/<target-name>/` and set `"fixed"` in `run.json` to that path. In a later round or a redo, keep the copy and edit it further.
2. Each finding has exactly one fixer, who edits every file the finding touches, so its parts stay consistent. Findings that share a file go to the same fixer; when that group is large (more than about 10 findings), split it into batches of whole findings and run the batches one after another, never in parallel by file. Groups with disjoint files run at once; a group that creates a file another group points to runs first. A redone or later-round fixer starts from the copy as it stands and reads the earlier fix parts of its findings first.
3. Write the diff: `git diff --no-index <target path from run.json> {OUT}/fixed/<target-name> > {OUT}/fix.diff` (run.json holds the absolute path; exit code 1 only means the folders differ).
4. Run `python ${CLAUDE_SKILL_DIR}/scripts/skill_lint.py {OUT}/fixed/<target-name> --out {OUT}/parts/inventory-after.json`.

Done when the report command prints no `[step 8]` line.

### 9. Quality verification

1. If `fix.diff` touches a script or the target has tests, run them in the fixed copy (its test command, or each changed script with `--help`) and keep the command and output for the regression checker.
2. Dispatch at once, each under a name no fixer used: reauditors (about ten findings each, `round` 1 first) and one walkthrough on the copy (the scenario recorded in audit-walk.json). Once the report command shows no ERROR or PENDING line naming a reaudit part (a status other than ok included) and no "has no re-audit check" line, dispatch one regression checker (give it `fix.diff`, the PRESERVATION lines and the step 9.1 output) under a name no fixer or reauditor used.
3. Run `python ${CLAUDE_SKILL_DIR}/scripts/audit_report.py {OUT} --require-pass`.

- Exit 0: go to step 10.
- Exit 3: a finding whose re-audit is NG goes back to step 8 under its own id, with the reauditor's reason in the fixer's brief. Regression entries and walkthrough breaks go to the recommender, which appends new findings citing them (`repairs`, `qa`); those that repair an approved finding are approved under the step 7 answer whatever their priority (they repair an approved fix), any other goes to the user; add each new id to approval.json, approved or, for the others after asking the user, approved or rejected. Run step 8 for both (new fixer names and batch labels; move the round's reaudit, regression and walkthrough parts, with their redo copies, to `parts/superseded/r<round>/`; the redo cap counts only `parts/superseded/` itself, so each round starts with fresh redos), then this step with the next `round` for every approved finding, the ones already OK included: a later fix can break an earlier one. After 2 rounds, stop and give the user the open items.

Done when the gate is PASS, or the round cap is hit and the user has the open items.

### 10. Deliver

Reply in the user's language from sections 1-5 of `report.md` (stop before section 6, the detailed checklist): the gate; OK/NG/NA counts by level and by criterion; the tier and the recommended architecture; the steps predicted to overload (section 2: step, risk, suggested fix; say it is a prediction); the P1 and P2 findings; in fix mode what changed, what was rejected or not applied; the paths of `report.md`, `findings.json` and, in fix mode, the fixed copy and `fix.diff`. Say the original is untouched and that copying the fixed folder over it is the user's call.

Done when the user has the gate and the paths.

## Common mistakes

- Deciding a verdict yourself from memory of the target: verdicts come from the role parts, checked by the script.
- Silencing an ERROR by editing a part: redo the role; the ERROR is the evidence the role failed.
- Letting a producer re-check its own work: every check runs under a new agent name.
- Splitting one finding's fix across parallel fixers by file: each fixer makes the shared rule its own way and the regression check finds new contradictions.

## Changing this skill

After editing `scripts/` or a contract in `references/roles.md`, run `python -m pytest ${CLAUDE_SKILL_DIR}/tests` and accept the change only when it passes. After editing SKILL.md, `references/roles.md` or `references/criteria.md`, re-run the skill on itself in audit mode and compare its gate and counts with the last saved run.
