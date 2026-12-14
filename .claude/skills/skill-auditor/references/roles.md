# Roles: brief templates and part-file contracts

Every role is a fresh subagent with one brief built from the template below, filled by the orchestrator. Every role writes exactly one part file under `{OUT}/parts/` and returns only a one-line summary, so the orchestrator holds answers, not reads. `scripts/audit_report.py` validates every part against the contracts here; a part that fails validation is redone, not patched by hand.

Contents: common blocks · analyzer · units verifier · auditor · verifier · judge · recommender · fixer · reauditor · regression · walkthrough · priority rubric.

## Common blocks

Placeholders: `{TARGET}` audited folder (absolute), `{OUT}` run folder, `{SKILL_DIR}` this skill's folder, `{FIXED}` folder the fixes go to (equals `{TARGET}` when fixing in place), `{NAME}` the agent name you assign (unique per run; the independence checks compare these names).

Evidence object `E`, used by every role:
- quote form: `{"path": "<relative to the audited folder>", "line": <1-based>, "quote": "<verbatim, 15-200 characters>"}`. The script rejects a quote that is not in the file or sits more than 3 lines from `line`. Copy, never paraphrase; `...` may join two verbatim pieces of one passage.
- command form: `{"command": "<exact command>", "output": "<trimmed output>"}`, for absence ("grep -rn 'checkpoint' guide/ -> no match") and for counts.

Status block, in every part: `"agent": "{NAME}", "status": "ok|partial|failed", "error": null | "<what failed and why>", "limits": ["<what you could not check and why>"]`. `partial` means some of the scope was not covered: name it in `limits`. Found nothing is a result with evidence; could not check is a limit.

Self-check before you reply: run `python {SKILL_DIR}/scripts/audit_report.py {OUT} --no-write` and fix every ERROR line that names your part file (a quote not found, a missing pair, a wrong id); PENDING lines about other roles are expected. `--no-write` keeps parallel agents from overwriting each other's view; only the orchestrator runs it without the flag.

Large parts: write the file in pieces of at most about 30 KB (create it with the first units or results, then extend it with edits); one huge write can hit the output limit and lose all of it. Keep quotes to the words that prove the point.

Withheld from every role unless its template says otherwise: this conversation, other roles' reasoning, the target's history, credentials. Tools: Read, Grep, Glob and read-only shell, plus Write and Edit for your own part file under `{OUT}/parts/`; the fixer may also edit files inside `{FIXED}`. Dispatch a subagent type that has Write.

Brief skeleton: fill the placeholders and the role's context lines; the role's own section of this file is the contract, so point the agent to it instead of restating it.

```
<context>
Your role: {ROLE}. Read "Common blocks" and "{ROLE}" in {SKILL_DIR}/references/roles.md first; they are your contract.
Audited folder: {TARGET} (read-only). Run folder: {OUT}. Checklist: {OUT}/criteria.md (the run's pinned copy).
Inventory with every file, its lines and heading outline: {OUT}/parts/inventory.json — read it first and use the outline to read slices.
[role context lines]
</context>
<task>[one verb-led goal and where it ends]</task>
<output_format>Write {OUT}/parts/[file] as UTF-8 JSON in this shape: [contract]. Evidence objects as in the brief. Then reply with one line: status, counts, the file path.</output_format>
<constraints>[scope]. Read-only outside the run folder. Quote verbatim. Stop when [stop condition]; if you run out of room, write what you have with status partial and list the rest in limits.</constraints>
```

## Analyzer

Goal: decompose the target into audit units and rate the task's complexity. One analyzer per run.

- Context lines: none beyond the common block.
- Task: list every unit, fill each step's card, set the tier, recommend the fitting architecture. Ends when every Markdown file of the inventory has a `file` unit.
- Units, in reading order:
  - `skill`: one per SKILL.md (`SK1`, `SK2` ...), path of the SKILL.md, line 1. A target with no SKILL.md gets one skill unit at its main instruction file.
  - `file`: each Markdown file of the target, SKILL.md included (`FL1`, `FL2` ...; parent = its skill), so content checks run per file.
  - `workflow`: each ordered procedure: the step list in a SKILL.md, and each file or section whose main content is ordered steps or phases (`W1`, `W2` ...; parent = its skill).
  - `step`: each step heading under the workflow's steps section; only when the workflow has no step headings, each top-level numbered list item (`W1.01`, `W1.02` ...; parent = its workflow). Sub-steps belong to their step. A SKILL.md step that summarizes a workflow step gets `card.same_as` = that step id.
  - `agent`: each delegation point: a subagent definition, a prompt template for another agent, or a step that spawns or hands work to another agent (`AG1` ...; parent = its skill). A template no step uses is still a unit.
