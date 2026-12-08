# Project state
updated: 2026-12-08
head: 2d8ff60

## Goal & scope
Personal Learning Base Builder: Udemy course transcripts, quizzes and attachments become clean Markdown for NotebookLM/LLMs (Python engine, now the manual skill `.claude/skills/udemy-learning`: `python .claude/skills/udemy-learning/udemy.py <cmd>` from the work folder, SQLite). AI extraction (vocab/knowledge) and the Claude-skill exporter were removed on purpose; do not rebuild them unprompted.
Second track: an agent-productivity skill set under `.claude/skills/` that carries project state across sessions and encodes context, prompt and orchestration practice from the CCAR course. Now integrating the four skills into one engineering workflow (agent-orchestration as entry point, no 5th skill); only build what a benchmark shows is missing. Out of scope: other projects for now (workspace-local on purpose, for audit).

## Current state
Ingestion pipeline is complete and unchanged: login, fetch, import, clean, export notebooklm, stats. CCAR (`certified-claude-architect-masterclass-2026`) is the only dev/test course.
project-state (hooks + installer + structure lint) is the active skill; the three knowledge skills (context-discipline, prompt-craft, agent-orchestration) are manual references, now deduplicated with one owner per meaning. Benchmark harness in `tests/bench/` (committed T1-T8; H1-H6 uncommitted). Hooks are wired in `.claude/settings.json`.

## In progress
- docs-to-md / docs-to-md-exe: .pptx support and trigger keywords committed as cf7a3e3; layout fixes in 7280e13 + 2d8ff60; all pushed to origin/master. Branch add-docs-to-md-skills was fully merged and deleted (2026-12-08). (decision in DECISIONS.md) Copies in ~/.claude/skills synced to it (user-level shadows project: re-sync after every change). Still open: AGPL vs MIT; silent excepts; same-stem overwrite.
- 2026-12-08: .pptx layout fixes: generator default titles fall back to the filename; title-less slides take the first top-third text as title; footers dropped (footer/number/date placeholders, bottom-15% short text equal to the slide number or repeated on >= half the slides); XY-cut reading order (columns first, adjacent multi-column rows merged). Bug found on the way: PptxGenJS writes duplicate shape_ids, so shapes are matched by XML element. Verified: pytest 13 passed; real deck 221/221 runs kept, exe output == Python output; 25 cresco decks: only the repeated copyright footer (110) and 3 date placeholders dropped; exe 248/248. Exe rebuilt and both folders re-synced to ~/.claude/skills. Committed.
- 2026-12-08: Udemy engine moved into the manual skill udemy-learning (decision in DECISIONS.md): engine/, quiz.html, config.yaml, example config, requirements and engine tests under .claude/skills/udemy-learning; launcher udemy.py; config split into skill defaults + work-folder data/token. Verified: 270 passed (curl_cffi installed, so test_udemy_client runs now); CLI from another folder writes only there. Uncommitted.
- 2026-12-08: project-state is user-level too (decision in DECISIONS.md): ~/.claude/skills/project-state + user hooks `--user` in ~/.claude/settings.json; folders without state get a one-time offer, declines go to ~/.claude/project-state/optout.txt. Verified: 254 tests pass (7 new); real hook command silent in this repo, offers in a fresh folder, silent after optout. Uncommitted. Re-sync ~/.claude/skills/project-state after any change.
- Integration plan reached Step 5 (final report): hard baseline passed 15/15 bare, so by the locked rule nothing is built for orchestration/prompt/context (details in DECISIONS.md).

