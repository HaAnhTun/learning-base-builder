# Project state
updated: 2026-12-24
head: 592843c

## Goal & scope
Personal Claude Code skills lab: the user creates, tests and keeps their own skills here. Every skill is a real folder in `.claude/skills/<skill>/` (groups only in README: academy: udemy-learning; documents: docs-to-md, docs-to-md-exe; agent-workflow: project-state, agent-orchestration, context-discipline, prompt-craft); `scripts/link_skills.py <name>` junctions a skill into `~/.claude/skills/`. The former Learning Base Builder (Udemy engine) is now the academy skill udemy-learning; AI extraction and the Claude-skill exporter stay removed on purpose.

## Current state
2026-12-09 (committed 61e168a): domain folders dropped at the user's request, all skills flat in .claude/skills (tracked). User-level junctions: docs-to-md, docs-to-md-exe, project-state (old copies backed up to ~/.claude/skills-backup/). project-state hooks: repo `.claude/settings.json` calls `.claude/skills/project-state/scripts/state_hook.py`; user hooks call `~/.claude/skills/project-state/...` (a link). Benchmark harness in `tests/bench/`.

## In progress
- 2026-12-11: NEW skill `skill-auditor` (uncommitted): SKILL.md 10 steps, criteria v4 (45 items, file-scope SD-03/04), roles.md 10 roles, skill_lint.py + audit_report.py; pytest all pass. t3 test run done (`output/skill-auditor/t3-write-naibu-sekkei-20261211/`, pinned v1, gitignored): 497 results, 41 findings, 2 fix rounds in `fixed/`, NG 273 -> 61, gate FAIL with 6 open (F01 F04 F11 F20 F26 rename, F29) + 6 round-2 conflicts. vs no-skill baseline: caught 49/84 (+12 partly), 34 skill-only; 23 missed -> v4 per-file content checks.
- 2026-12-11: project-state per-session Stop tracking (committed 77b8cba, Kiro 1a7e790; `--track`); repo + user settings updated (backup ~/.claude/settings.json.bak-2026-12-11). Kiro profile: `install.py --kiro` (stop nudge via stderr, cannot block; untested in real Kiro). Verified: pytest 296 passed; CLI runs ok. Cost ~0.3 s/Edit, ~0.6 s/Bash.
- docs-to-md / docs-to-md-exe: .pptx support and trigger keywords committed as cf7a3e3; layout fixes in 7280e13 + 2d8ff60; all pushed to origin/master. Branch add-docs-to-md-skills was fully merged and deleted (2026-12-08). (decision in DECISIONS.md) ~/.claude/skills entries are links to .claude/skills/ (no re-sync). Still open: AGPL vs MIT; silent excepts. 2026-12-11 xlsx bug hunt (3 subagents) then fixed (committed ff348b3): ~25 Excel/CLI bugs, tests/test_excel_fixes.py, exe rebuilt (same pinned libs). Verified: docs-to-md 52 passed, root 273 passed; 16 real cresco xlsx: coverage 99.7% -> 100%, table glued to text 127 -> 0, exe output == Python output; an independent verifier subagent re-ran all repros (3 regressions + rounding found, fixed, re-checked). Heuristics in DECISIONS.md.
- 2026-12-09: Skills lab layout (decision in DECISIONS.md): one flat .claude/skills/ (domain folders of 2026-12-08 dropped); scripts/link_skills.py only links to ~/.claude/skills; udemy docs, sample/ and old README live in .claude/skills/udemy-learning; new root README and a repo section in CLAUDE.md. Verified: pytest 273 passed + docs-to-md 13 passed; user junctions repointed (--status). Committed 61e168a.
- 2026-12-08: project-state is user-level too (decision in DECISIONS.md): ~/.claude/skills/project-state + user hooks `--user` in ~/.claude/settings.json; folders without state get a one-time offer, declines go to ~/.claude/project-state/optout.txt. Verified: 254 tests pass (7 new); real hook command silent in this repo, offers in a fresh folder, silent after optout. Uncommitted. ~/.claude/skills/project-state is now a link, so no re-sync.
- Integration plan reached Step 5 (final report): hard baseline passed 15/15 bare, so by the locked rule nothing is built for orchestration/prompt/context (details in DECISIONS.md).