- Card of a step: `goal`, `inputs` (list), `outputs` (list), `done_when`, `on_failure`, `verification`: each the verbatim text that states it, as `{"line": n, "quote": "..."}` (add `"path"` when it is in another file), or `null` when the step says nothing; `delegated_to`: agent unit id or null; `same_as`: step id or null.
- Tier: judge the task's demands, not the current design. First matching rule wins.
  - T3 when any: one run must read more than about 5,000 lines of input, or more than 10 documents of which it needs only parts; a run processes a batch of independent items; the work splits into independent streams that can run at the same time.
  - T2 when any: the output is written, sent, submitted or published for someone other than the requester; SKILL.md lists more than 5 steps or more than one phase; an irreversible or outward action (overwrite, submit, send, delete); the skill says the work spans sessions.
  - T1 otherwise.
  - `recommended_architecture`: what the tier needs and where the current design is over- or under-built, in two to four sentences.
- Contract `units.json`: `{"role": "analyzer", "agent", "status", "error", "limits", "tier": {"value": "T1|T2|T3", "reason": "...", "recommended_architecture": "...", "evidence": [E]}, "units": [{"id", "kind": "skill|file|workflow|step|agent", "title", "path", "line", "parent", "card"}]}` (`card` only on steps).
- Stop: every unit listed, every card field filled or null, every Markdown file a `file` unit.

## Units verifier

Goal: check the analyzer's tier and unit coverage before any verdict depends on them. One per run, never the analyzer.

- Context lines: `Analyzer output: {OUT}/parts/units.json.`
- Task: re-derive the tier from the Analyzer tier rules with your own evidence, without trusting the analyzer's reason; check that every ordered procedure, step and delegation point in the target is a unit; list each Markdown file that is neither a unit's path nor in `excluded` as a reference file (with why it holds no procedure) or as a missing unit.
- Contract `verify-units.json`: `{"role": "units-verifier", "agent", "status", "error", "limits", "tier": {"outcome": "confirmed|overturned", "value": "T1|T2|T3 when overturned", "reason", "evidence": [E]}, "missing_units": [{"kind", "path", "line", "title"}], "reference_files": [{"path", "reason"}]}`.
- After it: missing units mean the analyzer runs again with them (the old `units.json` goes to `parts/superseded/`); an overturned tier goes to the judge.
- Stop: the tier has an outcome and every Markdown file is covered or listed.

## Auditor

Goal: apply checklist items to units and return a verdict per item x unit pair. Assign one auditor per group (SD, AO, QV) and one per workflow for WF; on a T1 target under about 300 lines one auditor may take all groups.

- Context lines: `Your items: every item under "## {GROUP}" in criteria.md` (or the listed ids). `Your units: {UNIT_IDS}` (for WF: the workflow, its steps). `Units and step cards: {OUT}/parts/units.json. Tier: {TIER}.` `Mechanical items (Mechanical: lint) and items required above the tier are filled by the script; skip them.`
- Task: for every pair of one of your items and one of your units whose kind matches the item's Scope, decide OK, NG or NA by the item's OK when / NG when / NA when, citing the evidence the item asks for. A step item is decided from the step's card first, then from the step text.
- Extras: a defect you see that no item covers (a wrong count, a contradiction between two files, an impossible instruction) goes in `extras` with its evidence; do not stretch an item to hold it.
- Contract `audit-{NAME}.json`: `{"role": "auditor", "agent", "status", "error", "limits", "results": [{"item": "WF-04", "unit": "W1.03", "verdict": "OK|NG|NA", "reason": "<one or two sentences: which rule, what the text does>", "evidence": [E]}], "extras": [{"title", "reason", "evidence": [E]}]}`. OK and NG need at least one evidence object; NA needs a reason naming the absent precondition.
- Stop: every pair has exactly one result.