## Next
1. Give the user the final report (spec section 12) with the backward-compat notes (escalate-tool wording removed, head resume rule, run-record rule moved) and let them decide whether to add the workflow text to agent-orchestration anyway.
2. (done 2026-11-25: H cases committed as 090837e; this STATE.md edit stays uncommitted.)
3. (open) A harder, longer benchmark only if real use shows a gap; a sandbox cannot.
4. Watch whether `project-state` earns its keep over a few weeks (stale state? Stop nudges useful?).
5. Later: move the skills to user level or a plugin once audited (user's choice).

## Done
- 2026-12-08: Source tags stripped from the four workflow skills (414 x [CCAR NN] / [practice] / [D1-D5] plus the provenance sentences; the 5 mattpocock MIT attribution notes removed too, at the user's request; the source table stays in docs/agent-skills.md); docs/agent-skills.md updated, docs/SPEC.md left as history. Tests: 247 passed (test_udemy_client fails before and after: curl_cffi missing). Committed in 7280e13.
- 2026-12-08: docs-to-md .pptx support (cf7a3e3): parse_pptx.py, render_list keeps nesting, exe rebuilt with the same pinned libs + python-pptx 1.0.2; pytest 12 passed, frontmatter 7 passed; exe 248/248 real files under D:/cresco/30_TieuChuanHoa.
- 2026-11-25: Hard baseline (21 sessions, 3.65 USD): bare passed H1-H3, H5, H6 15/15, so nothing is built for orchestration; H4 (decisions only in state) bare 0/3 vs skills 3/3, from the SessionStart hook (docs: DECISIONS.md).
- 2026-11-25: Stage A baseline (bare Claude Code, T1-T8 x 2, effort high): 16/16 pass, 4.13 USD API-equivalent, no skills needed; only T6 used subagents. Hard cases H1-H6 built with adversarial grader review, selfcheck 6 passed in both modes, H4 also in the skills arm, full suite 260 passed, 14 skipped.
- 2026-11-24: Contract spec A/B (wf_da046088-f4e, 80 agents): valid rate 100% in both arms (prose vs JSON Schema + example) on 4 contracts and 2 models, so the locked rule ships no schema files; value correctness was higher with the example (C1 1.0 vs 0.7, C2 0.9 vs 0.6), from the example not the schema (docs: DECISIONS.md).
- 2026-11-24: Five extensions (wf_ffcf7da6-43f): STATE.md structure lint in the once-per-session Stop nudge + `state_hook.py check`, testing-prompts expansion, subtask criteria, handoff audit log, replan triggers; SKILL.md net-zero; 172 tests pass. Verifiers caught a secret leak in `check` (head: line) and non-UTF-8 crashes; both fixed and reproduced.
- 2026-11-24: mattpocock mechanisms adopted net-zero (phase-boundary tree, two-axis review, ADR gate, reference-not-copy, fail-closed hook example) + CCA-F domain map in docs/agent-skills.md; docs verifier was wrong once on the hook trust dialog, corrected from the hooks page verbatim.
- 2026-11-24: Quiz benchmark closed (docs/quiz-benchmark.md): Sonnet and Haiku, no skills, blind, ~100% on tests 1-3 and 59/60 on test 4; no rule passes the 30% rule; tests 5-6 stay sealed.

## Open questions
- Where the three knowledge skills should finally live (project-state is now user-level too; plugin still possible).
- Whether to keep the 14-day / 30-commit staleness limits (my defaults, not user-specified).

## Constraints & gotchas
- Code comments English; CLI messages and project docs Vietnamese. Skills are English; replies to the user Vietnamese.
- `config.local.yaml` holds the Udemy token: never grep or print it.
- Interactive sessions hold project hooks back until the workspace trust dialog is accepted; `claude -p` and the SDK run them without it. additionalContext is capped at 10,000 chars.
- Ask decisions with AskUserQuestion, not chat lists.

## Last session
Integration grilling settled (Q1-Q11), audit and ownership consolidation done, benchmark harness, Stage A and the hard baseline run; the locked rule says build nothing for orchestration. Left: final report to the user and their decision.
First thing next: nothing pending on docs-to-md; after any skill change, re-sync ~/.claude/skills. Then the integration final report (Next 1).
