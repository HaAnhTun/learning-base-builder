# Project state
updated: 2026-12-24
head: c0b69b2

## Goal & scope
Personal Claude Code skills lab: the user creates, tests and keeps their own skills here. Every skill is a real folder in `.claude/skills/<skill>/` (groups only in README: academy: udemy-learning; documents: docs-to-md, docs-to-md-exe; agent-workflow: project-state, agent-orchestration, context-discipline, prompt-craft); `scripts/link_skills.py <name>` junctions a skill into `~/.claude/skills/`. The former Learning Base Builder (Udemy engine) is now the academy skill udemy-learning; AI extraction and the Claude-skill exporter stay removed on purpose.

## Current state
2026-12-09 (committed 61e168a): domain folders dropped at the user's request, all skills flat in .claude/skills (tracked). User-level junctions: docs-to-md, docs-to-md-exe, project-state (old copies backed up to ~/.claude/skills-backup/). project-state hooks: repo `.claude/settings.json` calls `.claude/skills/project-state/scripts/state_hook.py`; user hooks call `~/.claude/skills/project-state/...` (a link). Benchmark harness in `tests/bench/`.

## In progress
- 2026-12-24: blog-writing audited and fixed with skill-auditor (run `output/skill-auditor/blog-writing-20261224/`; 36 findings, 35 confirmed by re-audit, the last 2 small gaps fixed after without re-audit). APPLIED, committed (c0b69b2), merged into master (fast-forward), branch fix-blog-writing deleted; not pushed. ~/.claude/skills/blog-writing now a link (old copy in ~/.claude/skills-backup/); machine paths in ~/.claude/blog-writing.config. Verified: regress + self-test pass via the link, frontmatter 9 passed. Not run: cover.mjs, preview vs backend, hook in a live session, the two subagents. Minor open: pack --repo takes one root in SKILL.md (Phase 4 allows several); dossier Brief has no project-root row.
- 2026-12-11: NEW skill `skill-auditor` (uncommitted): SKILL.md 10 steps, criteria v4 (45 items, file-scope SD-03/04), roles.md 10 roles, skill_lint.py + audit_report.py; pytest all pass. t3 test run done (`output/skill-auditor/t3-write-naibu-sekkei-20261211/`, pinned v1, gitignored): 497 results, 41 findings, 2 fix rounds in `fixed/`, NG 273 -> 61, gate FAIL with 6 open (F01 F04 F11 F20 F26 rename, F29) + 6 round-2 conflicts. vs no-skill baseline: caught 49/84 (+12 partly), 34 skill-only; 23 missed -> v4 per-file content checks.
- 2026-12-11: project-state per-session Stop tracking (committed 77b8cba, Kiro 1a7e790; `--track`); repo + user settings updated (backup ~/.claude/settings.json.bak-2026-12-11). Kiro profile: `install.py --kiro` (stop nudge via stderr, cannot block; untested in real Kiro). Verified: pytest 296 passed; CLI runs ok. Cost ~0.3 s/Edit, ~0.6 s/Bash.
- docs-to-md / docs-to-md-exe: .pptx support and trigger keywords committed as cf7a3e3; layout fixes in 7280e13 + 2d8ff60; all pushed to origin/master. Branch add-docs-to-md-skills was fully merged and deleted (2026-12-08). (decision in DECISIONS.md) ~/.claude/skills entries are links to .claude/skills/ (no re-sync). Still open: AGPL vs MIT; silent excepts. 2026-12-11 xlsx bug hunt (3 subagents) then fixed (committed ff348b3): ~25 Excel/CLI bugs, tests/test_excel_fixes.py, exe rebuilt (same pinned libs). Verified: docs-to-md 52 passed, root 273 passed; 16 real cresco xlsx: coverage 99.7% -> 100%, table glued to text 127 -> 0, exe output == Python output; an independent verifier subagent re-ran all repros (3 regressions + rounding found, fixed, re-checked). Heuristics in DECISIONS.md.
- 2026-12-09: Skills lab layout (decision in DECISIONS.md): one flat .claude/skills/ (domain folders of 2026-12-08 dropped); scripts/link_skills.py only links to ~/.claude/skills; udemy docs, sample/ and old README live in .claude/skills/udemy-learning; new root README and a repo section in CLAUDE.md. Verified: pytest 273 passed + docs-to-md 13 passed; user junctions repointed (--status). Committed 61e168a.
- 2026-12-08: project-state is user-level too (decision in DECISIONS.md): ~/.claude/skills/project-state + user hooks `--user` in ~/.claude/settings.json; folders without state get a one-time offer, declines go to ~/.claude/project-state/optout.txt. Verified: 254 tests pass (7 new); real hook command silent in this repo, offers in a fresh folder, silent after optout. Uncommitted. ~/.claude/skills/project-state is now a link, so no re-sync.
- Integration plan reached Step 5 (final report): hard baseline passed 15/15 bare, so by the locked rule nothing is built for orchestration/prompt/context (details in DECISIONS.md).

## Next
0. skill-auditor merged into master (fast-forward to 6b758a6; branch add-skill-auditor gone). Self-audit gate PASS (36 findings, NG 43 -> 0); pytest 331 passed. t3 round 3 still stopped (output/skill-auditor/t3-write-naibu-sekkei-20261211/).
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
- 2026-11-25: Hard baseline (21 sessions, 3.65 USD): bare passed H1-H3, H5, H6 15/15, so nothing is built for orchestration; H4 (decisions only in state) bare 0/3 vs skills 3/3, from the SessionStart hook (docs: DECISIONS.md).
- 2026-11-25: Stage A baseline (bare Claude Code, T1-T8 x 2, effort high): 16/16 pass, 4.13 USD API-equivalent, no skills needed; only T6 used subagents. Hard cases H1-H6 built with adversarial grader review, selfcheck 6 passed in both modes, H4 also in the skills arm, full suite 260 passed, 14 skipped.
- 2026-11-24: Contract spec A/B (wf_da046088-f4e, 80 agents): valid rate 100% in both arms (prose vs JSON Schema + example) on 4 contracts and 2 models, so the locked rule ships no schema files; value correctness was higher with the example (C1 1.0 vs 0.7, C2 0.9 vs 0.6), from the example not the schema (docs: DECISIONS.md).

## Open questions
- Where the three knowledge skills should finally live (project-state is now user-level too; plugin still possible).
- Whether to keep the 14-day / 30-commit staleness limits (my defaults, not user-specified).

## Constraints & gotchas
- Code comments English; CLI messages and project docs Vietnamese. Skills are English; replies to the user Vietnamese.
- `config.local.yaml` holds the Udemy token: never grep or print it.
- Interactive sessions hold project hooks back until the workspace trust dialog is accepted; `claude -p` and the SDK run them without it. additionalContext is capped at 10,000 chars.
- Ask decisions with AskUserQuestion, not chat lists.

## Last session
2026-12-24: blog-writing audit, fix and apply done (In progress, first line).
First thing next: push master if the user wants; the t3 open items (Next 0) are still unreported.