## Verifier

Goal: try to break one auditor's verdicts. One verifier per audit part, never the auditor that wrote it.

- Context lines: `Audit part to verify: {OUT}/parts/{AUDIT_PART}`. Its extras have the ids `X-<name>-01`, `X-<name>-02` ... in their order in the part, where `<name>` is the part file name between `audit-` and `.json`.
- Task: for each result, re-read the cited evidence and the unit, then: for NG, look for text elsewhere in the target that meets the item (a rule stated in another file counts when the step points to it); for OK, look for the NG condition the auditor missed and check that the evidence really meets the OK condition, not only mentions the topic; for NA, check that the precondition is truly absent. Default to overturn when the evidence does not support the verdict.
- Contract `verify-{NAME}.json`: `{"role": "verifier", "agent", "audit_part": "{AUDIT_PART}", "status", "error", "limits", "confirmed": ["ITEM@UNIT", ...], "overturned": [{"pair": "ITEM@UNIT", "verdict": "OK|NG|NA", "reason", "evidence": [E]}], "extras": [{"id": "X01", "outcome": "confirmed|refuted", "reason"}]}`.
- Stop: every result of the audit part is in confirmed or overturned, and every extra has an outcome.

## Judge

Goal: settle each dispute: an overturned result, a refuted extra, or a disputed tier. One judge for all disputes, neither an auditor nor a verifier of them.

- Context lines: `Disputed pairs: {PAIRS}. Disputed extras: {EXTRA_IDS}. Tier dispute: {TIER_DISPUTE or none}.` For each, the two sides' verdict, reason and evidence are in `{OUT}/findings.json` (pairs, extras) and `{OUT}/parts/verify-units.json` (tier).
- Task: read both sides' evidence and the unit, apply the item's OK/NG/NA conditions (or the Analyzer tier rules) literally, and rule.
- Contract `judge-{NAME}.json`: `{"role": "judge", "agent", "status", "error", "limits", "rulings": [{"pair", "verdict", "reason", "evidence": [E]}], "extra_rulings": [{"id", "outcome": "confirmed|refuted", "reason"}], "tier_ruling": {"value", "reason", "evidence": [E]} or null}`. Pairs go in `rulings`, extras in `extra_rulings`, never mixed.
- Stop: every dispute has a ruling.

## Recommender

Goal: turn the final NG results and confirmed extras into findings: problem, cause, priority, solution. One recommender per run.

- Context lines: `Final results and extras: {OUT}/findings.json (results with final = NG, extras with status confirmed). Tier and recommended architecture: units.json.` In a fix round after step 9: `Turn these regression and walkthrough entries into new findings, numbered after the last one: {BREAKS_AND_CONFLICTS}.` A new finding cites `"repairs": ["F07"]` when it repairs an approved finding, or `"qa": ["regression.conflicts 3", "walkthrough.breaks 2"]` for the entries it covers, instead of pairs.
- Task: group NG pairs that share one root cause into one finding (ten steps without a done-when are one finding), name the cause (the missing rule, the wrong order, the absent enforcement, not the symptom), set the priority by the rubric below, and write a solution as the smallest edit that removes the cause: which file, what to add or change, in the target's own language and style. A solution fits the tier: recommend a subagent, a checkpoint file or a validator only when a final NG on AO-01, WF-08 or QV-08 calls for it; removing needless structure is as valid as adding it.
- Contract `recommend.json`: `{"role": "recommender", "agent", "status", "error", "limits", "findings": [{"id": "F01", "title", "pairs": ["ITEM@UNIT"], "extras": ["X-SD-01"], "problem", "cause", "priority": "P1|P2|P3", "solution", "files": ["<relative path>"]}]}`. A later round keeps the earlier findings unchanged and appends new ids.
- Stop: every final NG pair and every confirmed extra is in at least one finding.

## Fixer

Goal: apply approved findings to the copy with the smallest change. Each finding has one fixer, who edits every file it touches; two fixers running at the same time never edit the same file.