## Next
- Ask the user: push master (LFS exe); docs-to-md-exe F12 (drop "extract text" from the triggers?); skill-auditor self-audit (its own rule after SKILL.md edits, ~15 subagents). Converter faults seen, not fixed: about 1 in 200 parallel Word/PowerPoint batches fails on a good file (lxml, old exe too; rerun helps); a table row holding only an image name is dropped and splits the table; `--help` text of --skip-existing.
0. skill-auditor merged into master (fast-forward to 6b758a6, not pushed; branch add-skill-auditor kept). Self-audit gate PASS (36 findings, NG 43 -> 0); pytest 331 passed. t3 round 3 still stopped (output/skill-auditor/t3-write-naibu-sekkei-20261211/).
1. Give the user the final report (spec section 12) with the backward-compat notes (escalate-tool wording removed, head resume rule, run-record rule moved) and let them decide whether to add the workflow text to agent-orchestration anyway.
2. (done 2026-11-25: H cases committed as 090837e; this STATE.md edit stays uncommitted.)
3. (open) A harder, longer benchmark only if real use shows a gap; a sandbox cannot.
4. Watch whether `project-state` earns its keep over a few weeks (stale state? Stop nudges useful?).
5. Later: move the skills to user level or a plugin once audited (user's choice).

## Done
- 2026-12-24: docs-to-md and docs-to-md-exe audited and fixed (592843c; 19 + 15 findings, output/skill-auditor/docs-to-md{,-exe}-20261224/), exe rebuilt: both gates PASS, 499 tests passed, 248 real documents compared old/new exe without regression. --shapes not run with Excel.
- 2026-12-24: one local branch, master: flow-load fast-forwarded, both old branches deleted, origin's blog-writing commit merged (b2f4d4a), not pushed. Evidence: git branch -a, frontmatter tests 9 passed.
- 2026-12-24: project-state audited and fixed (2cabb6e; 41 findings, 5 rounds, output/skill-auditor/project-state-20261224/): gate PASS, 391 tests passed; write guard on for all projects (user settings, .bak beside), refused a fake secret live.
- 2026-12-23: skill-auditor overload prediction (438eb5f; docs/superpowers/specs/2026-12-23-*): flow map, flow.md, item WF-13. Evidence: 346 tests passed; t3 map 76 steps, 13 high.
- 2026-12-08: Source tags stripped from the four workflow skills (414 x [CCAR NN] / [practice] / [D1-D5] plus the provenance sentences; the 5 mattpocock MIT attribution notes removed too, at the user's request; the source table stays in docs/agent-skills.md); docs/agent-skills.md updated, docs/SPEC.md left as history. Tests: 247 passed (test_udemy_client fails before and after: curl_cffi missing). Committed in 7280e13.
- 2026-12-08: docs-to-md .pptx support (cf7a3e3): parse_pptx.py, render_list keeps nesting, exe rebuilt with the same pinned libs + python-pptx 1.0.2; pytest 12 passed, frontmatter 7 passed; exe 248/248 real files under D:/cresco/30_TieuChuanHoa.

## Open questions
- Where the three knowledge skills should finally live (project-state is now user-level too; plugin still possible).
- Whether to keep the 14-day / 30-commit staleness limits (my defaults, not user-specified).

## Constraints & gotchas
- Code comments English; CLI messages and project docs Vietnamese. Skills are English; replies to the user Vietnamese.
- `config.local.yaml` holds the Udemy token: never grep or print it.
- Interactive sessions hold project hooks back until the workspace trust dialog is accepted; `claude -p` and the SDK run them without it. additionalContext is capped at 10,000 chars.
- Ask decisions with AskUserQuestion, not chat lists.

## Last session
2026-12-24 (skill audits): project-state, docs-to-md and docs-to-md-exe audited, fixed, applied and committed on master; old branches removed. Nothing half-done.
First thing next: the questions in the first Next item.