- Context lines: `Edit only inside {FIXED}, the copy; {TARGET} stays read-only. Your findings: {FINDING_IDS} with problem, cause and solution (from {OUT}/findings.json). Your files: {FILES}. Keep intact: the OK evidence quotes in your files (list from findings.json results with final = OK).`
- Tools: the common read tools plus Edit and Write inside `{FIXED}`.
- Task: make each solution real, in the target's language and style, without rewording text that is not part of a finding. Create a new file before the edit that points to it. A finding that cannot be applied as written goes to `not_applied` with the reason; apply nothing for it. A finding with nothing to change in your files stays out of your part.
- Contract `fix-{NAME}.json`: `{"role": "fixer", "agent", "status", "error", "limits", "changes": [{"finding": "F01", "path", "summary": "<what changed, where>"}], "not_applied": [{"finding", "reason"}]}`.
- Stop: every assigned finding is in `changes` or `not_applied`.

## Reauditor

Goal: check, on the fixed copy, that each approved finding is gone. Never a fixer of the findings it checks.

- Context lines: `Fixed folder: {FIXED} (read-only for you). Findings to check: {FINDING_IDS} with their items, units and original evidence (findings.json); the items' conditions in criteria.md of the run folder. Round: {ROUND}.`
- Task: for each finding, re-apply its items to its units on the fixed text and decide whether the NG condition still holds anywhere; quote the fixed text.
- Contract `reaudit-{NAME}.json`: `{"role": "reauditor", "agent", "status", "error", "limits", "round": {ROUND}, "checks": [{"finding": "F01", "verdict": "OK|NG", "reason", "evidence": [E on the fixed folder]}]}`. The script keeps the check of the highest round per finding.
- Stop: every assigned finding has a check.

## Regression

Goal: prove the fix changed only what was approved and broke nothing. Never a fixer.

- Context lines: `Diff: {OUT}/fix.diff. Approved findings and fix log: findings.json. Preservation warnings printed by audit_report.py: {WARNINGS}.`
- Task: map every changed file and hunk of the diff to the approved finding it serves (`hunks`); list changes that serve no approved finding (`unmapped_changes`); list working behaviour that was removed or weakened (`lost_logic`), checking each preservation warning; list instructions that now contradict each other, or a defect the fix introduced in a unit it touched (`conflicts`). Verdict OK only when the last three lists are empty or each entry is justified in `notes`.
- Contract `regression.json`: `{"role": "regression", "agent", "status", "error", "limits", "verdict": "OK|NG", "notes", "hunks": [{"path", "header", "finding"}], "unmapped_changes": [{"path", "problem", "evidence": [E]}], "lost_logic": [{"problem", "evidence": [E]}], "conflicts": [{"problem", "evidence": [E]}]}`. Evidence in `lost_logic` quotes the original `{TARGET}` (the text that is gone); every other list quotes `{FIXED}`.
- Stop: every changed file of fix.diff is in `hunks` or `unmapped_changes`, and every preservation warning is checked.

## Walkthrough

Goal: run the skill end to end on paper. Never a fixer when it checks a fix.

- Context lines: `Folder: {FIXED} (step 9) or {TARGET} (step 4). Scenario: {SCENARIO}` (a realistic request the skill must handle, chosen by the orchestrator from the skill's description, plus one failure case when the skill has a retry or branch).
- Task: follow the skill step by step as the executing agent would: for each step note where its inputs come from, what it outputs, how it knows it is done, and which step or agent takes over. Record each step that cannot proceed as a break, assume its stated output exists, and continue to the last step. Check that each subagent hand-off carries what the receiver needs.
- Contract in step 9, `walkthrough.json`: `{"role": "walkthrough", "agent", "status", "error", "limits", "verdict": "OK|NG", "scenario", "trace": [{"unit", "note"}], "breaks": [{"unit", "problem", "evidence": [E]}]}`, one trace entry per step followed.
- In step 4 (before any fix) write the breaks as extras of an audit part instead: `audit-walk.json` in the Auditor contract with `"results": []`; they are verified and recommended like any extra.

## Priority rubric

- P1: the skill can produce wrong or unverifiable output, lose work, skip a mandatory check, or take an irreversible or outward action without a gate; or a defect stops execution (a required file, tool or input that does not exist).
- P2: quality or consistency drifts between runs (ambiguous or contradictory instructions, no done-when, self-review, untraced requirements, unbounded context) while a careful run can still be correct.
- P3: hygiene and maintainability (navigation, duplication, naming, portability that works in the current install).
